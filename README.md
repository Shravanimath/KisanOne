# KisanOne

**Protect your crops. Be ready for tonight.**

KisanOne is a calm, mobile-first winter frost early-warning platform for Indian farmers. Aligned with **One person. One moment. One winter problem.** — it helps a farmer on a cold winter evening answer four questions within five seconds:

1. Are my crops safe tonight?
2. Which field or crop is at risk?
3. When will the risk peak?
4. What preventive action should I take?

> **Honest Heuristic Notice:** Radiative cooling offsets and crop frost thresholds in [`src/core/config.py`](src/core/config.py) are simplified **heuristic estimates**, not scientifically validated probabilities of crop damage. Verify thresholds with **ICAR** or your local **Krishi Vigyan Kendra (KVK)** before real-world farm use.

---

## Core Data Model

```text
Farmer Account (person)
  └── Fields (one or more agricultural fields with pin & optional boundary)
        └── Crop Plantings (multiple crops per field, across seasons; harvested history preserved)
              └── Frost Alerts (linked to farmer, field, and crop planting; de-duplicated & escalated)
```

- **No extra paid AWS resources**: Uses the existing `FarmersTable`, `AlertsTable`, `FeedbackTable`, and `FeedbackTokensTable` (with DynamoDB TTL cleanup for sessions and feedback tokens).
- **Backward compatible**: Legacy `/farmers`, `/risk`, and `/alerts` routes continue to work with all email addresses redacted from public responses.
- **Strict ownership checks**: Every authenticated route (`/me`, `/fields`, `/plantings`, `/my-risk`, `/my-alerts`) isolates data to the signed-in farmer account.
- **Salted password hashing**: Uses Python stdlib `PBKDF2-HMAC-SHA256` (210,000 iterations) and hashed opaque session tokens. Plaintext passwords are never stored.
- **Isolated Demo Mode (`#/demo`)**: Uses synthetic multi-field farmer data (`North Field` with Potato & Wheat, `Home Field` with Mustard) under an isolated `__DEMO__` simulation flag. It never modifies real farmer records or sends real alerts.

---

## Product & UX Overview

- **Public Landing Page (`#/`)**: Balanced image-and-content hero with North Indian farmer photography, *"हर फसल की सुरक्षा, हर किसान का भरोसा"*, *"Protect your crops before frost arrives."*, three clear steps, and a separate **Open Demo Mode** callout.
- **4-Step Onboarding (`#/register`)**:
  - Step A: Personal details (name, email, salted PBKDF2 password — no global language toggle).
  - Step B: Farm location (search village/town/district, GPS permission on click, or map pin — clarifies farm ≠ home).
  - Step C: **Integrated First Field & Crops** (Road/Satellite/Fullscreen Leaflet map, draggable pin or editable polygon with live acres/hectares OR manual area, crop photo picker, multiple crop rows in one save).
  - Step D: Final review & redirect directly to the personalized wide **Home Dashboard** (`#/home`).
- **Wide Responsive Layout (`92%` desktop width up to `1520px`)**: Exact palette (`#226F54`, `#87C38F`, `#F4F0BB`, `#43291F`, `#DA2C38`), **Manrope** + **Inter** + **Noto Sans Devanagari** typography, desktop header nav (`Home`, `My Farm`, `Alerts`, `Profile`), mobile bottom nav, side-by-side farm map and crop-photo field cards.
- **Unified Field & Crop Management (`POST /fields-with-crops`, `PUT /fields/{id}/with-crops`)**: Single **Add Field** and consolidated **Edit field & crops** workflow supporting active, planned, and harvested seasonal crops while preserving history and preventing duplicate active entries.
- **Inline Advisory Language Strategy**: No global language switcher in the navbar or registration flow. Each frost advisory panel and alert card includes its own **`English | हिन्दी | Listen`** buttons switching only that content (persisting preferred advisory language).
- **Honest Failure Handling**: Missing forecasts return `Unavailable` (never `"Low"` or `"No risk"`). Browser Web Speech API checks whether a Hindi voice is installed and warns clearly if unavailable.
- **AI Guardrails**: Deterministic Python frost risk engine computes scores, labels, peak hour, and confidence. Optional **Amazon Bedrock** only phrases concise advisories from strict allow-listed actions, falling back cleanly to templates.

---

## Project Structure

```text
KisanOne/
├── template.yaml                  # AWS SAM template (ap-south-1, Project=PaalaAlert)
├── pytest.ini                     # Runs pytest with pythonpath=src
├── scripts/run_local_demo.py      # Zero-Docker local demo server (API + frontend)
├── fixtures/                      # frost_night, mild_night, cloudy_windy_cold, api_error
├── src/
│   ├── core/                      # Pure Python (NO AWS imports)
│   │   ├── auth.py                # Salted PBKDF2 hashing & session token helpers
│   │   ├── geo.py                 # Optional boundary validation & acres/hectares estimate
│   │   ├── config.py, weather.py, risk.py, dedup.py, advice.py, feedback.py
│   │   └── tests/                 # 37 passing unit & integration tests
│   ├── shared/                    # store.py, evaluator.py, bedrock_client.py, polly_client.py
│   ├── checker/handler.py         # EventBridge scheduled Lambda (17:30, 22:00, 02:00 IST)
│   └── api/handler.py             # HTTP API Lambda (auth, fields, plantings, risk, alerts, demo)
└── frontend/                      # Zero-build static SPA (Amplify ready)
    ├── index.html, style.css, config.js
    ├── icons.js, i18n.js, voice.js, api.js, map-picker.js, app.js
    └── assets/hero-farmland.jpg
```

---

## Quick Start (Local Demo — No AWS Required)

```powershell
.\.venv\Scripts\pytest.exe
.\.venv\Scripts\python.exe scripts/run_local_demo.py
```

Open **http://127.0.0.1:8000**:
- Click **Try demo mode** to jump straight into Ramesh Kumar's two-field sample farm and toggle between a mild night and a frost night.
- Or click **Get started** to walk through the 6-step farmer onboarding flow with your own fields and crops.

---

## AWS Deployment Notes (`ap-south-1`)

Preserves the existing serverless stack: **Lambda**, **DynamoDB** (on-demand), **API Gateway HTTP API**, **EventBridge**, **SNS**, **Amplify** static hosting, optional **Bedrock**, and optional **Polly** (`PollyEnabled=false` by default).

- Deploy only after explicit review: `sam validate --region ap-south-1`, `sam build --region ap-south-1`, `sam deploy --guided`.
- Set `AllowedOrigin` to your Amplify URL in production to tighten CORS.
- `POST /simulate-cold-wave` requires authentication outside `USE_SAMPLE_DATA=true`; public demos use the isolated `/demo/*` routes.
- Limitations documented clearly: browser Web Speech API voice availability depends on the user's device; SMS, WhatsApp, and phone OTP are not active in this version; weather forecasts are regional rather than individual-meter precise.

---

## Cleanup

```powershell
aws s3 rm s3://<VoiceAlertsBucketName> --recursive --region ap-south-1
sam delete --stack-name kisanone-paala-alert --region ap-south-1
```
