"""Real MCP transport. Offline mode uses a deterministic HTTPS fixture."""
import asyncio
from datetime import datetime,timezone
import os
from pathlib import Path
import sys
from uuid import uuid4
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
import mcp_server as server

async def test(live):
    window=server.yesterday(datetime(2026,12,26,20,tzinfo=timezone.utc))
    assert window=={"start":"2026-12-26T00:00:00+05:30","end":"2026-12-27T00:00:00+05:30"}
    ids=[str(uuid4()) for _ in range(3)]
    def fake(path,params):
        if "cursor" not in params:return {"items":[dict(team_id=ids[0],spent_inr="9")],"next_cursor":ids[0]}
        return {"items":[dict(team_id=k,spent_inr="10.000000001") for k in ids[1:]]}
    assert [x["team_id"] for x in server.money_rows(fake,window)]==ids[1:]
    args=[str(Path(__file__).with_name("mcp_server.py"))] if live else [str(Path(__file__).resolve()),"--fixture"]
    async with stdio_client(StdioServerParameters(command=sys.executable,args=args)) as (reader,writer):
        async with ClientSession(reader,writer) as session:
            await session.initialize()
            tools=(await session.list_tools()).tools
            names={t.name for t in tools}
            assert names=={"providers","demo_comparison","experiments","experiment_report","provider_performance","top_spend_yesterday"}
            print("MCP tools",sorted(names))
            for name in ("providers","demo_comparison"):
                r=await session.call_tool(name,{})
                assert not r.isError and r.structuredContent, r.content
                if name=="providers":assert set(r.structuredContent["providers"])=={"groq","openrouter"}
                else:assert set(r.structuredContent["arms"])=={"A","B"}
                print(name,"OK")
            if not live:
                r=await session.call_tool("top_spend_yesterday",{})
                assert not r.isError and r.structuredContent["winners"][0]["name"]=="Test team"
                for name in ("experiments","provider_performance","experiment_report"):
                    kwargs={"experiment_id":ids[0]} if name=="experiment_report" else {}
                    assert not (await session.call_tool(name,kwargs)).isError
                print("All six MCP tools called using fixture data. India date boundary, pagination and ties OK.")
    print("PASS MCP", "hosted public data" if live else "offline")

if __name__=="__main__":
    if "--fixture" in sys.argv:
        def get(path,params=None,private=True):
            if path=="/api/eval/providers":return {"providers":["groq","openrouter"]}
            if path=="/api/admin/analytics/teams":return {"items":[dict(team_id=str(uuid4()),spent_inr="2.01")]}
            if path.startswith("/api/admin/teams/"):return {"name":"Test team"}
            if path=="/lab/trials":return []
            if path.endswith("/providers"):return {"items":[]}
            return {"arms":{"A":{},"B":{}}}
        server.get=get
        server.mcp.run(transport="stdio")
    else:asyncio.run(test("--live" in sys.argv))
