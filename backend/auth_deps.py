"""Auth dependency using Emergent session token (Bearer) or cookie."""
from fastapi import Depends, HTTPException, Request
from typing import Optional
from datetime import datetime, timezone
from db import sessions_collection, users_collection
from models import User


async def get_current_user(request: Request) -> User:
    token: Optional[str] = None
    auth = request.headers.get("Authorization") or ""
    if auth.startswith("Bearer "):
        token = auth.split(" ", 1)[1]
    if not token:
        token = request.cookies.get("session_token")
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    session = await sessions_collection.find_one({"session_token": token})
    if not session:
        raise HTTPException(status_code=401, detail="Invalid session")

    expires = session.get("expires_at")
    try:
        if expires and datetime.fromisoformat(expires) < datetime.now(timezone.utc):
            raise HTTPException(status_code=401, detail="Session expired")
    except ValueError:
        pass

    user = await users_collection.find_one({"id": session["user_id"]})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    user.pop("_id", None)
    return User(**user)


async def get_current_user_optional(request: Request) -> Optional[User]:
    try:
        return await get_current_user(request)
    except HTTPException:
        return None


async def get_optional_user(request: Request) -> Optional[User]:
    return await get_current_user_optional(request)
