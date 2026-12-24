from __future__ import annotations

import posixpath
from ftplib import FTP, FTP_TLS, error_perm
from io import BytesIO

from .base import Store, StoreError


class FtpStore(Store):
    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        remote_root: str,
        port: int = 21,
        tls: bool = False,
    ) -> None:
        if not host:
            raise StoreError("FTP braucht einen host.")
        self.remote_root = remote_root.rstrip("/") or "/"
        self._ftp: FTP = FTP_TLS() if tls else FTP()
        self._ftp.connect(host, port, timeout=30)
        self._ftp.login(username or "anonymous", password)
        if tls and isinstance(self._ftp, FTP_TLS):
            self._ftp.prot_p()

    def _remote(self, relpath: str) -> str:
        return posixpath.join(self.remote_root, relpath)

    def _mkdirs(self, remote_dir: str) -> None:
        parts = [part for part in remote_dir.split("/") if part]
        current = "/" if remote_dir.startswith("/") else ""
        for part in parts:
            current = posixpath.join(current, part) if current else part
            try:
                self._ftp.mkd(current)
            except error_perm:
                pass

    def describe(self, relpath: str) -> str:
        return f"ftp:{self._remote(relpath)}"

    def exists_valid_pdf(self, relpath: str, min_pdf_bytes: int) -> bool:
        remote = self._remote(relpath)
        try:
            size = self._ftp.size(remote)
        except error_perm:
            return False
        if size is None or size < min_pdf_bytes:
            return False
        buffer = BytesIO()
        try:
            self._ftp.retrbinary(f"RETR {remote}", buffer.write)
        except error_perm:
            return False
        return buffer.getvalue().startswith(b"%PDF-")

    def write_pdf(self, relpath: str, content: bytes) -> None:
        remote = self._remote(relpath)
        tmp_remote = posixpath.join(posixpath.dirname(remote), f".{posixpath.basename(remote)}.tmp")
        self._mkdirs(posixpath.dirname(remote))
        self._ftp.storbinary(f"STOR {tmp_remote}", BytesIO(content))
        try:
            self._ftp.delete(remote)
        except error_perm:
            pass
        self._ftp.rename(tmp_remote, remote)

    def close(self) -> None:
        try:
            self._ftp.quit()
        except Exception:
            self._ftp.close()
