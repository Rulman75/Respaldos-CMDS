from __future__ import annotations

import hashlib
import io
import json
import math
import re
import shutil
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from server.auth import create_access_token, decode_access_token, hash_password, verify_password
from server.config import BASE_DIR, Settings, save_settings, settings as default_settings
from server.models import AuditLog, BackupJob, Device, DiskSnapshot, UploadSession, User, create_session_factory, utcnow
from server.pdf_generator import generate_acta_pdf, generate_data_loss_report_pdf


VALID_CATEGORIES = {"PENDIENTE", "SLEP", "DESVINCULADO", "CONTINUA"}
VALID_PROFILES = {"SOLO_ARCHIVOS", "IMAGEN_COMPLETA", "HIBRIDO"}


def sanitize_name(value: str, fallback: str = "SIN_DATO") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (value or "").strip()).strip("._-")
    return cleaned[:64] or fallback


def sanitize_relative_path(rel_path: str) -> Path:
    parts = [p for p in Path(rel_path.replace("\\", "/")).parts if p not in ("", ".", "..", "/", "\\")]
    if not parts:
        raise HTTPException(status_code=400, detail="Ruta relativa inválida")
    safe_parts = [re.sub(r'[<>:"|?*]', "_", p) for p in parts]
    return Path(*safe_parts)


def get_disk_status(storage_root: str, min_free_gb: float) -> dict:
    Path(storage_root).mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(storage_root)
    total_gb = round(usage.total / (1024**3), 2)
    used_gb = round(usage.used / (1024**3), 2)
    free_gb = round(usage.free / (1024**3), 2)
    return {
        "total_gb": total_gb,
        "used_gb": used_gb,
        "free_gb": free_gb,
        "used_percent": round((usage.used / usage.total) * 100, 1) if usage.total else 0.0,
        "min_free_disk_gb": min_free_gb,
        "safety_brake_active": free_gb < min_free_gb,
    }


# --- Pydantic Schemas ---


class LoginRequest(BaseModel):
    username: str
    password: str


class CreateUserRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    full_name: str = Field(min_length=2, max_length=128)
    password: str = Field(min_length=6, max_length=128)
    role: str = Field(default="operador")


class UpdateUserStatusRequest(BaseModel):
    is_active: bool


class ResetPasswordRequest(BaseModel):
    new_password: str = Field(min_length=6, max_length=128)


class DeviceRegisterRequest(BaseModel):
    hostname: str
    ip_address: Optional[str] = None
    subnet_vlan: Optional[str] = None
    ad_user: Optional[str] = None
    department: Optional[str] = None
    os_version: Optional[str] = None
    disk_total_gb: float = 0.0
    disk_used_gb: float = 0.0
    estimated_files_gb: float = 0.0
    category: Optional[str] = None
    backup_profile: Optional[str] = None
    agent_version: str = "1.0.0"


class DeviceUpdateRequest(BaseModel):
    department: Optional[str] = None
    ad_user: Optional[str] = None
    subnet_vlan: Optional[str] = None
    category: Optional[str] = None
    backup_profile: Optional[str] = None
    notes: Optional[str] = None


class BulkClassifyRequest(BaseModel):
    device_ids: List[int]
    category: Optional[str] = None
    backup_profile: Optional[str] = None
    department: Optional[str] = None


class CreateJobsRequest(BaseModel):
    device_ids: List[int]
    bandwidth_limit_mbps: Optional[int] = None
    profile_override: Optional[str] = None


class HeartbeatRequest(BaseModel):
    hostname: str
    ip_address: Optional[str] = None
    estimated_files_gb: Optional[float] = None
    disk_used_gb: Optional[float] = None


class UploadInitRequest(BaseModel):
    job_id: int
    relative_path: str
    artifact_type: str = "ARCHIVO"  # ARCHIVO | IMAGEN | MANIFIESTO
    total_size: int = Field(ge=0)
    chunk_size: int = Field(gt=0)
    expected_sha256: Optional[str] = None


class JobCompleteRequest(BaseModel):
    manifest_sha256: str
    files_count: int = 0
    total_bytes: int = 0
    notes: Optional[str] = None


class JobFailRequest(BaseModel):
    error_message: str


