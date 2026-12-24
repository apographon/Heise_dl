from __future__ import annotations

from abc import ABC, abstractmethod


class StoreError(RuntimeError):
    pass


class Store(ABC):
    """Austauschbare PDF-Ablage. Pfade sind relativ, mit Slash getrennt."""

    @abstractmethod
    def describe(self, relpath: str) -> str:
        raise NotImplementedError

    @abstractmethod
    def exists_valid_pdf(self, relpath: str, min_pdf_bytes: int) -> bool:
        raise NotImplementedError

    @abstractmethod
    def write_pdf(self, relpath: str, content: bytes) -> None:
        raise NotImplementedError

    def close(self) -> None:
        return None

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
