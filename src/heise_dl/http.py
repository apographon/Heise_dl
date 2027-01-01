from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import requests

from .login import USER_AGENT


class HttpError(RuntimeError):
    pass


@dataclass(frozen=True)
class CurlResponse:
    status_code: int
    url: str
    content: bytes
    headers: dict[str, str]


def _cookie_header(session: requests.Session) -> str:
    return "; ".join(f"{cookie.name}={cookie.value}" for cookie in session.cookies)


def _parse_headers(raw: str) -> dict[str, str]:
    headers: dict[str, str] = {}
    blocks = [block for block in raw.split("\r\n\r\n") if block.strip()]
    last = blocks[-1] if blocks else raw
    for line in last.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        headers[key.strip().lower()] = value.strip()
    return headers


def curl_get(
    session: requests.Session,
    url: str,
    timeout_sec: int,
    max_time_sec: int | None = None,
) -> CurlResponse:
    max_time = max_time_sec or (timeout_sec + 90)
    cookie = _cookie_header(session)
    with tempfile.TemporaryDirectory(prefix="heise-dl-") as tmp:
        body_path = Path(tmp) / "body"
        header_path = Path(tmp) / "headers"
        command = [
            "curl",
            "-4",
            "--http1.1",
            "-sS",
            "-L",
            "--connect-timeout",
            "15",
            "--max-time",
            str(max_time),
            "-A",
            USER_AGENT,
            "-H",
            "Accept-Language: de-DE,de;q=0.9,en;q=0.8",
            "-H",
            "Connection: close",
            "-D",
            str(header_path),
            "-o",
            str(body_path),
            "-w",
            "%{http_code}\n%{url_effective}",
            url,
        ]
        if cookie:
            command.extend(["-b", cookie])
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                timeout=max_time + 15,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"curl Zeitüberschreitung nach {max_time}s: {url}") from exc

        if completed.returncode == 28:
            raise TimeoutError(f"curl Zeitüberschreitung nach {max_time}s: {url}")
        if completed.returncode != 0:
            detail = completed.stderr.decode("utf-8", errors="replace").strip()
            raise HttpError(f"curl Fehler {completed.returncode} für {url}: {detail}")

        lines = completed.stdout.decode("utf-8", errors="replace").splitlines()
        if len(lines) < 2:
            raise HttpError(f"curl lieferte keine Statuszeile für {url}")
        status_code = int(lines[-2])
        final_url = lines[-1].strip() or url
        content = body_path.read_bytes() if body_path.exists() else b""
        headers = _parse_headers(
            header_path.read_text(encoding="utf-8", errors="replace")
            if header_path.exists()
            else ""
        )
        return CurlResponse(
            status_code=status_code,
            url=final_url,
            content=content,
            headers=headers,
        )


def curl_get_html(session: requests.Session, url: str, timeout_sec: int) -> str:
    response = curl_get(session, url, timeout_sec, max_time_sec=timeout_sec + 30)
    if response.status_code >= 400:
        raise HttpError(f"HTTP {response.status_code} für {url}")
    return response.content.decode("utf-8", errors="replace")
