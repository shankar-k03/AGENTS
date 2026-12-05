import os
from pathlib import Path
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv(dotenv_path=Path(__file__).with_name(".env"))

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

supabase: Client | None = None

if SUPABASE_URL and SUPABASE_KEY:
    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)


def get_db():
    if supabase is None:
        raise RuntimeError(
            "Supabase is not configured. Check your .env file."
        )
    return supabase


def test_connection():
    db = get_db()
    result = db.table("products").select("id").limit(1).execute()
    return result.data
