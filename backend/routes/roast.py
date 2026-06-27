"""Roast generation: vision-driven structured script + multi-voice TTS + credit cost engine."""
import asyncio
import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from pydantic import BaseModel
from PIL import Image
import io
from datetime import datetime, timezone

from auth_deps import get_current_user
from models import User, RoastRecord, CreditTransaction
from db import users_collection, roasts_collection, credits_collection
from crypto_utils import decrypt
from services.openai_service import generate_roast_script
from services.voice_orchestrator import synthesize_line
from routes.personas import get_personas_by_ids
from routes.payments import compute_roast_cost, ROAST_COSTS

log = logging.getLogger(__name__)

router = APIRouter(prefix="/roast", tags=["roast"])

MAX_PERSONAS = 5
MAX_IMAGES = 4
MAX_IMAGE_PIXELS = 1280


def _resize_image(raw: bytes) -> tuple[bytes, str]:
    try:
        img = Image.open(io.BytesIO(raw))
        img = img.convert("RGB")
        if max(img.size) > MAX_IMAGE_PIXELS:
            img.thumbnail((MAX_IMAGE_PIXELS, MAX_IMAGE_PIXELS))
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=85)
        return out.getvalue(), "image/jpeg"
    except Exception as e:
        log.warning("Image preprocess failed: %s", e)
        return raw, "image/jpeg"


def _has_active_plan(user: User) -> bool:
    if not user.plan_until:
        return False
    try:
        end = datetime.fromisoformat(user.plan_until.replace("Z", "+00:00"))
        return end > datetime.now(timezone.utc)
    except Exception:
        return False


def _today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


@router.get("/cost-quote")
async def cost_quote(
    roast_tier: str = "standard",
    premium_voice: bool = False,
    premium_persona: bool = False,
    hd_export: bool = False,
    current_user: User = Depends(get_current_user),
):
    """Return the exact credit cost for the requested roast configuration, plus the user's free-roast availability."""
    cost = compute_roast_cost(
        roast_tier=roast_tier,
        uses_premium_voice=premium_voice,
        uses_premium_persona=premium_persona,
        hd_export=hd_export,
    )
    free_available = (
        roast_tier == "standard"
        and not premium_voice and not premium_persona and not hd_export
        and current_user.last_free_roast_date != _today_utc()
    )
    return {
        "credit_cost": cost,
        "free_available": free_available,
        "credits_balance": current_user.credits,
        "plan_tier": current_user.plan_tier,
        "roast_costs": ROAST_COSTS,
    }


