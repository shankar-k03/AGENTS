
import os
import time
from collections import defaultdict
from typing import Dict, Tuple

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from dotenv import load_dotenv

from database import get_supabase

load_dotenv()

bearer_scheme = HTTPBearer(auto_error=False)

# Private single-owner system.
OWNER_USER_ID = os.getenv("OWNER_USER_ID", "").strip()

# Basic in-memory rate limit. Suitable for local development only.
_request_counts: Dict[str, Tuple[int, int]] = defaultdict(lambda: (0, 0))

WINDOW_SECONDS = 60
MAX_REQUESTS_PER_WINDOW = 60


async def rate_limit(request: Request):
    ip = request.client.host if request.client else "unknown"
    now = int(time.time())
    window = now // WINDOW_SECONDS

    current_window, count = _request_counts[ip]

    if current_window != window:
        count = 0

    count += 1
    _request_counts[ip] = (window, count)

    if count > MAX_REQUESTS_PER_WINDOW:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please try again shortly."
        )


async def require_owner(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)
):
    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="Authentication required."
        )

    if not OWNER_USER_ID:
        raise HTTPException(
            status_code=503,
            detail="Server owner account has not been configured."
        )

    token = credentials.credentials

    try:
        supabase = get_supabase()

        # Validate token with Supabase Auth instead of trusting browser data.
        result = supabase.auth.get_user(token)

        user = result.user if result else None

        if not user:
            raise HTTPException(
                status_code=401,
                detail="Invalid or expired session."
            )

        if str(user.id) != OWNER_USER_ID:
            raise HTTPException(
                status_code=403,
                detail="This account is not authorized."
            )

        return {
            "id": str(user.id),
            "email": user.email
        }

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=401,
            detail="Authentication validation failed."
        )
