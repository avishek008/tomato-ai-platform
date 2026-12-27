"""Optional experiment gateway. The main gateway remains authoritative."""
import os
import time
import re
from pathlib import Path
from typing import Literal
from uuid import UUID
import httpx
from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, ConfigDict
from .core import Store, MODELS, assign, summarize

ROOT=Path(__file__).resolve().parent
CONTROL="http://127.0.0.1:8001"
GATEWAY="http://127.0.0.1:8016"


class Trial(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)
    team: UUID
    name: str=Field(min_length=1,max_length=48,pattern=r"^[a-zA-Z0-9 _.-]+$")
    b_percent: int=Field(strict=True,ge=0,le=100)


class Message(BaseModel):
    model_config=ConfigDict(extra="forbid")
    role: Literal["user","system","assistant"]
    content: str=Field(min_length=1,max_length=6000)


class Chat(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    model: Literal["auto"]="auto"
    messages: list[Message]=Field(min_length=1,max_length=12)
    temperature: float=Field(default=0,ge=0,le=2)
    max_tokens: int=Field(default=128,ge=1,le=512)
    stream: Literal[False]=False


async def authorize_team(token,team):
    from backend.shared.database import AsyncSessionLocal
    from backend.shared.models import APIKey, Team
    from backend.shared.security import hash_api_key
    from sqlalchemy import select
    async with AsyncSessionLocal() as db:
        q=select(APIKey.id).join(Team,APIKey.team_id==Team.id).where(
            APIKey.key_hash==hash_api_key(token),APIKey.team_id==UUID(team),
            APIKey.is_active.is_(True),Team.is_active.is_(True))
        return (await db.scalar(q)) is not None


async def accounting(team,ids):
    if not ids: return {}
    from backend.shared.database import AsyncSessionLocal
    from sqlalchemy import text
    query=text("""SELECT request_id,
        coalesce(sum(actual_inr) FILTER(WHERE status='settled'),0) AS cost,
        coalesce(sum(total_tokens) FILTER(WHERE status='settled'),0) AS tokens,
        count(*) FILTER(WHERE status IN ('reserved','pending_reconciliation')) AS pending
        FROM budget_reservations WHERE team_id=:team AND request_id=ANY(CAST(:ids AS uuid[]))
        GROUP BY request_id""")
    async with AsyncSessionLocal() as db:
        await db.execute(text("SET LOCAL statement_timeout='3s'"))
        rows=await db.execute(query,{"team":UUID(team),"ids":[UUID(i) for i in ids]})
        return {str(r["request_id"]):dict(r) for r in rows.mappings()}


def build(store,transport=None,allowed=authorize_team,balances=accounting,public_file=None):
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None,redirect_slashes=False)

    @app.exception_handler(RequestValidationError)
    async def invalid(request,exc):
        return Response("Invalid input",status_code=422)

    @app.middleware("http")
    async def private_cache(request,call_next):
        response=await call_next(request)
        response.headers["Cache-Control"]="no-store"
        return response

    @app.get("/lab/")
    async def home(): return FileResponse(ROOT/"index.html")

    @app.get("/lab/app.js")
    async def script(): return FileResponse(ROOT/"app.js",media_type="text/javascript")

    @app.get("/lab/style.css")
    async def style(): return FileResponse(ROOT/"style.css")

    async def admin(request: Request):
        auth=request.headers.get("authorization","")
        if not re.fullmatch("Bearer [a-f0-9]{64}",auth):raise HTTPException(401)
        async with httpx.AsyncClient(transport=transport,trust_env=False,timeout=6) as c:
            try: r=await c.get(CONTROL+"/api/admin/teams?limit=1",headers={"Authorization":auth})
            except httpx.HTTPError: raise HTTPException(503)
        if r.status_code!=200:raise HTTPException(401 if r.status_code in (401,403) else 503)
        return auth

    @app.get("/lab/trials")
    async def trials(auth=Depends(admin)): return store.all()

    @app.post("/lab/trials",status_code=201)
    async def create(item:Trial,auth=Depends(admin)):
        async with httpx.AsyncClient(transport=transport,trust_env=False,timeout=6) as c:
            r=await c.get(CONTROL+"/api/admin/teams/"+str(item.team),headers={"Authorization":auth})
            if r.status_code!=200 or not r.json().get("is_active"): raise HTTPException(409,"Check active team ID")
        return store.create(str(item.team),item.name,item.b_percent)

    @app.post("/lab/trials/{uid}/stop")
    async def stop(uid:UUID,auth=Depends(admin)):
        if not store.get(str(uid)): raise HTTPException(404)
        store.stop(str(uid))
        return {"active":False}

    async def results(uid):
        t=store.get(str(uid))
        if not t: raise HTTPException(404)
        rows=store.rows(t["id"])
        ledger=await balances(t["team"],[r["rid"] for r in rows if r["rid"]])
        return {"trial":t,"arms":summarize(rows,ledger)}

    @app.get("/lab/trials/{uid}")
    async def report(uid:UUID,auth=Depends(admin)):return await results(uid)

    @app.get("/lab/demo")
    async def demo():
        if public_file is None or not public_file.is_file():return {"arms":summarize([],{})}
        result=await results(UUID(public_file.read_text().strip()))
        return {"arms":result["arms"]}

    @app.post("/lab/trials/{uid}/v1/chat/completions")
    async def chat(uid:UUID,body:Chat,request:Request):
        auth=request.headers.get("authorization","")
        if not re.fullmatch(r"Bearer tm_[!-~]{1,256}",auth): raise HTTPException(401)
        t=store.get(str(uid))
        if not t or not await allowed(auth[7:],t["team"]): raise HTTPException(403)
        subject=request.headers.get("x-tomato-cohort","")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}",subject): raise HTTPException(400,"Use an opaque cohort ID")
        arm=assign(t,subject)
        payload=body.model_dump()
        payload["model"]=MODELS[arm]
        # The gateway retains all validation, limits, accounting and retries.
        headers={"Authorization":auth}
        if "x-tomato-chaos" in request.headers:headers["X-Tomato-Chaos"]=request.headers["x-tomato-chaos"]
        eid=store.begin(t["id"],arm)
        if not eid: raise HTTPException(409,"Experiment stopped")
        started=time.monotonic()
        rid=provider=None
        code=502
        fallback=False
        try:
            async with httpx.AsyncClient(transport=transport,trust_env=False,timeout=105) as client:
                r=await client.post(GATEWAY+"/v1/chat/completions",json=payload,headers=headers)
            code=r.status_code
            try:rid=str(UUID(r.headers.get("x-tomato-request-id","")))
            except ValueError:pass
            provider=r.headers.get("x-tomato-provider")
            if provider not in ("groq","openrouter"):provider=None
            fallback=r.headers.get("x-tomato-fallback","").lower()=="true"
            out={k:v for k,v in r.headers.items() if k.startswith("x-tomato-") or k in ("retry-after","content-type")}
            out["X-Tomato-Arm"]=arm
            return Response(r.content,status_code=code,headers=out)
        except httpx.HTTPError:raise HTTPException(502,"Gateway unreachable")
        finally:
            store.finish(eid,rid,code,round((time.monotonic()-started)*1000),provider,fallback)
    return app


def factory():
    folder=Path(os.environ["STATE_DIRECTORY"])
    return build(Store(folder/"experiments.sqlite"),public_file=folder/"public-id")
