# Da RoastBox — Product Requirements Document

## Original Problem Statement (current iteration)
> The user explicitly rejected the "per minute" / "true unlimited" model and instructed:
> Use the model: **Subscriptions + Credit Packs + One-Time Upgrades**.
> Free tier (1 free roast/day, standard voice/persona) drives sharing/virality.
> Per-roast credit costs: Standard 5cr / Premium 10cr / +3 voice / +5 persona / +5 HD export.
> Plus $14.99/mo (150 cr) · VIP $29.99/mo (500 cr) — never offer "true unlimited" (margin protection).
> One-time add-ons: Premium Personas Bundle $9.99 · Premium Voices Bundle $9.99 · Roast Battle $4.99 · Brutality+ $9.99 · Lifetime Founder $99.99.

## Architecture
- **Frontend**: React (CRA) + Tailwind, multi-voice TTS playback with AI-timed crowd laughter
- **Backend**: FastAPI + Motor (Mongo) + emergentintegrations Stripe + OpenAI/Anthropic via Emergent gateway
- **AI brain**: Claude Sonnet 4.5 (primary, uncensored Comedy-Central tone) → GPT-4.1 → GPT-4o fallback
- **Voice**: ElevenLabs (BYOK or Plus/VIP/Voice-Bundle hosted key) → OpenAI TTS fallback per-persona voice mapping
- **Payments**: Stripe Checkout (sk_test_emergent), 7 pack types fully wired

## Pricing & Credit System (v5)
### Per-Roast Cost
| Component | Credits |
|---|---|
| Standard Roast | 5 |
| Premium Roast (tighter writing) | 10 |
| Premium Voice add-on | +3 |
| Premium Persona add-on | +5 |
| HD Video Export | +5 |
| **Daily Free Roast** (standard, no add-ons) | **FREE · 1/day** |

### Catalog (11 SKUs)
| SKU | Type | Price |
|---|---|---|
| Starter Pack | 50 credits | $4.99 |
| Savage Pack ⭐ | 125 credits | $9.99 |
| Kingpin Pack | 300 credits | $19.99 |
| Legend Pack | 1000 credits | $49.99 |
| RoastBox Plus ⭐ | 150cr/mo + premium voices + 5 premium persona uses + faster gen + exclusive personas | $14.99/mo |
| RoastBox VIP | 500cr/mo + ALL premium personas + ALL premium voices + priority queue + 10% off credit packs | $29.99/mo |
| Premium Personas Bundle | unlock 5 elite roasters forever | $9.99 |
| Premium Voices Bundle | HD ElevenLabs on every persona forever | $9.99 |
| Roast Battle Mode | 1v1 duels | $4.99 |
| Brutality+ Mode | extra-filthy AI prompt mode | $9.99 |
| Lifetime Founder Pack 👑 | all add-ons + 1500 cr + Founder badge | $99.99 |

