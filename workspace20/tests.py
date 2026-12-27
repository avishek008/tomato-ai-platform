import asyncio,json,tempfile,unittest
from pathlib import Path
from uuid import uuid4
import httpx
from .app import build,ORIGIN,COOKIE

class Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.teams={}
        self.calls=[]
        self.work=[]
        def upstream(req):
            self.assertEqual(req.headers.get("authorization"),"Bearer test")
            path=req.url.path
            self.calls.append(str(req.url))
            data=json.loads(req.content or b"{}")
            if path=="/api/admin/teams":
                tid=str(uuid4())
                self.teams[tid]=dict(id=tid,**data)
                out=self.teams[tid]
            elif path.endswith("/keys"):out={"api_key":"temporary","key":{"id":str(uuid4())}}
            elif path.endswith("/trials"):out=dict(data,id=str(uuid4()))
            elif path.split("/")[-1] in self.teams:out=self.teams[path.split("/")[-1]]
            else:out={"ok":True}
            return httpx.Response(200,json=out)
        async def worker(key):self.work.append(key)
        self.app=build(Path(d.name)/"test.db","test",httpx.MockTransport(upstream),worker)
        self.a,self.b=self.client(),self.client()
        self.p=dict(name="Sample",email="a@example.com",password="sample only test 24")
        self.signup=await self.a.post("signup",json=self.p)
        self.assertEqual(self.signup.status_code,200)
        self.t=next(iter(self.teams))
    def client(self):
        c=httpx.AsyncClient(base_url=ORIGIN+"/workspace/",transport=httpx.ASGITransport(app=self.app),
            headers={"authorization":"Bearer workspace","origin":ORIGIN})
        self.addAsyncCleanup(c.aclose)
        return c
    async def test_cookie_and_logout(self):
        for x in ("HttpOnly","Secure","SameSite=strict","Path=/workspace/"):
            self.assertIn(x,self.signup.headers["set-cookie"])
        self.assertEqual((await self.a.get("me")).status_code,200)
        self.assertEqual((await self.a.post("logout",json={})).status_code,200)
        self.assertEqual((await self.a.get("me")).status_code,401)
        self.assertEqual((await self.a.post("login",json=self.p)).status_code,200)
    async def test_password(self):
        await self.b.post("login",json=self.p)
        r=await self.a.post("password",json={"current":self.p["password"],"password":"a different test 55"})
        self.assertEqual(r.status_code,200)
        self.assertEqual((await self.b.get("me")).status_code,401)
        self.assertEqual((await self.b.post("login",json=self.p)).status_code,401)
    async def test_isolation(self):
        await self.b.post("signup",json=dict(self.p,email="b@example.com"))
        self.assertNotIn(self.t,(await self.b.get("teams")).text)
        n=len(self.calls)
        for tail in ("","/keys","/prompts","/policy","/budget","/evaluations"):
            self.assertEqual((await self.b.get("teams/"+self.t+tail)).status_code,403)
        self.assertEqual((await self.b.patch("teams/"+self.t,json={"rpm":2})).status_code,403)
        self.assertEqual((await self.b.get("analytics/daily?team_id="+self.t)).status_code,403)
        self.assertEqual((await self.b.post("trials",json={"team":self.t})).status_code,403)
        self.assertEqual(n,len(self.calls))
    async def test_reporting(self):
        self.assertEqual((await self.a.get("analytics/summary")).status_code,403)
        self.assertEqual((await self.a.get("analytics/summary?team_id="+self.t)).status_code,200)
        self.assertIn("team_id="+self.t,self.calls[-1])
        r=await self.a.post("report-key",json={"team":self.t})
        h={"Authorization":"Bearer "+r.json()["key"]}
        self.assertEqual((await self.b.get("reports/analytics/providers",headers=h)).status_code,200)
        self.assertIn("team_id="+self.t,self.calls[-1])
        self.assertEqual((await self.b.get("reports/teams",headers=h)).status_code,403)
        await self.a.post("report-key",json={"revoke":True})
        self.assertEqual((await self.b.get("reports/trials",headers=h)).status_code,401)
    async def test_scoped_trial(self):
        r=await self.a.post("trials",json={"team":self.t,"name":"Example","b_percent":50})
        path="trials/"+r.json()["id"]
        await self.b.post("signup",json=dict(self.p,email="b@example.com"))
        self.assertEqual((await self.b.get(path)).status_code,403)
        self.assertEqual((await self.b.post(path+"/stop",json={})).status_code,403)
        self.assertEqual((await self.a.post(path+"/stop",json={})).status_code,200)
    async def test_limits(self):
        for patch in [{"rpm":31},{"budget_inr":"5.1"},{"token_budget":21000},{"team_id":self.t}]:
            self.assertEqual((await self.a.patch("teams/"+self.t,json=patch)).status_code,422)
        for code in (200,200,409):
            self.assertEqual((await self.a.post("teams",json={"name":"Example"})).status_code,code)
    async def test_origin(self):
        self.assertEqual((await self.a.post("logout",headers={"origin":"https://other.invalid"})).status_code,403)
        self.assertEqual((await self.b.get("teams")).status_code,401)
        self.assertEqual((await self.a.get("analytics/teams")).status_code,403)
    async def test_worker(self):
        url="teams/"+self.t+"/evaluations"
        plan=dict(cases=[{}],models=["mock-model"],versions=[1],max_tokens=64)
        self.assertEqual((await self.a.post(url,json={"plan":dict(plan,models=["auto"])})).status_code,422)
        self.assertEqual((await self.a.post(url,json={"plan":plan})).status_code,200)
        await asyncio.sleep(.02)
        self.assertEqual(self.work,["temporary"])
        self.assertTrue(self.calls[-1].endswith("/revoke"))

if __name__=="__main__":unittest.main()
