#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
ROOT=$PWD
repo="$HOME/tomato-ai-platform"
py="$repo/.venv/bin/python"
ip=16.179.255.152
opts=(-o StrictHostKeyChecking=yes -o IdentitiesOnly=yes -o ConnectTimeout=15 -i "$HOME/.ssh/tomato-ai-key.pem")
remote(){ ssh "${opts[@]}" "ubuntu@$ip" "$@"; }
rollback(){ remote 'sudo -n bash /opt/tomato-phase19/rollback.sh'; }
mode=${1:---check}
case "$mode" in
 --rollback) rollback; exit;;
 --live)
   echo "Two synthetic chats with possible retries, fallback, charges and retained records. A new team requests a 3 INR gateway budget."
   echo "Success publishes anonymous aggregate metrics for that test only. Keep SSH connected for cleanup."
   read -rp 'Type LIVE: ' answer
   [[ $answer == LIVE ]] || exit 0
   remote 'cd /opt/tomato-phase19 && bash server.sh LIVE'
   bash check-mcp.sh --live
   exit;;
 --check|--deploy|--copy) ;;
 *) echo 'Use --check, --deploy, --live, --rollback or --copy'; exit 1;;
esac
[[ -x "$py" ]]
export PYTHONDONTWRITEBYTECODE=1
if [[ "$mode" == --copy ]]; then
 [[ ! -e $repo/phase19 && ! -L $repo/phase19 && -z $(git -C "$repo" status --porcelain) ]] || { echo "Expected a clean repo without phase19"; exit 1; }
 mkdir "$repo/phase19"
 mkdir "$repo/phase19/experiments"
 cp README.md *.sh tomato-lab.service "$repo/phase19/"
 cp experiments/*.{py,js,html,css,txt} "$repo/phase19/experiments/"
 echo 'Copied source only. Review git status. No staging, commit or push.'
 exit
fi
"$py" -B -m experiments.tests
node --check experiments/app.js
for f in *.sh; do bash -n "$f"; done
bash check-mcp.sh
if [[ $mode == --check ]]; then echo 'PASS local tests. No EC2, Git or provider changes.'; exit; fi
echo 'Deploys port 8019 on loopback and adds /lab/ to the existing HTTPS site. No provider calls.'
read -rp 'Type INSTALL to publish the lab: ' choice
[[ $choice == INSTALL ]] || exit 0
temp=$(remote 'mktemp -d /home/ubuntu/phase19.XXXXXXXX')
[[ $temp =~ ^/home/ubuntu/phase19\.[a-zA-Z0-9]{8}$ ]]
trap 'remote "rm -rf -- $temp" || true' EXIT
tar -czf - server.sh rollback.sh tomato-lab.service experiments/*.{py,js,html,css} | remote "cd $temp && tar -xzf - && bash server.sh INSTALL"
if ! "$py" -B - <<'PY'
import httpx,sys
from pathlib import Path
with httpx.Client(base_url='https://16.179.255.152',timeout=20,trust_env=False) as c:
    for path,status in [('/',200),('/refunds/orders',200),('/api/eval/providers',200),('/lab/',200),('/lab/style.css',200),('/lab/app.js',200),('/lab/demo',200),('/lab/trials',401),('/api/admin/teams',401),('/v1/traces',401)]:
        r=c.get(path)
        print(path,r.status_code)
        if r.status_code!=status:sys.exit(1)
        if path in ('/lab/','/lab/app.js','/lab/style.css'):
            if r.content!=(Path('experiments')/(path[5:] or 'index.html')).read_bytes():sys.exit(1)
PY
then rollback; exit 1; fi
bash check-mcp.sh --live
echo 'PASS public https://16.179.255.152/lab/ . No synthetic chat yet.'
