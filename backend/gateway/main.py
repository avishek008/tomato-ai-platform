from fastapi import FastAPI


app = FastAPI(
    title="Tomato AI Gateway",
    description="Centralized LLM Gateway for Tomato AI Platform",
    version="0.1.0",
)


@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": "tomato-ai-gateway",
        "version": app.version,
    }