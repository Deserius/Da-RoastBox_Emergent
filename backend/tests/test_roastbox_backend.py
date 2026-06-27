"""Da RoastBox backend integration tests.

Covers: health, personas, packs, dev-auth, BYOK, roast generation,
audio playback, credit decrement / out-of-credits, Stripe checkout,
source.zip download, persona/sfx static assets, history, logout.
"""
import io
import os
import uuid
import time
import pytest
import requests
from PIL import Image

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://roastbox-pro.preview.emergentagent.com").rstrip("/")
FRONTEND_URL = BASE_URL  # served by ingress

DEFAULT_TIMEOUT = 60
ROAST_TIMEOUT = 240  # LLM + multiple TTS


def _make_jpg_bytes(color=(220, 60, 60), size=(200, 200)) -> bytes:
    img = Image.new("RGB", size, color)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85)
    return out.getvalue()


# ---------- session-scoped fixtures ----------
@pytest.fixture(scope="session")
def main_user():
    """Fresh dev user with 10 starter credits (test-isolated email)."""
    email = f"TEST_{uuid.uuid4().hex[:8]}@roastbox.dev"
    r = requests.post(f"{BASE_URL}/api/auth/dev-login",
                      json={"email": email}, timeout=DEFAULT_TIMEOUT)
    assert r.status_code == 200, f"dev-login failed: {r.status_code} {r.text}"
    data = r.json()
    assert "session_token" in data and data["session_token"]
    assert data["user"]["credits"] == 10
    return {"email": email, "token": data["session_token"], "user": data["user"]}


@pytest.fixture(scope="session")
def auth_headers(main_user):
    return {"Authorization": f"Bearer {main_user['token']}"}


