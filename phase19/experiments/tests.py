import tempfile,unittest,httpx,asyncio,json
from uuid import uuid4
from pathlib import Path
from .core import Store,assign,MODELS,summarize
from .service import build

class Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        self.store=Store(self.path/"state")
        self.team=str(uuid4())
        self.auth={"Authorization":"Bearer "+"a"*64}
        self.sent=[]
        self.cost={}
        self.error=False
        self.fallback=False
        def upstream(req):
            if req.url.port==8001:
                if req.headers["Authorization"]!=self.auth["Authorization"]:return httpx.Response(401)
                return httpx.Response(200,json={"is_active":True})
            self.assertEqual(req.url.port,8016)
            self.assertNotIn("x-tomato-cohort",req.headers)
            data=json.loads(req.content)
            self.sent.append(data)
            rid=str(uuid4())
            if self.error:return httpx.Response(429,headers={"retry-after":"5"})
            self.cost[rid]={"cost":"0.000123","tokens":9,"pending":0}
            provider="groq" if data["model"]==MODELS["A"] else "openrouter"
            if self.fallback:provider="openrouter" if provider=="groq" else "groq"
            return httpx.Response(200,json={"choices":[]},headers={"x-tomato-request-id":rid,"x-tomato-provider":provider,"x-tomato-fallback":str(self.fallback)})
        async def auth(key,team):return key=="tm_test" and team==self.team
        async def ledger(team,ids):return {rid:self.cost[rid] for rid in ids}
        app=build(self.store,httpx.MockTransport(upstream),auth,ledger,self.path/"demo")
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)
        self.item=dict(team=self.team,name="test",b_percent=50)
        r=await self.client.post("/lab/trials",headers=self.auth,json=self.item)
        self.assertEqual(r.status_code,201)
        self.t=r.json()
        self.url="/lab/trials/"+self.t["id"]

    async def send(self,key="tm_test",sub="c1",**changes):
        return await self.client.post(self.url+"/v1/chat/completions",headers={"Authorization":"Bearer "+key,"x-tomato-cohort":sub},json={"messages":[{"role":"user","content":"private text"}],**changes})

    async def test_access(self):
        for url in (self.url,"/lab/trials"):
            self.assertEqual((await self.client.get(url)).status_code,401)
        self.assertEqual((await self.send("tm_wrong")).status_code,403)
        self.assertEqual((await self.send(sub="")).status_code,400)
        self.assertEqual((await self.send(stream=True)).status_code,422)
        self.assertEqual((await self.send(model="forced")).status_code,422)
        self.assertFalse(self.sent)

    async def test_weights(self):
        for n in (0,100):
            self.assertEqual(assign(dict(self.t,b_percent=n),"x"),"B" if n else "A")
        r=await self.client.post("/lab/trials",headers=self.auth,json=dict(self.item,b_percent=101))
        self.assertEqual(r.status_code,422)
        self.assertTrue(4500<sum(assign(self.t,str(i))=="B" for i in range(10000))<5500)

    async def test_sticky_and_reporting(self):
        for arm in ("A","B"):
            sub=next(str(i) for i in range(1000) if assign(self.t,str(i))==arm)
            for _ in range(2):
                r=await self.send(sub=sub)
                self.assertEqual(r.headers["x-tomato-arm"],arm)
                self.assertEqual(self.sent[-1]["model"],MODELS[arm])
        report=(await self.client.get(self.url,headers=self.auth)).json()
        for a in report["arms"].values():
            self.assertEqual(a["settled_inr"],"0.000246")
            self.assertEqual(a["on_target"],2)
        self.assertEqual(len(self.sent),4)
        self.assertEqual(len(Store(self.path/"state").rows(self.t["id"])),4)
        self.assertNotIn(b"private text",(self.path/"state").read_bytes())

    async def test_fallback_and_429(self):
        self.fallback=True
        a=(await self.send()).headers["x-tomato-arm"]
        self.error=True
        r=await self.send()
        self.assertEqual(r.status_code,429)
        self.assertEqual(r.headers["retry-after"],"5")
        row=(await self.client.get(self.url,headers=self.auth)).json()["arms"][a]
        self.assertEqual((row["success_pct"],row["on_target"],row["fallbacks"]),(50,0,1))

    async def test_stop(self):
        self.assertEqual((await self.client.post(self.url+"/stop",headers=self.auth)).status_code,200)
        self.assertEqual((await self.send()).status_code,409)
        self.assertFalse(self.sent)

    async def test_public_scope(self):
        await self.send()
        self.assertNotIn(self.team,(await self.client.get("/lab/demo")).text)
        (self.path/"demo").write_text(self.t["id"])
        r=await self.client.get("/lab/demo")
        self.assertEqual(set(r.json()),{"arms"})
        self.assertNotIn(self.team,r.text)
        self.assertNotIn(self.t["id"],r.text)

    async def test_pending(self):
        self.store.begin(self.t["id"],"A")
        a=summarize(self.store.rows(self.t["id"]),{})["A"]
        self.assertEqual(a["unfinished"],1)
        self.assertIsNone(a["success_pct"])

class SmokeTests(unittest.TestCase):
    def simulate(self,fail):
        from .smoke import smoke
        import io,contextlib
        trial_id=str(uuid4())
        actions=[]
        def reply(req):
            path=req.url.path
            if path=="/api/admin/teams":return httpx.Response(201,json=dict(id=str(uuid4())))
            if path.endswith("/keys"):return httpx.Response(201,json={"api_key":"tm_test","key":{"id":str(uuid4())}})
            if path.endswith(("/revoke","/suspend","/stop")):
                actions.append(path.rsplit("/",1)[1])
                return httpx.Response(200,json={"is_active":False})
            if path=="/lab/trials":return httpx.Response(201,json=dict(id=trial_id,b_percent=50))
            if path.endswith("/completions"):
                arm=assign(dict(id=trial_id,b_percent=50),req.headers["X-Tomato-Cohort"])
                actions.append(arm)
                self.assertEqual(json.loads(req.content)["max_tokens"],512)
                truncated=arm=="B" and fail=="length"
                return httpx.Response(200,headers={"X-Tomato-Arm":arm},json={
                    "model":MODELS[arm],"choices":[{"finish_reason":"length" if truncated else "stop",
                    "message":{"content":None if truncated else "OK"}}]})
            return httpx.Response(200,json={"arms":{a:dict(requests=1,successes=1,on_target=1,
                fallbacks=int(a=="B" and fail is True),missing_ledger=0,unresolved_attempts=0,settled_tokens=4)
                for a in ("A","B")}})
        with tempfile.TemporaryDirectory() as tmp, httpx.Client(transport=httpx.MockTransport(reply),base_url="http://test") as c:
            dest=Path(tmp)/"public-id"
            dest.write_text("previous")
            with contextlib.redirect_stdout(io.StringIO()):
                if fail:
                    with self.assertRaises(RuntimeError):smoke(c,c,c,Path(tmp))
                else:smoke(c,c,c,Path(tmp))
            self.assertEqual(dest.read_text(),"previous" if fail else trial_id)
            self.assertEqual(actions,["A","B","stop","revoke","suspend"])

    def test_empty_answer_cleanup(self):self.simulate("length")
    def test_smoke_publish(self):self.simulate(False)
    def test_smoke_fallback_cleanup(self):self.simulate(True)

if __name__=="__main__":unittest.main()
