"""Local only. Invoke from repo root with its activated Python environment."""
import asyncio
import contextvars
import inspect
import json
import math
import os
from pathlib import Path
import secrets
import sys
import time
from decimal import Decimal
from uuid import UUID
import httpx

clock=time.perf_counter_ns
metric=contextvars.ContextVar("meter",default=None)
samples={}
PAUSE=2.0

def require(condition,why):
    if not condition:
        raise ValueError(why)

def instrument(cls):
    original=cls.stream_chat_completion
    async def generate(*args,**kwargs):
        meter=metric.get()
        if meter is None:
            raise RuntimeError("No request timer")
        t=clock()
        try:
            source=original(*args,**kwargs)
            if inspect.isawaitable(source):
                source=await source
            it=aiter(source)
        finally:
            meter["provider"]+=clock()-t
        count=0
        try:
            while True:
                t=clock()
                try:
                    if count==1 and meter["load"]:
                        await asyncio.sleep(PAUSE)
                    chunk=await anext(it)
                except StopAsyncIteration:
                    return
                finally:
                    meter["provider"]+=clock()-t
                count+=1
                yield chunk
        finally:
            if hasattr(it,"aclose"):
                await it.aclose()
    if inspect.iscoroutinefunction(original):
        async def create(*args,**kwargs):
            return generate(*args,**kwargs)
        cls.stream_chat_completion=create
    else:
        cls.stream_chat_completion=generate

async def metered(scope,receive,send):
    if scope["type"]!="http":
        return await gateway(scope,receive,send)
    if scope["path"]=="/_local_benchmark":
        await send(dict(type="http.response.start",status=200,headers=[(b"content-type",b"application/json")]))
        return await send(dict(type="http.response.body",body=json.dumps(samples).encode()))
    if scope["path"]!="/v1/chat/completions":
        return await gateway(scope,receive,send)
    rec=dict(start=clock(),provider=0,load=dict(scope["headers"]).get(b"x-bench-load")==b"1")
    tok=metric.set(rec)
    async def capture(msg):
        if msg["type"]=="http.response.start":
            rid=dict(msg["headers"]).get(b"x-tomato-request-id",b"").decode()
            if rid: samples[rid]=rec
        await send(msg)
        if msg["type"]=="http.response.body":
            if msg.get("body"): rec.setdefault("first",clock())
            if not msg.get("more_body"): rec["end"]=clock()
    try:
        await gateway(scope,receive,capture)
    finally:
        metric.reset(tok)

def app_factory():
    from backend.shared.config import get_settings
    cfg=get_settings()
    require(cfg.provider_mode=="mock" and not cfg.cache_enabled and cfg.db_host=="127.0.0.1","Requires local mock")
    from backend.gateway.providers import mock_provider
    classes=[obj for obj in vars(mock_provider).values() if inspect.isclass(obj)
             and obj.__module__==mock_provider.__name__ and hasattr(obj,"stream_chat_completion")]
    require(len(classes)==1,"Expected a single mock streaming adapter")
    instrument(classes[0])
    global gateway
    from backend.gateway.main import app
    gateway=app
    return metered

if __name__=="bench1819":
    app=app_factory()

async def stream(client,i,gate):
    await gate.wait()
    start=clock()
    chunks=done=stops=0
    async with client.stream("POST","/v1/chat/completions",headers={"X-Bench-Load":str(int(i>=0))},
        json=dict(model="mock-model",temperature=0,max_tokens=64,stream=True,
                  messages=[dict(role="user",content=f"benchmark sample {i}")])) as r:
        require(r.status_code==200,"HTTP "+str(r.status_code))
        require(r.headers.get("content-type","").startswith("text/event-stream"),"Missing SSE")
        require(r.headers.get("x-tomato-provider","").startswith("mock"),"Not mock")
        rid=str(UUID(r.headers["x-tomato-request-id"]))
        async for line in r.aiter_lines():
            if not line.startswith("data:"): continue
            require(not done,"Data after DONE")
            data=line[5:].strip()
            if data=="[DONE]":
                done+=1
                continue
            obj=json.loads(data)
            require("error" not in obj,"Error event")
            for c in obj.get("choices",[]):
                chunks+=bool((c.get("delta") or {}).get("content"))
                stops+=c.get("finish_reason")=="stop"
    require(done==1 and stops==1 and chunks>0,"Incomplete SSE")
    return rid,(clock()-start)/1e6

async def load(port,key):
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}",trust_env=False,timeout=90,
            limits=httpx.Limits(max_connections=60,max_keepalive_connections=55),
            headers={"Authorization":"Bearer "+key}) as c:
        start=asyncio.Event()
        start.set()
        warm=[await stream(c,i,start) for i in (-2,-1)]
        gate=asyncio.Event()
        tasks=[asyncio.create_task(stream(c,i,gate)) for i in range(50)]
        await asyncio.sleep(0)
        gate.set()
        results=await asyncio.gather(*tasks,return_exceptions=True)
        bad=[e for e in results if isinstance(e,BaseException)]
        print("Successful streams",50-len(bad),"/ 50")
        if bad:
            from collections import Counter
            print("Failures",dict(Counter(str(e) if type(e)==ValueError else type(e).__name__ for e in bad)))
            raise ValueError("Incomplete load run")
        return warm,results

