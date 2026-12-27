"""Single-worker workspace broker. Admin credentials stay on loopback."""
import asyncio, hashlib, hmac, json, os, re, secrets, sqlite3, sys, time
from contextlib import closing, contextmanager
from decimal import Decimal
from pathlib import Path
from uuid import UUID
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

ORIGIN = "https://16.179.255.152"
COOKIE = "__Secure-tomato-session"
ID = r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}"
PROMPT = "/prompts/" + ID
JOB = "/evaluations/" + ID
RULES = {
    "GET": ["", "/keys", "/budget", "/budget/reservations", "/policy", "/prompts",
            PROMPT, PROMPT+"/versions/[1-9][0-9]*", "/evaluations", JOB, JOB+"/results"],
    "POST": ["/activate","/suspend","/keys","/keys/"+ID+"/(?:rotate|revoke)",
             "/policy/preview","/prompts",PROMPT+"/versions",PROMPT+"/versions/[1-9][0-9]*/preview",
             "/evaluations", JOB+"/cancel"],
    "PATCH": ["","/keys/"+ID],
    "PUT": [PROMPT+"/release"],
}

def require(ok, status=422):
    if not ok:
        raise HTTPException(status)

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def derive(password, salt):
    return hashlib.scrypt(password.encode(),salt=salt,n=2**15,r=8,p=3,maxmem=64*1024*1024)

def validate_limits(data):
    require(set(data)<=set("name rpm budget_inr token_budget routing_policy blocked_topics".split()))
    for key,limit in (("rpm",30),("token_budget",20000)):
        if key in data:
            require(type(data[key]) is int and 0<=data[key]<=limit)
    if "budget_inr" in data:
        s=str(data["budget_inr"])
        require(re.fullmatch(r"[0-9]{1,2}(?:\.[0-9]{1,6})?",s) and Decimal(s)<=5)

def plan_ok(data):
    p=data.get("plan")
    require(isinstance(p,dict) and p.get("models")==["mock-model"])
    require(type(p.get("max_tokens")) is int and 1<=p["max_tokens"]<=512)
    for k in ("cases","versions"):
        require(isinstance(p.get(k),list) and p[k])
    require(len(p["cases"])*len(p["versions"])<=8)

