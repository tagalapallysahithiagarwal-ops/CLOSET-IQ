# CLOSET IQ LEARN

**Understand. Explore. Empower.**

CLOSET IQ LEARN is an education-first fashion learning platform for ConstructEd 2026. It helps learners understand why colour, fabric, style and occasion choices work, test those ideas in a visual lab, apply them to a wardrobe, and measure how their understanding changes. The existing CLOSET IQ wardrobe tools remain available as a practical learning context. Purchase scores and learning assessment signals use explainable rules; the optional tutor is clearly labeled as configured AI or demonstration mode.

## Product capabilities

- **Learning dashboard:** progress, topic understanding, lessons, focus areas, recorded misconceptions and learning activity. Milestone badges unlock from completed lessons, written assessment reasoning and challenge submissions. Demo learner figures are visibly labeled.
- **Fashion Academy:** eleven short lessons across colour theory, clothing styles, fabric intelligence, occasion styling and sustainable fashion. Each lesson combines an explanation, a visual, practical steps and a knowledge check.
- **AI Fashion Tutor:** answers with a reason, practical example and follow-up check. It uses the configured server-side Responses API when available and curated rule-based explanations otherwise; the active mode is shown in the interface.
- **Visual Learning Lab:** compare colour-wheel relationships and fabric cues, then experiment with wardrobe labels. Results explain their rules and limitations instead of claiming trained image understanding.
- **Knowledge diagnostics:** a five-topic check with a visual colour-palette identification item and an extra focus question when the learner has an assessed growth area. Reports retain answer accuracy, confidence, written rationale, topic signals and misconception labels.
- **Learning challenges:** practical colour, wardrobe capsule, purchasing, occasion and misconception exercises with saved submissions and principle-based feedback.
- **Learning analytics:** topic understanding, assessment history, misconceptions and saved lesson progress. The assessment chart uses Recharts and is built only from recorded attempts.
- **My Closet:** public read-only 15-piece demo wardrobe plus private, account-owned pieces with private image uploads.
- **Outfit Studio:** generate modeled looks by occasion or around a selected item, find looks using low-wear pieces, and save favorites as outfit history.
- **Purchase Intelligence:** an eight-component Wardrobe Value Score with component weights, point contributions, explanations, limitations, duplicate evidence, and a final recommendation.
- **What If:** before/after modeled combinations, occasion coverage, color and category distribution, gaps, and concrete examples from stored wardrobe rows.
- **Try-on Studio:** a real Clothsy API workflow with photo consent, account credit status, asynchronous polling, results, and temporary history. It never fabricates a generated image.
- **Style DNA:** stored color, style, category, and occasion distributions, rule-based compatible pairs, and graph-backed category gaps.
- **Ask Your Closet:** retrieves wardrobe records before answering. It uses deterministic rules by default and can optionally ask a backend-only LLM to phrase a grounded answer.
- **Accounts:** registration, login, logout, scrypt password hashes, HTTP-only session cookies, and user-scoped uploads, wardrobe items, purchase history, saved looks, and try-on history. Demo records are shared and read-only.

## Architecture

```mermaid
flowchart LR
  Browser[React + TypeScript] -->|same-origin /api via Vite proxy| API[FastAPI]
  API --> DB[(SQLAlchemy + SQLite)]
  API --> Value[Explainable value and counterfactual rules]
  API --> Vision[Optional CLIP adapter + cached embeddings]
  API --> Images[Pillow image normalization and color quantization]
  API -->|optional backend key| LLM[OpenAI Responses API]
  API -->|optional backend key| Clothsy[Clothsy AI Try-on API]
```

The frontend uses React 19, TypeScript, Vite, Recharts, Framer Motion, Lucide React, and a custom responsive CSS design system. The API uses Python, FastAPI, SQLAlchemy, Pydantic, Pillow, and HTTPX. SQLite is the default local database. Additive schema updates preserve the existing 15 demo pieces. Learning modules, lesson checks, assessment attempts, tutor messages and challenge submissions share that SQLite store.

## Wardrobe Value Score

Every score is calculated from the candidate fields and wardrobe records. The eight weights remain unchanged:

