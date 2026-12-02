"""Agente portátil alternativo en Python puro (sin PyInstaller) para CMDS Backup Manager.
Útil para pruebas automatizadas o ejecución con Python Embeddable oficial firmado por PSF.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import shutil
import socket
import tempfile
import time
import zipfile
from pathlib import Path

import httpx


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def upload_file_resumable(
    client: httpx.Client,
    job_id: int,
    local_path: Path,
    relative_path: str,
    artifact_type: str,
    chunk_size: int,
    bandwidth_mbps: int,
) -> dict:
    total_size = local_path.stat().st_size
    file_hash = sha256_file(local_path)

    init_resp = client.post(
        "/api/agent/uploads/init",
        json={
            "job_id": job_id,
            "relative_path": relative_path,
            "artifact_type": artifact_type,
            "total_size": total_size,
            "chunk_size": chunk_size,
            "expected_sha256": file_hash,
        },
    )
    init_resp.raise_for_status()
    info = init_resp.json()
    upload_id = info["upload_id"]
    received = set(info["received_chunks"])
    total_chunks = info["total_chunks"]

    with local_path.open("rb") as f:
        for idx in range(total_chunks):
            if idx in received:
                continue
            f.seek(idx * chunk_size)
            chunk = f.read(chunk_size)
            chunk_hash = hashlib.sha256(chunk).hexdigest()
            t0 = time.monotonic()
            r = client.put(
                f"/api/agent/uploads/{upload_id}/chunk/{idx}",
                content=chunk,
                headers={"X-Chunk-SHA256": chunk_hash},
            )
            r.raise_for_status()
            elapsed = time.monotonic() - t0
            if bandwidth_mbps > 0 and chunk:
                target = len(chunk) / (bandwidth_mbps * 1024 * 1024)
                if target > elapsed:
                    time.sleep(target - elapsed)

    comp = client.post(f"/api/agent/uploads/{upload_id}/complete")
    comp.raise_for_status()
    return {"path": relative_path, "size": total_size, "sha256": file_hash}


def run_agent(config_path: Path, source_dir: Path | None = None, once: bool = False):
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    server_url = cfg["server_url"].rstrip("/")
    token = cfg["agent_token"]
    poll_s = int(cfg.get("poll_interval_seconds", 5))
    verify_ssl = bool(cfg.get("verify_ssl", False))

    hostname = socket.gethostname().upper()
    try:
        ip = socket.gethostbyname(hostname)
    except Exception:
        ip = "127.0.0.1"
    octets = ip.split(".")
    subnet = f"{octets[0]}.{octets[1]}.{octets[2]}.0/24" if len(octets) == 4 else "Local"

    disk = shutil.disk_usage(str(source_dir or Path.home()))
    disk_total_gb = round(disk.total / (1024**3), 2)
    disk_used_gb = round(disk.used / (1024**3), 2)

    headers = {"X-Agent-Token": token}
    with httpx.Client(base_url=server_url, headers=headers, verify=verify_ssl, timeout=120.0) as client:
        reg = client.post(
            "/api/agent/register",
            json={
                "hostname": hostname,
                "ip_address": ip,
                "subnet_vlan": subnet,
                "ad_user": f"{os.environ.get('USERDOMAIN', 'LOCAL')}\\{os.environ.get('USERNAME', 'user')}",
                "os_version": f"{platform.system()} {platform.release()}",
                "disk_total_gb": disk_total_gb,
                "disk_used_gb": disk_used_gb,
                "estimated_files_gb": 0.1,
                "agent_version": "1.0.0-py",
            },
        )
        reg.raise_for_status()
        print(f"[OK] Registrado {hostname} -> {reg.json()}")

        while True:
            hb = client.post("/api/agent/heartbeat", json={"hostname": hostname, "ip_address": ip})
            hb.raise_for_status()
            data = hb.json()
            job = data.get("job")
            if job:
                job_id = job["id"]
                chunk_size = int(job["chunk_size_bytes"])
                bw = int(job["bandwidth_limit_mbps"])
                target_dir = source_dir or (Path.home() / "Documents")
                with tempfile.TemporaryDirectory(prefix=f"cmds_job_{job_id}_") as tmp:
                    tmp_path = Path(tmp)
                    zip_path = tmp_path / f"{target_dir.name}.zip"
                    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                        for f in target_dir.rglob("*"):
                            if f.is_file():
                                zf.write(f, arcname=f.relative_to(target_dir))
                    item = upload_file_resumable(
                        client, job_id, zip_path, zip_path.name, "ARCHIVO", chunk_size, bw
                    )
                    manifest = {
                        "job_id": job_id,
                        "hostname": hostname,
                        "items": [item],
                    }
                    mpath = tmp_path / "manifest_sha256.json"
                    mpath.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
                    m_item = upload_file_resumable(
                        client, job_id, mpath, "manifest_sha256.json", "MANIFIESTO", chunk_size, bw
                    )
                    done = client.post(
                        f"/api/agent/jobs/{job_id}/complete",
                        json={
                            "manifest_sha256": m_item["sha256"],
                            "files_count": 1,
                            "total_bytes": item["size"],
                        },
                    )
                    done.raise_for_status()
                    print(f"[OK] Trabajo #{job_id} completado: {done.json()}")
                if once:
                    return
            elif once:
                return
            time.sleep(poll_s)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=str(Path(__file__).parent / "agent_config.json"))
    parser.add_argument("--source", default=None)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    run_agent(Path(args.config), Path(args.source) if args.source else None, args.once)
