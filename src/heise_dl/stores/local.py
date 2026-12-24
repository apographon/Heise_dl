from __future__ import annotations

from pathlib import Path

from .base import Store, StoreError


class LocalStore(Store):
    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, relpath: str) -> Path:
        path = (self.root / relpath).resolve()
        if self.root.resolve() not in path.parents and path != self.root.resolve():
            raise StoreError(f"Ungültiger Ablagepfad: {relpath}")
        return path

    def describe(self, relpath: str) -> str:
        return str(self._path(relpath))

    def exists_valid_pdf(self, relpath: str, min_pdf_bytes: int) -> bool:
        path = self._path(relpath)
        if not path.is_file():
            return False
        try:
            if path.stat().st_size < min_pdf_bytes:
                return False
            with path.open("rb") as handle:
                return handle.read(5) == b"%PDF-"
        except OSError:
            return False

    def write_pdf(self, relpath: str, content: bytes) -> None:
        path = self._path(relpath)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_name(f".{path.name}.tmp")
        tmp_path.write_bytes(content)
        tmp_path.replace(path)

    def read_pdf(self, relpath: str) -> bytes:
        return self._path(relpath).read_bytes()

    def file_size(self, relpath: str) -> int:
        return self._path(relpath).stat().st_size

    def local_path(self, relpath: str) -> Path:
        return self._path(relpath)
