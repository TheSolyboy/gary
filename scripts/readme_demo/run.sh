#!/bin/bash
REPO="${GARY_REPO:?set GARY_REPO to the checkout}"
# the whole README shoot from a fresh demo database
set -e
D=/tmp/gary-demo; A=$REPO/apps/desktop
[ -f $D/serve.pid ] && kill $(cat $D/serve.pid) 2>/dev/null || true
pkill -f "gary serve --host 127.0.0.1 --port 7527" || true
[ -f $D/vite.pid ] && kill $(cat $D/vite.pid) 2>/dev/null || true; pkill -f "vite preview --port 1420" || true
sleep 1
rm -f $D/home/.gary/gary.db*; rm -rf $D/home/.gary/artifacts $D/home/.gary/uploads $D/shots; mkdir -p $D/shots
$D/restart-helpers.sh
setsid nohup $D/serve.sh > $D/serve.log 2>&1 < /dev/null & echo $! > $D/serve.pid
sleep 3
$D/fill.sh > $D/fill.log 2>&1
cd $A
(setsid nohup npx vite preview --port 1420 --strictPort > $D/vite.log 2>&1 < /dev/null & echo $! > $D/vite.pid); sleep 3
GARY_E2E_HOME=$D/home/.gary node e2e/shoot-readme.mjs $D/shots live 2>&1 | grep -v "^ *'"
cp $D/backup.sh.orig $D/home/projects/homelab/backup.sh
python3 $D/stage.py
GARY_E2E_HOME=$D/home/.gary node e2e/shoot-readme.mjs $D/shots staged 2>&1 | grep -v "^ *'"
echo ALL DONE
