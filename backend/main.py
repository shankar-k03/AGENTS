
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
except ImportError:
    from routes import router

app = FastAPI(
    title="ImportProfit AI",
    description="AI-powered business management and financial intelligence",
    version="1.0.0"
)

configured_origins = os.getenv("FRONTEND_ORIGINS", os.getenv("FRONTEND_ORIGIN", ""))
allowed_origins = {
    "http://localhost:5500",
    "http://127.0.0.1:5500",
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

