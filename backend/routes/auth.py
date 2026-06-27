"""Authentication via Emergent Managed Google Auth.

Frontend redirects user to https://auth.emergentagent.com/?redirect=<APP_URL>/profile
Emergent appends ?session_id=... in the URL fragment. Frontend POSTs the session_id here.
We call https://demobackend.emergentagent.com/auth/v1/env/oauth/session-data with header
X-Session-ID to retrieve user info + session_token, then create our session.
"""
import os
import httpx
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional
from fastapi import APIRouter, HTTPException, Response, Request, Depends
from pydantic import BaseModel

from db import users_collection, sessions_collection
from models import User
from auth_deps import get_current_user

log = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

EMERGENT_AUTH_URL = "https://demobackend.emergentagent.com/auth/v1/env/oauth/session-data"


class SessionRequest(BaseModel):
    session_id: str


@router.post("/session")
async def create_session(body: SessionRequest, response: Response):
    """Exchange Emergent session_id for our session_token + create/upsert user."""
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            r = await client.get(
                EMERGENT_AUTH_URL,
                headers={"X-Session-ID": body.session_id},
            )
        except Exception as e:
            log.exception("Emergent auth error: %s", e)
            raise HTTPException(status_code=502, detail="Auth provider unreachable")
        if r.status_code != 200:
            raise HTTPException(status_code=401, detail="Invalid session_id")
        data = r.json()

    email = data.get("email")
    if not email:
        raise HTTPException(status_code=400, detail="No email in session data")

    user_doc = await users_collection.find_one({"email": email})
    if not user_doc:
        new_user = User(
            email=email,
            name=data.get("name"),
            picture=data.get("picture"),
        )
        await users_collection.insert_one(new_user.model_dump())
        user = new_user
    else:
        user_doc.pop("_id", None)
        user = User(**user_doc)
        # update profile fields
        await users_collection.update_one(
            {"id": user.id},
            {"$set": {"name": data.get("name"), "picture": data.get("picture")}},
        )

    session_token = data.get("session_token")
    expires_at = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    await sessions_collection.update_one(
        {"session_token": session_token},
        {"$set": {"user_id": user.id, "expires_at": expires_at}},
        upsert=True,
    )

    response.set_cookie(
        key="session_token",
        value=session_token,
        httponly=True,
        secure=True,
        samesite="none",
        max_age=7 * 24 * 60 * 60,
        path="/",
    )

    return {
        "user": {
            "id": user.id, "email": user.email, "name": user.name,
            "picture": user.picture, "credits": user.credits,
        },
        "session_token": session_token,
    }


@router.get("/me")
async def me(current_user: User = Depends(get_current_user)):
    return {
        "id": current_user.id,
        "email": current_user.email,
        "name": current_user.name,
        "picture": current_user.picture,
        "credits": current_user.credits,
        "has_byok_openai": current_user.has_byok_openai,
        "has_byok_elevenlabs": current_user.has_byok_elevenlabs,
        "premium_personas_unlocked": current_user.premium_personas_unlocked,
        "premium_voices_unlocked": current_user.premium_voices_unlocked,
        "roast_battle_unlocked": current_user.roast_battle_unlocked,
        "nsfw_edgier_unlocked": current_user.nsfw_edgier_unlocked,
        "lifetime_founder": current_user.lifetime_founder,
        "plan_tier": current_user.plan_tier,
        "plan_until": current_user.plan_until,
        "last_free_roast_date": current_user.last_free_roast_date,
        "preferred_intensity": current_user.preferred_intensity,
        "adult_language": current_user.adult_language,
    }


class PreferencesRequest(BaseModel):
    preferred_intensity: Optional[str] = None
    adult_language: Optional[bool] = None


@router.patch("/preferences")
async def update_preferences(body: PreferencesRequest, current_user: User = Depends(get_current_user)):
    """Persist the user's roast preferences so they're restored on every device/session."""
    update: dict = {}
    if body.preferred_intensity is not None:
        intensity = body.preferred_intensity.lower()
        if intensity not in ("light", "savage", "nuclear", "atomic"):
            raise HTTPException(status_code=400, detail="Invalid intensity")
        # Atomic Brutality is a premium entitlement
        if intensity == "atomic" and not (current_user.nsfw_edgier_unlocked or current_user.lifetime_founder):
            raise HTTPException(status_code=402, detail="Atomic Brutality is a premium upgrade. Unlock Brutality+ Mode.")
        update["preferred_intensity"] = intensity
    if body.adult_language is not None:
        update["adult_language"] = bool(body.adult_language)
    if update:
        await users_collection.update_one({"id": current_user.id}, {"$set": update})
    return {"status": "ok", **update}


@router.post("/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get("session_token") or (
        request.headers.get("Authorization", "").replace("Bearer ", "")
    )
    if token:
        await sessions_collection.delete_one({"session_token": token})
    response.delete_cookie("session_token", path="/")
    return {"status": "ok"}


class DevLoginRequest(BaseModel):
    email: str
    name: Optional[str] = None


# Optional dev/test login (gated by env). Useful for E2E testing without OAuth.
@router.post("/dev-login")
async def dev_login(body: DevLoginRequest, response: Response):
    if os.environ.get("ALLOW_DEV_LOGIN", "true").lower() not in ("1", "true", "yes"):
        raise HTTPException(status_code=404, detail="Not found")
    import secrets
    from datetime import timedelta

    user_doc = await users_collection.find_one({"email": body.email})
    if not user_doc:
        new_user = User(email=body.email, name=body.name or body.email.split("@")[0])
        await users_collection.insert_one(new_user.model_dump())
        user = new_user
    else:
        user_doc.pop("_id", None)
        user = User(**user_doc)

    token = secrets.token_urlsafe(32)
    expires_at = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    await sessions_collection.update_one(
        {"session_token": token},
        {"$set": {"user_id": user.id, "expires_at": expires_at}},
        upsert=True,
    )
    response.set_cookie("session_token", token, httponly=True, secure=True, samesite="none", max_age=604800, path="/")
    return {"user": {"id": user.id, "email": user.email, "credits": user.credits}, "session_token": token}
