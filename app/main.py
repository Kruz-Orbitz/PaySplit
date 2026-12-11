from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.api.v1.endpoints import router

app = FastAPI(
    title=settings.APP_NAME,
    description="PaySplit - Automated Salary Splitting API",
    version="1.0.0",
)

origins = [origin.strip() for origin in settings.CORS_ORIGINS.split(",") if origin.strip()]
if origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    )

app.include_router(router, prefix="/api/v1")


@app.get("/")
def home():
    return {"message": "Welcome to PaySplit API", "status": "running"}


@app.get("/health")
def health_check():
    return {"status": "healthy", "application": settings.APP_NAME}
