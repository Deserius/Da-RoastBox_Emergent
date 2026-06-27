"""Da RoastBox UPGRADE-pass backend tests.

Covers the v2 upgrade: Claude Sonnet 4.5 roast, premium persona gating,
structured beats with laughter-timing metadata, duration_minutes slider,
and the 7-product Stripe catalog (4 credit packs + 3 unlocks/subscription).

Cost-conscious: POST /api/roast/generate is called AT MOST ONCE in the whole suite.
"""
import io
import os
import uuid
import time
import pytest
import requests
from PIL import Image, ImageDraw

BASE_URL = os.environ.get(
    "REACT_APP_BACKEND_URL",
    "https://uncensored-roasts.preview.emergentagent.com",
).rstrip("/")

DEFAULT_TIMEOUT = 60
ROAST_TIMEOUT = 240  # generous: LLM + parallel TTS


def _make_realistic_jpg(size=(256, 256)) -> bytes:
    """Synthetic but non-uniform JPEG that vision models can describe."""
    img = Image.new("RGB", size, (245, 230, 200))
    d = ImageDraw.Draw(img)
    # face-like blob
    d.ellipse((48, 48, 208, 208), fill=(255, 218, 185))
    d.ellipse((90, 105, 115, 130), fill=(70, 50, 30))   # left eye
    d.ellipse((140, 105, 165, 130), fill=(70, 50, 30))  # right eye
    d.arc((100, 140, 156, 175), 0, 180, fill=(120, 30, 30), width=4)  # mouth
    d.rectangle((80, 70, 175, 90), fill=(40, 25, 15))   # eyebrows / hat brim
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85)
    return out.getvalue()


@pytest.fixture(scope="session")
def main_user():
    """Fresh dev user (10 starter credits, no premium unlocks)."""
    email = f"TEST_{uuid.uuid4().hex[:8]}@roastbox.dev"
    r = requests.post(
        f"{BASE_URL}/api/auth/dev-login",
        json={"email": email}, timeout=DEFAULT_TIMEOUT,
    )
    assert r.status_code == 200, f"dev-login failed: {r.status_code} {r.text}"
    data = r.json()
    assert data["session_token"]
    assert data["user"]["credits"] == 10
    return {"email": email, "token": data["session_token"], "user": data["user"]}


@pytest.fixture(scope="session")
def auth_headers(main_user):
    return {"Authorization": f"Bearer {main_user['token']}"}


