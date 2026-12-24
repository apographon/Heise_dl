from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class NotifyError(RuntimeError):
    pass


class Notifier(ABC):
    @abstractmethod
    def send(self, payload: dict[str, Any]) -> bool:
        raise NotImplementedError
