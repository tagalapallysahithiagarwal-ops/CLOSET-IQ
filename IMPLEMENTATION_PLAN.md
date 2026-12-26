# CLOSET IQ Upgrade Checklist

## Audit

- [x] Map frontend, backend, dependencies, database tables, API routes, and sample records.
- [x] Confirm the app starts locally: Vite on port 5173 and FastAPI on port 8000.
- [x] Confirm the API currently returns all 15 demo wardrobe pieces.
- [x] Record the current limits: no accounts or data isolation; no learned vision model; deterministic Ask; no live Clothsy key in this environment.
- [x] Preserve the existing sample wardrobe and explainable eight-part purchase score.

## Implementation

- [x] Add cached, optional CLIP image embeddings and garment visual categorization; report metadata fallback explicitly. (Adapter is implemented; runtime and model weights are optional and absent here.)
- [x] Feed image similarity into duplication evidence while keeping visual similarity separate from outfit compatibility.
- [x] Improve purchase explanations and What-If comparisons with concrete modeled outfits and category/occasion changes.
- [x] Improve outfit generation, saved outfit retrieval, and chat retrieval without inventing wardrobe items.
- [x] Add optional backend-only LLM support with deterministic fallback and method labels.
- [x] Add secure accounts, sessions, and user-scoped wardrobe, saved outfits, purchase records, and try-on history while preserving public demo records.
- [x] Review the Clothsy integration against its official contract and verify it with a provider test double. Live generation remains blocked because this workspace has no provider key.
- [x] Improve responsive UI, complete error/empty states, and align README with verified behavior.
- [x] Run backend and frontend checks and exercise important API journeys.

## External service blockers

- `CLOTHSY_API_KEY` is absent from the shell and no local `.env` file is configured. `/api/try-on/status` correctly reports that live generation is unavailable; real results require a user-owned key and credits.
- The optional CLIP runtime and model weights are not installed. Purchase image comparison reports metadata fallback instead of claiming learned vision results.
- `OPENAI_API_KEY` is not configured. Ask Your Closet uses deterministic retrieval and wardrobe rules.
- The Try-on Studio now gives backend-only key setup instructions, a connection recheck, and a direct sign-in action. Its real generation button remains gated until Clothsy reports available credits.

## Audit Notes

- Frontend: React 19, TypeScript, Vite, one main application module, and a custom CSS design system.
- Backend: FastAPI, SQLAlchemy, SQLite by default, Pillow image inspection, a deterministic wardrobe-value engine, and an async Clothsy adapter.
- Existing tables: wardrobe items (15 demo rows), saved outfits, purchase evaluations, and try-on jobs. The current database schema is preserved; schema additions must be safe and additive.
- Existing API areas: health, wardrobe CRUD, image inspection, purchase analysis and What-If, outfit generation and saves, graph, style DNA, Ask, and Clothsy status/start/poll/history.
- Live Clothsy calls need `CLOTHSY_API_KEY`; this workspace has none. Never show a simulated try-on as a real result.
- The current upload files are served from a public static path and the prototype has no account boundary. That must change before the app is presented as multi-user or exposed publicly.