# ------------------- 1. Health -------------------
class TestHealth:
    def test_health(self):
        r = requests.get(f"{BASE_URL}/api/health", timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        assert r.json() == {"status": "ok"}


# ------------------- 2. Personas (25 = 20 free + 5 premium, locked for new user) -------------------
class TestPersonas:
    def test_returns_25_personas(self, auth_headers):
        r = requests.get(f"{BASE_URL}/api/personas", headers=auth_headers, timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        data = r.json()
        assert "personas" in data
        personas = data["personas"]
        assert len(personas) == 25, f"expected 25 personas, got {len(personas)}"

        premium = [p for p in personas if p.get("is_premium")]
        free = [p for p in personas if not p.get("is_premium")]
        assert len(premium) == 5, f"expected 5 premium, got {len(premium)}"
        assert len(free) == 20, f"expected 20 free, got {len(free)}"

        # new user => no premium unlock => all premium personas locked
        assert data.get("premium_unlocked") is False
        for p in premium:
            assert p["locked"] is True, f"premium persona {p['id']} should be locked for new user"
        for p in free:
            assert p["locked"] is False, f"free persona {p['id']} should NOT be locked"

        # 5 premium personas exist with expected ids (persona_p1..persona_p5)
        premium_ids = {p["id"] for p in premium}
        assert premium_ids == {"persona_p1", "persona_p2", "persona_p3", "persona_p4", "persona_p5"}, \
            f"unexpected premium ids: {premium_ids}"

    def test_personas_anonymous_locks_premium(self):
        r = requests.get(f"{BASE_URL}/api/personas", timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        data = r.json()
        for p in data["personas"]:
            if p.get("is_premium"):
                assert p["locked"] is True


# ------------------- 3. Auth & new user fields -------------------
class TestAuth:
    def test_dev_login_user_has_new_fields(self, main_user):
        u = main_user["user"]
        assert u["credits"] == 10
        # user payload from dev-login is minimal; check via /auth/me below

    def test_me_returns_new_premium_fields(self, auth_headers, main_user):
        r = requests.get(f"{BASE_URL}/api/auth/me", headers=auth_headers, timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        data = r.json()
        assert data["email"] == main_user["email"]
        assert data["credits"] == 10
        # new upgrade fields
        assert "premium_personas_unlocked" in data
        assert "premium_voices_unlocked" in data
        assert "unlimited_until" in data
        assert data["premium_personas_unlocked"] is False
        assert data["premium_voices_unlocked"] is False
        assert data["unlimited_until"] is None


# ------------------- 4. Payments catalog (7 products) -------------------
class TestPaymentsCatalog:
    def test_packs_returns_seven_products(self):
        r = requests.get(f"{BASE_URL}/api/payments/packs", timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        packs = r.json()["packs"]
        assert len(packs) == 7, f"expected 7 packs, got {len(packs)}"

        by_id = {p["id"]: p for p in packs}
        # 4 credit packs
        for cid in ("credits_starter", "credits_pro", "credits_savage", "credits_kingpin"):
            assert cid in by_id, f"missing {cid}"
            assert by_id[cid]["type"] == "credits"

        # premium personas
        assert by_id["premium_personas"]["type"] == "premium_personas"
        assert by_id["premium_personas"]["amount_usd"] == 7.99

        # premium voices
        assert by_id["premium_voices"]["type"] == "premium_voices"
        assert by_id["premium_voices"]["amount_usd"] == 4.99

        # unlimited subscription
        assert by_id["unlimited_monthly"]["type"] == "unlimited"
        assert by_id["unlimited_monthly"]["amount_usd"] == 14.99
        assert by_id["unlimited_monthly"].get("days") == 30


# ------------------- 5. Premium-persona gating (no LLM call required) -------------------
class TestPremiumGating:
    def test_premium_persona_blocked_without_unlock(self, auth_headers):
        img = _make_realistic_jpg()
        files = [("images", ("face.jpg", img, "image/jpeg"))]
        data = {
            "persona_ids": "persona_p1",  # Big Tony (premium)
            "subject_name": "TestSubject",
            "user_context": "test gating",
            "duration_minutes": 3,
        }
        r = requests.post(
            f"{BASE_URL}/api/roast/generate",
            headers=auth_headers, files=files, data=data,
            timeout=30,
        )
        # Must be 402 BEFORE any LLM call (router checks gating up-front).
        assert r.status_code == 402, f"expected 402, got {r.status_code} {r.text[:300]}"
        detail = (r.json().get("detail") or "").lower()
        assert "premium" in detail and "lock" in detail, f"unexpected detail: {detail}"


# ------------------- 6. Single full roast generation (THE ONLY LLM CALL) -------------------
class TestRoastGenerationOnce:
    def test_generate_structured_roast_with_beats(self, auth_headers):
        # Snapshot credits
        me0 = requests.get(f"{BASE_URL}/api/auth/me", headers=auth_headers, timeout=DEFAULT_TIMEOUT).json()
        before = me0["credits"]
        assert before >= 1

        img = _make_realistic_jpg()
        files = [("images", ("face.jpg", img, "image/jpeg"))]
        data = {
            "persona_ids": "persona_3,persona_18",  # 2 free personas
            "subject_name": "Brad",
            "user_context": "claims alpha gym bro but skips leg day",
            "duration_minutes": 3,
        }
        t0 = time.time()
        r = requests.post(
            f"{BASE_URL}/api/roast/generate",
            headers=auth_headers, files=files, data=data,
            timeout=ROAST_TIMEOUT,
        )
        elapsed = time.time() - t0
        print(f"\n[roast] HTTP {r.status_code} in {elapsed:.1f}s")
        assert r.status_code == 200, f"roast failed: {r.status_code} {r.text[:500]}"

        body = r.json()
        assert body.get("roast_id")
        assert body.get("duration_minutes") == 3

        transcript = body.get("transcript")
        assert isinstance(transcript, list) and len(transcript) >= 3, \
            f"too few beats: {len(transcript) if transcript else 0}"

        valid_laughs = {"none", "small", "medium", "big", "explosive"}
        valid_types = {"intro", "joke", "punchline", "closer", "tag", "callback", "bit"}

        for beat in transcript:
            assert beat["persona_id"] in ("persona_3", "persona_18"), beat
            # structured fields
            assert isinstance(beat.get("text"), str) and len(beat["text"]) > 0, beat
            assert beat.get("type"), f"missing 'type' on beat: {beat}"
            assert beat["type"] in valid_types, f"unexpected beat type: {beat['type']}"
            assert beat.get("laugh_after") in valid_laughs, f"bad laugh_after: {beat.get('laugh_after')}"
            assert isinstance(beat.get("pause_before_ms"), int)
            assert isinstance(beat.get("pause_after_ms"), int)
            assert beat["pause_before_ms"] >= 0
            assert beat["pause_after_ms"] >= 0
            # audio_url present (or None if TTS soft-failed)
            assert "audio_url" in beat

        # At least one intro and one closer
        types_seen = [b["type"] for b in transcript]
        assert "intro" in types_seen, f"no intro beat: {types_seen}"
        assert "closer" in types_seen, f"no closer beat: {types_seen}"
        # closer should have explosive laugh
        closer = next(b for b in transcript if b["type"] == "closer")
        assert closer["laugh_after"] == "explosive", \
            f"closer laugh_after should be 'explosive', got {closer['laugh_after']}"

        # Credit decremented by 1 (no unlimited sub)
        assert body["credits_remaining"] == before - 1
        me1 = requests.get(f"{BASE_URL}/api/auth/me", headers=auth_headers, timeout=DEFAULT_TIMEOUT).json()
        assert me1["credits"] == before - 1

        # Save roast id for history test
        pytest._roast_id = body["roast_id"]
        pytest._roast_personas = {"persona_3", "persona_18"}

    def test_history_contains_the_roast(self, auth_headers):
        rid = getattr(pytest, "_roast_id", None)
        assert rid, "previous test must have created a roast"
        r = requests.get(f"{BASE_URL}/api/roast/history", headers=auth_headers, timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        hist = r.json().get("history", [])
        assert len(hist) >= 1
        found = next((h for h in hist if h.get("id") == rid), None)
        assert found, f"roast {rid} not found in history"
        assert set(found["persona_ids"]) == getattr(pytest, "_roast_personas")
        assert found.get("duration_minutes") == 3
        assert isinstance(found.get("transcript"), list) and len(found["transcript"]) >= 3


# ------------------- 7. Stripe checkout for all product types -------------------
class TestCheckout:
    ORIGIN = "https://uncensored-roasts.preview.emergentagent.com"

    @pytest.mark.parametrize("pack_id", [
        "premium_personas",
        "unlimited_monthly",
        "credits_pro",
        "premium_voices",
        "credits_starter",
    ])
    def test_checkout_url_for_pack(self, auth_headers, pack_id):
        r = requests.post(
            f"{BASE_URL}/api/payments/checkout",
            headers=auth_headers,
            json={"pack_id": pack_id, "origin_url": self.ORIGIN},
            timeout=DEFAULT_TIMEOUT,
        )
        assert r.status_code == 200, f"{pack_id} checkout failed: {r.status_code} {r.text[:300]}"
        body = r.json()
        assert body.get("checkout_url"), f"no checkout_url for {pack_id}"
        assert "checkout.stripe.com" in body["checkout_url"], \
            f"unexpected checkout_url for {pack_id}: {body['checkout_url']}"
        assert body.get("session_id"), f"no session_id for {pack_id}"

    def test_checkout_invalid_pack_id(self, auth_headers):
        r = requests.post(
            f"{BASE_URL}/api/payments/checkout",
            headers=auth_headers,
            json={"pack_id": "totally_bogus", "origin_url": self.ORIGIN},
            timeout=DEFAULT_TIMEOUT,
        )
        assert r.status_code == 400, f"expected 400, got {r.status_code} {r.text[:300]}"

    def test_checkout_requires_auth(self):
        r = requests.post(
            f"{BASE_URL}/api/payments/checkout",
            json={"pack_id": "credits_starter", "origin_url": self.ORIGIN},
            timeout=DEFAULT_TIMEOUT,
        )
        assert r.status_code == 401
