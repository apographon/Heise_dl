#!/bin/sh
# Native DSM entry point. Uses the Package Center Python 3.9 install.
set -eu

PROJECT_DIR="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

PYTHON=""
for candidate in \
  /usr/local/bin/python3.9 \
  /var/packages/Python3.9/target/usr/bin/python3.9 \
  /volume2/@appstore/Python3.9/usr/bin/python3.9 \
  /volume2/@appstore/Python3.9/bin/python3.9
do
  if [ -x "$candidate" ]; then
    PYTHON="$candidate"
    break
  fi
done

if [ -z "$PYTHON" ]; then
  echo "Python 3.9 nicht gefunden. Paket Python3.9 im Package Center prüfen." >&2
  exit 1
fi

if [ ! -f "$PROJECT_DIR/secrets/heise.env" ]; then
  echo "secrets/heise.env fehlt. Vorlage secrets/heise.env.example ausfüllen." >&2
  exit 1
fi

export PYTHONPATH="$PROJECT_DIR/vendor:$PROJECT_DIR/src${PYTHONPATH:+:$PYTHONPATH}"
exec "$PYTHON" -m heise_dl "$@"