async def run_worker(key):
    env=dict(PATH="/usr/bin:/bin",TOMATO_EVAL_TEAM_KEY=key,PROVIDER_MODE="mock",
             HF_HUB_OFFLINE="1",EVAL_ENABLED="false",OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1")
    proc=await asyncio.create_subprocess_exec(sys.executable,"-B","-m","scripts.run_evaluation_worker","--once",
        cwd="/home/ubuntu/tomato-ai-platform",env=env,stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
    try:
        await asyncio.wait_for(proc.wait(),180)
        if proc.returncode:raise RuntimeError()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()

def build(dbfile,admin,transport=None,worker=run_worker):
    app=FastAPI(openapi_url=None,docs_url=None,redoc_url=None)
    create_lock=asyncio.Lock()
    hash_lock=asyncio.Lock()
    jobs=set()
    @contextmanager
    def db():
        with closing(sqlite3.connect(dbfile,timeout=3)) as c,c:
            c.row_factory=sqlite3.Row
            yield c
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,name TEXT,salt BLOB,pw BLOB);
        CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY,uid INTEGER,expires INTEGER);
        CREATE TABLE IF NOT EXISTS teams(id TEXT PRIMARY KEY,uid INTEGER);
        CREATE TABLE IF NOT EXISTS trials(id TEXT PRIMARY KEY,uid INTEGER,team TEXT);
        CREATE TABLE IF NOT EXISTS limits(bucket TEXT PRIMARY KEY,n INTEGER);
        CREATE TABLE IF NOT EXISTS reports(hash TEXT PRIMARY KEY,uid INTEGER UNIQUE,team TEXT,expires INTEGER);
        """)
    def limit(k,n,seconds=86400):
        bucket=k+":"+str(int(time.time())//seconds)
        with db() as c:
            c.execute("INSERT INTO limits VALUES(?,1) ON CONFLICT(bucket) DO UPDATE SET n=n+1",(bucket,))
            require(c.execute("SELECT n FROM limits WHERE bucket=?",(bucket,)).fetchone()[0]<=n,429)
    def identity(request):
        token=request.cookies.get(COOKIE,"")
        with db() as c:
            row=c.execute("SELECT users.* FROM users JOIN sessions ON users.id=sessions.uid WHERE hash=? AND expires>?",
                          (digest(token),time.time())).fetchone()
        require(row,401)
        return row
    def owned(uid):
        with db() as c:
            return [r[0] for r in c.execute("SELECT id FROM teams WHERE uid=? ORDER BY rowid",(uid,))]
    async def upstream(path,method="GET",data=None,query=None):
        port=8019 if path.startswith("/lab/") else 8001
        async with httpx.AsyncClient(transport=transport,trust_env=False,timeout=15) as client:
            r=await client.request(method,"http://127.0.0.1:"+str(port)+path,
                params=query,json=data,headers={"Authorization":"Bearer "+admin})
        if not r.is_success:raise HTTPException(r.status_code if r.status_code in (400,403,404,409,422,429) else 502)
        return r.json() if r.content else {}
    async def new_team(uid,data):
        require(len(owned(uid))<3,409)
        require(set(data)<= {"name","rpm"})
        validate_limits(data)
        team=await upstream("/api/admin/teams","POST",dict(name=data.get("name"),rpm=data.get("rpm",15),budget_inr="2",token_budget=10000))
        tid=str(UUID(team["id"]))
        with db() as c:c.execute("INSERT INTO teams VALUES(?,?)",(tid,uid))
        return team
    async def execute(base,secret,kid):
        try:
            await worker(secret)
        except Exception:
            print("Workspace worker failed",flush=True)
        finally:
            try:await upstream(base+"/keys/"+kid+"/revoke","POST")
            except Exception:print("Check temporary evaluation key",kid,flush=True)
    @app.middleware("http")
    async def guard(req,call):
        try:
            resp=await call(req)
        except Exception:
            resp=JSONResponse({"detail":"Service unavailable"},502)
        resp.headers["Cache-Control"]="no-store"
        return resp
    @app.api_route("/workspace/{path:path}",methods=["GET","POST","PATCH","PUT"])
    async def api(path:str,request:Request):
        method=request.method
        params=dict(request.query_params)
        require(len(params)==len(request.query_params.multi_items()))
        require(set(params)<={"start","end","team_id","limit","cursor","prompt_id"})
        raw=await request.body()
        require(len(raw)<=65536,413)
        if method!="GET":
            require(request.headers.get("origin")==ORIGIN and not params,403)
        else:require(not raw)
        try:
            data=json.loads(raw) if raw else {}
            require(isinstance(data,dict))
            json.dumps(data,allow_nan=False)
        except ValueError:raise HTTPException(422)
        report_team=None
        if path.startswith("reports/"):
            require(method=="GET",403)
            bearer=request.headers.get("authorization","")
            require(bearer.startswith("Bearer wr_"),401)
            with db() as c:
                row=c.execute("SELECT uid,team FROM reports WHERE hash=? AND expires>?",(digest(bearer[7:]),time.time())).fetchone()
            require(row,401)
            uid,report_team=row
            path=path[8:]
            require(path in ("analytics/providers","analytics/summary","trials") or re.fullmatch("trials/"+ID,path),403)
        else:
            require(request.headers.get("authorization")=="Bearer workspace",403)
            if path in ("signup","login","password") and method=="POST":
                limit("auth",50,60)
                old=identity(request) if path=="password" else None
                email=old["email"] if old else str(data.get("email","")).strip().lower()
                pw=data.get("password")
                require(len(email)<=254 and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email))
                require(isinstance(pw,str) and 12<=len(pw)<=128)
                async with hash_lock:
                    with db() as c:row=c.execute("SELECT * FROM users WHERE email=?",(email,)).fetchone()
                    if path!="signup":
                        current=data.get("current") if old else pw
                        require(isinstance(current,str) and len(current)<=128)
                        check=await asyncio.to_thread(derive,current,row["salt"] if row else bytes(16))
                        require(row and hmac.compare_digest(row["pw"],check),401)
                    if path!="login":
                        salt=secrets.token_bytes(16)
                        hashed=await asyncio.to_thread(derive,pw,salt)
                    if path=="signup":
                        name=data.get("name")
                        require(isinstance(name,str) and 1<=len(name.strip())<=64)
                        require(not row,409)
                        limit("accounts",40)
                        with db() as c:
                            require(c.execute("SELECT count(*) FROM users").fetchone()[0]<400,429)
                            uid=c.execute("INSERT INTO users(email,name,salt,pw) VALUES(?,?,?,?)",(email,name.strip(),salt,hashed)).lastrowid
                        try:await new_team(uid,{"name":"My first team"})
                        except Exception:
                            with db() as c:c.execute("DELETE FROM users WHERE id=?",(uid,))
                            raise
                    else:
                        uid=row["id"]
                        if old:
                            with db() as c:
                                c.execute("UPDATE users SET salt=?,pw=? WHERE id=?",(salt,hashed,uid))
                                c.execute("DELETE FROM sessions WHERE uid=?",(uid,))
                                c.execute("DELETE FROM reports WHERE uid=?",(uid,))
                    token=secrets.token_urlsafe(32)
                    with db() as c:
                        c.execute("DELETE FROM sessions WHERE expires<=? OR hash=?",(time.time(),digest(request.cookies.get(COOKIE,""))))
                        c.execute("INSERT INTO sessions VALUES(?,?,?)",(digest(token),uid,int(time.time())+86400))
                    res=JSONResponse({"ok":True})
                    res.set_cookie(COOKIE,token,secure=True,httponly=True,samesite="strict",max_age=86400,path="/workspace/")
                    return res
            if path=="logout" and method=="POST":
                with db() as c:c.execute("DELETE FROM sessions WHERE hash=?",(digest(request.cookies.get(COOKIE,"")),))
                res=JSONResponse({"ok":True})
                res.delete_cookie(COOKIE,path="/workspace/",secure=True,httponly=True,samesite="strict")
                return res
            user=identity(request)
            uid=user["id"]
            if path=="me" and method=="GET":return {"name":user["name"]}
        teams=owned(uid)
        if method!="GET":limit("writes"+str(uid),180)
        if path=="teams" and method=="GET":
            return {"items":[await upstream("/api/admin/teams/"+t) for t in teams],"next_cursor":None}
        if path=="teams" and method=="POST":
            async with create_lock:return await new_team(uid,data)
        if path=="report-key" and method=="POST":
            with db() as c:
                if data.get("revoke"):
                    c.execute("DELETE FROM reports WHERE uid=?",(uid,))
                    return {"ok":True}
                require(data.get("team") in teams,403)
                key="wr_"+secrets.token_urlsafe(32)
                c.execute("INSERT OR REPLACE INTO reports VALUES(?,?,?,?)",(digest(key),uid,data["team"],time.time()+86400))
            return {"key":key}
        if path in ("analytics/daily","analytics/providers","analytics/summary") and method=="GET":
            tid=report_team or params.get("team_id")
            require(tid in teams,403)
            require(set(params)<= {"start","end","team_id"})
            return await upstream("/api/admin/"+path,query={**params,"team_id":tid})
        if path=="trials":
            if method=="GET":
                with db() as c:
                    return [dict(r) for r in c.execute("SELECT id,team FROM trials WHERE uid=?",(uid,)) if not report_team or r["team"]==report_team]
            require(method=="POST" and data.get("team") in teams,403)
            limit("trials"+str(uid),10)
            t=await upstream("/lab/trials","POST",data)
            require(t["team"]==data["team"])
            with db() as c:c.execute("INSERT INTO trials VALUES(?,?,?)",(str(UUID(t["id"])),uid,t["team"]))
            return t
        if re.fullmatch("trials/"+ID+"(/stop)?",path):
            require(method==("POST" if path.endswith("/stop") else "GET"),403)
            with db() as c:r=c.execute("SELECT team FROM trials WHERE id=? AND uid=?",(path.split("/")[1],uid)).fetchone()
            require(r and r[0] in teams and (not report_team or report_team==r[0]),403)
            return await upstream("/lab/"+path,method)
        match=re.fullmatch("teams/("+ID+")(.*)",path)
        require(match and match[1] in teams,403)
        base="/api/admin/teams/"+match[1]
        tail=match[2]
        require(any(re.fullmatch(p,tail) for p in RULES[method]),403)
        require(set(params)<= {"limit","cursor","prompt_id"})
        if method=="PATCH" and not tail:validate_limits(data)
        if tail=="/evaluations" and method=="POST":
            plan_ok(data)
            limit("eval"+str(uid),10)
            async with create_lock:
                require(not jobs,429)
                k=await upstream(base+"/keys","POST",{"name":"Temporary evaluation worker"})
                kid=str(UUID(k["key"]["id"]))
                try:job=await upstream(base+tail,method,data)
                except Exception:
                    await upstream(base+"/keys/"+kid+"/revoke","POST")
                    raise
                task=asyncio.create_task(execute(base,k["api_key"],kid))
                jobs.add(task)
                task.add_done_callback(jobs.discard)
                return job
        if method=="POST" and tail=="/keys":limit("keys"+str(uid),15)
        return await upstream(base+tail,method,data if raw else None,params)
    return app

def factory():
    token=(Path(os.environ["CREDENTIALS_DIRECTORY"])/"control").read_text().strip().removeprefix("TOMATO_ADMIN_TOKEN=")
    require(re.fullmatch("[a-f0-9]{64}",token))
    return build("/var/lib/tomato-workspace/users.db",token)
