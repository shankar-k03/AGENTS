
import os
import logging
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

load_dotenv(dotenv_path=Path(__file__).with_name(".env"))

log_level = getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO)
logging.basicConfig(
    level=log_level,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

try:
    from .routes import router
    from .database import set_request_access_token, reset_request_access_token
except ImportError:
    from routes import router
    from database import set_request_access_token, reset_request_access_token

app = FastAPI(
    title="ImportProfit AI",
    description="AI-powered business management and financial intelligence",
    version="1.0.0"
)

configured_origins = os.getenv("FRONTEND_ORIGINS", os.getenv("FRONTEND_ORIGIN", ""))
allowed_origins = {
    "http://localhost:5500",
    "http://127.0.0.1:5500",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
}
allowed_origins.update(
    origin.strip().rstrip("/")
    for origin in configured_origins.split(",")
    if origin.strip()
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(allowed_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def bind_supabase_user_token(request, call_next):
    """Forward each request JWT to PostgREST so database RLS runs as the user."""
    authorization = request.headers.get("authorization", "")
    access_token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else None
    context_token = set_request_access_token(access_token or None)
    try:
        return await call_next(request)
    finally:
        reset_request_access_token(context_token)


app.include_router(router)

@app.get("/")
def home():
    return {
        "app": "ImportProfit AI",
        "status": "running",
        "message": "Backend API is online"
    }

@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "ImportProfit AI API"
    }
