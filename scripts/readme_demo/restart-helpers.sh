#!/bin/bash
# restart the fake model and the fake memory (not the daemon)
cd /tmp/gary-demo
kill $(cat model.pid) $(cat mem.pid) 2>/dev/null; sleep 0.5
setsid nohup python3 /tmp/gary-demo/fake_model.py 7528 > model.log 2>&1 < /dev/null & echo $! > model.pid
FAKE_HINDSIGHT_STATE=/tmp/gary-demo/memory.json setsid nohup python3 /tmp/gary-demo/demo_memory.py --port 7538 > memory.log 2>&1 < /dev/null & echo $! > mem.pid
sleep 1