## Personas (25 total)
- 20 free roasters each labeled with comic_inspiration (Jamie Foxx, Betty White, Bill Burr, D.C. Young Fly, Robin Williams, Wanda Sykes, Iliza Shlesinger, Don Rickles, Donnell Rawlings, Mo'Nique, Joan Rivers, Maria Bamford, Hannibal Buress, Norm Macdonald, etc.)
- 5 PREMIUM roasters (unlocked via Persona Bundle / VIP / Founder):
  - Big Tony (Ralphie May / Mike Epps)
  - Gl1tchKing (Schulz / Blaustein)
  - Mama Sazón (Vergara / Lopez)
  - The Reverend (Eddie Murphy / D.C. Young Fly)
  - King Lavish (Kevin Hart / Jamie Foxx)

## Roast Engine
- Structured beat format: `{persona_id, type, text, laugh_after, pause_before_ms, pause_after_ms}`
- Beat types: intro / joke / punchline / callback / closer
- Laugh levels: none / small / medium / big / explosive (synthesized client-side from `laugh.mp3` + `crowd_applause.mp3` with volume + playbackRate + repeats + applause-layering)
- Duration slider 3-10 min (24-beat hard cap to fit 60s ingress window)
- AI generates the host intro line itself — no hardcoded SFX

## What's Implemented This Iteration (2026-06-18)
- ✅ Full pricing restructure per user's strategic spec
- ✅ Daily Free Roast logic (last_free_roast_date tracking, UTC-day reset)
- ✅ Cost engine `compute_roast_cost()` + live `/api/roast/cost-quote` endpoint
- ✅ Premium persona / voice gating (402 + clear error messages)
- ✅ Plus/VIP subscriptions grant monthly credits + perks on each Stripe purchase
- ✅ Lifetime Founder unlocks everything + 1500 credits in one transaction
- ✅ VIP gets 10% off credit packs at checkout
- ✅ Frontend Studio: tier toggle (Standard/Premium), premium voice toggle, HD export toggle, live cost summary, daily-free banner
- ✅ Frontend Credits page: balance row, cost table, 4 sections (Subscriptions / Credit Packs / Add-Ons / Founder)
- ✅ CheckoutSuccess handles all 7 new pack types with custom success messaging
- ✅ TopBar shows "Credits" (was "Roasts")
- ✅ 17/17 backend tests passed (`test_roastbox_monetization_v5.py`)

## Backlog / Future
- **P1** Atomic `find_one_and_update` guard on `_apply_paid_purchase` to harden against status-poll × webhook race
- **P1** Wire real `ELEVENLABS_API_KEY` env var for the hosted Premium Voice path
- **P2** Pydantic enums on `roast_tier` to surface 400s on invalid client values
- **P2** Surface VIP 10% discount transparently in checkout response (`discount_applied`)
- **P2** Build actual HD Video Export, Roast Battle Mode, Brutality+ Mode features (entitlements are sold; experiences are TBD)
- **P2** Local-time aware daily-free window (currently UTC)
- **P3** Stripe Subscription objects + auto-renewal webhook (currently each month is a fresh one-time charge via Checkout)
- **P3** Credit-rollover-3-months policy for Plus (currently we just grant fresh credits on each purchase, never expire)

## Testing
- Backend: 17/17 pytest cases pass (`/app/backend/tests/test_roastbox_monetization_v5.py`)
- Manual screenshot verification of Studio + Credits in production preview URL
- Single LLM call burned for the free-roast happy path test (~25s, well within budget)

## Upload & Deployment Prep (2026-06-18)
- ✅ Re-uploaded source into /app, preserved protected .env vars (MONGO_URL, DB_NAME, REACT_APP_BACKEND_URL)
- ✅ Backend .env configured: EMERGENT_LLM_KEY, STRIPE_API_KEY (sk_test_emergent), JWT_SECRET, APP_BASE_URL, CORS_ORIGINS
- ✅ Installed missing dep `elevenlabs==2.53.0`; backend imports + runs clean
- ✅ Services healthy: /api/health OK, /api/personas OK, frontend compiles, splash screen loads
- ✅ deployment_agent: PASS — no blockers (no hardcoded secrets/URLs/ports, CORS ok, dynamic auth redirect)
- ▶️ Ready for user to click Deploy in Emergent UI


## Premium Features & Comedy-Show Refinement (2026-06-18, this iteration)
Goal: add the 4 missing spec features + roast-quality refinement with minimal, surgical changes (≈6 files). UI/branding/architecture preserved.

### Roast Intensity (Light · Savage · Nuclear · Atomic)
- Light/Savage/Nuclear = FREE. Atomic Brutality = premium (requires nsfw_edgier_unlocked or lifetime_founder).
- Default = Nuclear. Persisted to User.preferred_intensity, restored across sessions/devices (PATCH /auth/preferences, also persisted on each /roast/generate).
- Drives prompt construction via INTENSITY_NOTES in openai_service.generate_roast_script.

### Adult Language toggle
- FREE per-roast toggle, default ON. Persisted to User.adult_language.
- OFF = CLEAN MODE (workplace/family-safe, no profanity/sexual/graphic) — overrides the uncensored system prompt.

### Share system (RoastStudio transcript header)
- Copy (clipboard), Share (Web Share API → fallback copy), Download Text (.txt). Free.

### Highlight Reel + MP4 export (client-side, $0 server cost)
- New component frontend/src/components/HighlightReel.jsx: canvas (720x1280) + MediaRecorder.
- Flow: splash logo intro → highlight scenes (Ken-burns images + ghost-style animated captions, punchlines emphasized, progress dots) → branded end card ("Generated with Da RoastBox").
- 30s / 60s formats. Records MP4 where supported, else WebM. Download + native Share.
- Server-authoritative gate: GET /roast/export-quote + POST /roast/export-charge. Free for VIP/Plus/Founder, else 5 credits; charged once per roast (RoastRecord.exported) so re-downloads are free (restore).

### Comedy-show / persona / crowd-reaction refinement (prompt-only)
- SYSTEM_PROMPT rewritten: live televised roast structure (cold-open MC welcome to Da RoastBox, hype crowd, introduce each roaster + the subject), LIVE PANEL INTERACTION (react/build/escalate/clapback/interrupt/callback), signature mannerisms per persona.
- New beat type `reaction`; new crowd reactions `shock | gasp | hype | applause` (plus none/small/medium/big/explosive). Reaction-intelligence guidance (match reaction to moment + intensity, avoid constant laughter).
- Parser (_parse_beats) accepts new types/reactions. Frontend LAUGH_PROFILE + playLaughter synthesize new reactions from laugh.mp3 + crowd_applause.mp3 (applauseFirst for shock/gasp). Reaction emoji map in transcript tags.

### Files touched
- backend: models.py, routes/auth.py, routes/roast.py, services/openai_service.py, .env
- frontend: pages/RoastStudio.jsx, components/HighlightReel.jsx (new), index.css

### Verified (lightweight, per user request — no full testing agent)
- ✅ Backend imports clean, services healthy, frontend compiles.
- ✅ /auth/me returns + persists preferred_intensity & adult_language; PATCH works; Atomic→402 when not entitled.
- ✅ /roast/export-quote returns cost 5 for non-premium.
- ✅ Real roast generation (savage, adult=true): host intro welcomes Da RoastBox + introduces roasters & subject; types include reaction/callback; reactions include shock/hype/applause/big; roast_id returned. Daily-free path worked (0 credits).
- ✅ Screenshot: Intensity grid + Adult toggle render in existing design language.

### Backlog / notes
- P1: Consider setting ALLOW_DEV_LOGIN=false for production hardening (currently true for testing/fork agents).
- P2: Reel audio track (currently visual-only captions) — could mix TTS via Web Audio if desired.
- P2: MP4 vs WebM depends on browser MediaRecorder codec support (Safari=mp4, Chrome often webm).

## Global API Key Routing (2026-06-18)
- Added OPENAI_API_KEY and ELEVENLABS_API_KEY to backend/.env (empty placeholders — user sets real values at deploy).
- openai_service._resolve_key priority: user BYOK > global OPENAI_API_KEY (real api.openai.com) > EMERGENT_LLM_KEY gateway (fallback). Model chain: GPT-4.1→GPT-4o on real OpenAI; Claude→GPT on Emergent.
- All non-BYOK roast generation + OpenAI TTS now run on the app-owned OpenAI account once OPENAI_API_KEY is set.
- Premium voices use global ELEVENLABS_API_KEY; ElevenLabs failure/no-credits already auto-falls-back to OpenAI TTS (voice_orchestrator.synthesize_line). Standard voices = OpenAI TTS.
- Verified: empty key→Emergent, BYOK/global→real OpenAI; full generation HTTP 200, 10 beats, TTS provider=openai.
- ACTION FOR USER AT DEPLOY: paste real OPENAI_API_KEY and ELEVENLABS_API_KEY into backend/.env (or deployment env).
