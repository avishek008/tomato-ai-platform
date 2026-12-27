#!/usr/bin/env bash
set -euo pipefail
umask 077
py=/home/ubuntu/tomato-ai-platform/.venv/bin/python
dst=/opt/tomato-phase19
conf=/etc/nginx/conf.d/tomato-console.conf
unit=/etc/systemd/system/tomato-lab.service
sudo -n true
check(){
 sudo -n cat /etc/tomato-ai/control.env | PYTHONPATH="$dst" "$py" -B -u -m experiments.smoke "$1"
}
if [[ $1 == LIVE ]]; then
 cd "$dst"
 systemctl is-active --quiet tomato-lab
 check LIVE
 exit
fi
cd "$(dirname "$0")"
[[ $1 == INSTALL && ! -e "$unit" && ! -e "$dst" ]] || { echo "Lab exists or layout changed. No overwrite."; exit 1; }
systemctl is-active --quiet tomato-live
systemctl is-active --quiet tomato-control
root=$(systemctl show tomato-live -p WorkingDirectory --value)
[[ $(cat "$root/selected-model") == 'liquid/lfm-3-1.7b:free' ]]
grep -q 'GROQ_MODEL=openai/gpt-oss-20b' /etc/systemd/system/tomato-live.service
"$py" -B -m experiments.tests
(
cd /home/ubuntu/tomato-ai-platform
"$py" -B - <<'PY'
import socket,asyncio
from backend.shared.models import APIKey,Team
from backend.shared.security import hash_api_key
from backend.shared.database import AsyncSessionLocal
from sqlalchemy import text
assert APIKey.is_active is not None and Team.is_active is not None
with socket.socket() as s:s.bind(("127.0.0.1",8019))
async def go():
    async with AsyncSessionLocal() as db:
        await db.execute(text("select request_id,status,actual_inr,total_tokens from budget_reservations limit 0"))
asyncio.run(go())
PY
)
sudo -n cat "$conf" >before.conf
"$py" - <<'PY'
from pathlib import Path
s=Path("before.conf").read_text()
key="    location ^~ /api/admin/ {"
assert s.count(key)==1 and "/lab/" not in s and "127.0.0.1:8016" in s
block="""    location = /lab { return 308 /lab/; }
    location ^~ /lab/ {
        limit_req zone=tomato_console burst=15 nodelay;
        client_max_body_size 64k;
        proxy_set_header Host $host;
        proxy_set_header Authorization $http_authorization;
        proxy_set_header Cookie "";
        proxy_read_timeout 125s;
        proxy_pass http://127.0.0.1:8019;
    }
"""
Path("after.conf").write_text(s.replace(key,block+key))
PY
sudo -n install -d -m755 "$dst" "$dst/experiments"
sudo -n install -m644 server.sh "$dst/server.sh"
sudo -n install -m644 experiments/*.{py,html,js,css} "$dst/experiments/"
sudo -n install -m600 before.conf after.conf rollback.sh "$dst/"
sudo -n install -m644 tomato-lab.service "$unit"
sudo -n systemctl daemon-reload
trap 'echo "Lab install interrupted; restoring previous routing"; sudo -n bash "$dst/rollback.sh"' ERR HUP INT TERM
sudo -n systemctl enable --now tomato-lab
for i in {1..25}; do
 if curl -q -fs --max-time 2 http://127.0.0.1:8019/lab/ >/dev/null; then break;fi
 sleep 1
done
check CHECK
sudo -n cmp before.conf "$conf"
sudo -n install -m644 after.conf "$conf"
sudo -n nginx -t
sudo -n systemctl reload nginx
sleep 2
curl -q --noproxy '*' --resolve 16.179.255.152:443:127.0.0.1 -fsS --max-time 10 https://16.179.255.152/lab/demo | "$py" -c 'import json,sys; assert set(json.load(sys.stdin)["arms"])=={"A","B"}'
trap - ERR HUP INT TERM
echo 'PASS installed /lab/. Gateway, admin UI and refund services unchanged.'
