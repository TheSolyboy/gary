#!/bin/bash
REPO="${GARY_REPO:?set GARY_REPO to the checkout}"
# a fresh demo database: filler sessions, jobs and their runs, a month of usage. The daemon must run.
export HOME=/tmp/gary-demo/home GARY_HOME=/tmp/gary-demo/home/.gary TZ=Europe/Oslo
G=$REPO/.venv/bin/gary
cd $HOME/projects/homelab; cp /tmp/gary-demo/backup.sh.orig backup.sh
for m in "Ideas for Sam's birthday, under 300 euro" "Draft the onboarding release notes for Priya" "Is the NAS getting full?" "Summarise this week's homelab alerts"; do $G -p "$m" >/dev/null 2>&1; done
$G jobs add "Morning briefing" --schedule "0 7 * * 1-5" --agent merlin --prompt "News that matters to me, five lines."
$G jobs add "Backup check" --schedule "30 7 * * *" --agent percival --skill homelab-health --prompt "Did last night's backup run? Check disks too."
$G jobs add "Weekly review" --schedule "0 19 * * 0" --skill weekly-review --prompt "Run the weekly review."
$G jobs add "Sintra train prices" --schedule "0 9 * * 1" --prompt "Check Lisbon to Sintra train prices for 16 March."
for j in weekly-review morning-briefing backup-check; do $G jobs run $j >/dev/null 2>&1; done
python3 /tmp/gary-demo/seed_usage.py
/tmp/gary-demo/seed_vault.sh
