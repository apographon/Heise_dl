from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import ROOT, load_settings
from .lock import AlreadyRunningError, RunLock
from .runner import run


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Lädt Heft-PDFs aus dem Heise-Select-Archiv."
    )
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    parser.add_argument("--secrets", type=Path, default=ROOT / "secrets" / "heise.env")
    parser.add_argument("--year", type=int, default=None, help="Nur dieses Jahr laden")
    parser.add_argument(
        "--magazine",
        action="append",
        dest="magazines",
        help="Nur diese Zeitschrift laden, z. B. ct, ix oder ct-wissen",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Archiv listen, ohne Login und ohne PDF-Download",
    )
    parser.add_argument(
        "--download-only",
        action="store_true",
        help="Nur von Heise in den lokalen Cache laden",
    )
    parser.add_argument(
        "--store-only",
        action="store_true",
        help="Nur bereits geladene PDFs in das Ablage-Modul übertragen",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    settings = load_settings(args.config, args.secrets)
    settings.download_root.mkdir(parents=True, exist_ok=True)
    settings.state_dir.mkdir(parents=True, exist_ok=True)

    try:
        with RunLock(settings.state_dir / "heise_dl.lock"):
            return run(
                settings,
                year=args.year,
                magazines=args.magazines,
                dry_run=args.dry_run,
                download_only=args.download_only,
                store_only=args.store_only,
                verbose=args.verbose,
            )
    except AlreadyRunningError as exc:
        print(exc, file=sys.stderr)
        return 1
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
