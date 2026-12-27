"""Start using the Phase 19 MCP environment. Only accepts a workspace report key."""
import os
from datetime import datetime,timedelta,timezone
from uuid import UUID
import httpx
from mcp.server.fastmcp import FastMCP

mcp=FastMCP("Tomato workspace")
def read(path,params=None):
    key=os.environ.get("TOMATO_WORKSPACE_KEY","")
    if not key.startswith("wr_"):raise ValueError("Workspace report key required")
    r=httpx.get("https://16.179.255.152/workspace/reports/"+path,
        headers={"Authorization":"Bearer "+key},params=params,trust_env=False,timeout=15)
    if not r.is_success:raise ValueError("Check access and report key expiration")
    return r.json()

@mcp.tool()
def team_usage() -> dict:
    """Show the selected team's usage in the last 24 hours."""
    now=datetime.now(timezone.utc)
    return read("analytics/summary",dict(start=(now-timedelta(days=1)).isoformat(),end=now.isoformat()))

@mcp.tool()
def provider_performance() -> dict:
    """Show provider performance for the selected team over 24 hours."""
    now=datetime.now(timezone.utc)
    return read("analytics/providers",dict(start=(now-timedelta(days=1)).isoformat(),end=now.isoformat()))

@mcp.tool()
def experiments() -> dict:
    """List this team's experiment identifiers."""
    return {"experiments":read("trials")}

@mcp.tool()
def experiment_report(experiment_id:str) -> dict:
    """Return assigned and actual provider metrics for one experiment."""
    return read("trials/"+str(UUID(experiment_id)))

if __name__=="__main__":mcp.run(transport="stdio")