def peak(rows,field):
    events=[(r[k],delta) for r in rows for k,delta in [(field,1),("end",-1)]]
    active=high=0
    for _,delta in sorted(events):
        active+=delta
        high=max(active,high)
    return high

def describe(name,values):
    ordered=sorted(values)
    p50=ordered[math.ceil(len(values)*.50)-1]
    p95=ordered[math.ceil(len(values)*.95)-1]
    print(f"{name} p50={p50:.2f} ms p95={p95:.2f} ms max={max(values):.2f} ms")
    return p95

def summary(results,stats):
    records=[stats[i] for i,_ in results]
    require(len(set(i for i,_ in results))==len(records)==50,"Expected 50 unique IDs")
    require(all(r["load"] and r["end"]>r["first"]>=r["start"] and
                PAUSE*1e9<=r["provider"]<=r["end"]-r["start"] for r in records),"Invalid timing sample")
    concurrent=peak(records,"first")
    print("Peak in-flight requests",peak(records,"start"),"peak overlapping SSE bodies",concurrent)
    describe("Client total",[v for _,v in results])
    describe("Server total",[(r["end"]-r["start"])/1e6 for r in records])
    describe("Mock provider", [r["provider"]/1e6 for r in records])
    p95=describe("Gateway excluding mock provider",[(r["end"]-r["start"]-r["provider"])/1e6 for r in records])
    return concurrent==50 and p95<50

def measure(server,port,admin,base,key,request):
    warm,results=asyncio.run(load(port,key["api_key"]))
    ok=summary(results,server.get("/_local_benchmark").json())
    ids={i for i,_ in warm+results}
    require(len(ids)==52,"Duplicate request ID")
    server.headers["Authorization"]="Bearer "+key["api_key"]
    for _ in range(30):
        traces=request(server,"GET","/v1/traces?limit=100")["items"]
        if len(traces)>=52: break
        time.sleep(.5)
    attempts=request(admin,"GET",base+"/budget/reservations?limit=100")["items"]
    balance=request(admin,"GET",base+"/budget")
    for name,rows in (("traces",traces),("attempts",attempts)):
        print(name,len(rows))
        require(len(rows)==52 and {r["request_id"] for r in rows}==ids,"Unmatched "+name)
    require(all(r["outcome"]=="success" and r["streaming"] and not r["fallback"]
                and r["http_status"]==200 for r in traces),"Trace check failed")
    require(all(a["status"]=="settled" and a["total_tokens"]>0 for a in attempts),"Settlement check failed")
    require(balance["reserved_tokens"]==0 and Decimal(balance["reserved_inr"])==0
            and sum(a["total_tokens"] for a in attempts)==balance["used_tokens"]
            and sum(Decimal(a["actual_inr"]) for a in attempts)==Decimal(balance["spent_inr"]),"Balance mismatch")
    print("52 settlements and traces matched including warmups. No remaining holds.")
    print("G2 sample target", "MET" if ok else "NOT MET")

def main():
    require(Path("scripts/check_evaluation_e2e.py").is_file(),"Run from the repository root.")
    sys.path.insert(0,os.getcwd())
    os.environ.update(PROVIDER_MODE="mock",DB_HOST="127.0.0.1",REDIS_URL="redis://127.0.0.1:6379/0",
                      CACHE_ENABLED="false",HF_HUB_OFFLINE="1",PYTHONDONTWRITEBYTECODE="1",
                      PYTHONPATH=os.pathsep.join((os.getcwd(),str(Path(__file__).resolve().parent))))
    from backend.shared.config import get_settings
    cfg=get_settings()
    require(cfg.db_host=="127.0.0.1" and cfg.provider_mode=="mock" and cfg.app_env!="production","Use development database only")
    from scripts.check_evaluation_e2e import server,request
    teams="/api/admin/teams"
    print("One loopback Uvicorn worker, two warmups, one 50-client burst, 2-second mock pause after first chunk")
    print("ASGI entry to final body send minus per-request mock iterator waits. Nearest rank.")
    with server("bench1819:app","/ready") as (gateway,port),server("backend.control_plane.main:app",teams+"?limit=1",secrets.token_hex(32)) as (admin,_):
        team=request(admin,"POST",teams,201,dict(name="stream-bench-"+secrets.token_hex(5),rpm=300,token_budget=100000,budget_inr="10"))
        base=teams+"/"+team["id"]
        print("Local test team",team["id"],flush=True)
        try:
            key=request(admin,"POST",base+"/keys",201,{"name":"Local mock load"})
            try:
                measure(gateway,port,admin,base,key,request)
            finally:
                require(request(admin,"POST",base+"/keys/"+key["key"]["id"]+"/revoke")["is_active"] is False,"Review key revocation")
                print("Key revoked")
        finally:
            require(request(admin,"POST",base+"/suspend")["is_active"] is False,"Review team status")
            print("Team suspended")

if __name__=="__main__":
    try: main()
    except Exception as e:
        sys.exit("STOP "+(str(e) if type(e)==ValueError or type(e).__name__=="CheckError" else type(e).__name__))
