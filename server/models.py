from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker


Base = declarative_base()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(64), unique=True, nullable=False, index=True)
    full_name = Column(String(128), nullable=False)
    role = Column(String(32), nullable=False, default="operador")  # admin | operador
    password_hash = Column(String(256), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Device(Base):
    __tablename__ = "devices"

    id = Column(Integer, primary_key=True, index=True)
    hostname = Column(String(128), unique=True, nullable=False, index=True)
    ip_address = Column(String(64), nullable=True)
    subnet_vlan = Column(String(64), nullable=True)
    ad_user = Column(String(128), nullable=True)
    department = Column(String(128), nullable=True, default="Sin Asignar")
    os_version = Column(String(128), nullable=True)
    disk_total_gb = Column(Float, default=0.0)
    disk_used_gb = Column(Float, default=0.0)
    estimated_files_gb = Column(Float, default=0.0)
    initial_disk_used_gb = Column(Float, nullable=True)
    initial_estimated_files_gb = Column(Float, nullable=True)
    # PENDIENTE | SLEP | DESVINCULADO | CONTINUA
    category = Column(String(32), nullable=False, default="PENDIENTE", index=True)
    # SOLO_ARCHIVOS | IMAGEN_COMPLETA | HIBRIDO
    backup_profile = Column(String(32), nullable=False, default="SOLO_ARCHIVOS")
    notes = Column(Text, nullable=True, default="")
    agent_version = Column(String(32), nullable=True, default="1.0.0")
    last_seen = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    jobs = relationship("BackupJob", back_populates="device", cascade="all, delete-orphan")


class BackupJob(Base):
    __tablename__ = "backup_jobs"

    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(Integer, ForeignKey("devices.id"), nullable=False, index=True)
    category_snapshot = Column(String(32), nullable=False)
    profile = Column(String(32), nullable=False)
    # EN_COLA | EN_PROGRESO | PAUSADO | COMPLETADO | ERROR | CANCELADO
    status = Column(String(32), nullable=False, default="EN_COLA", index=True)
    total_bytes = Column(Integer, default=0)
    uploaded_bytes = Column(Integer, default=0)
    files_count = Column(Integer, default=0)
    bandwidth_limit_mbps = Column(Integer, default=10)
    storage_path = Column(Text, nullable=True)
    manifest_sha256 = Column(String(64), nullable=True)
    acta_code = Column(String(64), nullable=True, unique=True)
    acta_pdf_path = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    created_by = Column(String(64), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    device = relationship("Device", back_populates="jobs")
    uploads = relationship("UploadSession", back_populates="job", cascade="all, delete-orphan")


class UploadSession(Base):
    __tablename__ = "upload_sessions"

    id = Column(String(64), primary_key=True, index=True)
    job_id = Column(Integer, ForeignKey("backup_jobs.id"), nullable=False, index=True)
    relative_path = Column(Text, nullable=False)
    artifact_type = Column(String(32), nullable=False, default="ARCHIVO")  # ARCHIVO | IMAGEN | MANIFIESTO
    total_size = Column(Integer, nullable=False)
    chunk_size = Column(Integer, nullable=False)
    total_chunks = Column(Integer, nullable=False)
    received_chunks_json = Column(Text, nullable=False, default="[]")
    expected_sha256 = Column(String(64), nullable=True)
    verified_sha256 = Column(String(64), nullable=True)
    completed = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    job = relationship("BackupJob", back_populates="uploads")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    actor = Column(String(64), nullable=False)
    action = Column(String(64), nullable=False)
    target = Column(String(128), nullable=False)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class DiskSnapshot(Base):
    __tablename__ = "disk_snapshots"

    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(Integer, ForeignKey("devices.id"), nullable=False, index=True)
    disk_used_gb = Column(Float, nullable=False)
    estimated_files_gb = Column(Float, nullable=False, default=0.0)
    delta_from_initial_gb = Column(Float, nullable=False, default=0.0)
    source = Column(String(32), nullable=False, default="heartbeat")  # register | heartbeat
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


def build_engine(db_path: str):
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA busy_timeout=30000;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()

    return engine


def _ensure_migrations(engine) -> None:
    """Agrega columnas nuevas en bases SQLite existentes sin perder datos."""
    with engine.begin() as conn:
        cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(devices)").fetchall()}
        if "initial_disk_used_gb" not in cols:
            conn.exec_driver_sql("ALTER TABLE devices ADD COLUMN initial_disk_used_gb FLOAT")
            conn.exec_driver_sql("UPDATE devices SET initial_disk_used_gb = disk_used_gb WHERE initial_disk_used_gb IS NULL")
        if "initial_estimated_files_gb" not in cols:
            conn.exec_driver_sql("ALTER TABLE devices ADD COLUMN initial_estimated_files_gb FLOAT")
            conn.exec_driver_sql(
                "UPDATE devices SET initial_estimated_files_gb = estimated_files_gb WHERE initial_estimated_files_gb IS NULL"
            )


def create_session_factory(db_path: str):
    engine = build_engine(db_path)
    Base.metadata.create_all(bind=engine)
    _ensure_migrations(engine)
    return engine, sessionmaker(autocommit=False, autoflush=False, bind=engine)