@router.post("/generate")
async def generate_roast(
    persona_ids: str = Form(...),
    subject_name: Optional[str] = Form(None),
    user_context: Optional[str] = Form(None),
    duration_minutes: int = Form(3),
    roast_tier: str = Form("standard"),     # "standard" | "premium"
    intensity: str = Form("nuclear"),        # "light" | "savage" | "nuclear" | "atomic"
    adult_language: bool = Form(True),
    use_premium_voice: bool = Form(False),
    hd_export: bool = Form(False),
    images: List[UploadFile] = File(default=[]),
    current_user: User = Depends(get_current_user),
):
    ids = [p.strip() for p in persona_ids.split(",") if p.strip()][:MAX_PERSONAS]
    if not ids:
        raise HTTPException(status_code=400, detail="Select at least one roaster")

    personas = get_personas_by_ids(ids)
    if not personas:
        raise HTTPException(status_code=400, detail="Unknown personas")

    # Premium persona gating: must have entitlement to even SELECT a premium persona
    premium_selected = [p for p in personas if p.get("tier") == "premium"]
    uses_premium_persona = bool(premium_selected)
    if uses_premium_persona and not current_user.premium_personas_unlocked:
        raise HTTPException(status_code=402, detail="Premium personas locked. Unlock the Premium Personas Bundle or subscribe to RoastBox VIP.")

    # Premium voice gating
    if use_premium_voice and not (current_user.premium_voices_unlocked or current_user.plan_tier in ("plus", "vip")):
        raise HTTPException(status_code=402, detail="Premium voices locked. Unlock Premium Voices Bundle or subscribe to RoastBox Plus/VIP.")

    if not images:
        raise HTTPException(status_code=400, detail="At least one subject image required")
    images = images[:MAX_IMAGES]

    duration_minutes = max(3, min(10, int(duration_minutes or 3)))
    if roast_tier not in ("standard", "premium"):
        roast_tier = "standard"

    # ===== Roast intensity (Light / Savage / Nuclear free · Atomic = premium) =====
    intensity = (intensity or "nuclear").lower()
    if intensity not in ("light", "savage", "nuclear", "atomic"):
        intensity = "nuclear"
    if intensity == "atomic" and not (current_user.nsfw_edgier_unlocked or current_user.lifetime_founder):
        raise HTTPException(status_code=402, detail="Atomic Brutality is a premium upgrade. Unlock Brutality+ Mode to go nuclear-plus.")

    # Persist the user's chosen preferences so they're restored next session/device
    await users_collection.update_one(
        {"id": current_user.id},
        {"$set": {"preferred_intensity": intensity, "adult_language": bool(adult_language)}},
    )

    # ===== Cost computation =====
    credit_cost = compute_roast_cost(
        roast_tier=roast_tier,
        uses_premium_voice=use_premium_voice,
        uses_premium_persona=uses_premium_persona,
        hd_export=hd_export,
    )

    # Daily free roast — only for the cheapest config (standard / no premium / no HD)
    today = _today_utc()
    free_roast_eligible = (
        roast_tier == "standard"
        and not use_premium_voice and not uses_premium_persona and not hd_export
        and current_user.last_free_roast_date != today
    )

    was_free_roast = False
    if free_roast_eligible:
        was_free_roast = True
        credit_cost = 0
    elif current_user.credits < credit_cost:
        raise HTTPException(
            status_code=402,
            detail=f"Not enough credits — this roast costs {credit_cost}. You have {current_user.credits}.",
        )

    img_bytes_list, img_types_list = [], []
    for up in images:
        raw = await up.read()
        b, t = _resize_image(raw)
        img_bytes_list.append(b)
        img_types_list.append(t)

    byok_openai = decrypt(current_user.openai_key_encrypted) if current_user.has_byok_openai else None
    byok_eleven = decrypt(current_user.elevenlabs_key_encrypted) if current_user.has_byok_elevenlabs else None

    # ===== Generate structured roast beats =====
    try:
        beats = await generate_roast_script(
            personas=personas,
            subject_name=subject_name,
            user_context=user_context,
            images=img_bytes_list,
            image_types=img_types_list,
            duration_minutes=duration_minutes,
            byok_key=byok_openai,
            extra_brutality=current_user.nsfw_edgier_unlocked or current_user.lifetime_founder,
            premium_roast=(roast_tier == "premium"),
            intensity=intensity,
            adult_language=bool(adult_language),
        )
    except Exception as e:
        log.exception("Roast generation failed: %s", e)
        msg = str(e)
        low = msg.lower()
        if "cloudflare" in low or "403" in low or "blocked" in low:
            raise HTTPException(status_code=502, detail="Upstream filter blocked this roast. Try a different photo or context.")
        if "refused" in low or "policy" in low:
            raise HTTPException(status_code=502, detail="AI refused this combination. Try a different subject or rephrase.")
        raise HTTPException(status_code=502, detail=f"Roast generation failed: {msg}")

    if not beats:
        raise HTTPException(status_code=502, detail="Empty roast result")

    persona_meta_by_id = {p["id"]: p for p in personas}

    # ===== Synthesize TTS per beat =====
    sem = asyncio.Semaphore(16)
    PER_LINE_TIMEOUT = 12.0
    # Premium voice for the whole script if requested OR Plus/VIP plans
    voices_premium = use_premium_voice or current_user.premium_voices_unlocked or current_user.plan_tier in ("plus", "vip")

    async def _one(beat):
        async with sem:
            try:
                audio_url, provider = await asyncio.wait_for(
                    synthesize_line(
                        text=beat["text"],
                        persona_id=beat["persona_id"],
                        persona_meta=persona_meta_by_id.get(beat["persona_id"]),
                        user_elevenlabs_key=byok_eleven,
                        user_openai_key=byok_openai,
                        premium_voices_unlocked=voices_premium,
                    ),
                    timeout=PER_LINE_TIMEOUT,
                )
                return {**beat, "audio_url": audio_url, "provider": provider}
            except asyncio.TimeoutError:
                return {**beat, "audio_url": None, "provider": "timeout"}
            except Exception as e:
                log.warning("TTS failed: %s", e)
                return {**beat, "audio_url": None, "provider": "none"}

    transcript = await asyncio.gather(*[_one(b) for b in beats])
    providers = {t["provider"] for t in transcript if t.get("provider") not in ("none", "timeout")}

    # ===== Credit ledger =====
    if was_free_roast:
        await users_collection.update_one(
            {"id": current_user.id},
            {"$set": {"last_free_roast_date": today}},
        )
        await credits_collection.insert_one(
            CreditTransaction(
                user_id=current_user.id, amount=0, type="free_roast",
                description=f"Daily free roast ({duration_minutes}min)",
            ).model_dump()
        )
    else:
        result = await users_collection.update_one(
            {"id": current_user.id, "credits": {"$gte": credit_cost}},
            {"$inc": {"credits": -credit_cost}},
        )
        if result.modified_count == 0:
            raise HTTPException(status_code=402, detail="Insufficient credits at time of charge")
        await credits_collection.insert_one(
            CreditTransaction(
                user_id=current_user.id, amount=-credit_cost, type="spend",
                description=f"{roast_tier.capitalize()} Roast ({duration_minutes}min)"
                            + (" +PremiumVoice" if use_premium_voice else "")
                            + (" +PremiumPersona" if uses_premium_persona else "")
                            + (" +HDExport" if hd_export else ""),
            ).model_dump()
        )

    # ===== Persist roast record =====
    record = RoastRecord(
        user_id=current_user.id,
        persona_ids=ids,
        subject_name=subject_name,
        user_context=user_context,
        image_count=len(img_bytes_list),
        duration_minutes=duration_minutes,
        roast_tier=roast_tier,
        intensity=intensity,
        adult_language=bool(adult_language),
        used_premium_voice=use_premium_voice,
        used_premium_persona=uses_premium_persona,
        hd_export=hd_export,
        credits_spent=credit_cost,
        was_free_roast=was_free_roast,
        transcript=transcript,
        audio_provider=",".join(sorted(providers)) or None,
    )
    await roasts_collection.insert_one(record.model_dump())

    new_doc = await users_collection.find_one({"id": current_user.id})
    credits_remaining = (new_doc or {}).get("credits", 0)

    return {
        "roast_id": record.id,
        "transcript": transcript,
        "audio_provider": record.audio_provider,
        "duration_minutes": duration_minutes,
        "roast_tier": roast_tier,
        "credits_spent": credit_cost,
        "was_free_roast": was_free_roast,
        "credits_remaining": credits_remaining,
        "plan_tier": current_user.plan_tier,
    }


