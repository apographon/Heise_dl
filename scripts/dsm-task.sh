#!/bin/sh
# DSM Task Scheduler entry point. Adjust PROJECT_DIR to the folder on the NAS.
set -eu

PROJECT_DIR="${PROJECT_DIR:-/volume1/docker/heise-dl}"
cd "$PROJECT_DIR"

/usr/local/bin/docker compose run --rm heise-dl
