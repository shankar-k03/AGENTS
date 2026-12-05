import os
from contextvars import ContextVar, Token
from pathlib import Path
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv(dotenv_path=Path(__file__).with_name(".env"))

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
SUPABASE_PUBLIC_KEY = os.getenv("SUPABASE_ANON_KEY") or os.getenv("SUPABASE_PUBLISHABLE_KEY")

_request_access_token: ContextVar[str | None] = ContextVar("importprofit_supabase_access_token", default=None)
_admin_client: Client | None = None


def set_request_access_token(access_token: str | None) -> Token:
    return _request_access_token.set(access_token)


def reset_request_access_token(token: Token) -> None:
    _request_access_token.reset(token)


def get_db() -> Client:
    """Use the signed-in user's JWT for API work so Supabase RLS is enforced."""
    global _admin_client
    if not SUPABASE_URL:
        raise RuntimeError("Supabase URL is not configured.")

    access_token = _request_access_token.get()
    if access_token:
        if not SUPABASE_PUBLIC_KEY:
            raise RuntimeError("Set SUPABASE_ANON_KEY or SUPABASE_PUBLISHABLE_KEY for user-scoped database access.")
        client = create_client(SUPABASE_URL, SUPABASE_PUBLIC_KEY)
        client.postgrest.auth(access_token)
        return client

    # Service-role access is reserved for trusted background tasks without a user request.
    if not SUPABASE_SERVICE_ROLE_KEY:
        raise RuntimeError("Supabase service-role key is not configured for background operations.")
    if _admin_client is None:
        _admin_client = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)
    return _admin_client


def test_connection():
    result = get_db().table("products").select("id").limit(1).execute()
    return result.data