| Component | Weight | Evidence |
| --- | ---: | --- |
| Visual compatibility | 18% | Color, style, and occasion pairability against complementary categories. If CLIP is enabled, same-category image resemblance is shown separately as duplicate evidence. |
| Colour compatibility | 14% | Explicit color-pair rules with normalized aliases such as denim/blue and gray/grey. |
| Style compatibility | 12% | Agreement between stored style labels. |
| Outfit expansion | 18% | Change in complete category-product counts. |
| Duplication risk | 12% | Same-category/color counts plus same-category CLIP similarity when available. Image resemblance is not treated as outfit compatibility. |
| Occasion versatility | 10% | Candidate occasion tags against the supported occasion set. |
| Wardrobe gap contribution | 8% | Whether a core category is missing or already represented. |
| Utilization fit | 8% | Recorded average wear count compared with the candidate's user-entered expected wears. This is not a wear forecast. |

Every component reports its score, weight, weighted points, and basis. The summary also lists positive contributions, limitations, possible outfit examples, and one of five recommendations: Excellent addition, Good addition, Consider carefully, Low wardrobe value, or Highly repetitive purchase. The app identifies metadata fallback whenever CLIP evidence is unavailable.

## Visual intelligence

`backend/app/services/visual_intelligence.py` provides a lazy CPU-capable `openai/clip-vit-base-patch32` adapter through Hugging Face Transformers. It extracts cached image embeddings and ranks text labels for garment category, pattern, material, style and possible occasion. Upload screens show these as uncalibrated suggestions for the learner to confirm. Image cosine similarity can affect duplicate evidence only; it does not declare that two pieces make a good outfit. Pillow color quantization runs independently and reports dominant image pixels, which may include background pixels.

The base environment in this workspace does not have PyTorch, Transformers, or the model weights installed, so real CLIP inference is **not active here yet**. Until those optional dependencies and weights are available, category, style and occasion tags remain manual and the UI says so. Pillow color quantization is active and independent of CLIP.

To enable CLIP locally:

```bash
cd backend
pip install -r requirements-vision.txt
```

The first image analysis downloads model weights from Hugging Face. The local embedding cache is keyed by image hash and model name in the database; an in-process LRU cache avoids retaining source image bytes. The vision model runs on CPU by default. Keep `CLOSET_IQ_CLIP_MODEL` set to a compatible CLIP model identifier if you change it.

## Accounts and image privacy

The demo wardrobe is available without an account and cannot be edited. Personal records require sign-in. Passwords are stored as salted scrypt hashes; sessions use random tokens stored as hashes in SQLite and sent to the browser in an HTTP-only, SameSite cookie. `COOKIE_SECURE=true` should be set behind HTTPS. Browser writes with an unexpected `Origin` are rejected.

User uploads are reoriented, resized, converted to metadata-free JPEG, and served through an owner-checked route. The app does not log image bytes. Users can delete standalone uploaded purchase photos; deleting a wardrobe piece also removes its unshared photo. A photo attached to a piece must be removed with that piece. Try-on person photos are normalized in memory and are not saved locally.

The adult and photo-rights check is a user attestation before Clothsy processing. The app does not claim to automatically estimate age from an image.

## Clothsy virtual try-on

