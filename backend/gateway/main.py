from fastapi import FastAPI

from backend.gateway.router import router as chat_router
from backend.shared.config import get_settings


settings = get_settings()


app = FastAPI(
    title="Tomato AI Gateway",
    description="Centralized LLM Gateway for Tomato AI Platform",
    version="0.2.0",
)


app.include_router(chat_router)


if settings.eval_enabled:
    from backend.control_plane.router import router as eval_router

    app.include_router(eval_router)


@app.get("/health", tags=["Health"])
async def health_check():
    return {
        "status": "healthy",
        "service": "tomato-ai-gateway",
        "version": app.version,
    }