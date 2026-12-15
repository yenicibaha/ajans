# 🔥 AJANS — Social Media + Adobe Firefly AI Video Content Factory

This module integrates the **Autonomous Social Media & AI Video Orchestration** pipeline (`Strategy ➔ Hook ➔ JSON Storyboard ➔ Adobe Firefly / Veo / FFmpeg Assets ➔ Automated QA ➔ Human Approval ➔ Multi-Platform Publishing`) directly into the AJANS Studio via **Nova (`media`)** and [`engine/media_factory.py`](../engine/media_factory.py).

---

## 🎨 Adobe Firefly Services + Tiered Provider Router

`engine/media_factory.py` implements a resilient **Tiered Router (`T0–T3`)** with a **Circuit Breaker** (`3` failures ➔ `10m` cooldown) and **SHA-256 Idempotency Keys**:

| Stage / Tier | Primary Engine | Fallback Chain | Commercial & Safety Features |
|---|---|---|---|
| **Keyframes & Carousels** | **Adobe Firefly Image 3** (`firefly-api.adobe.io/v3/images/generate`) | `gemini-2.5-flash-image` ➔ `fal-ai/flux/schnell` ➔ Local SVG | **C2PA Content Credentials**, Style Lock |
| **T0 (Draft / Zero-Cost)** | Firefly Keyframe + **FFmpeg Ken Burns (`1080x1920` 9:16)** | Interactive HTML5 9:16 Reel Player | $0–$0.04 per reel |
| **T1 (Standard Social)** | **Adobe Firefly Video (`v3/videos/generate`)** | `fal-ai/minimax/hailuo-02` ➔ `kling-v2` | Async job + exponential backoff polling |
| **T2 (Ad Creative)** | **Adobe Firefly Video + Firefly Reframe v2** | `veo-3.0-fast-generate-001` | Modular `Hook (3s) × Body (12s) × CTA (4s)` |
| **T3 (Hero Launch)** | **Adobe Firefly Video Pro** | `veo-3.0-generate-001` | Full C2PA & SynthID provenance |

---

## ⚙️ Optional Adobe Firefly Credentials (`.env`)

`T0` works out of the box with **zero API keys**. To enable live Adobe Firefly Services calls, add your Adobe Developer Console OAuth credentials to `.env`:

```env
FIREFLY_CLIENT_ID=<YOUR_ADOBE_CLIENT_ID>
FIREFLY_CLIENT_SECRET=<YOUR_ADOBE_CLIENT_SECRET>
MEDIA_DAILY_BUDGET_USD=25
```

---

## 🚀 Usage (Dashboard & CLI)

- **Studio Dashboard (`http://localhost:3333`):** Click **`🔥 Firefly Reel`** (or **`+ New Reel`** in the *Firefly & Video Factory* card) to generate a 9:16 vertical reel, preview it live, and **Approve (`✓`)** or **Reject (`✕`)** it in the Human-in-the-Loop queue.
- **CLI / Leader Dispatch:**
  ```bash
  python3 engine/media_factory.py create "Highlight 1-tap store discovery" tiktok T1
  python3 engine/media_factory.py approve <REEL_ID>
  ```
