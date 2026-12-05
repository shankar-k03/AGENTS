
import os
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()

app = FastAPI(
    title="ImportProfit AI",
    description="AI-powered business management and financial intelligence",
    version="1.0.0"
)

FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://127.0.0.1:5500")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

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

@app.get("/api/dashboard")
def dashboard():
    return {
        "business": "ImportProfit AI",
        "revenue": 0,
        "expenses": 0,
        "profit": 0,
        "products": 0,
        "inventory_value": 0,
        "agents": {
            "website_operations": "ready",
            "financial_advisor": "ready"
        }
    }
