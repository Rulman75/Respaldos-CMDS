from __future__ import annotations

import hashlib
import io
import json
import os
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ["CMDS_TESTING"] = "1"

from server.config import Settings
from server.main import create_app


@pytest.fixture()
def client_and_storage(tmp_path: Path):
    storage_dir = tmp_path / "storage"
    db_file = tmp_path / "test.db"
    cfg = Settings(
        storage_root=str(storage_dir),
        db_path=str(db_file),
        secret_key="test-secret-key-cmds",
        agent_token="cmds-test-agent-token",
        min_free_disk_gb=0.01,
        max_concurrent_jobs=2,
        default_bandwidth_mbps=20,
        chunk_size_mb=1,
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        yield client, storage_dir, cfg


def auth_headers(client: TestClient) -> dict:
    r = client.post("/api/auth/login", json={"username": "admin", "password": "CMDS2026!"})
    assert r.status_code == 200
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_full_multivlan_backup_resumable_and_acta_pdf(client_and_storage):
    client, storage_dir, cfg = client_and_storage
    headers = auth_headers(client)
    agent_headers = {"X-Agent-Token": cfg.agent_token}

    # 1. Registrar 2 equipos desde VLANs distintas
    r1 = client.post(
        "/api/agent/register",
        headers=agent_headers,
        json={
            "hostname": "PC-FINANZAS-01",
            "ip_address": "10.10.20.45",
            "subnet_vlan": "10.10.20.0/24",
            "ad_user": "CMDS\\mperez",
            "department": "Finanzas",
            "os_version": "Windows 10 Pro",
            "disk_total_gb": 500,
            "disk_used_gb": 120,
            "estimated_files_gb": 18.5,
        },
    )
    assert r1.status_code == 200
    dev1_id = r1.json()["device_id"]

    r2 = client.post(
        "/api/agent/register",
        headers=agent_headers,
        json={
            "hostname": "PC-EDUCACION-07",
            "ip_address": "10.10.30.88",
            "subnet_vlan": "10.10.30.0/24",
            "ad_user": "CMDS\\jlopez",
            "department": "Educacion",
            "os_version": "Windows 11 Pro",
            "disk_total_gb": 500,
            "disk_used_gb": 95,
            "estimated_files_gb": 12.0,
        },
    )
    assert r2.status_code == 200
    dev2_id = r2.json()["device_id"]

    # 2. Clasificación masiva (SLEP / DESVINCULADO)
    r_bulk = client.post(
        "/api/devices/bulk-classify",
        headers=headers,
        json={"device_ids": [dev1_id], "category": "DESVINCULADO", "backup_profile": "HIBRIDO"},
    )
    assert r_bulk.status_code == 200
    assert r_bulk.json()["updated"] == 1

    r_upd = client.patch(
        f"/api/devices/{dev2_id}",
        headers=headers,
        json={"category": "SLEP", "backup_profile": "SOLO_ARCHIVOS"},
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["category"] == "SLEP"

    # 3. Encolar respaldo para PC-FINANZAS-01
    r_jobs = client.post("/api/jobs", headers=headers, json={"device_ids": [dev1_id]})
    assert r_jobs.status_code == 201
    assert r_jobs.json()["count"] == 1
    job_id = r_jobs.json()["created"][0]["id"]

    # 4. Heartbeat del agente recoge el trabajo
    hb = client.post("/api/agent/heartbeat", headers=agent_headers, json={"hostname": "PC-FINANZAS-01"})
    assert hb.status_code == 200
    assert hb.json()["job"]["id"] == job_id
    assert hb.json()["job"]["profile"] == "HIBRIDO"

    # 5. Subida por chunks con simulación de corte de red y reanudación
    payload = b"CMDS-DATA-CHUNK-0-" * 200 + b"CMDS-DATA-CHUNK-1-" * 200
    chunk_size = len(payload) // 2
    chunk0 = payload[:chunk_size]
    chunk1 = payload[chunk_size:]
    full_sha = hashlib.sha256(payload).hexdigest()

    init1 = client.post(
        "/api/agent/uploads/init",
        headers=agent_headers,
        json={
            "job_id": job_id,
            "relative_path": "Documentos.zip",
            "artifact_type": "ARCHIVO",
            "total_size": len(payload),
            "chunk_size": chunk_size,
            "expected_sha256": full_sha,
        },
    )
    assert init1.status_code == 200
    upload_id = init1.json()["upload_id"]
    assert init1.json()["total_chunks"] == 2

    # Subir chunk 0 con hash inválido primero (debe fallar 422)
    bad_put = client.put(
        f"/api/agent/uploads/{upload_id}/chunk/0",
        headers={**agent_headers, "X-Chunk-SHA256": "0" * 64},
        content=chunk0,
    )
    assert bad_put.status_code == 422

    # Subir chunk 0 correcto
    ok_put0 = client.put(
        f"/api/agent/uploads/{upload_id}/chunk/0",
        headers={**agent_headers, "X-Chunk-SHA256": hashlib.sha256(chunk0).hexdigest()},
        content=chunk0,
    )
    assert ok_put0.status_code == 200

    # Simular corte de red y reconexión: init debe devolver resumed=True y chunk 0 ya recibido
    init_resume = client.post(
        "/api/agent/uploads/init",
        headers=agent_headers,
        json={
            "job_id": job_id,
            "relative_path": "Documentos.zip",
            "artifact_type": "ARCHIVO",
            "total_size": len(payload),
            "chunk_size": chunk_size,
            "expected_sha256": full_sha,
        },
    )
    assert init_resume.status_code == 200
    assert init_resume.json()["resumed"] is True
    assert init_resume.json()["received_chunks"] == [0]

    # Subir chunk 1 faltante y completar
    ok_put1 = client.put(
        f"/api/agent/uploads/{upload_id}/chunk/1",
        headers={**agent_headers, "X-Chunk-SHA256": hashlib.sha256(chunk1).hexdigest()},
        content=chunk1,
    )
    assert ok_put1.status_code == 200

    comp = client.post(f"/api/agent/uploads/{upload_id}/complete", headers=agent_headers)
    assert comp.status_code == 200
    assert comp.json()["sha256"] == full_sha
    assert Path(comp.json()["path"]).read_bytes() == payload

    # 6. Finalizar trabajo y verificar generación automática de Acta PDF
    done = client.post(
        f"/api/agent/jobs/{job_id}/complete",
        headers=agent_headers,
        json={"manifest_sha256": full_sha, "files_count": 1, "total_bytes": len(payload)},
    )
    assert done.status_code == 200
    acta_code = done.json()["acta_code"]
    assert acta_code.startswith("ACTA-CMDS-")

    pdf_resp = client.get(f"/api/jobs/{job_id}/acta", headers=headers)
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.content.startswith(b"%PDF-")

    # 7. Verificar descarga del paquete portátil del agente
    bundle = client.get("/api/download/agent-bundle", headers=headers)
    assert bundle.status_code == 200
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as zf:
        names = set(zf.namelist())
        assert "CMDS-Agente-Portatil/agent_config.json" in names
        assert "CMDS-Agente-Portatil/CMDS-Agente.ps1" in names
        assert "CMDS-Agente-Portatil/Iniciar-Respaldo.bat" in names
        cfg_in_zip = json.loads(zf.read("CMDS-Agente-Portatil/agent_config.json"))
        assert cfg_in_zip["agent_token"] == cfg.agent_token


def test_disk_safety_brake_blocks_new_jobs(client_and_storage):
    client, _, cfg = client_and_storage
    headers = auth_headers(client)
    agent_headers = {"X-Agent-Token": cfg.agent_token}

    reg = client.post(
        "/api/agent/register",
        headers=agent_headers,
        json={"hostname": "PC-TEST-BRAKE", "ip_address": "10.10.40.12"},
    )
    dev_id = reg.json()["device_id"]

    # Forzar umbral de disco mayor al espacio libre real para activar el freno
    upd = client.patch("/api/settings", headers=headers, json={"min_free_disk_gb": 9999999})
    assert upd.status_code == 200

    summary = client.get("/api/dashboard/summary", headers=headers).json()
    assert summary["disk"]["safety_brake_active"] is True

    # Intentar encolar trabajo debe ser rechazado con 507 Insufficient Storage
    job_resp = client.post("/api/jobs", headers=headers, json={"device_ids": [dev_id]})
    assert job_resp.status_code == 507


def test_user_disable_and_reset_password(client_and_storage):
    client, _, _ = client_and_storage
    headers = auth_headers(client)

    # Crear operador
    u = client.post(
        "/api/users",
        headers=headers,
        json={"username": "op1", "full_name": "Operador Uno", "password": "Password123", "role": "operador"},
    )
    assert u.status_code == 201
    uid = u.json()["id"]

    # Deshabilitar usuario -> login debe fallar (401)
    dis = client.patch(f"/api/users/{uid}/status", headers=headers, json={"is_active": False})
    assert dis.status_code == 200
    assert client.post("/api/auth/login", json={"username": "op1", "password": "Password123"}).status_code == 401

    # Rehabilitar y resetear clave
    ena = client.patch(f"/api/users/{uid}/status", headers=headers, json={"is_active": True})
    assert ena.status_code == 200
    rst = client.post(f"/api/users/{uid}/reset-password", headers=headers, json={"new_password": "NuevaClave2026"})
    assert rst.status_code == 200

    # Clave antigua falla, nueva funciona
    assert client.post("/api/auth/login", json={"username": "op1", "password": "Password123"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "op1", "password": "NuevaClave2026"}).status_code == 200