class SettingsUpdateRequest(BaseModel):
    min_free_disk_gb: Optional[float] = None
    max_concurrent_jobs: Optional[int] = None
    default_bandwidth_mbps: Optional[int] = None
    public_url: Optional[str] = None


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    cfg = custom_settings or default_settings
    Path(cfg.storage_root).mkdir(parents=True, exist_ok=True)
    _, SessionLocal = create_session_factory(cfg.db_path)

    # Seed default admin user if empty
    with SessionLocal() as db:
        if db.query(User).count() == 0:
            admin = User(
                username=cfg.default_admin_user,
                full_name="Administrador TI CMDS",
                role="admin",
                password_hash=hash_password(cfg.default_admin_password),
                is_active=True,
            )
            db.add(admin)
            db.commit()

    app = FastAPI(title=cfg.app_name, version="1.0.0")
    app.state.settings = cfg
    app.state.SessionLocal = SessionLocal

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def log_audit(db: Session, actor: str, action: str, target: str, details: str = ""):
        db.add(AuditLog(actor=actor, action=action, target=target, details=details))

    def require_user(
        authorization: Optional[str] = Header(default=None),
        db: Session = Depends(get_db),
    ) -> User:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token requerido")
        token = authorization.split(" ", 1)[1].strip()
        payload = decode_access_token(token)
        if not payload:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token inválido o expirado")
        user = db.query(User).filter(User.username == payload["sub"], User.is_active.is_(True)).first()
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuario no activo")
        return user

    def require_agent(x_agent_token: Optional[str] = Header(default=None)):
        if not x_agent_token or x_agent_token != cfg.agent_token:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token de agente inválido")
        return True

    def serialize_device(d: Device) -> dict:
        now = utcnow()
        last_seen = d.last_seen
        if last_seen and last_seen.tzinfo is None:
            last_seen = last_seen.replace(tzinfo=timezone.utc)
        is_online = bool(last_seen and (now - last_seen) <= timedelta(minutes=5))
        latest_job = sorted(d.jobs, key=lambda j: j.id, reverse=True)[0] if d.jobs else None
        init_disk = d.initial_disk_used_gb if d.initial_disk_used_gb is not None else d.disk_used_gb
        init_files = d.initial_estimated_files_gb if d.initial_estimated_files_gb is not None else d.estimated_files_gb
        disk_delta = round((d.disk_used_gb or 0.0) - (init_disk or 0.0), 2)
        return {
            "id": d.id,
            "hostname": d.hostname,
            "ip_address": d.ip_address,
            "subnet_vlan": d.subnet_vlan,
            "ad_user": d.ad_user,
            "department": d.department,
            "os_version": d.os_version,
            "disk_total_gb": d.disk_total_gb,
            "disk_used_gb": d.disk_used_gb,
            "estimated_files_gb": d.estimated_files_gb,
            "initial_disk_used_gb": init_disk,
            "initial_estimated_files_gb": init_files,
            "disk_delta_gb": disk_delta,
            "category": d.category,
            "backup_profile": d.backup_profile,
            "notes": d.notes,
            "agent_version": d.agent_version,
            "last_seen": d.last_seen.isoformat() if d.last_seen else None,
            "is_online": is_online,
            "latest_job": (
                {
                    "id": latest_job.id,
                    "status": latest_job.status,
                    "progress_percent": (
                        round((latest_job.uploaded_bytes / latest_job.total_bytes) * 100, 1)
                        if latest_job.total_bytes
                        else (100.0 if latest_job.status == "COMPLETADO" else 0.0)
                    ),
                    "acta_code": latest_job.acta_code,
                    "has_acta": bool(latest_job.acta_pdf_path and Path(latest_job.acta_pdf_path).exists()),
                }
                if latest_job
                else None
            ),
        }

    def serialize_job(j: BackupJob) -> dict:
        est_gb = 0.0
        if j.device:
            if j.profile in ("IMAGEN_COMPLETA", "HIBRIDO"):
                est_gb = round((j.device.disk_used_gb or 0.0) * 0.55, 2)
            else:
                est_gb = round((j.device.estimated_files_gb or 0.0) * 0.75, 2)
        estimated_bytes = int(est_gb * (1024**3))
        uploaded = j.uploaded_bytes or 0
        known_total = j.total_bytes or 0
        if j.status == "COMPLETADO":
            display_total = known_total or uploaded
            progress = 100.0
        else:
            display_total = max(known_total, estimated_bytes)
            if display_total > 0:
                progress = round(min(99.0, (uploaded / display_total) * 100), 1)
            else:
                progress = 0.0
        latest_upload = sorted(j.uploads, key=lambda u: u.created_at or utcnow(), reverse=True)[0] if j.uploads else None
        completed_packages = sum(1 for u in j.uploads if u.completed and u.artifact_type != "MANIFIESTO")
        current_pkg = None
        current_pkg_chunks_done = 0
        current_pkg_chunks_total = 0
        if latest_upload and latest_upload.artifact_type != "MANIFIESTO":
            current_pkg = latest_upload.relative_path
            try:
                current_pkg_chunks_done = len(json.loads(latest_upload.received_chunks_json or "[]"))
            except Exception:
                current_pkg_chunks_done = 0
            current_pkg_chunks_total = latest_upload.total_chunks or 0

        now = utcnow()
        agent_online = False
        minutes_since_seen = None
        if j.device and j.device.last_seen:
            ls = j.device.last_seen
            if ls.tzinfo is None:
                ls = ls.replace(tzinfo=timezone.utc)
            delta_min = int((now - ls).total_seconds() // 60)
            minutes_since_seen = max(0, delta_min)
            agent_online = (now - ls) <= timedelta(minutes=5)

        return {
            "id": j.id,
            "device_id": j.device_id,
            "hostname": j.device.hostname if j.device else "—",
            "ad_user": j.device.ad_user if j.device else "—",
            "department": j.device.department if j.device else "—",
            "subnet_vlan": j.device.subnet_vlan if j.device else "—",
            "agent_online": agent_online,
            "minutes_since_seen": minutes_since_seen,
            "category_snapshot": j.category_snapshot,
            "profile": j.profile,
            "status": j.status,
            "total_bytes": known_total,
            "estimated_bytes": estimated_bytes,
            "display_total_bytes": display_total,
            "uploaded_bytes": uploaded,
            "progress_percent": progress,
            "files_count": j.files_count,
            "completed_packages": completed_packages or (j.files_count or 0),
            "current_package": current_pkg,
            "current_pkg_chunks_done": current_pkg_chunks_done,
            "current_pkg_chunks_total": current_pkg_chunks_total,
            "bandwidth_limit_mbps": j.bandwidth_limit_mbps,
            "storage_path": j.storage_path,
            "manifest_sha256": j.manifest_sha256,
            "acta_code": j.acta_code,
            "has_acta": bool(j.acta_pdf_path and Path(j.acta_pdf_path).exists()),
            "error_message": j.error_message,
            "created_by": j.created_by,
            "started_at": j.started_at.isoformat() if j.started_at else None,
            "finished_at": j.finished_at.isoformat() if j.finished_at else None,
            "created_at": j.created_at.isoformat() if j.created_at else None,
        }

    # --- Health ---
    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "app": cfg.app_name,
            "disk": get_disk_status(cfg.storage_root, cfg.min_free_disk_gb),
        }

    # --- Auth & Users ---
    @app.post("/api/auth/login")
    def login(body: LoginRequest, db: Session = Depends(get_db)):
        user = db.query(User).filter(User.username == body.username, User.is_active.is_(True)).first()
        if not user or not verify_password(body.password, user.password_hash):
            raise HTTPException(status_code=401, detail="Credenciales incorrectas")
        token = create_access_token(user.username, user.role)
        log_audit(db, user.username, "LOGIN", "panel", "Inicio de sesión exitoso")
        db.commit()
        return {
            "access_token": token,
            "token_type": "bearer",
            "user": {"id": user.id, "username": user.username, "full_name": user.full_name, "role": user.role},
        }

    @app.get("/api/auth/me")
    def auth_me(user: User = Depends(require_user)):
        return {"id": user.id, "username": user.username, "full_name": user.full_name, "role": user.role}

    @app.get("/api/users")
    def list_users(user: User = Depends(require_user), db: Session = Depends(get_db)):
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Solo administradores pueden ver usuarios")
        users = db.query(User).order_by(User.id.asc()).all()
        return [
            {
                "id": u.id,
                "username": u.username,
                "full_name": u.full_name,
                "role": u.role,
                "is_active": u.is_active,
                "created_at": u.created_at.isoformat(),
            }
            for u in users
        ]

    @app.post("/api/users", status_code=201)
    def create_user(body: CreateUserRequest, user: User = Depends(require_user), db: Session = Depends(get_db)):
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Solo administradores pueden crear usuarios")
        if body.role not in ("admin", "operador"):
            raise HTTPException(status_code=400, detail="Rol inválido")
        if db.query(User).filter(User.username == body.username).first():
            raise HTTPException(status_code=409, detail="El usuario ya existe")
        new_user = User(
            username=body.username,
            full_name=body.full_name,
            role=body.role,
            password_hash=hash_password(body.password),
            is_active=True,
        )
        db.add(new_user)
        log_audit(db, user.username, "CREATE_USER", body.username, f"Rol: {body.role}")
        db.commit()
        db.refresh(new_user)
        return {"id": new_user.id, "username": new_user.username, "full_name": new_user.full_name, "role": new_user.role}

    @app.patch("/api/users/{user_id}/status")
    def update_user_status(
        user_id: int,
        body: UpdateUserStatusRequest,
        user: User = Depends(require_user),
        db: Session = Depends(get_db),
    ):
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Solo administradores pueden modificar usuarios")
        target = db.query(User).filter(User.id == user_id).first()
        if not target:
            raise HTTPException(status_code=404, detail="Usuario no encontrado")
        if target.id == user.id and not body.is_active:
            raise HTTPException(status_code=400, detail="No puedes deshabilitar tu propio usuario en sesión")
        target.is_active = body.is_active
        estado = "HABILITADO" if body.is_active else "DESHABILITADO"
        log_audit(db, user.username, "USER_STATUS", target.username, f"Estado cambiado a {estado}")
        db.commit()
        return {"id": target.id, "username": target.username, "is_active": target.is_active}

    @app.post("/api/users/{user_id}/reset-password")
    def reset_user_password(
        user_id: int,
        body: ResetPasswordRequest,
        user: User = Depends(require_user),
        db: Session = Depends(get_db),
    ):
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Solo administradores pueden resetear contraseñas")
        target = db.query(User).filter(User.id == user_id).first()
        if not target:
            raise HTTPException(status_code=404, detail="Usuario no encontrado")
        target.password_hash = hash_password(body.new_password)
        log_audit(db, user.username, "RESET_PASSWORD", target.username, "Contraseña restablecida por administrador")
        db.commit()
        return {"status": "ok", "username": target.username}

    # --- Dashboard & Settings ---
    @app.get("/api/dashboard/summary")
    def dashboard_summary(user: User = Depends(require_user), db: Session = Depends(get_db)):
        devices = db.query(Device).all()
        jobs = db.query(BackupJob).all()

        by_category = {cat: 0 for cat in VALID_CATEGORIES}
        estimated_total_gb = 0.0
        for d in devices:
            by_category[d.category] = by_category.get(d.category, 0) + 1
            if d.backup_profile in ("IMAGEN_COMPLETA", "HIBRIDO"):
                # Estimación conservadora comprimida ~55% del disco usado
                estimated_total_gb += round(d.disk_used_gb * 0.55, 2)
            else:
                estimated_total_gb += round(d.estimated_files_gb * 0.75, 2)

        jobs_by_status = {}
        total_backed_up_bytes = 0
        for j in jobs:
            jobs_by_status[j.status] = jobs_by_status.get(j.status, 0) + 1
            if j.status == "COMPLETADO":
                total_backed_up_bytes += j.total_bytes or 0

        disk = get_disk_status(cfg.storage_root, cfg.min_free_disk_gb)
        return {
            "total_devices": len(devices),
            "by_category": by_category,
            "jobs_by_status": jobs_by_status,
            "total_backed_up_gb": round(total_backed_up_bytes / (1024**3), 2),
            "estimated_pending_gb": round(estimated_total_gb, 2),
            "disk": disk,
            "settings": {
                "min_free_disk_gb": cfg.min_free_disk_gb,
                "max_concurrent_jobs": cfg.max_concurrent_jobs,
                "default_bandwidth_mbps": cfg.default_bandwidth_mbps,
                "public_url": cfg.public_url,
                "storage_root": cfg.storage_root,
                "agent_token_preview": f"{cfg.agent_token[:10]}...{cfg.agent_token[-4:]}",
            },
        }

    @app.patch("/api/settings")
    def update_settings(body: SettingsUpdateRequest, user: User = Depends(require_user), db: Session = Depends(get_db)):
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Solo administradores pueden cambiar la configuración")
        if body.min_free_disk_gb is not None:
            cfg.min_free_disk_gb = max(10.0, body.min_free_disk_gb)
        if body.max_concurrent_jobs is not None:
            cfg.max_concurrent_jobs = max(1, min(30, body.max_concurrent_jobs))
        if body.default_bandwidth_mbps is not None:
            cfg.default_bandwidth_mbps = max(1, min(1000, body.default_bandwidth_mbps))
        if body.public_url is not None:
            cfg.public_url = body.public_url.rstrip("/")
        save_settings(cfg)
        log_audit(db, user.username, "UPDATE_SETTINGS", "server", body.model_dump_json(exclude_none=True))
        db.commit()
        return {"status": "ok"}

    # --- Devices ---
    @app.get("/api/devices")
    def list_devices(
        category: Optional[str] = None,
        search: Optional[str] = None,
        user: User = Depends(require_user),
        db: Session = Depends(get_db),
    ):
        q = db.query(Device)
        if category and category in VALID_CATEGORIES:
            q = q.filter(Device.category == category)
        devices = q.order_by(Device.last_seen.desc()).all()
        if search:
            term = search.lower()
            devices = [
                d
                for d in devices
                if term in (d.hostname or "").lower()
                or term in (d.ad_user or "").lower()
                or term in (d.department or "").lower()
                or term in (d.ip_address or "").lower()
                or term in (d.subnet_vlan or "").lower()
            ]
        return [serialize_device(d) for d in devices]

    def sync_device_category_to_jobs(db: Session, device: Device, new_category: str):
        for job in device.jobs:
            if job.status in ("EN_COLA", "EN_PROGRESO", "PAUSADO", "COMPLETADO"):
                job.category_snapshot = new_category
                if job.status == "COMPLETADO" and job.acta_pdf_path and job.acta_code:
                    generate_acta_pdf(
                        Path(job.acta_pdf_path),
                        acta_code=job.acta_code,
                        hostname=device.hostname,
                        ip_address=device.ip_address or "—",
                        subnet_vlan=device.subnet_vlan or "—",
                        ad_user=device.ad_user or "—",
                        department=device.department or "Sin Asignar",
                        os_version=device.os_version or "Windows",
                        category=new_category,
                        profile=job.profile,
                        files_count=job.files_count or 0,
                        total_bytes=job.total_bytes or 0,
                        storage_path=job.storage_path or "",
                        manifest_sha256=job.manifest_sha256 or "",
                        started_at=job.started_at,
                        finished_at=job.finished_at,
                        operator_name=job.created_by or "Equipo TI CMDS",
                        notes=device.notes or "",
                    )

    @app.patch("/api/devices/{device_id}")
    def update_device(
        device_id: int,
        body: DeviceUpdateRequest,
        user: User = Depends(require_user),
        db: Session = Depends(get_db),
    ):
        device = db.query(Device).filter(Device.id == device_id).first()
        if not device:
            raise HTTPException(status_code=404, detail="Equipo no encontrado")
        if body.category is not None:
            if body.category not in VALID_CATEGORIES:
                raise HTTPException(status_code=400, detail="Categoría inválida")
            device.category = body.category
            sync_device_category_to_jobs(db, device, body.category)
        if body.backup_profile is not None:
            if body.backup_profile not in VALID_PROFILES:
                raise HTTPException(status_code=400, detail="Perfil de respaldo inválido")
            device.backup_profile = body.backup_profile
        if body.department is not None:
            device.department = body.department
        if body.ad_user is not None:
            device.ad_user = body.ad_user
        if body.subnet_vlan is not None:
            device.subnet_vlan = body.subnet_vlan
        if body.notes is not None:
            device.notes = body.notes
        log_audit(db, user.username, "UPDATE_DEVICE", device.hostname, body.model_dump_json(exclude_none=True))
        db.commit()
        db.refresh(device)
        return serialize_device(device)

    @app.post("/api/devices/bulk-classify")
    def bulk_classify(body: BulkClassifyRequest, user: User = Depends(require_user), db: Session = Depends(get_db)):
        if body.category and body.category not in VALID_CATEGORIES:
            raise HTTPException(status_code=400, detail="Categoría inválida")
        if body.backup_profile and body.backup_profile not in VALID_PROFILES:
            raise HTTPException(status_code=400, detail="Perfil inválido")
        devices = db.query(Device).filter(Device.id.in_(body.device_ids)).all()
        for d in devices:
            if body.category:
                d.category = body.category
                sync_device_category_to_jobs(db, d, body.category)
            if body.backup_profile:
                d.backup_profile = body.backup_profile
            if body.department:
                d.department = body.department
        log_audit(
            db,
            user.username,
            "BULK_CLASSIFY",
            f"{len(devices)} equipos",
            body.model_dump_json(exclude_none=True),
        )
        db.commit()
        return {"updated": len(devices)}

    # --- Jobs ---
    @app.get("/api/jobs")
    def list_jobs(status_filter: Optional[str] = None, user: User = Depends(require_user), db: Session = Depends(get_db)):
        q = db.query(BackupJob)
        if status_filter:
            q = q.filter(BackupJob.status == status_filter)
        jobs = q.order_by(BackupJob.id.desc()).limit(500).all()
        return [serialize_job(j) for j in jobs]

    @app.post("/api/jobs", status_code=201)
    def create_jobs(body: CreateJobsRequest, user: User = Depends(require_user), db: Session = Depends(get_db)):
        disk = get_disk_status(cfg.storage_root, cfg.min_free_disk_gb)
        if disk["safety_brake_active"]:
            raise HTTPException(
                status_code=507,
                detail=f"Freno de seguridad activo: solo quedan {disk['free_gb']} GB libres (mínimo {cfg.min_free_disk_gb} GB).",
            )

        created = []
        skipped = []
        for dev_id in body.device_ids:
            device = db.query(Device).filter(Device.id == dev_id).first()
            if not device:
                continue
            active = (
                db.query(BackupJob)
                .filter(BackupJob.device_id == dev_id, BackupJob.status.in_(["EN_COLA", "EN_PROGRESO", "PAUSADO", "ERROR"]))
                .order_by(BackupJob.id.desc())
                .first()
            )
            if active:
                if active.status == "ERROR":
                    # Reanudar el trabajo en ERROR en lugar de crear un duplicado
                    active.status = "EN_COLA"
                    active.error_message = None
                    active.bandwidth_limit_mbps = body.bandwidth_limit_mbps or cfg.default_bandwidth_mbps
                    log_audit(db, user.username, "JOB_AUTO_RESUME", device.hostname, f"Reanudado Job #{active.id} sin duplicar")
                    created.append(serialize_job(active))
                else:
                    skipped.append(f"{device.hostname} (ya está {active.status})")
                continue

            profile = body.profile_override or device.backup_profile
            if profile not in VALID_PROFILES:
                profile = "SOLO_ARCHIVOS"

            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            cat_dir = sanitize_name(device.category, "PENDIENTE")
            dept_dir = sanitize_name(device.department or "General", "General")
            leaf_dir = f"{sanitize_name(device.hostname)}_{sanitize_name(device.ad_user or 'sin_usuario')}_{stamp}"
            storage_dir = Path(cfg.storage_root) / cat_dir / dept_dir / leaf_dir
            storage_dir.mkdir(parents=True, exist_ok=True)

            job = BackupJob(
                device_id=device.id,
                category_snapshot=device.category,
                profile=profile,
                status="EN_COLA",
                bandwidth_limit_mbps=body.bandwidth_limit_mbps or cfg.default_bandwidth_mbps,
                storage_path=str(storage_dir),
                created_by=user.username,
            )
            db.add(job)
            db.flush()
            log_audit(db, user.username, "ENQUEUE_JOB", device.hostname, f"Job #{job.id} ({profile})")
            created.append(serialize_job(job))

        db.commit()
        return {"created": created, "count": len(created), "skipped": skipped}

    @app.delete("/api/jobs/{job_id}")
    def delete_job(job_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
        job = db.query(BackupJob).filter(BackupJob.id == job_id).first()
        if not job:
            raise HTTPException(status_code=404, detail="Trabajo no encontrado")
        if job.status not in ("CANCELADO", "ERROR"):
            raise HTTPException(
                status_code=400,
                detail="Solo se pueden eliminar trabajos en estado CANCELADO o ERROR (primero cancélalo si está activo).",
            )
        host = job.device.hostname if job.device else f"Job #{job.id}"
        db.delete(job)
        log_audit(db, user.username, "DELETE_JOB", host, f"Eliminado registro duplicado/cancelado Job #{job_id}")
        db.commit()
        return {"deleted": job_id}

    @app.post("/api/jobs/{job_id}/{action}")
    def control_job(job_id: int, action: str, user: User = Depends(require_user), db: Session = Depends(get_db)):
        job = db.query(BackupJob).filter(BackupJob.id == job_id).first()
        if not job:
            raise HTTPException(status_code=404, detail="Trabajo no encontrado")
        if action == "pause" and job.status in ("EN_COLA", "EN_PROGRESO"):
            job.status = "PAUSADO"
        elif action == "resume" and job.status in ("PAUSADO", "ERROR"):
            job.status = "EN_COLA"
            job.error_message = None
            job.bandwidth_limit_mbps = cfg.default_bandwidth_mbps
        elif action == "cancel" and job.status not in ("COMPLETADO",):
            job.status = "CANCELADO"
        else:
            raise HTTPException(status_code=400, detail=f"Acción '{action}' no permitida en estado {job.status}")
        log_audit(db, user.username, f"JOB_{action.upper()}", f"Job #{job.id}", job.device.hostname if job.device else "")
        db.commit()
        return serialize_job(job)

    @app.get("/api/jobs/{job_id}/acta")
    def download_acta(job_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
        job = db.query(BackupJob).filter(BackupJob.id == job_id).first()
        if not job or not job.acta_pdf_path or not Path(job.acta_pdf_path).exists():
            raise HTTPException(status_code=404, detail="Acta PDF no disponible para este respaldo")
        filename = f"{job.acta_code or f'Acta_Job_{job.id}'}.pdf"
        return FileResponse(job.acta_pdf_path, media_type="application/pdf", filename=filename)

    @app.get("/api/audit")
    def list_audit(user: User = Depends(require_user), db: Session = Depends(get_db)):
        logs = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(200).all()
        return [
            {
                "id": l.id,
                "actor": l.actor,
                "action": l.action,
                "target": l.target,
                "details": l.details,
                "created_at": l.created_at.isoformat(),
            }
            for l in logs
        ]

    def _build_data_loss_rows(db: Session, min_drop_gb: float = 0.0) -> list[dict]:
        devices = db.query(Device).all()
        rows = []
        for d in devices:
            init_disk = d.initial_disk_used_gb if d.initial_disk_used_gb is not None else (d.disk_used_gb or 0.0)
            curr_disk = d.disk_used_gb or 0.0
            delta = round(curr_disk - init_disk, 2)
            drop_gb = round(max(0.0, -delta), 2)
            if drop_gb < min_drop_gb:
                continue
            drop_pct = round((drop_gb / init_disk) * 100, 1) if init_disk > 0 else 0.0
            latest_job = sorted(d.jobs, key=lambda j: j.id, reverse=True)[0] if d.jobs else None
            snaps = (
                db.query(DiskSnapshot)
                .filter(DiskSnapshot.device_id == d.id)
                .order_by(DiskSnapshot.id.desc())
                .limit(5)
                .all()
            )
            rows.append(
                {
                    "id": d.id,
                    "hostname": d.hostname,
                    "ip_address": d.ip_address,
                    "subnet_vlan": d.subnet_vlan,
                    "ad_user": d.ad_user,
                    "department": d.department,
                    "category": d.category,
                    "backup_profile": d.backup_profile,
                    "initial_disk_used_gb": round(init_disk, 2),
                    "disk_used_gb": round(curr_disk, 2),
                    "disk_delta_gb": delta,
                    "drop_gb": drop_gb,
                    "drop_percent": drop_pct,
                    "initial_estimated_files_gb": round(
                        d.initial_estimated_files_gb if d.initial_estimated_files_gb is not None else (d.estimated_files_gb or 0.0),
                        2,
                    ),
                    "estimated_files_gb": round(d.estimated_files_gb or 0.0, 2),
                    "latest_job_status": latest_job.status if latest_job else "Sin respaldo",
                    "acta_code": latest_job.acta_code if latest_job else None,
                    "last_seen": d.last_seen.isoformat() if d.last_seen else None,
                    "snapshots_count": len(snaps),
                }
            )
        rows.sort(key=lambda r: r["disk_delta_gb"])
        return rows

    @app.get("/api/reports/data-loss")
    def report_data_loss(
        min_drop_gb: float = 0.0,
        user: User = Depends(require_user),
        db: Session = Depends(get_db),
    ):
        rows = _build_data_loss_rows(db, min_drop_gb=min_drop_gb)
        total_drop_gb = round(sum(r["drop_gb"] for r in rows), 2)
        affected_gt_1gb = sum(1 for r in rows if r["drop_gb"] >= 1.0)
        return {
            "items": rows,
            "total_devices": len(rows),
            "affected_gt_1gb": affected_gt_1gb,
            "total_drop_gb": total_drop_gb,
        }

    @app.get("/api/reports/data-loss/pdf")
    def report_data_loss_pdf(
        min_drop_gb: float = 1.0,
        user: User = Depends(require_user),
        db: Session = Depends(get_db),
    ):
        rows = _build_data_loss_rows(db, min_drop_gb=min_drop_gb)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        out_path = Path(cfg.storage_root) / "_reportes" / f"Reporte_Variacion_CMDS_{stamp}.pdf"
        generate_data_loss_report_pdf(out_path, rows=rows, min_drop_gb=min_drop_gb, generated_by=user.full_name or user.username)
        return FileResponse(str(out_path), media_type="application/pdf", filename=f"Reporte_Variacion_CMDS_{stamp}.pdf")

    # --- Portable Agent Bundle Download (Anti-Sophos Native PowerShell + Optional Python) ---
    @app.get("/api/download/agent-bundle")
    def download_agent_bundle(request: Request, user: User = Depends(require_user)):
        server_url = cfg.public_url
        if "localhost" in server_url and request.headers.get("host"):
            scheme = request.url.scheme or "http"
            server_url = f"{scheme}://{request.headers['host']}"

        agent_dir = BASE_DIR / "agent"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            agent_cfg = {
                "server_url": server_url.rstrip("/"),
                "agent_token": cfg.agent_token,
                "chunk_size_mb": cfg.chunk_size_mb,
                "poll_interval_seconds": 10,
                "verify_ssl": False,
            }
            zf.writestr("CMDS-Agente-Portatil/agent_config.json", json.dumps(agent_cfg, indent=2))
            for fname in ("CMDS-Agente.ps1", "Iniciar-Respaldo.bat", "Iniciar-Respaldo-Oculto.bat", "cmds_agent.py", "README_AGENTE.txt"):
                fpath = agent_dir / fname
                if fpath.exists():
                    zf.write(fpath, arcname=f"CMDS-Agente-Portatil/{fname}")

        buf.seek(0)
        return StreamingResponse(
            buf,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="CMDS-Agente-Portatil.zip"'},
        )

    # --- Agent Endpoints (Push over HTTPS, Authenticated with X-Agent-Token) ---
    @app.post("/api/agent/register")
    def agent_register(
        body: DeviceRegisterRequest,
        request: Request,
        _: bool = Depends(require_agent),
        db: Session = Depends(get_db),
    ):
        hostname = body.hostname.strip().upper()
        device = db.query(Device).filter(Device.hostname == hostname).first()
        client_ip = body.ip_address or (request.client.host if request.client else None)

        if not device:
            device = Device(
                hostname=hostname,
                ip_address=client_ip,
                subnet_vlan=body.subnet_vlan,
                ad_user=body.ad_user,
                department=body.department or "Sin Asignar",
                os_version=body.os_version,
                disk_total_gb=body.disk_total_gb,
                disk_used_gb=body.disk_used_gb,
                estimated_files_gb=body.estimated_files_gb,
                initial_disk_used_gb=body.disk_used_gb,
                initial_estimated_files_gb=body.estimated_files_gb,
                category=body.category if body.category in VALID_CATEGORIES else "PENDIENTE",
                backup_profile=body.backup_profile if body.backup_profile in VALID_PROFILES else "SOLO_ARCHIVOS",
                agent_version=body.agent_version,
                last_seen=utcnow(),
            )
            db.add(device)
            log_audit(
                db,
                f"agent:{hostname}",
                "AGENT_REGISTER",
                hostname,
                f"IP {client_ip} | VLAN {body.subnet_vlan} | Inicial: Disco {body.disk_used_gb} GB / Est. {body.estimated_files_gb} GB",
            )
        else:
            device.ip_address = client_ip or device.ip_address
            if body.subnet_vlan:
                device.subnet_vlan = body.subnet_vlan
            if body.ad_user:
                device.ad_user = body.ad_user
            if body.department and device.department == "Sin Asignar":
                device.department = body.department
            if body.os_version:
                device.os_version = body.os_version
            device.disk_total_gb = body.disk_total_gb or device.disk_total_gb
            device.disk_used_gb = body.disk_used_gb or device.disk_used_gb
            device.estimated_files_gb = body.estimated_files_gb or device.estimated_files_gb
            if device.initial_disk_used_gb is None and body.disk_used_gb:
                device.initial_disk_used_gb = body.disk_used_gb
            if device.initial_estimated_files_gb is None and body.estimated_files_gb:
                device.initial_estimated_files_gb = body.estimated_files_gb
            device.agent_version = body.agent_version
            device.last_seen = utcnow()

        db.commit()
        db.refresh(device)
        return {"device_id": device.id, "hostname": device.hostname, "category": device.category, "profile": device.backup_profile}

    @app.post("/api/agent/heartbeat")
    def agent_heartbeat(
        body: HeartbeatRequest,
        request: Request,
        _: bool = Depends(require_agent),
        db: Session = Depends(get_db),
    ):
        hostname = body.hostname.strip().upper()
        device = db.query(Device).filter(Device.hostname == hostname).first()
        if not device:
            raise HTTPException(status_code=404, detail="Equipo no registrado")

        device.last_seen = utcnow()
        if body.ip_address:
            device.ip_address = body.ip_address
        elif request.client:
            device.ip_address = request.client.host
        if body.estimated_files_gb is not None:
            device.estimated_files_gb = body.estimated_files_gb
        if body.disk_used_gb is not None and body.disk_used_gb > 0:
            prev_disk = device.disk_used_gb or 0.0
            if device.initial_disk_used_gb is None:
                device.initial_disk_used_gb = body.disk_used_gb
            device.disk_used_gb = body.disk_used_gb
            if abs(body.disk_used_gb - prev_disk) >= 0.5:
                delta_init = round(body.disk_used_gb - (device.initial_disk_used_gb or body.disk_used_gb), 2)
                db.add(
                    DiskSnapshot(
                        device_id=device.id,
                        disk_used_gb=body.disk_used_gb,
                        estimated_files_gb=device.estimated_files_gb or 0.0,
                        delta_from_initial_gb=delta_init,
                        source="heartbeat",
                    )
                )
                if body.disk_used_gb - prev_disk <= -1.0:
                    log_audit(
                        db,
                        f"agent:{hostname}",
                        "DISK_DROP_DETECTED",
                        hostname,
                        f"Disco bajó de {prev_disk:.2f} GB a {body.disk_used_gb:.2f} GB (delta vs inicial: {delta_init:+.2f} GB)",
                    )

        disk = get_disk_status(cfg.storage_root, cfg.min_free_disk_gb)
        assigned_job = None

        # Check if device already has an active job in progress
        in_progress = (
            db.query(BackupJob)
            .filter(BackupJob.device_id == device.id, BackupJob.status == "EN_PROGRESO")
            .first()
        )
        if in_progress:
            if disk["safety_brake_active"]:
                in_progress.status = "PAUSADO"
                in_progress.error_message = "Pausado automáticamente por freno de seguridad de disco"
            else:
                assigned_job = in_progress
        elif not disk["safety_brake_active"]:
            active_count = db.query(func.count(BackupJob.id)).filter(BackupJob.status == "EN_PROGRESO").scalar() or 0
            if active_count < cfg.max_concurrent_jobs:
                queued = (
                    db.query(BackupJob)
                    .filter(BackupJob.device_id == device.id, BackupJob.status == "EN_COLA")
                    .order_by(BackupJob.id.asc())
                    .first()
                )
                if queued:
                    queued.status = "EN_PROGRESO"
                    if not queued.started_at:
                        queued.started_at = utcnow()
                    assigned_job = queued

        db.commit()
        script_path = BASE_DIR / "agent" / "CMDS-Agente.ps1"
        latest_sha = hashlib.sha256(script_path.read_bytes()).hexdigest() if script_path.exists() else None
        return {
            "status": "ok",
            "safety_brake_active": disk["safety_brake_active"],
            "latest_agent_sha256": latest_sha,
            "job": (
                {
                    "id": assigned_job.id,
                    "profile": assigned_job.profile,
                    "category": assigned_job.category_snapshot,
                    "bandwidth_limit_mbps": assigned_job.bandwidth_limit_mbps,
                    "chunk_size_bytes": cfg.chunk_size_mb * 1024 * 1024,
                }
                if assigned_job
                else None
            ),
        }

    @app.get("/api/agent/script")
    def agent_download_script(_: bool = Depends(require_agent)):
        script_path = BASE_DIR / "agent" / "CMDS-Agente.ps1"
        if not script_path.exists():
            raise HTTPException(status_code=404, detail="Script de agente no encontrado")
        raw = script_path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        return StreamingResponse(
            io.BytesIO(raw),
            media_type="text/plain; charset=utf-8",
            headers={"X-Script-SHA256": sha},
        )

    @app.post("/api/agent/uploads/init")
    def upload_init(body: UploadInitRequest, _: bool = Depends(require_agent), db: Session = Depends(get_db)):
        job = db.query(BackupJob).filter(BackupJob.id == body.job_id).first()
        if not job:
            raise HTTPException(status_code=404, detail="Trabajo no encontrado")
        if job.status in ("PAUSADO", "CANCELADO"):
            raise HTTPException(status_code=409, detail=f"El trabajo está en estado {job.status}")

        disk = get_disk_status(cfg.storage_root, cfg.min_free_disk_gb)
        if disk["safety_brake_active"]:
            job.status = "PAUSADO"
            job.error_message = "Pausado por falta de espacio en servidor"
            db.commit()
            raise HTTPException(status_code=507, detail="Freno de seguridad de disco activo")

        rel = sanitize_relative_path(body.relative_path).as_posix()
        existing = (
            db.query(UploadSession)
            .filter(
                UploadSession.job_id == job.id,
                UploadSession.relative_path == rel,
                UploadSession.completed.is_(False),
            )
            .first()
        )
        if existing:
            # Solo reanudar si el archivo es exactamente el mismo (mismo tamaño y mismo SHA-256).
            # Si fue regenerado (ej. ZIP tras pausar/reanudar), limpiar chunks viejos y crear sesión nueva.
            same_file = (
                existing.total_size == body.total_size
                and existing.chunk_size == body.chunk_size
                and (not body.expected_sha256 or existing.expected_sha256 == body.expected_sha256)
            )
            if same_file:
                return {
                    "upload_id": existing.id,
                    "resumed": True,
                    "received_chunks": json.loads(existing.received_chunks_json),
                    "total_chunks": existing.total_chunks,
                }
            old_chunks_dir = Path(job.storage_path) / ".chunks" / existing.id
            shutil.rmtree(old_chunks_dir, ignore_errors=True)
            db.delete(existing)
            db.flush()

        total_chunks = max(1, math.ceil(body.total_size / body.chunk_size)) if body.total_size > 0 else 1
        upload_id = uuid.uuid4().hex
        session = UploadSession(
            id=upload_id,
            job_id=job.id,
            relative_path=rel,
            artifact_type=body.artifact_type,
            total_size=body.total_size,
            chunk_size=body.chunk_size,
            total_chunks=total_chunks,
            received_chunks_json="[]",
            expected_sha256=body.expected_sha256,
            completed=False,
        )
        job.total_bytes = (job.total_bytes or 0) + body.total_size
        db.add(session)
        db.commit()
        return {
            "upload_id": upload_id,
            "resumed": False,
            "received_chunks": [],
            "total_chunks": total_chunks,
        }

    @app.put("/api/agent/uploads/{upload_id}/chunk/{chunk_index}")
    async def upload_chunk(
        upload_id: str,
        chunk_index: int,
        request: Request,
        x_chunk_sha256: Optional[str] = Header(default=None),
        _: bool = Depends(require_agent),
        db: Session = Depends(get_db),
    ):
        session = db.query(UploadSession).filter(UploadSession.id == upload_id).first()
        if not session:
            raise HTTPException(status_code=404, detail="Sesión de subida no encontrada")
        job = session.job
        if job.status in ("PAUSADO", "CANCELADO"):
            raise HTTPException(status_code=409, detail=f"Trabajo en estado {job.status}")
        if chunk_index < 0 or chunk_index >= session.total_chunks:
            raise HTTPException(status_code=400, detail="Índice de bloque fuera de rango")

        data = await request.body()
        computed = hashlib.sha256(data).hexdigest()
        if x_chunk_sha256 and computed.lower() != x_chunk_sha256.lower():
            raise HTTPException(status_code=422, detail="Hash SHA-256 de bloque no coincide")

        chunks_dir = Path(job.storage_path) / ".chunks" / upload_id
        chunks_dir.mkdir(parents=True, exist_ok=True)
        chunk_file = chunks_dir / f"{chunk_index:08d}.part"
        chunk_file.write_bytes(data)

        received = set(json.loads(session.received_chunks_json))
        if chunk_index not in received:
            received.add(chunk_index)
            job.uploaded_bytes = (job.uploaded_bytes or 0) + len(data)
            session.received_chunks_json = json.dumps(sorted(received))
        job.device.last_seen = utcnow()
        db.commit()
        return {"chunk_index": chunk_index, "sha256": computed, "received_count": len(received)}

    @app.post("/api/agent/uploads/{upload_id}/complete")
    def upload_complete(upload_id: str, _: bool = Depends(require_agent), db: Session = Depends(get_db)):
        session = db.query(UploadSession).filter(UploadSession.id == upload_id).first()
        if not session:
            raise HTTPException(status_code=404, detail="Sesión de subida no encontrada")
        received = set(json.loads(session.received_chunks_json))
        if len(received) < session.total_chunks:
            missing = sorted(set(range(session.total_chunks)) - received)
            raise HTTPException(status_code=400, detail=f"Faltan bloques: {missing[:10]}")

        job = session.job
        subdir = "imagen_disco" if session.artifact_type == "IMAGEN" else ("." if session.artifact_type == "MANIFIESTO" else "archivos")
        target_path = (Path(job.storage_path) / subdir / sanitize_relative_path(session.relative_path)).resolve()
        storage_root_resolved = Path(job.storage_path).resolve()
        if storage_root_resolved not in target_path.parents and target_path != storage_root_resolved:
            raise HTTPException(status_code=400, detail="Ruta destino fuera del repositorio")
        target_path.parent.mkdir(parents=True, exist_ok=True)

        chunks_dir = Path(job.storage_path) / ".chunks" / upload_id
        hasher = hashlib.sha256()
        with target_path.open("wb") as out_f:
            for idx in range(session.total_chunks):
                part = chunks_dir / f"{idx:08d}.part"
                chunk_bytes = part.read_bytes()
                hasher.update(chunk_bytes)
                out_f.write(chunk_bytes)

        final_hash = hasher.hexdigest()
        if session.expected_sha256 and final_hash.lower() != session.expected_sha256.lower():
            target_path.unlink(missing_ok=True)
            raise HTTPException(status_code=422, detail="SHA-256 final del archivo no coincide con el esperado")

        shutil.rmtree(chunks_dir, ignore_errors=True)
        session.verified_sha256 = final_hash
        session.completed = True
        if session.artifact_type != "MANIFIESTO":
            job.files_count = (job.files_count or 0) + 1
        db.commit()
        return {"status": "verified", "sha256": final_hash, "path": str(target_path)}

    @app.post("/api/agent/jobs/{job_id}/complete")
    def job_complete(
        job_id: int,
        body: JobCompleteRequest,
        _: bool = Depends(require_agent),
        db: Session = Depends(get_db),
    ):
        job = db.query(BackupJob).filter(BackupJob.id == job_id).first()
        if not job:
            raise HTTPException(status_code=404, detail="Trabajo no encontrado")

        job.status = "COMPLETADO"
        job.finished_at = utcnow()
        job.manifest_sha256 = body.manifest_sha256
        if body.files_count:
            job.files_count = body.files_count
        if body.total_bytes:
            job.total_bytes = body.total_bytes
            job.uploaded_bytes = body.total_bytes

        acta_code = f"ACTA-CMDS-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{job.id:04d}"
        job.acta_code = acta_code
        acta_path = Path(job.storage_path) / f"{acta_code}.pdf"

        device = job.device
        generate_acta_pdf(
            acta_path,
            acta_code=acta_code,
            hostname=device.hostname,
            ip_address=device.ip_address or "—",
            subnet_vlan=device.subnet_vlan or "—",
            ad_user=device.ad_user or "—",
            department=device.department or "Sin Asignar",
            os_version=device.os_version or "Windows",
            category=job.category_snapshot,
            profile=job.profile,
            files_count=job.files_count or 0,
            total_bytes=job.total_bytes or 0,
            storage_path=job.storage_path or "",
            manifest_sha256=body.manifest_sha256,
            started_at=job.started_at,
            finished_at=job.finished_at,
            operator_name=job.created_by or "Equipo TI CMDS",
            notes=body.notes or (device.notes or ""),
        )
        job.acta_pdf_path = str(acta_path)
        log_audit(db, f"agent:{device.hostname}", "JOB_COMPLETED", f"Job #{job.id}", f"Acta {acta_code} | SHA256 {body.manifest_sha256[:16]}...")
        db.commit()
        return {"status": "completed", "acta_code": acta_code, "acta_pdf": str(acta_path)}

    @app.post("/api/agent/jobs/{job_id}/fail")
    def job_fail(
        job_id: int,
        body: JobFailRequest,
        _: bool = Depends(require_agent),
        db: Session = Depends(get_db),
    ):
        job = db.query(BackupJob).filter(BackupJob.id == job_id).first()
        if not job:
            raise HTTPException(status_code=404, detail="Trabajo no encontrado")
        job.status = "ERROR"
        job.error_message = body.error_message
        job.finished_at = utcnow()
        log_audit(db, f"agent:{job.device.hostname}", "JOB_FAILED", f"Job #{job.id}", body.error_message[:250])
        db.commit()
        return {"status": "failed"}

    # --- Serve Frontend SPA if built ---
    web_dist = BASE_DIR / "web" / "dist"
    if web_dist.exists():
        assets_dir = web_dist / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Endpoint no encontrado")
            if full_path:
                candidate = (web_dist / full_path).resolve()
                if web_dist.resolve() in candidate.parents and candidate.is_file():
                    return FileResponse(str(candidate))
            index_file = web_dist / "index.html"
            if index_file.exists():
                return HTMLResponse(index_file.read_text(encoding="utf-8"))
            raise HTTPException(status_code=404, detail="Panel web no compilado")

    return app


app = create_app()
