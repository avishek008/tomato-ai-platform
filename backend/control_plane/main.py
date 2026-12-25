"""Local admin application. Serve independently of gateway and evaluation APIs."""
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from backend.shared.database import get_db
from backend.shared.models import Team
from .admin_auth import AdminAccess
from .analytics import router as analytics_router
from .prompts import router as prompts_router
from .prompt_releases import router as releases_router
from .evaluations import router as evaluations_router
from .policies import router as policy_router
from .budget_reports import router as budget_router
from .keys import router as keys_router
from .team_updates import router as updates_router
from .admin_schemas import TeamCreate, TeamPage, TeamView

app = FastAPI(title="Tomato control plane", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(AdminAccess)
app.include_router(analytics_router)
app.include_router(prompts_router)
app.include_router(releases_router)
app.include_router(evaluations_router)
app.include_router(policy_router)
app.include_router(budget_router)
app.include_router(keys_router)
app.include_router(updates_router)


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    return JSONResponse({"detail": "Invalid admin request"}, status_code=422)


@app.exception_handler(SQLAlchemyError)
async def unavailable(request, exc):
    return JSONResponse({"detail": "Team storage unavailable"}, status_code=503)


@app.post("/api/admin/teams", status_code=201)
async def create_team(payload: TeamCreate, db=Depends(get_db)) -> TeamView:
    async with db.begin():
        team = Team(**payload.model_dump(), is_active=True)
        db.add(team)
        await db.flush()
        await db.refresh(team)
        result = TeamView.model_validate(team)
    return result


@app.get("/api/admin/teams")
async def list_teams(limit: int = Query(25, ge=1, le=100), cursor: UUID | None = None,
                     active: bool | None = None, db=Depends(get_db)) -> TeamPage:
    stmt = select(Team)
    if cursor is not None:
        stmt = stmt.where(Team.id > cursor)
    if active is not None:
        stmt = stmt.where(Team.is_active.is_(active))
    async with db.begin():
        rows = (await db.scalars(stmt.order_by(Team.id).limit(limit + 1))).all()
        items = [TeamView.model_validate(row) for row in rows[:limit]]
        return TeamPage(items=items, next_cursor=items[-1].id if len(rows) > limit else None)


@app.get("/api/admin/teams/{team_id}")
async def get_team(team_id: UUID, db=Depends(get_db)) -> TeamView:
    async with db.begin():
        team = await db.get(Team, team_id)
        if team is None:
            raise HTTPException(404, "Team not found")
        return TeamView.model_validate(team)
