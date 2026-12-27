#!/usr/bin/env bash
set -eu
cd /opt/tomato-phase19
conf=/etc/nginx/conf.d/tomato-console.conf
if cmp -s "$conf" after.conf; then
 install -m644 before.conf "$conf"
 nginx -t && systemctl reload nginx || exit 1
elif ! cmp -s "$conf" before.conf; then
 echo 'Nginx changed independently. No rollback performed.'; exit 1
fi
systemctl disable --now tomato-lab
echo 'Previous Nginx restored. Lab disabled. Code and records retained.'
