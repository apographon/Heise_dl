from __future__ import annotations

import posixpath
from io import BytesIO

from .base import Store, StoreError


class SftpStore(Store):
    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        remote_root: str,
        port: int = 22,
    ) -> None:
        if not host or not username:
            raise StoreError("SFTP braucht host und username.")
        try:
            import paramiko
        except ImportError as exc:
            raise StoreError("Für SFTP wird das Paket paramiko benötigt.") from exc

        self.remote_root = remote_root.rstrip("/") or "/"
        self._transport = paramiko.Transport((host, port))
        self._transport.connect(username=username, password=password)
        self._sftp = paramiko.SFTPClient.from_transport(self._transport)
        if self._sftp is None:
            raise StoreError("SFTP-Verbindung konnte nicht aufgebaut werden.")

    def _remote(self, relpath: str) -> str:
        return posixpath.join(self.remote_root, relpath)

    def _mkdirs(self, remote_dir: str) -> None:
        parts = [part for part in remote_dir.split("/") if part]
        current = "/" if remote_dir.startswith("/") else ""
        for part in parts:
            current = posixpath.join(current, part) if current else part
            try:
                self._sftp.stat(current)
            except FileNotFoundError:
                self._sftp.mkdir(current)

    def describe(self, relpath: str) -> str:
        return f"sftp:{self._remote(relpath)}"

    def exists_valid_pdf(self, relpath: str, min_pdf_bytes: int) -> bool:
        remote = self._remote(relpath)
        try:
            info = self._sftp.stat(remote)
            if info.st_size is None or info.st_size < min_pdf_bytes:
                return False
            with self._sftp.open(remote, "rb") as handle:
                return handle.read(5) == b"%PDF-"
        except FileNotFoundError:
            return False
        except OSError:
            return False

    def write_pdf(self, relpath: str, content: bytes) -> None:
        remote = self._remote(relpath)
        tmp_remote = posixpath.join(posixpath.dirname(remote), f".{posixpath.basename(remote)}.tmp")
        self._mkdirs(posixpath.dirname(remote))
        self._sftp.putfo(BytesIO(content), tmp_remote)
        try:
            self._sftp.remove(remote)
        except FileNotFoundError:
            pass
        self._sftp.rename(tmp_remote, remote)

    def close(self) -> None:
        self._sftp.close()
        self._transport.close()