class ExportChargeRequest(BaseModel):
    roast_id: str


def _can_export_free(user: User) -> bool:
    return bool(user.lifetime_founder or user.plan_tier in ("plus", "vip"))


@router.get("/export-quote")
async def export_quote(current_user: User = Depends(get_current_user)):
    """Highlight Reel / MP4 export entitlement. Free for VIP/Plus/Founder, else costs credits."""
    free = _can_export_free(current_user)
    return {
        "can_export_free": free,
        "export_cost": 0 if free else ROAST_COSTS["hd_export"],
        "credits_balance": current_user.credits,
    }


@router.post("/export-charge")
async def export_charge(body: ExportChargeRequest, current_user: User = Depends(get_current_user)):
    """Server-authoritative gate for reel/MP4 download. Charges once per roast; re-downloads are free (restore)."""
    rec = await roasts_collection.find_one({"id": body.roast_id, "user_id": current_user.id})
    if not rec:
        raise HTTPException(status_code=404, detail="Roast not found")
    if rec.get("exported"):
        return {"ok": True, "already_owned": True, "credits_remaining": current_user.credits}

    cost = 0 if _can_export_free(current_user) else ROAST_COSTS["hd_export"]
    if cost > 0:
        result = await users_collection.update_one(
            {"id": current_user.id, "credits": {"$gte": cost}},
            {"$inc": {"credits": -cost}},
        )
        if result.modified_count == 0:
            raise HTTPException(status_code=402, detail=f"Highlight Reel export costs {cost} credits. Top up to export.")
        await credits_collection.insert_one(
            CreditTransaction(
                user_id=current_user.id, amount=-cost, type="spend",
                description="Highlight Reel / MP4 export",
            ).model_dump()
        )
    await roasts_collection.update_one({"id": body.roast_id}, {"$set": {"exported": True}})
    new_doc = await users_collection.find_one({"id": current_user.id}) or {}
    return {"ok": True, "already_owned": False, "credits_remaining": new_doc.get("credits", 0)}


@router.get("/history")
async def history(current_user: User = Depends(get_current_user)):
    cursor = roasts_collection.find({"user_id": current_user.id}).sort("created_at", -1).limit(50)
    out = []
    async for d in cursor:
        d.pop("_id", None)
        out.append(d)
    return {"history": out}
