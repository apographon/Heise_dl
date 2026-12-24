from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import Store, StoreError
from .ftp import FtpStore
from .local import LocalStore
from .smb import SmbStore
from .sftp import SftpStore


def create_store(backend: str, options: dict[str, Any], secrets: dict[str, str], root: Path) -> Store:
    name = backend.strip().lower()
    if name == "local":
        local_root = Path(options.get("root") or root)
        return LocalStore(local_root)
    if name == "sftp":
        return SftpStore(
            host=str(options.get("host", "")),
            port=int(options.get("port", 22)),
            username=str(options.get("username") or secrets.get("SFTP_USERNAME", "")),
            password=str(secrets.get("SFTP_PASSWORD") or options.get("password") or ""),
            remote_root=str(options.get("remote_root", "/")),
        )
    if name == "ftp":
        return FtpStore(
            host=str(options.get("host", "")),
            port=int(options.get("port", 21)),
            username=str(options.get("username") or secrets.get("FTP_USERNAME", "")),
            password=str(secrets.get("FTP_PASSWORD") or options.get("password") or ""),
            remote_root=str(options.get("remote_root", "/")),
            tls=bool(options.get("tls", False)),
        )
    if name == "smb":
        return SmbStore(
            host=str(options.get("host", "")),
            share=str(options.get("share", "")),
            username=str(options.get("username") or secrets.get("SMB_USERNAME", "")),
            password=str(secrets.get("SMB_PASSWORD") or options.get("password") or ""),
            remote_root=str(options.get("remote_root", "")),
        )
    raise StoreError(
        f"Unbekanntes Ablage-Modul '{backend}'. Verfügbar: local, sftp, ftp, smb."
    )


__all__ = ["Store", "StoreError", "create_store"]
