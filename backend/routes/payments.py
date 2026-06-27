"""Stripe checkout + entitlements engine for Da RoastBox.

Architecture:
  • Credit Packs (one-time, credits never expire)
  • One-time Add-ons (persona/voice/feature unlocks, lifetime founder)
  • Plus & VIP recurring subscriptions (grant monthly credits + perks)

Server-authoritative pricing. Idempotent purchase application.
"""
import os
import logging
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from emergentintegrations.payments.stripe.checkout import (
    StripeCheckout, CheckoutSessionRequest
)

from auth_deps import get_current_user
from models import User, PaymentTransaction, CreditTransaction
from db import users_collection, payments_collection, credits_collection

log = logging.getLogger(__name__)
router = APIRouter(prefix="/payments", tags=["payments"])

STRIPE_API_KEY = os.environ.get("STRIPE_API_KEY", "sk_test_emergent")


# ============================================================================
# PRODUCT CATALOG (server-authoritative pricing)
# ============================================================================
PRODUCT_CATALOG = {
    # ---- Credit Packs (never expire) ----
    "credits_starter":  {"type": "credits", "credits": 50,   "amount_usd": 4.99,
                          "name": "Starter Pack",      "tagline": "50 credits — never expire"},
    "credits_savage":   {"type": "credits", "credits": 125,  "amount_usd": 9.99,
                          "name": "Savage Pack",       "tagline": "125 credits — most popular", "highlight": True},
    "credits_kingpin":  {"type": "credits", "credits": 300,  "amount_usd": 19.99,
                          "name": "Kingpin Pack",      "tagline": "300 credits — best value"},
    "credits_legend":   {"type": "credits", "credits": 1000, "amount_usd": 49.99,
                          "name": "Legend Pack",       "tagline": "1000 credits — heavyweight champion"},

    # ---- Subscriptions ----
    "plus_subscription": {
        "type": "plus_subscription", "credits": 150, "days": 30, "amount_usd": 14.99,
        "name": "RoastBox Plus",
        "tagline": "150 credits/mo · 5 Premium Persona uses · Premium Voices · faster gen",
        "highlight": True,
        "perks": ["150 credits granted monthly", "5 premium persona uses", "Premium voices included",
                  "Faster generation queue", "Exclusive personas", "Credits roll 3 months"],
    },
    "vip_subscription": {
        "type": "vip_subscription", "credits": 500, "days": 30, "amount_usd": 29.99,
        "name": "RoastBox VIP",
        "tagline": "500 credits/mo · ALL premium personas & voices · priority queue · early access",
        "perks": ["500 credits granted monthly", "All Premium Personas unlocked", "All Premium Voices unlocked",
                  "Priority queue", "Early access to new features", "10% off all credit packs"],
    },

    # ---- One-time Add-ons ----
    "premium_personas_bundle": {
        "type": "premium_personas", "credits": 0, "amount_usd": 9.99,
        "name": "Premium Personas Bundle",
        "tagline": "Unlock 5 elite roasters: Big Tony, Gl1tchKing, Mama Sazón, The Reverend, King Lavish",
    },
    "premium_voices_bundle": {
        "type": "premium_voices", "credits": 0, "amount_usd": 9.99,
        "name": "Premium Voices Bundle",
        "tagline": "HD studio-grade ElevenLabs voices on every persona, forever",
    },
    "roast_battle_mode": {
        "type": "roast_battle", "credits": 0, "amount_usd": 4.99,
        "name": "Roast Battle Mode",
        "tagline": "Head-to-head 1v1 roast duels with crowd-judged winner",
    },
    "nsfw_edgier_mode": {
        "type": "nsfw_edgier", "credits": 0, "amount_usd": 9.99,
        "name": "Brutality+ Mode",
        "tagline": "Extra filthy, extra dark, extra brutal — for grown-up audiences only",
    },
    "lifetime_founder": {
        "type": "lifetime_founder", "credits": 1500, "amount_usd": 99.99,
        "name": "Lifetime Founder Pack",
        "tagline": "ALL add-ons + 1500 bonus credits + Founder badge — one-time, forever",
        "highlight": True,
        "perks": ["All Premium Personas FOREVER", "All Premium Voices FOREVER",
                  "Roast Battle + Brutality+ Modes", "1500 bonus credits",
                  "Founder badge on profile", "All future add-ons included"],
    },
}


# ============================================================================
# COST ENGINE (server-side credit math)
# ============================================================================
ROAST_COSTS = {
    "standard_roast": 5,
    "premium_roast":  10,
    "premium_voice":  3,   # add-on per roast
    "premium_persona": 5,  # add-on per roast (charged once even if multiple premium personas picked)
    "hd_export": 5,        # add-on per roast
}