The integration follows the [official Clothsy API documentation](https://clothsyai.fabricvton.com/docs/api/): check account credits, upload images to `/images`, start an asynchronous `/tryons` job with an idempotency key, and poll its status until it returns a real result URL. Image upload does not use credits; a completed try-on uses one credit. Successful same-user image pairs are reused while the provider result remains valid.

The browser never receives `CLOTHSY_API_KEY`. No valid key is configured in this workspace, so the live generation path has not been tested against a paid Clothsy account and the UI correctly reports that it needs setup. Do not claim a real try-on result until testing with an authorized key.

## Ask Your Closet model option

Ask first selects relevant wardrobe rows and computes a verified answer with deterministic rules. If `OPENAI_API_KEY` is set, the backend can send the question, selected records, and verified answer to the Responses API to phrase it. `store=false` is used, credentials remain server-side, and purchase scores are never generated or changed by the LLM. With no key or a failed provider request, the deterministic answer is returned and the response method identifies the path used. See the [Responses API text guide](https://developers.openai.com/api/docs/guides/text?lang=python).

## Local setup

Requirements: Python 3.11+ and Node.js 20.19+ (or 22.12+).

1. Start the API:

   ```bash
   cd backend
   python -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

2. In a second terminal, start the frontend:

   ```bash
   cd frontend
   npm install
   npm run dev -- --host 127.0.0.1
   ```

3. Open `http://127.0.0.1:5173`. Vite proxies `/api` to the FastAPI server. Health and interactive API docs are available at `http://127.0.0.1:8000/api/health` and `http://127.0.0.1:8000/docs`.

The current SQLite file is `backend/closet_iq.db`. Startup creates missing tables and applies additive per-user columns; it does not delete the sample wardrobe. Avoid deleting the database if you want to keep account and wardrobe records.

## Environment variables

The server reads process environment variables; it does not load `.env` automatically. `.env.example` lists names and defaults. Export values in the backend terminal before starting Uvicorn:

```bash
export CLOTHSY_API_KEY='your_backend_only_key'
export CLOTHSY_BASE_URL='https://api.clothsyai.fabricvton.com/api/v1'
export OPENAI_API_KEY='optional_backend_only_key'
export OPENAI_MODEL='gpt-6.2-sol'
export COOKIE_SECURE='true' # use true when served through HTTPS
```

`OPENAI_BASE_URL` can point to a compatible Responses API endpoint. If `VITE_API_URL` is unset, the frontend uses its same-origin Vite proxy. For a split deployment, set `VITE_API_URL` and configure `CORS_ORIGINS` to the exact frontend origin. Keep authentication and image delivery behind HTTPS and a same-site origin in production.

## Test and build

```bash
cd backend
PYTHONPATH=. pytest -q
cd ../frontend
npm run build
```

Tests cover score weights and explanations, counterfactual examples, model fallback and similarity behavior, API journeys, image validation, accounts and data isolation, private upload access, outfit history, Ask retrieval, and the Clothsy adapter using a provider test double. The Clothsy test double verifies the API contract; it is not a live paid-provider test.

## ConstructEd 2026 learning demo

The learning catalog and a clearly labeled demo learner record are created locally on startup. No external service is needed to teach lessons, run assessments, or use the visual lab.

1. Open **Dashboard** to see the sample learner's topic signals and the lesson selected as a next step.
2. Open **Fashion Academy**, complete a colour theory lesson and answer its check. Progress is stored in SQLite.
3. In **Visual Learning Lab**, compare blue and orange, then change hues and read the hue-distance explanation. Select pieces from the demo closet to run an outfit-label experiment.
4. Ask the **AI Tutor** why a combination works. Without `OPENAI_API_KEY`, the tutor returns labeled rule-based teaching responses and a reasoning check.
5. Complete the **Knowledge Assessment**. It covers all five topics, includes a visual palette-identification item and adds a focus question when saved assessment results show a growth area.
6. Review the knowledge-gap report, answer reasoning, confidence, and recorded misconception. **Analytics** then shows the saved attempt and topic understanding.
7. Try a **Learning Challenge** and inspect its principle-based feedback.
8. Sign in or create an account, then open **My Wardrobe** to upload a clothing image. Pillow extracts pixel colours; confirm garment colour and enter category, style and occasion metadata before saving. The learning lab can then experiment with that item alongside the demo closet.

## Wardrobe extension demo

1. Open the read-only 15-piece sample closet.
2. Show the Outfit Studio by occasion and around a selected piece; save one look after sign-in.
3. Evaluate a candidate in Purchase Intelligence and explain all eight components and their weighted contributions.
4. Open What If to compare actual stored wardrobe examples and supported occasion coverage before and after.
5. Show Style DNA and select graph nodes to reveal rule-based compatible items.
6. Ask about the sample wardrobe; show the deterministic method, or optional LLM-assisted phrasing if configured.
7. Open Try-on Studio. Show the account credit check and consent flow. Generate and present a result only with an authorized live Clothsy key and actual returned image.

## Current limits

- CLIP inference is implemented but optional runtime and weights are not installed in this workspace; image-based scoring uses explicit metadata fallback until enabled.
- Live Clothsy generation requires a valid `CLOTHSY_API_KEY` and available credits. This workspace has no key, so no live result has been verified.
- Accounts have local password/session handling but no email verification, password reset, or account deletion flow. Use HTTPS and a persistent database before a hosted demo.
- Outfit combinations and graph edges are transparent category/color/style/occasion rules. They are possibilities, not guaranteed wearable looks or a learned fashion judgment.
- Weather integration and outfit wear-history learning are not included. The current utilization input is recorded wear count and a user-entered expected-wear estimate.
- The app makes no quantified environmental-impact claims. It reports stored wear counts and wardrobe coverage only.
- No screenshots are committed yet. Capture them from the running app for a final hackathon deck.
