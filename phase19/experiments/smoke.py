"""Run as ubuntu on the EC2 host. The key and admin token stay in memory."""
from contextlib import contextmanager
import os,secrets,sys,time
from pathlib import Path
import httpx
from .core import assign,MODELS

def require(value,message):
    if not value:raise RuntimeError(message)

def check(client,method,path,status=200,body=None):
    r=client.request(method,path,json=body)
    require(r.status_code==status,f"{method} {path} HTTP {r.status_code}")
    return r.json()

@contextmanager
def team(admin):
    root="/api/admin/teams"
    name="ab-test-"+secrets.token_hex(5)
    t=check(admin,"POST",root,201,dict(name=name,rpm=20,token_budget=12000,budget_inr="3"))
    path=root+"/"+t["id"]
    print("Synthetic team",t["id"])
    try:
        issue=check(admin,"POST",path+"/keys",201,{"name":"Experiment smoke"})
        try:yield t["id"],issue["api_key"]
        finally:
            require(check(admin,"POST",path+"/keys/"+issue["key"]["id"]+"/revoke")["is_active"] is False,"Review key")
            print("Test key revoked")
    finally:
        require(check(admin,"POST",path+"/suspend")["is_active"] is False,"Review team")
        print("Test team suspended")

def smoke(admin,lab,public,folder=Path("/var/lib/tomato-lab")):
    with team(admin) as (team_id,key):
        t=check(lab,"POST","/lab/trials",201,dict(name="Synthetic model comparison",team=team_id,b_percent=50))
        path="/lab/trials/"+t["id"]
        print("Experiment",t["id"])
        try:
            for arm in MODELS:
                cohort=next(str(i) for i in range(1000) if assign(t,str(i))==arm)
                r=public.post(path+"/v1/chat/completions",json=dict(model="auto",
                    messages=[dict(role="user",content="Reply with exactly OK and nothing else.")],
                    temperature=0,max_tokens=512),headers={"Authorization":"Bearer "+key,"X-Tomato-Cohort":cohort})
                print("Assigned",arm,"HTTP",r.status_code,"served by",r.headers.get("X-Tomato-Provider"),"fallback",r.headers.get("X-Tomato-Fallback"))
                require(r.headers.get("X-Tomato-Arm")==arm,"Missing assignment")
                require(r.status_code==200,"Gateway request failed")
                data=r.json()
                choice=data["choices"][0]
                text=choice["message"].get("content")
                visible=isinstance(text,str) and bool(text.strip())
                stopped=choice.get("finish_reason")=="stop"
                matched=data.get("model")==MODELS[arm]
                print("Visible answer",visible,"normal stop",stopped,"target model",matched)
                require(visible and stopped and matched,"Incomplete answer or wrong model. No publication.")
            for _ in range(5):
                report=check(lab,"GET",path)["arms"]
                if not any(a["missing_ledger"] for a in report.values()):break
                time.sleep(1)
            for k,a in report.items():
                print(k,a)
                require(a["requests"]==1 and a["successes"]==1 and a["on_target"]==1 and
                    not a["fallbacks"] and not a["missing_ledger"] and not a["unresolved_attempts"] and
                    a["settled_tokens"]>0,"Partial trial. Check status, fallback or accounting before claiming comparison.")
        finally:
            check(lab,"POST",path+"/stop")
            print("Experiment stopped")
    tmp=folder/("public-"+secrets.token_hex(6))
    tmp.write_text(t["id"])
    tmp.replace(folder/"public-id")
    print("PASS two synthetic live calls. Published only these aggregate results.")

def main():
    token=sys.stdin.read().strip()
    require(token.startswith("TOMATO_ADMIN_TOKEN="),"Admin config unavailable")
    auth={"Authorization":"Bearer "+token.split("=",1)[1]}
    with httpx.Client(base_url="http://127.0.0.1:8001",headers=auth,timeout=15,trust_env=False) as admin, httpx.Client(base_url="http://127.0.0.1:8019",headers=auth,timeout=20,trust_env=False) as lab, httpx.Client(base_url="http://127.0.0.1:8019",timeout=125,trust_env=False) as public:
        check(admin,"GET","/api/admin/teams?limit=1")
        check(lab,"GET","/lab/trials")
        require(public.get("/lab/trials").status_code==401,"Anonymous admin access")
        require(public.get("/lab/").status_code==200,"UI unavailable")
        require(set(check(public,"GET","/lab/demo")["arms"])=={"A","B"},"Bad report")
        print("PASS service and admin boundary")
        if sys.argv[1]=="LIVE":smoke(admin,lab,public)

if __name__=="__main__":
    try:main()
    except RuntimeError as exc:sys.exit(str(exc))
    except Exception as exc:sys.exit("STOP "+type(exc).__name__)