def compute_roast_cost(*, roast_tier: str, uses_premium_voice: bool,
                       uses_premium_persona: bool, hd_export: bool) -> int:
    base = ROAST_COSTS["premium_roast"] if roast_tier == "premium" else ROAST_COSTS["standard_roast"]
    if uses_premium_voice:   base += ROAST_COSTS["premium_voice"]
    if uses_premium_persona: base += ROAST_COSTS["premium_persona"]
    if hd_export:            base += ROAST_COSTS["hd_export"]
    return base


class CheckoutRequest(BaseModel):
    pack_id: str
    origin_url: str


def _checkout(host_url: str | None = None) -> StripeCheckout:
    return StripeCheckout(api_key=STRIPE_API_KEY, webhook_url=host_url)


@router.get("/packs")
async def list_packs():
    return {
        "packs": [{"id": k, **v} for k, v in PRODUCT_CATALOG.items()],
        "roast_costs": ROAST_COSTS,
    }


@router.post("/checkout")
async def create_checkout(body: CheckoutRequest, current_user: User = Depends(get_current_user)):
    pack = PRODUCT_CATALOG.get(body.pack_id)
    if not pack:
        raise HTTPException(status_code=400, detail="Invalid pack")

    # VIP gets 10% off credit packs
    amount = pack["amount_usd"]
    if pack["type"] == "credits" and current_user.plan_tier == "vip":
        amount = round(amount * 0.90, 2)

    success_url = f"{body.origin_url}/credits/success?session_id={{CHECKOUT_SESSION_ID}}"
    cancel_url = f"{body.origin_url}/credits/cancel"

    req = CheckoutSessionRequest(
        amount=amount,
        currency="usd",
        success_url=success_url,
        cancel_url=cancel_url,
        metadata={
            "user_id": current_user.id,
            "pack_id": body.pack_id,
            "pack_type": pack["type"],
            "credits": str(pack.get("credits", 0)),
            "days": str(pack.get("days", 0)),
            "name": pack["name"],
        },
    )

    try:
        sc = _checkout()
        resp = await sc.create_checkout_session(req)
    except Exception as e:
        log.exception("Stripe checkout error: %s", e)
        raise HTTPException(status_code=502, detail=str(e))

    tx = PaymentTransaction(
        user_id=current_user.id,
        stripe_session_id=resp.session_id,
        amount_usd=amount,
        credits=pack.get("credits", 0),
        pack_id=body.pack_id,
        pack_type=pack["type"],
        payment_status="pending",
    )
    await payments_collection.insert_one(tx.model_dump())

    return {"checkout_url": resp.url, "session_id": resp.session_id}


def _extend_plan(user_doc: dict, days: int) -> str:
    existing = user_doc.get("plan_until")
    try:
        base = datetime.fromisoformat(existing) if existing else datetime.now(timezone.utc)
        if base < datetime.now(timezone.utc):
            base = datetime.now(timezone.utc)
    except Exception:
        base = datetime.now(timezone.utc)
    return (base + timedelta(days=days)).isoformat()


