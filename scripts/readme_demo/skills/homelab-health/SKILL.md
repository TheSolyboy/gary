---
name: homelab-health
description: Check disks, backups and containers on the homelab and say what needs attention.
---
1. `df -h` on every host; flag anything over 85 %.
2. Read the last backup log; a run older than 26 hours is a failure.
3. `docker ps --filter health=unhealthy`.
