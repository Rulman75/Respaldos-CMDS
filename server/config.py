from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from pydantic import BaseModel


BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = BASE_DIR / "server_config.json"


class Settings(BaseModel):
    app_name: str = "CMDS Backup Manager - Casa Central"
    host: str = "0.0.0.0"
    port: int = 8443
    public_url: str = "http://localhost:8443"
    storage_root: str = str(BASE_DIR / "storage_respaldos")
    db_path: str = str(BASE_DIR / "cmds_backup.db")
    secret_key: str = ""
    agent_token: str = ""
    min_free_disk_gb: float = 200.0
    max_concurrent_jobs: int = 6
    default_bandwidth_mbps: int = 10
    chunk_size_mb: int = 8
    default_admin_user: str = "admin"
    default_admin_password: str = "CMDS2026!"


def load_settings(config_path: Path | None = None) -> Settings:
    path = config_path or Path(os.environ.get("CMDS_CONFIG_PATH", str(DEFAULT_CONFIG_PATH)))
    data: dict = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8-sig"))

    # Environment variable overrides
    env_map = {
        "CMDS_HOST": "host",
        "CMDS_PORT": "port",
        "CMDS_PUBLIC_URL": "public_url",
        "CMDS_STORAGE_ROOT": "storage_root",
        "CMDS_DB_PATH": "db_path",
        "CMDS_SECRET_KEY": "secret_key",
        "CMDS_AGENT_TOKEN": "agent_token",
        "CMDS_MIN_FREE_DISK_GB": "min_free_disk_gb",
        "CMDS_MAX_CONCURRENT_JOBS": "max_concurrent_jobs",
        "CMDS_DEFAULT_BANDWIDTH_MBPS": "default_bandwidth_mbps",
    }
    for env_key, field in env_map.items():
        if env_key in os.environ and os.environ[env_key] != "":
            data[field] = os.environ[env_key]

    settings = Settings(**data)

    changed = False
    if not settings.secret_key:
        settings.secret_key = secrets.token_hex(32)
        changed = True
    if not settings.agent_token:
        settings.agent_token = f"cmds-{secrets.token_urlsafe(24)}"
        changed = True

    if changed and not os.environ.get("CMDS_TESTING"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(settings.model_dump_json(indent=2), encoding="utf-8")

    Path(settings.storage_root).mkdir(parents=True, exist_ok=True)
    return settings


def save_settings(cfg: Settings, config_path: Path | None = None) -> None:
    if os.environ.get("CMDS_TESTING"):
        return
    path = config_path or Path(os.environ.get("CMDS_CONFIG_PATH", str(DEFAULT_CONFIG_PATH)))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")


settings = load_settings()