# ---------- 1. Health & catalog ----------
class TestHealthAndCatalog:
    def test_root(self):
        r = requests.get(f"{BASE_URL}/api/", timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        data = r.json()
        assert "version" in data
        assert data.get("message")

    def test_personas_returns_20(self):
        r = requests.get(f"{BASE_URL}/api/personas", timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        data = r.json()
        assert "personas" in data
        assert len(data["personas"]) == 20
        ids = [p["id"] for p in data["personas"]]
        assert "persona_3" in ids and "persona_18" in ids

    def test_packs_returns_four(self):
        r = requests.get(f"{BASE_URL}/api/payments/packs", timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        data = r.json()
        ids = {p["id"] for p in data["packs"]}
        assert ids == {"starter", "pro", "savage", "kingpin"}
        by_id = {p["id"]: p for p in data["packs"]}
        assert by_id["starter"]["credits"] == 10 and by_id["starter"]["amount_usd"] == 4.99
        assert by_id["pro"]["credits"] == 25 and by_id["pro"]["amount_usd"] == 9.99
        assert by_id["savage"]["credits"] == 60 and by_id["savage"]["amount_usd"] == 19.99
        assert by_id["kingpin"]["credits"] == 200 and by_id["kingpin"]["amount_usd"] == 49.99


# ---------- 2. Dev auth ----------
class TestAuth:
    def test_dev_login_creates_user_with_10_credits(self, main_user):
        assert main_user["user"]["credits"] == 10
        assert main_user["user"]["email"] == main_user["email"]

    def test_me_returns_user(self, auth_headers, main_user):
        r = requests.get(f"{BASE_URL}/api/auth/me", headers=auth_headers, timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        data = r.json()
        assert data["email"] == main_user["email"]
        assert data["credits"] == 10
        assert data["has_byok_openai"] is False
        assert data["has_byok_elevenlabs"] is False

    def test_me_unauthorized(self):
        r = requests.get(f"{BASE_URL}/api/auth/me", timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 401


# ---------- 3. Roast generation flow ----------
class TestRoastGeneration:
    def test_generate_roast_decrements_credit(self, auth_headers):
        # Capture credits before
        r0 = requests.get(f"{BASE_URL}/api/auth/me", headers=auth_headers, timeout=DEFAULT_TIMEOUT)
        before = r0.json()["credits"]
        assert before >= 1, "Need at least 1 credit to run roast test"

        img = _make_jpg_bytes()
        files = [("images", ("brad.jpg", img, "image/jpeg"))]
        data = {
            "persona_ids": "persona_3,persona_18",
            "subject_name": "Brad",
            "user_context": "claims alpha gym bro but skips leg day",
        }
        t0 = time.time()
        r = requests.post(f"{BASE_URL}/api/roast/generate",
                          headers=auth_headers, files=files, data=data,
                          timeout=ROAST_TIMEOUT)
        elapsed = time.time() - t0
        print(f"\n[roast] generated in {elapsed:.1f}s")
        assert r.status_code == 200, f"roast failed: {r.status_code} {r.text[:500]}"
        assert elapsed < 60, f"roast took too long: {elapsed:.1f}s (must be <60s)"
        body = r.json()
        assert "transcript" in body
        transcript = body["transcript"]
        assert isinstance(transcript, list) and len(transcript) >= 2, f"too few lines: {len(transcript)}"
        for item in transcript:
            assert item["persona_id"] in ("persona_3", "persona_18")
            assert isinstance(item["line"], str) and len(item["line"]) > 5
            # audio_url should exist & start with /api/audio/
            assert item.get("audio_url"), f"missing audio_url on item: {item}"
            assert item["audio_url"].startswith("/api/audio/")
            # provider must be openai (no BYOK ElevenLabs)
            assert item["provider"] == "openai", f"unexpected provider {item['provider']}"

        # Credit decremented to before-1
        assert body["credits_remaining"] == before - 1

        # /auth/me reflects new credit
        r2 = requests.get(f"{BASE_URL}/api/auth/me", headers=auth_headers, timeout=DEFAULT_TIMEOUT)
        assert r2.json()["credits"] == before - 1

        # Save first audio URL for next test
        pytest._roastbox_audio_url = transcript[0]["audio_url"]
        pytest._roastbox_persona_ids = ["persona_3", "persona_18"]

    def test_audio_playback(self, auth_headers):
        audio_url = getattr(pytest, "_roastbox_audio_url", None)
        assert audio_url, "previous test did not set audio_url"
        r = requests.get(f"{BASE_URL}{audio_url}", timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("audio/mpeg")
        assert len(r.content) > 500  # non-trivial audio

    def test_history_contains_latest_roast(self, auth_headers):
        r = requests.get(f"{BASE_URL}/api/roast/history", headers=auth_headers, timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        data = r.json()
        assert "history" in data
        history = data["history"]
        assert len(history) >= 1
        latest = history[0]
        assert "persona_ids" in latest and "transcript" in latest
        assert set(latest["persona_ids"]) == set(getattr(pytest, "_roastbox_persona_ids"))

    def test_out_of_credits(self):
        """Use a fresh user + Mongo shortcut to set credits=1, do 1 roast, then expect 402.

        This avoids running ~10 roasts to drain credits naturally.
        """
        from pymongo import MongoClient

        mongo_url = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
        db_name = os.environ.get("DB_NAME", "da_roastbox")
        client = MongoClient(mongo_url)
        db = client[db_name]

        # Create isolated user
        email = f"TEST_lowcred_{uuid.uuid4().hex[:6]}@roastbox.dev"
        r = requests.post(f"{BASE_URL}/api/auth/dev-login",
                          json={"email": email}, timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        token = r.json()["session_token"]
        h = {"Authorization": f"Bearer {token}"}

        # Shortcut: set credits=1 directly in DB
        upd = db["users"].update_one({"email": email}, {"$set": {"credits": 1}})
        assert upd.modified_count == 1, "Failed to set credits=1 in Mongo shortcut"

        me = requests.get(f"{BASE_URL}/api/auth/me", headers=h, timeout=DEFAULT_TIMEOUT).json()
        assert me["credits"] == 1, f"Expected 1 credit after shortcut, got {me['credits']}"

        img = _make_jpg_bytes(color=(60, 200, 60))
        files = [("images", ("v.jpg", img, "image/jpeg"))]
        data = {"persona_ids": "persona_1", "subject_name": "Vic", "user_context": "loves protein shakes"}

        # Consume the single credit
        r1 = requests.post(f"{BASE_URL}/api/roast/generate",
                          headers=h, files=files, data=data, timeout=ROAST_TIMEOUT)
        assert r1.status_code == 200, f"unexpected status: {r1.status_code} {r1.text[:300]}"
        assert r1.json()["credits_remaining"] == 0

        # Next call must 402
        r402 = requests.post(f"{BASE_URL}/api/roast/generate",
                             headers=h, files=files, data=data,
                             timeout=ROAST_TIMEOUT)
        assert r402.status_code == 402, f"expected 402, got {r402.status_code} {r402.text[:300]}"


# ---------- 4. BYOK keys ----------
class TestBYOK:
    def test_set_and_clear_byok_keys(self, auth_headers):
        r = requests.post(f"{BASE_URL}/api/voice-settings/keys",
                          headers=auth_headers,
                          json={"openai_key": "sk-test123", "elevenlabs_key": "el-test123"},
                          timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok"

        me = requests.get(f"{BASE_URL}/api/auth/me", headers=auth_headers, timeout=DEFAULT_TIMEOUT).json()
        assert me["has_byok_openai"] is True
        assert me["has_byok_elevenlabs"] is True

        # clear
        rd = requests.delete(f"{BASE_URL}/api/voice-settings/keys",
                             headers=auth_headers, timeout=DEFAULT_TIMEOUT)
        assert rd.status_code == 200
        me2 = requests.get(f"{BASE_URL}/api/auth/me", headers=auth_headers, timeout=DEFAULT_TIMEOUT).json()
        assert me2["has_byok_openai"] is False
        assert me2["has_byok_elevenlabs"] is False


# ---------- 5. Stripe checkout ----------
class TestStripe:
    def test_create_checkout_url(self, auth_headers):
        r = requests.post(
            f"{BASE_URL}/api/payments/checkout",
            headers=auth_headers,
            json={"pack_id": "starter", "origin_url": "https://roastbox-pro.preview.emergentagent.com"},
            timeout=DEFAULT_TIMEOUT,
        )
        assert r.status_code == 200, f"{r.status_code} {r.text[:300]}"
        data = r.json()
        assert "checkout_url" in data
        assert "checkout.stripe.com" in data["checkout_url"], f"unexpected checkout_url: {data['checkout_url']}"

    def test_invalid_pack(self, auth_headers):
        r = requests.post(
            f"{BASE_URL}/api/payments/checkout",
            headers=auth_headers,
            json={"pack_id": "bogus", "origin_url": "https://roastbox-pro.preview.emergentagent.com"},
            timeout=DEFAULT_TIMEOUT,
        )
        assert r.status_code == 400


# ---------- 6. Source download ----------
class TestSourceDownload:
    def test_download_zip(self):
        r = requests.get(f"{BASE_URL}/api/download/source.zip", timeout=120, stream=True)
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("application/zip")
        cd = r.headers.get("content-disposition", "")
        assert "attachment" in cd.lower()
        # read at least a bit
        chunk = next(r.iter_content(chunk_size=4096), b"")
        assert len(chunk) > 0


# ---------- 7. Frontend static assets ----------
class TestStaticAssets:
    def test_persona_png(self):
        r = requests.get(f"{FRONTEND_URL}/assets/personas/persona_1.png", timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("image/")
        assert len(r.content) > 100

    def test_sfx_mp3(self):
        r = requests.get(f"{FRONTEND_URL}/assets/sfx/laugh.mp3", timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        ct = r.headers.get("content-type", "")
        assert "audio" in ct or "mpeg" in ct or "octet-stream" in ct
        assert len(r.content) > 100


# ---------- 8. Logout ----------
class TestLogout:
    def test_logout_invalidates_token(self):
        # Use a dedicated user so we don't affect other tests
        email = f"TEST_logout_{uuid.uuid4().hex[:6]}@roastbox.dev"
        r = requests.post(f"{BASE_URL}/api/auth/dev-login",
                          json={"email": email}, timeout=DEFAULT_TIMEOUT)
        assert r.status_code == 200
        token = r.json()["session_token"]
        h = {"Authorization": f"Bearer {token}"}

        # confirm authed
        me = requests.get(f"{BASE_URL}/api/auth/me", headers=h, timeout=DEFAULT_TIMEOUT)
        assert me.status_code == 200

        # logout
        lo = requests.post(f"{BASE_URL}/api/auth/logout", headers=h, timeout=DEFAULT_TIMEOUT)
        assert lo.status_code == 200

        # now /me should 401
        me2 = requests.get(f"{BASE_URL}/api/auth/me", headers=h, timeout=DEFAULT_TIMEOUT)
        assert me2.status_code == 401
