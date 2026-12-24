from __future__ import annotations

from .base import Store, StoreError


class SmbStore(Store):
    def __init__(
        self,
        host: str,
        share: str,
        username: str,
        password: str,
        remote_root: str = "",
    ) -> None:
        if not host or not share:
            raise StoreError("SMB braucht host und share.")
        try:
            import smbclient
        except ImportError as exc:
            raise StoreError("Für SMB wird das Paket smbprotocol benötigt.") from exc

        self._smbclient = smbclient
        self.host = host
        self.share = share.strip("\\/")
        self.remote_root = remote_root.strip("\\/")
        smbclient.register_session(host, username=username, password=password)

    def _unc(self, relpath: str) -> str:
        parts = [self.share]
        if self.remote_root:
            parts.append(self.remote_root.replace("/", "\\"))
        parts.append(relpath.replace("/", "\\"))
        return "\\\\" + self.host + "\\" + "\\".join(parts)

    def describe(self, relpath: str) -> str:
        return self._unc(relpath)

    def exists_valid_pdf(self, relpath: str, min_pdf_bytes: int) -> bool:
        path = self._unc(relpath)
        try:
            info = self._smbclient.stat(path)
            if info.st_size < min_pdf_bytes:
                return False
            with self._smbclient.open_file(path, mode="rb") as handle:
                return handle.read(5) == b"%PDF-"
        except Exception:
            return False

    def write_pdf(self, relpath: str, content: bytes) -> None:
        path = self._unc(relpath)
        directory = path.rsplit("\\", 1)[0]
        filename = path.rsplit("\\", 1)[1]
        tmp_path = directory + "\\." + filename + ".tmp"
        self._smbclient.makedirs(directory, exist_ok=True)
        with self._smbclient.open_file(tmp_path, mode="wb") as handle:
            handle.write(content)
        try:
            self._smbclient.remove(path)
        except Exception:
            pass
        self._smbclient.rename(tmp_path, path)

    def close(self) -> None:
        self._smbclient.reset_connection_cache()