async def _apply_paid_purchase(user_id: str, txn: dict, session_id: str):
    """Idempotent application of a paid purchase."""
    pack_id = txn["pack_id"]
    pack = PRODUCT_CATALOG.get(pack_id) or {}
    ptype = txn.get("pack_type") or pack.get("type") or "credits"
    user_doc = await users_collection.find_one({"id": user_id}) or {}
    update_op: dict = {}
    credit_amount = 0
    tx_type = "purchase"
    description = f"Purchase: {pack_id}"

    if ptype == "credits":
        credit_amount = int(txn.get("credits") or pack.get("credits") or 0)
        update_op = {"$inc": {"credits": credit_amount}}
        tx_type = "purchase"

    elif ptype == "premium_personas":
        update_op = {"$set": {"premium_personas_unlocked": True}}
        tx_type = "unlock"
        description = "Unlocked Premium Personas Bundle"

    elif ptype == "premium_voices":
        update_op = {"$set": {"premium_voices_unlocked": True}}
        tx_type = "unlock"
        description = "Unlocked Premium Voices Bundle"

    elif ptype == "roast_battle":
        update_op = {"$set": {"roast_battle_unlocked": True}}
        tx_type = "unlock"
        description = "Unlocked Roast Battle Mode"

    elif ptype == "nsfw_edgier":
        update_op = {"$set": {"nsfw_edgier_unlocked": True}}
        tx_type = "unlock"
        description = "Unlocked Brutality+ Mode"

    elif ptype == "lifetime_founder":
        credit_amount = int(pack.get("credits") or 0)
        update_op = {
            "$set": {
                "lifetime_founder": True,
                "premium_personas_unlocked": True,
                "premium_voices_unlocked": True,
                "roast_battle_unlocked": True,
                "nsfw_edgier_unlocked": True,
            },
            "$inc": {"credits": credit_amount},
        }
        tx_type = "unlock"
        description = "Unlocked Lifetime Founder Pack (+1500 credits, all add-ons forever)"

    elif ptype == "plus_subscription":
        new_until = _extend_plan(user_doc, int(pack.get("days") or 30))
        credit_amount = int(pack.get("credits") or 150)
        # If user was VIP, don't downgrade
        target_tier = "vip" if user_doc.get("plan_tier") == "vip" else "plus"
        update_op = {
            "$set": {
                "plan_tier": target_tier,
                "plan_until": new_until,
                "plan_renew_on": datetime.now(timezone.utc).strftime("%Y-%m"),
                "premium_voices_unlocked": True,  # Plus includes premium voices
            },
            "$inc": {"credits": credit_amount},
        }
        tx_type = "subscription"
        description = f"RoastBox Plus active until {new_until} (+{credit_amount} credits)"

    elif ptype == "vip_subscription":
        new_until = _extend_plan(user_doc, int(pack.get("days") or 30))
        credit_amount = int(pack.get("credits") or 500)
        update_op = {
            "$set": {
                "plan_tier": "vip",
                "plan_until": new_until,
                "plan_renew_on": datetime.now(timezone.utc).strftime("%Y-%m"),
                "premium_personas_unlocked": True,
                "premium_voices_unlocked": True,
            },
            "$inc": {"credits": credit_amount},
        }
        tx_type = "subscription"
        description = f"RoastBox VIP active until {new_until} (+{credit_amount} credits)"

    if update_op:
        await users_collection.update_one({"id": user_id}, update_op)
    await payments_collection.update_one(
        {"stripe_session_id": session_id},
        {"$set": {"payment_status": "paid"}},
    )
    await credits_collection.insert_one(
        CreditTransaction(
            user_id=user_id, amount=credit_amount, type=tx_type,
            stripe_session_id=session_id, description=description,
        ).model_dump()
    )


@router.get("/status/{session_id}")
async def payment_status(session_id: str, current_user: User = Depends(get_current_user)):
    txn = await payments_collection.find_one({"stripe_session_id": session_id})
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not tracked")
    if txn["user_id"] != current_user.id:
        raise HTTPException(status_code=403, detail="Not your transaction")

    try:
        sc = _checkout()
        status = await sc.get_checkout_status(session_id)
    except Exception as e:
        log.exception("Stripe status error: %s", e)
        raise HTTPException(status_code=502, detail=str(e))

    payment_status_str = (status.payment_status or "unknown").lower()

    if payment_status_str == "paid" and txn["payment_status"] != "paid":
        await _apply_paid_purchase(current_user.id, txn, session_id)

    updated_user = await users_collection.find_one({"id": current_user.id}) or {}
    return {
        "payment_status": payment_status_str,
        "pack_type": txn.get("pack_type") or "credits",
        "pack_name": PRODUCT_CATALOG.get(txn["pack_id"], {}).get("name", txn["pack_id"]),
        "amount_total": status.amount_total,
        "currency": status.currency,
        "credits_added": txn.get("credits", 0) if payment_status_str == "paid" else 0,
        "credits_balance": updated_user.get("credits", 0),
        "premium_personas_unlocked": updated_user.get("premium_personas_unlocked", False),
        "premium_voices_unlocked": updated_user.get("premium_voices_unlocked", False),
        "roast_battle_unlocked": updated_user.get("roast_battle_unlocked", False),
        "nsfw_edgier_unlocked": updated_user.get("nsfw_edgier_unlocked", False),
        "lifetime_founder": updated_user.get("lifetime_founder", False),
        "plan_tier": updated_user.get("plan_tier", "free"),
        "plan_until": updated_user.get("plan_until"),
    }


@router.post("/webhook")
async def stripe_webhook(request: Request):
    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")
    sc = _checkout()
    try:
        evt = await sc.handle_webhook(payload, sig)
    except Exception as e:
        log.warning("Webhook handler failed: %s", e)
        return {"received": False}

    if getattr(evt, "payment_status", "").lower() == "paid":
        sid = getattr(evt, "session_id", None)
        if sid:
            txn = await payments_collection.find_one({"stripe_session_id": sid})
            if txn and txn.get("payment_status") != "paid":
                await _apply_paid_purchase(txn["user_id"], txn, sid)
    return {"received": True}
