#!/usr/bin/env bash
# 9router brand watcher — scheduler bootstrap
#
# Starts the hourly model-watch loop in the background. Safe to re-run:
# if a live watcher exists it does nothing. The loop survives shell exits
# via nohup; it stops if the sandbox itself is recycled (re-run this
# bootstrap then, or run watcher-start.sh after any restart).
#
# Cadence:
#   - every 3600s: python3 scripts/brand_watcher.py   (model ids per brand)
#   - every 86400s: same script with --daily flag    (deep capability scan)
#
# Note: the sandbox has no crontab/systemd, so a nohup loop is the only
# durable scheduler available here.

set -u
BASE=/home/z/my-project
PIDFILE="$BASE/scripts/watcher.pid"
LOG="$BASE/scripts/watcher-runs.log"

if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "watcher already running (PID $(cat "$PIDFILE"))"
  exit 0
fi

nohup bash -c '
  hour=0
  while true; do
    {
      date
      if [ "$hour" = "24" ]; then
        python3 /home/z/my-project/scripts/brand_watcher.py --daily
        hour=0
      else
        python3 /home/z/my-project/scripts/brand_watcher.py
      fi
    } >> /home/z/my-project/scripts/watcher-runs.log 2>&1
    hour=$((hour+1))
    sleep 3600
  done
' >/dev/null 2>&1 &

echo $! > "$PIDFILE"
echo "watcher started (PID $(cat "$PIDFILE")); hourly model scan, daily deep scan; log: $LOG"
