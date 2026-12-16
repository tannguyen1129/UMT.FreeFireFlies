#!/usr/bin/env bash
# Run once on VM2 after the unprivileged smoke test and independent unit review.
set -euo pipefail
cd /home/ubuntu/green-aqi-v3/phase2b
test -r pipeline/shadow.py
test -r ../shadow.sqlite
base=green-aqi-v3-shadow
for suffix in service timer; do
    test ! -e "/etc/systemd/system/$base.$suffix"
done
sudo systemd-analyze verify "deployment/$base.service" "deployment/$base.timer"
for suffix in service timer; do
    sudo install -m 0644 "deployment/$base.$suffix" "/etc/systemd/system/$base.$suffix"
done
sudo systemctl daemon-reload
sudo systemctl start "$base.service"
sudo systemctl enable --now "$base.timer"
systemctl list-timers "$base.timer" --no-pager
