#!/bin/bash
REPO="${GARY_REPO:-$(cd "$(dirname "$0")/../.." && pwd)}"
export HOME=/tmp/gary-demo/home GARY_HOME=/tmp/gary-demo/home/.gary TZ=Europe/Oslo
cd /tmp/gary-demo/home/projects/homelab
exec $REPO/.venv/bin/gary serve --host 127.0.0.1 --port 7527
