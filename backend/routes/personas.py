"""Persona catalog endpoint."""
import json
from pathlib import Path
from fastapi import APIRouter, Depends
from typing import Optional

from auth_deps import get_optional_user
from models import User

router = APIRouter(prefix="/personas", tags=["personas"])

_DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "personas.json"
_PERSONAS = json.loads(_DATA_FILE.read_text())


@router.get("")
async def list_personas(current_user: Optional[User] = Depends(get_optional_user)):
    unlocked = bool(current_user and current_user.premium_personas_unlocked)
    out = []
    for p in _PERSONAS:
        item = {**p}
        item["is_premium"] = (p.get("tier") == "premium")
        item["locked"] = item["is_premium"] and not unlocked
        out.append(item)
    return {"personas": out, "premium_unlocked": unlocked}


def get_personas_by_ids(ids):
    by_id = {p["id"]: p for p in _PERSONAS}
    return [by_id[i] for i in ids if i in by_id]


def all_personas():
    return _PERSONAS
