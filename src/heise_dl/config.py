from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Magazine:
    slug: str
    name: str
    start_year: int
    aliases: tuple[str, ...] = ()

    @property
    def slugs(self) -> tuple[str, ...]:
        seen: list[str] = []
        for item in (self.slug, *self.aliases):
            if item and item not in seen:
                seen.append(item)
        return tuple(seen)

    def matches_slug(self, slug: str) -> bool:
        return slug in self.slugs


@dataclass(frozen=True)
class Settings:
    download_root: Path
    log_dir: Path
    state_dir: Path
    min_pdf_bytes: int
    pause_between_downloads_sec: float
    max_tries: int
    request_timeout_sec: int
    max_wait_cycles: int
    magazines: tuple[Magazine, ...]
    username: str
    password: str
    webhook_url: str
    storage_backend: str
    storage_options: dict[str, Any]
    notify_backends: tuple[str, ...]
    notify_options: dict[str, Any]
    secrets: dict[str, str] = field(repr=False)


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("'").strip('"')
    return values


def _resolve_path(value: str, base: Path) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = (base / path).resolve()
    return path


def load_settings(
    config_path: Path | None = None,
    secrets_path: Path | None = None,
) -> Settings:
    config_path = config_path or (ROOT / "config.yaml")
    secrets_path = secrets_path or (ROOT / "secrets" / "heise.env")

    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    file_env = load_env_file(secrets_path)
    env = {**file_env, **{k: v for k, v in os.environ.items() if v}}

    magazines = tuple(
        Magazine(
            slug=item["slug"],
            name=item["name"],
            start_year=int(item["start_year"]),
            aliases=tuple(str(alias) for alias in item.get("aliases") or ()),
        )
        for item in raw.get("magazines", [])
    )
    if not magazines:
        raise ValueError("config.yaml enthält keine Zeitschriften.")

    download_root = env.get("DOWNLOAD_ROOT") or raw.get("download_root", "./downloads")
    log_dir = env.get("LOG_DIR") or raw.get("log_dir", "./logs")
    state_dir = env.get("STATE_DIR") or raw.get("state_dir", "./state")
    resolved_root = _resolve_path(str(download_root), ROOT)

    storage_cfg = raw.get("storage") or {}
    storage_backend = str(env.get("STORAGE_BACKEND") or storage_cfg.get("backend") or "local")
    storage_options = dict(storage_cfg.get(storage_backend) or {})
    if storage_backend == "local" and "root" not in storage_options:
        storage_options["root"] = str(resolved_root)
    elif storage_backend == "local":
        storage_options["root"] = str(_resolve_path(str(storage_options["root"]), ROOT))

    notify_cfg = raw.get("notify") or {}
    notify_backends_raw = env.get("NOTIFY_BACKENDS") or notify_cfg.get("backends") or ["log", "homeassistant"]
    if isinstance(notify_backends_raw, str):
        notify_backends = tuple(part.strip() for part in notify_backends_raw.split(",") if part.strip())
    else:
        notify_backends = tuple(str(item).strip() for item in notify_backends_raw)

    return Settings(
        download_root=resolved_root,
        log_dir=_resolve_path(str(log_dir), ROOT),
        state_dir=_resolve_path(str(state_dir), ROOT),
        min_pdf_bytes=int(raw.get("min_pdf_bytes", 200000)),
        pause_between_downloads_sec=float(raw.get("pause_between_downloads_sec", 3)),
        max_tries=int(raw.get("max_tries", 3)),
        request_timeout_sec=int(raw.get("request_timeout_sec", 90)),
        max_wait_cycles=int(raw.get("max_wait_cycles", 10)),
        magazines=magazines,
        username=env.get("HEISE_USERNAME", "").strip(),
        password=env.get("HEISE_PASSWORD", "").strip(),
        webhook_url=env.get("HA_WEBHOOK_URL", "").strip(),
        storage_backend=storage_backend,
        storage_options=storage_options,
        notify_backends=notify_backends,
        notify_options=dict(notify_cfg),
        secrets=env,
    )
