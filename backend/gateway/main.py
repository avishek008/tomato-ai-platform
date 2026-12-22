from fastapi import FastAPI

from backend.gateway.router import router as chat_router


app = FastAPI(
    title="Tomato AI Gateway",
    description="Centralized LLM Gateway for Tomato AI Platform",
    version="0.1.0",
)


app.include_router(chat_router)


@app.get("/health", tags=["Health"])
async def health_check():
    return {
        "status": "healthy",
        "service": "tomato-ai-gateway",
        "version": app.version,
    }