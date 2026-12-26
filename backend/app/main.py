from __future__ import annotations
import os
import re
import uuid
import hashlib
import time
import hmac
import secrets
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from fastapi import FastAPI, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import inspect, or_, text
from sqlalchemy.orm import Session
from .db import Base, SessionLocal, engine
from .models import WardrobeItem, SavedOutfit, PurchaseEvaluation, TryOnJob, User, AuthSession, UploadAsset, LearningModule, LearningLesson, LearningQuestion, LearnerProgress, AssessmentAttempt, TutorMessage, ChallengeSubmission
from .schemas import ItemCreate, Candidate, OutfitSave, AskRequest, AuthRegister, AuthLogin, LessonCompletion, AssessmentSubmission, TutorAsk, LabColorRequest, LabFabricRequest, LabOutfitRequest, ChallengeSubmissionInput
from .services.wardrobe_value_engine import analyze_purchase, category_group, counterfactual, generate_outfits, outfit_count, wardrobe_graph
from .services.image_service import inspect_image, normalize_for_clothsy
from .services.clothsy_client import ClothsyAPIError, ClothsyClient
from .services.visual_intelligence import compare_candidate_image, inspect_visual, runtime_status
from .services.language_model import phrase_wardrobe_answer, llm_configured
from .services.learning import MODULES, QUESTIONS, CHALLENGES, seed_learning_catalog, color_lesson, compare_fabrics, assess_outfit
from .services.tutor import demo_tutor, model_tutor

BASE_DIR = Path(__file__).resolve().parents[1]
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
app = FastAPI(title="CLOSET IQ API", version="1.0.0", description="Wardrobe intelligence API with explainable local scoring.")
ALLOWED_ORIGINS = {origin.strip() for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if origin.strip()}
app.add_middleware(CORSMiddleware, allow_origins=sorted(ALLOWED_ORIGINS), allow_credentials=True, allow_methods=["GET", "POST", "DELETE", "OPTIONS"], allow_headers=["Content-Type", "Accept"])
Base.metadata.create_all(bind=engine)

def ensure_user_scope_columns():
    """Additive migration for existing single-user demo databases."""
    false_literal = "FALSE" if engine.dialect.name == "postgresql" else "0"
    columns_by_table = {
        "wardrobe_items": {"user_id": "INTEGER"},
        "saved_outfits": {"user_id": "INTEGER"},
        "purchase_evaluations": {"user_id": "INTEGER", "is_demo": f"BOOLEAN NOT NULL DEFAULT {false_literal}"},
        "tryon_jobs": {"user_id": "INTEGER"},
    }
    with engine.begin() as connection:
        inspector = inspect(connection)
        for table, additions in columns_by_table.items():
            existing = {column["name"] for column in inspector.get_columns(table)}
            for name, sql_type in additions.items():
                if name not in existing:
                    connection.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {sql_type}'))
            connection.execute(text(f'CREATE INDEX IF NOT EXISTS "ix_{table}_user_id" ON "{table}" ("user_id")'))

ensure_user_scope_columns()
client = ClothsyClient()
SESSION_COOKIE = "closet_iq_session"
SESSION_DAYS = 30

@app.middleware("http")
async def same_site_write_guard(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.cookies.get(SESSION_COOKIE) and origin and origin not in ALLOWED_ORIGINS:
        return JSONResponse(status_code=403, content={"detail": "This request origin is not allowed."})
    return await call_next(request)

def db_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()

def _password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=64)
    return f"scrypt$16384$8$1${salt.hex()}${digest.hex()}"

def _password_matches(password: str, encoded: str) -> bool:
    try:
        scheme, n, r, p, salt_hex, digest_hex = encoded.split("$")
        if scheme != "scrypt": return False
        digest = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex), n=int(n), r=int(r), p=int(p), dklen=len(bytes.fromhex(digest_hex)))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False

def current_user(request: Request, db: Session = Depends(db_session)) -> User | None:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if not raw_token: return None
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    record = db.query(AuthSession).filter(AuthSession.token_hash == token_hash).first()
    if not record: return None
    expires = record.expires_at.replace(tzinfo=UTC) if record.expires_at.tzinfo is None else record.expires_at
    if expires <= datetime.now(UTC):
        db.delete(record); db.commit(); return None
    return db.get(User, record.user_id)

def require_user(user: User | None = Depends(current_user)) -> User:
    if user is None:
        raise HTTPException(401, "Sign in to use personal wardrobe uploads and saved data.")
    return user

def create_session(user: User, response: Response, db: Session):
    raw_token = secrets.token_urlsafe(48)
    expires = datetime.now(UTC).replace(tzinfo=None) + timedelta(days=SESSION_DAYS)
    db.add(AuthSession(token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(), user_id=user.id, expires_at=expires))
    db.commit()
    response.set_cookie(SESSION_COOKIE, raw_token, max_age=SESSION_DAYS * 86400, httponly=True, secure=os.getenv("COOKIE_SECURE", "false").lower() == "true", samesite="lax", path="/")

def public_user(user: User) -> dict:
    return {"id": user.id, "email": user.email, "display_name": user.display_name}

def wardrobe_scope(db: Session, user: User | None):
    query = db.query(WardrobeItem)
    return query.filter(or_(WardrobeItem.is_demo.is_(True), WardrobeItem.user_id == user.id)) if user else query.filter(WardrobeItem.is_demo.is_(True))

def check_owned_image(image_url: str | None, user: User | None, db: Session) -> None:
    if image_url is None: return
    filename = Path(image_url).name if image_url.startswith("/api/uploads/") else ""
    asset = db.query(UploadAsset).filter(UploadAsset.filename == filename).first() if filename else None
    if not user or not asset or asset.user_id != user.id:
        raise HTTPException(403, "Choose an image uploaded to your signed-in account.")

def serialize(item: WardrobeItem) -> dict:
    return {"id": item.id, "name": item.name, "category": item.category, "color": item.color, "style": item.style, "occasions": item.occasions or [], "image_url": item.image_url, "wear_count": item.wear_count, "is_demo": item.is_demo, "created_at": item.created_at.isoformat()}

def stored_image(image_url: str | None) -> bytes | None:
    if not image_url or not image_url.startswith("/api/uploads/"):
        return None
    path = (UPLOAD_DIR / Path(image_url).name).resolve()
    if path.parent != UPLOAD_DIR.resolve() or not path.is_file():
        return None
    try:
        return path.read_bytes()
    except OSError:
        return None

DEMO_ITEMS = [
    ("The white cotton shirt", "shirt", "white", "classic", ["office", "casual", "college", "travel"], 18),
    ("Relaxed blue jeans", "jeans", "denim", "minimal", ["casual", "college", "travel"], 24),
    ("Tailored black trousers", "trousers", "black", "smart casual", ["office", "formal", "party"], 9),
    ("Everyday white sneakers", "sneakers", "white", "minimal", ["casual", "college", "travel"], 30),
    ("Sandstone knit sweater", "sweater", "beige", "classic", ["office", "casual", "seasonal"], 7),
    ("Sculpted navy blazer", "blazer", "navy", "smart casual", ["office", "formal", "party"], 3),
    ("Soft grey tee", "t-shirt", "grey", "minimal", ["casual", "college", "travel"], 14),
    ("Olive utility trousers", "trousers", "green", "streetwear", ["casual", "travel", "college"], 5),
    ("Black leather loafers", "shoes", "black", "classic", ["office", "formal", "party"], 8),
    ("Striped weekend shirt", "shirt", "blue", "classic", ["casual", "travel", "college"], 4),
    ("Chocolate midi skirt", "skirt", "brown", "contemporary", ["office", "party", "casual"], 2),
    ("Cream canvas tote", "bag", "cream", "minimal", ["casual", "college", "travel"], 11),
    ("Charcoal wool coat", "coat", "grey", "classic", ["office", "formal", "seasonal"], 6),
    ("Rust evening top", "top", "red", "contemporary", ["party", "casual"], 1),
    ("Black ankle boots", "boots", "black", "minimal", ["office", "travel", "seasonal"], 4),
]

def seed_demo(db: Session):
    if not db.query(WardrobeItem).filter(WardrobeItem.is_demo.is_(True)).count():
        for name, category, color, style, occasions, wear_count in DEMO_ITEMS:
            db.add(WardrobeItem(name=name, category=category, color=color, style=style, occasions=occasions, wear_count=wear_count, is_demo=True))
        db.commit()
    demo_check = db.query(PurchaseEvaluation).filter(PurchaseEvaluation.name == "The sculpted black jacket").order_by(PurchaseEvaluation.id).first()
    if demo_check:
        demo_check.is_demo = True
        db.commit()
    else:
        candidate = {"name": "The sculpted black jacket", "category": "jacket", "color": "black", "style": "minimal", "occasions": ["office", "casual", "travel"], "expected_wears": 8}
        result = analyze_purchase(candidate, db.query(WardrobeItem).all())
        db.add(PurchaseEvaluation(name=candidate["name"], category=candidate["category"], color=candidate["color"], style=candidate["style"], occasions=candidate["occasions"], score=result["score"], result=result, is_demo=True))
        db.commit()

with SessionLocal() as initial_db:
    seed_demo(initial_db)
    seed_learning_catalog(initial_db)

@app.post("/api/auth/register", status_code=201)
def register(data: AuthRegister, response: Response, db: Session = Depends(db_session)):
    email = data.email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(422, "Enter a valid email address.")
    display_name = data.display_name.strip()
    if not display_name:
        raise HTTPException(422, "Enter a display name.")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(409, "An account with this email already exists.")
    user = User(email=email, display_name=display_name, password_hash=_password_hash(data.password))
    db.add(user); db.commit(); db.refresh(user)
    create_session(user, response, db)
    return {"authenticated": True, "user": public_user(user)}

@app.post("/api/auth/login")
def login(data: AuthLogin, response: Response, db: Session = Depends(db_session)):
    email = data.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if not user or not _password_matches(data.password, user.password_hash):
        raise HTTPException(401, "Email or password is incorrect.")
    create_session(user, response, db)
    return {"authenticated": True, "user": public_user(user)}

@app.post("/api/auth/logout")
def logout(response: Response, request: Request, db: Session = Depends(db_session)):
    raw_token = request.cookies.get(SESSION_COOKIE)
    if raw_token:
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        db.query(AuthSession).filter(AuthSession.token_hash == token_hash).delete(synchronize_session=False)
        db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, secure=os.getenv("COOKIE_SECURE", "false").lower() == "true", samesite="lax")
    return {"authenticated": False, "user": None}

@app.get("/api/auth/me")
def who_am_i(user: User | None = Depends(current_user)):
    return {"authenticated": user is not None, "user": public_user(user) if user else None}

@app.get("/api/health")
def health():
    vision = runtime_status()
    return {"status": "ok", "product": "CLOSET IQ", "features": {"local_image_color_extraction": True, "clip_runtime_installed": vision["runtime_installed"], "clip_model_loaded": vision["loaded"], "llm_configured": llm_configured(), "clothsy_configured": client.configured, "clothsy_docs_verified": True}}

@app.get("/api/wardrobe")
def list_wardrobe(q: str | None = None, category: str | None = None, db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    query = wardrobe_scope(db, user)
    if q:
        query = query.filter(WardrobeItem.name.ilike(f"%{q[:80]}%"))
    if category and category != "all":
        query = query.filter(WardrobeItem.category == category)
    return [serialize(i) for i in query.order_by(WardrobeItem.created_at.desc()).all()]

@app.get("/api/metrics")
def metrics(db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    items = wardrobe_scope(db, user).all()
    graph_data = wardrobe_graph(items)
    versatile_name = graph_data["insights"].get("most_versatile")
    versatile_item = next((item for item in items if item.name == versatile_name), None)
    return {"item_count": len(items), "modeled_outfit_count": outfit_count(items), "underutilized_count": sum(1 for item in items if item.wear_count <= 3), "missing_core_categories": sorted({"tops", "bottoms", "shoes"} - {category_group(item.category) for item in items}), "most_versatile": {"id": versatile_item.id, "name": versatile_item.name, "links": next((node["compatibility_degree"] for node in graph_data["nodes"] if node["id"] == versatile_item.id), 0)} if versatile_item else None, "method": "complete tops × bottoms × shoes or one-piece × shoes combinations, with optional outerwear variants"}

@app.post("/api/wardrobe", status_code=201)
def create_item(data: ItemCreate, db: Session = Depends(db_session), user: User = Depends(require_user)):
    check_owned_image(data.image_url, user, db)
    item = WardrobeItem(**data.model_dump(), is_demo=False, user_id=user.id)
    db.add(item); db.commit(); db.refresh(item)
    return serialize(item)

@app.delete("/api/wardrobe/{item_id}", status_code=204)
def delete_item(item_id: int, db: Session = Depends(db_session), user: User = Depends(require_user)):
    item = db.get(WardrobeItem, item_id)
    if not item or item.user_id != user.id: raise HTTPException(404, "Personal wardrobe item not found")
    image_url = item.image_url
    db.delete(item); db.commit()
    if image_url and image_url.startswith("/api/uploads/"):
        asset = db.query(UploadAsset).filter(UploadAsset.filename == Path(image_url).name, UploadAsset.user_id == user.id).first()
        still_used = db.query(WardrobeItem).filter(WardrobeItem.user_id == user.id, WardrobeItem.image_url == image_url).first()
        if asset and not still_used:
            file_path = (UPLOAD_DIR / asset.filename).resolve()
            if file_path.parent == UPLOAD_DIR.resolve() and file_path.is_file(): file_path.unlink()
            db.delete(asset); db.commit()

@app.post("/api/images/inspect")
async def upload_image(file: UploadFile = File(...), db: Session = Depends(db_session), user: User = Depends(require_user)):
    data = await file.read(8 * 1024 * 1024 + 1)
    if len(data) > 8 * 1024 * 1024: raise HTTPException(413, "Image is larger than 8 MB")
    try:
        details = inspect_image(data)
        stored_data = normalize_for_clothsy(data)
    except Exception:
        raise HTTPException(415, "Please upload a valid JPEG, PNG, or WebP image")
    try:
        visual = inspect_visual(data, db)
        visual_analysis = {
            "available": True,
            "method": "Optional CLIP image-to-text similarity",
            "model": visual["model"],
            "attributes": visual["attributes"],
            "note": "These are uncalibrated model suggestions. Confirm category, style and occasion before saving.",
        }
    except Exception as exc:
        visual_analysis = {
            "available": False,
            "method": "Pillow color quantization; wardrobe labels entered manually",
            "reason": str(exc) if str(exc).startswith("CLIP is unavailable:") else "Optional CLIP suggestions are unavailable.",
        }
    filename = f"{uuid.uuid4().hex}.jpg"
    (UPLOAD_DIR / filename).write_bytes(stored_data)
    db.add(UploadAsset(filename=filename, user_id=user.id)); db.commit()
    return {"image_url": f"/api/uploads/{filename}", **details, "visual_analysis": visual_analysis}

@app.get("/api/uploads/{filename}")
def get_private_upload(filename: str, db: Session = Depends(db_session), user: User = Depends(require_user)):
    safe_name = Path(filename).name
    asset = db.query(UploadAsset).filter(UploadAsset.filename == safe_name, UploadAsset.user_id == user.id).first()
    path = (UPLOAD_DIR / safe_name).resolve()
    if not asset or path.parent != UPLOAD_DIR.resolve() or not path.is_file():
        raise HTTPException(404, "Image not found.")
    return FileResponse(path, headers={"Cache-Control": "private, no-store"})

@app.delete("/api/uploads/{filename}", status_code=204)
def delete_private_upload(filename: str, db: Session = Depends(db_session), user: User = Depends(require_user)):
    safe_name = Path(filename).name
    asset = db.query(UploadAsset).filter(UploadAsset.filename == safe_name, UploadAsset.user_id == user.id).first()
    if not asset: raise HTTPException(404, "Image not found.")
    image_url = f"/api/uploads/{safe_name}"
    if db.query(WardrobeItem).filter(WardrobeItem.user_id == user.id, WardrobeItem.image_url == image_url).first():
        raise HTTPException(409, "This photo is attached to a wardrobe piece. Remove that piece before deleting its image.")
    path = (UPLOAD_DIR / safe_name).resolve()
    if path.parent != UPLOAD_DIR.resolve(): raise HTTPException(400, "Invalid image path.")
    if path.is_file(): path.unlink()
    db.delete(asset); db.commit()

@app.post("/api/purchase/analyze")
def purchase_analyze(candidate: Candidate, db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    check_owned_image(candidate.image_url, user, db)
    wardrobe = wardrobe_scope(db, user).all()
    candidate_data = candidate.model_dump()
    visual = compare_candidate_image(stored_image(candidate.image_url), [{"id": item.id, "name": item.name, "category": item.category, "image": stored_image(item.image_url)} for item in wardrobe], db)
    result = analyze_purchase(candidate_data, wardrobe, visual)
    saved = None
    if user:
        saved = PurchaseEvaluation(name=candidate.name, category=candidate.category, color=candidate.color, style=candidate.style, occasions=candidate.occasions, score=result["score"], result=result, user_id=user.id)
        db.add(saved); db.commit(); db.refresh(saved)
    return {"id": saved.id if saved else None, "candidate": candidate.model_dump(), **result}

@app.get("/api/visual/status")
def visual_status():
    return runtime_status()

@app.post("/api/purchase/what-if")
def purchase_what_if(candidate: Candidate, db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    check_owned_image(candidate.image_url, user, db)
    return counterfactual(candidate.model_dump(), wardrobe_scope(db, user).all())

@app.get("/api/purchase/recent")
def recent_purchases(limit: int = 5, db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    query = db.query(PurchaseEvaluation).filter(or_(PurchaseEvaluation.is_demo.is_(True), PurchaseEvaluation.user_id == user.id)) if user else db.query(PurchaseEvaluation).filter(PurchaseEvaluation.is_demo.is_(True))
    return [{"id": entry.id, "name": entry.name, "score": entry.score, "category": entry.category, "created_at": entry.created_at.isoformat(), "is_demo": entry.is_demo} for entry in query.order_by(PurchaseEvaluation.created_at.desc()).limit(min(max(limit, 1), 10)).all()]

@app.get("/api/outfits")
def outfits(occasion: str = "casual", limit: int = 6, item_id: int | None = None, db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    return generate_outfits(wardrobe_scope(db, user).all(), occasion, min(max(limit, 1), 12), around_item_id=item_id)

@app.post("/api/outfits/save", status_code=201)
def save_outfit(data: OutfitSave, db: Session = Depends(db_session), user: User = Depends(require_user)):
    known = {i.id for i in wardrobe_scope(db, user).filter(WardrobeItem.id.in_(data.item_ids)).all()}
    if known != set(data.item_ids): raise HTTPException(400, "An outfit can only contain items in the wardrobe")
    outfit = SavedOutfit(**data.model_dump(), user_id=user.id)
    db.add(outfit); db.commit(); db.refresh(outfit)
    return {"id": outfit.id, **data.model_dump()}

@app.get("/api/outfits/saved")
def saved_outfits(db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    if not user: return []
    query = db.query(SavedOutfit).filter(SavedOutfit.user_id == user.id)
    return [{"id": o.id, "name": o.name, "item_ids": o.item_ids, "occasion": o.occasion, "score": o.score, "created_at": o.created_at.isoformat()} for o in query.order_by(SavedOutfit.created_at.desc()).all()]

@app.get("/api/graph")
def graph(db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    return wardrobe_graph(wardrobe_scope(db, user).all())

@app.get("/api/style-dna")
def style_dna(db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    items = wardrobe_scope(db, user).all()
    style = Counter(i.style for i in items)
    colors = Counter(i.color for i in items)
    categories = Counter(i.category for i in items)
    occasions = Counter(occasion for item in items for occasion in (item.occasions or []))
    n = max(1, len(items))
    compatibility = wardrobe_graph(items)
    by_id = {item.id: item.name for item in items}
    common_pairs = sorted(compatibility["edges"], key=lambda edge: (-edge["weight"], edge["source"], edge["target"]))[:6]
    core_counts = Counter(category_group(item.category) for item in items)
    return {
        "item_count": len(items),
        "styles": [{"name": k, "count": v, "share": round(v / n * 100)} for k, v in style.most_common()],
        "colors": [{"name": k, "count": v, "share": round(v / n * 100)} for k, v in colors.most_common()],
        "categories": [{"name": k, "count": v, "share": round(v / n * 100)} for k, v in categories.most_common()],
        "occasions": [{"name": k, "count": v, "share": round(v / max(1, sum(occasions.values())) * 100)} for k, v in occasions.most_common()],
        "compatible_combinations": [{"items": [by_id.get(edge["source"]), by_id.get(edge["target"])], "weight": edge["weight"], "signals": edge["signals"]} for edge in common_pairs],
        "underrepresented_categories": [group for group in ("tops", "bottoms", "shoes", "outerwear", "one-piece") if core_counts[group] == 1],
        "missing_core_categories": [group for group in ("tops", "bottoms", "shoes") if core_counts[group] == 0],
        "diversity": {"distinct_colors": len(colors), "distinct_categories": len(categories), "distinct_styles": len(style), "distinct_occasions": len(occasions)},
        "profile": style.most_common(1)[0][0] if style else "Not enough wardrobe data",
        "basis": "Style, color, category and occasion shares are counts from stored wardrobe labels. Pairings are rule-based graph edges; they are modeled possibilities, not user-validated outfits.",
    }

@app.post("/api/ask")
async def ask(data: AskRequest, db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    items = wardrobe_scope(db, user).all()
    q = data.question.lower()
    suggestion_count = 0
    names = [i.name for i in items]
    if not items: return {"answer": "Your closet is empty. Add some clothes and I can suggest combinations using what you own.", "source_item_ids": [], "method": "wardrobe retrieval"}
    def referenced_item(question: str):
        tokens = set(re.findall(r"[a-z]+", question.lower()))
        ignored = {"the", "what", "should", "wear", "create", "outfit", "using", "with", "from", "my", "which", "clothing", "items", "match", "matches", "pair", "pairing", "show", "five", "four", "three", "two", "one", "tomorrow", "today", "for", "trip", "travel", "please", "can", "you"}
        ranked = []
        for item in items:
            terms = {term for term in re.findall(r"[a-z]+", item.name.lower()) if len(term) > 2 and term not in ignored}
            overlap = len(terms & tokens)
            if overlap:
                ranked.append((overlap, len(terms & tokens) / max(1, len(terms)), item))
        return max(ranked, key=lambda record: (record[0], record[1]))[2] if ranked else None
    if any(term in q for term in ["outfit", "wear", "create", "trip"]):
        occasion = next((o for o in ["college", "office", "travel", "party", "casual", "formal", "seasonal"] if o in q), "travel" if "trip" in q else "casual")
        requested = re.search(r"\b(\d+)\b", q)
        number_words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
        word_count = next((count for word, count in number_words.items() if re.search(rf"\b{word}\b", q)), None)
        limit = min(12, max(1, int(requested.group(1)))) if requested else (word_count or 3)
        picks = generate_outfits(items, occasion, limit)
        target = referenced_item(q) if any(phrase in q for phrase in ["using my", "with my", "wearing my", "from my"]) else None
        if target and category_group(target.category) in {"tops", "bottoms", "shoes"}:
            picks = [pick for pick in picks if target.id in pick["item_ids"]]
        suggestion_count = len(picks)
        answer = "Here are combinations from your closet: " + "; ".join(" + ".join(p["items"]) for p in picks) if picks else "I need at least one top, bottom and pair of shoes in the closet to build a complete outfit."
        if target and not picks:
            answer = f"I found {target.name}, but no complete {occasion} combination can be built around it from the currently tagged tops, bottoms and shoes."
        ids = [id for p in picks for id in p["item_ids"]]
    elif "versatile" in q or "most compatible" in q:
        graph_data = wardrobe_graph(items)
        item_id = graph_data["insights"].get("most_versatile")
        chosen = next((item for item in items if item.name == item_id), None)
        edges = [edge for edge in graph_data["edges"] if chosen and chosen.id in {edge["source"], edge["target"]}]
        linked = [item for item in items if chosen and item.id in {edge["target"] if edge["source"] == chosen.id else edge["source"] for edge in edges}]
        answer = (f"{chosen.name} has the most rule-based compatibility links in your closet ({len(edges)}). It links to " + ", ".join(item.name for item in linked[:5]) + ". This is a metadata-based modeled result, not a wear-history statistic.") if chosen else "No wardrobe item currently passes enough compatibility rules to be ranked as most versatile."
        ids = ([chosen.id] if chosen else []) + [item.id for item in linked[:5]]
    elif ("similar" in q or "too many" in q or "how many" in q) and any(word in q for word in ["shirt", "top", "trouser", "jean", "skirt", "shoe", "jacket", "coat", "blazer", "dress", "bag"]):
        category_words = {"shirt": {"shirt", "t-shirt", "blouse"}, "top": {"top", "shirt", "t-shirt", "blouse", "sweater"}, "trouser": {"trousers", "jeans", "skirt", "shorts"}, "jean": {"jeans"}, "skirt": {"skirt"}, "shoe": {"shoes", "sneakers", "boots", "heels"}, "jacket": {"jacket", "coat", "blazer"}, "coat": {"coat"}, "blazer": {"blazer"}, "dress": {"dress", "jumpsuit"}, "bag": {"bag"}}
        asked = next(word for word in ["shirt", "top", "trouser", "jean", "skirt", "shoe", "jacket", "coat", "blazer", "dress", "bag"] if word in q)
        allowed = category_words[asked]
        group_items = [item for item in items if item.category.lower() in allowed]
        color_counts = Counter(item.color.lower() for item in group_items)
        repeated_colors = [color for color, count in color_counts.items() if count > 1]
        answer = f"You have {len(group_items)} recorded {asked} piece(s): " + ", ".join(item.name for item in group_items[:8]) + "."
        if repeated_colors:
            answer += " Same-color repeats in this category: " + ", ".join(f"{color} ({color_counts[color]})" for color in repeated_colors) + ". Similarity is judged from stored category and color labels; there is no CLIP evidence unless garment photos and model weights are available."
        else:
            answer += " No repeated color labels were found within this category. This is metadata comparison, not learned image similarity."
        ids = [item.id for item in group_items[:8]]
    elif any(phrase in q for phrase in ["what should i buy", "what to buy", "buy next", "what do i need"]):
        group_counts = Counter(category_group(item.category) for item in items)
        gaps = [group for group in ("tops", "bottoms", "shoes", "outerwear", "one-piece") if group_counts[group] == 0]
        scarce = [group for group in ("tops", "bottoms", "shoes", "outerwear", "one-piece") if group_counts[group] == 1]
        answer = ("The core category gaps in your wardrobe are " + ", ".join(gaps) + "." if gaps else "Your core outfit categories are represented.")
        if scarce: answer += " The least represented groups are " + ", ".join(scarce) + ". These are wardrobe counts, not a claim about what you should buy; compare a specific item in Purchase Intelligence."
        else: answer += " Compare a specific candidate in Purchase Intelligence before deciding what to buy."
        ids = [item.id for item in items if category_group(item.category) in set(gaps + scarce)][:8]
    elif "match" in q or "pair" in q:
        found = referenced_item(q) or next((i for i in items if i.color.lower() in q), None)
        connected_ids = set()
        if found:
            for edge in wardrobe_graph(items)["edges"]:
                if edge["source"] == found.id: connected_ids.add(edge["target"])
                if edge["target"] == found.id: connected_ids.add(edge["source"])
        candidates = [i for i in items if i.id in connected_ids]
        answer = (f"For {found.name}, try " + ", ".join(i.name for i in candidates[:4]) + ". These are actual wardrobe pieces; choose the occasion and I can narrow the combinations.") if found and candidates else "Tell me the name or color of an item from your closet, and I’ll find real matches."
        ids = [found.id] + [i.id for i in candidates[:4]] if found else []
    elif "rarely" in q or "underused" in q or "reuse" in q:
        low = [i for i in items if i.wear_count <= 3]
        answer = "These pieces have the lowest recorded wear counts: " + ", ".join(f"{i.name} ({i.wear_count} wears)" for i in low[:5]) if low else "Your closet items have no low-wear entries right now."
        ids = [i.id for i in low[:5]]
    elif "jacket" in q or "purchase" in q or "buy" in q or "need another" in q:
        jackets = [i for i in items if any(k in i.category.lower() for k in ["jacket", "coat", "blazer", "outerwear"])]
        answer = f"Your closet has {len(jackets)} jacket, coat or blazer item(s): " + ", ".join(i.name for i in jackets) + ". To assess another purchase accurately, enter its color and category in Purchase Intelligence." if jackets else "Your closet has no jacket, coat or blazer recorded. An outer layer could fill a category gap; use Purchase Intelligence to compare a specific item."
        ids = [i.id for i in jackets]
    else:
        answer = f"I found {len(items)} real pieces in your closet, including {', '.join(names[:5])}. Ask for an occasion outfit, item matches, low-wear pieces, or a purchase check."
        ids = [i.id for i in items[:5]]
    retrieved = [item for item in items if item.id in set(ids)]
    assisted = await phrase_wardrobe_answer(data.question, answer, [serialize(item) for item in retrieved])
    return {"answer": assisted or answer, "source_item_ids": ids, "suggestion_count": suggestion_count, "method": "LLM-assisted phrasing grounded in retrieved wardrobe records" if assisted else "deterministic wardrobe retrieval and outfit rules"}

def clothsy_message(code: str, fallback: str) -> str:
    messages = {
        "NOT_CONFIGURED": "Add CLOTHSY_API_KEY to the backend environment and restart the API.",
        "INVALID_API_KEY": "Clothsy rejected the API key. Check CLOTHSY_API_KEY in the backend environment.",
        "INSUFFICIENT_CREDITS": "The Clothsy account has no try-on credits left.",
        "PERSON_PHOTO_REJECTED": "Use a clear photo showing one adult, ideally full-length and facing the camera.",
        "GARMENT_REJECTED": "Clothsy could not use this garment image. Try a clear, single-item photo.",
        "IMAGE_REJECTED": "Clothsy could not use one of these images. Try a clearer JPEG or PNG.",
        "IMAGE_DOWNLOAD_FAILED": "Clothsy could not retrieve the garment image. Upload the image file directly.",
        "RATE_LIMITED": "Clothsy is rate-limiting requests. Wait briefly and try again.",
        "UNAVAILABLE": "Clothsy is temporarily unavailable. Try again shortly.",
        "START_FAILED": "Clothsy could not start this try-on. No credit was used; retry with the same request.",
    }
    return messages.get(code, fallback)

@app.get("/api/try-on/status")
async def try_on_status():
    if not client.configured:
        return {"available": False, "configured": False, "api_valid": False, "docs_verified": True, "credits": None, "message": clothsy_message("NOT_CONFIGURED", "")}
    try:
        account = await client.account()
        credits = int(account.get("credits", 0))
        return {"available": credits > 0, "configured": True, "api_valid": True, "docs_verified": True, "credits": credits, "message": f"Clothsy is connected · {credits} credits available" if credits else clothsy_message("INSUFFICIENT_CREDITS", "")}
    except ClothsyAPIError as exc:
        return {"available": False, "configured": True, "api_valid": False, "docs_verified": True, "credits": None, "code": exc.code, "message": clothsy_message(exc.code, str(exc))}
    except Exception:
        return {"available": False, "configured": True, "api_valid": False, "docs_verified": True, "credits": None, "message": "Could not reach Clothsy. Check server network access and try again."}

@app.post("/api/try-on", status_code=202)
async def try_on(
    person: UploadFile = File(...),
    garment: UploadFile | None = File(None),
    garment_item_id: int | None = Form(None),
    title: str = Form(""),
    consent: bool = Form(False),
    idempotency_key: str = Form(...),
    db: Session = Depends(db_session),
    user: User = Depends(require_user),
):
    if not client.configured:
        raise HTTPException(503, clothsy_message("NOT_CONFIGURED", ""))
    if not consent:
        raise HTTPException(403, "Confirm that the person is an adult and has consented before uploading either photo.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", idempotency_key):
        raise HTTPException(400, "The try-on request key must be 8–128 letters, digits, underscores or hyphens.")
    if garment is not None and garment_item_id is not None:
        raise HTTPException(400, "Choose an uploaded garment or an existing closet photo, not both.")
    existing = db.query(TryOnJob).filter(TryOnJob.idempotency_key == idempotency_key, TryOnJob.user_id == user.id).first()
    if existing and existing.remote_id:
        return {"id": existing.remote_id, "status": existing.status, "cache_hit": False, "title": existing.title}
    person_source = await person.read(16 * 1024 * 1024 + 1)
    if len(person_source) > 16 * 1024 * 1024:
        raise HTTPException(413, "The person photo is larger than 16 MB. Choose a smaller image.")
    if garment is not None:
        garment_source = await garment.read(16 * 1024 * 1024 + 1)
        garment_title = title.strip() or Path(garment.filename or "garment").stem.replace("_", " ")
    elif garment_item_id is not None:
        item = db.get(WardrobeItem, garment_item_id)
        if not item or item.user_id != user.id or not item.image_url or not item.image_url.startswith("/api/uploads/"):
            raise HTTPException(400, "Choose a closet item with an uploaded garment photo, or upload a new garment photo.")
        image_path = (UPLOAD_DIR / Path(item.image_url).name).resolve()
        if image_path.parent != UPLOAD_DIR.resolve() or not image_path.is_file():
            raise HTTPException(400, "The selected closet photo is no longer available. Upload it again.")
        garment_source = image_path.read_bytes()
        garment_title = title.strip() or item.name
    else:
        raise HTTPException(400, "Upload a garment photo or choose a closet piece with an uploaded photo.")
    if len(garment_source) > 16 * 1024 * 1024:
        raise HTTPException(413, "The garment photo is larger than 16 MB. Choose a smaller image.")
    try:
        person_bytes = normalize_for_clothsy(person_source)
        garment_bytes = normalize_for_clothsy(garment_source)
    except Exception as exc:
        raise HTTPException(415, "Both photos must be valid image files that can be converted to JPEG.") from exc
    garment_title = garment_title[:120] or "Wardrobe garment"
    cache_key = hashlib.sha256(person_bytes + b"\0" + garment_bytes + b"\0" + garment_title.encode("utf-8")).hexdigest()
    cached = db.query(TryOnJob).filter(TryOnJob.user_id == user.id, TryOnJob.cache_key == cache_key, TryOnJob.status == "success", TryOnJob.cache_expires_at > time.time()).order_by(TryOnJob.id.desc()).first()
    if cached:
        return {"id": cached.remote_id, "status": "success", "resultUrl": cached.result_url, "cache_hit": True, "title": cached.title}
    try:
        result = await client.start_tryon(person_bytes, garment_bytes, garment_title, idempotency_key)
    except ClothsyAPIError as exc:
        raise HTTPException(exc.status, clothsy_message(exc.code, str(exc)))
    except Exception as exc:
        raise HTTPException(502, "Could not reach Clothsy to start the try-on. Retry with the same request key.") from exc
    job = existing or TryOnJob(remote_id=result["id"], idempotency_key=idempotency_key, cache_key=cache_key, title=garment_title, status=result.get("status", "pending"), user_id=user.id)
    job.remote_id = result["id"]
    job.cache_key = cache_key
    job.title = garment_title
    job.status = result.get("status", "pending")
    db.add(job); db.commit()
    if job.status == "success" and result.get("resultUrl"):
        job.result_url = result["resultUrl"]
        job.cache_expires_at = time.time() + 23 * 60 * 60
        db.commit()
    return {"id": job.remote_id, "status": job.status, "pollUrl": result.get("pollUrl"), "resultUrl": job.result_url, "cache_hit": False, "title": job.title}

@app.get("/api/try-on/{tryon_id}")
async def get_try_on(tryon_id: str, db: Session = Depends(db_session), user: User = Depends(require_user)):
    job = db.query(TryOnJob).filter(TryOnJob.remote_id == tryon_id, TryOnJob.user_id == user.id).first()
    if not job:
        raise HTTPException(404, "Try-on job not found in this CLOSET IQ session.")
    if job.status in {"success", "failed"}:
        return {"id": job.remote_id, "status": job.status, "resultUrl": job.result_url, "message": job.message, "title": job.title}
    try:
        result = await client.get_tryon(job.remote_id)
    except ClothsyAPIError as exc:
        raise HTTPException(exc.status, clothsy_message(exc.code, str(exc)))
    except Exception as exc:
        raise HTTPException(502, "Could not reach Clothsy to check this try-on. It is safe to retry the status check.") from exc
    job.status = result.get("status", job.status)
    job.result_url = result.get("resultUrl")
    job.message = result.get("message")
    if job.status == "success" and job.result_url:
        job.cache_expires_at = time.time() + 23 * 60 * 60
    db.commit()
    return {"id": job.remote_id, "status": job.status, "resultUrl": job.result_url, "message": job.message, "title": job.title}

@app.get("/api/try-ons/history")
def try_on_history(db: Session = Depends(db_session), user: User = Depends(require_user)):
    now = time.time()
    jobs = db.query(TryOnJob).filter(TryOnJob.user_id == user.id, TryOnJob.status == "success", TryOnJob.cache_expires_at > now).order_by(TryOnJob.id.desc()).limit(12).all()
    return [{"id": job.remote_id, "title": job.title, "resultUrl": job.result_url, "created_at": job.created_at.isoformat(), "expires_at": job.cache_expires_at} for job in jobs]


# CLOSET IQ LEARN: educational records share the existing wardrobe account and SQLite store.
def learner_key(user: User | None) -> str:
    return f"user:{user.id}" if user else "demo"


def seed_demo_learning(db: Session) -> None:
    if db.query(LearnerProgress).filter(LearnerProgress.learner_key == "demo").first():
        return
    for lesson_id, understanding in (("colour-wheel", 85), ("style-language", 78), ("sustainability-lifecycle", 70)):
        db.add(LearnerProgress(learner_key="demo", lesson_id=lesson_id, completed=True, understanding=understanding))
    sample = []
    topic_scores = {"Colour theory": 85, "Clothing styles": 78, "Fabric knowledge": 45, "Occasion styling": 70, "Sustainable fashion": 70}
    sample_ids = {"q-colour-visual-palette", "q-style-signals", "q-fabric-care", "q-occasion-context", "q-sustainable-use"}
    for q in (question for question in QUESTIONS if question["id"] in sample_ids):
        chosen = q["correct_index"] if q["topic"] != "Fabric knowledge" else 1
        sample.append({"question_id": q["id"], "topic": q["topic"], "answer_index": chosen, "correct": chosen == q["correct_index"], "confidence": 3, "rationale": "I compared the garment properties and the situation.", "misconception": None if chosen == q["correct_index"] else q["misconception"], "reasoning_strength": 70 if chosen == q["correct_index"] else 20})
    db.add(AssessmentAttempt(learner_key="demo", score=80, understanding=73, topic_scores=topic_scores, responses=sample, misconceptions=["Fibre name gives all care instructions"]))
    db.commit()


def topic_understanding(db: Session, key: str) -> dict[str, int | None]:
    attempts = db.query(AssessmentAttempt).filter(AssessmentAttempt.learner_key == key).order_by(AssessmentAttempt.id.desc()).limit(5).all()
    if not attempts:
        return {q["topic"]: None for q in QUESTIONS}
    topics = dict.fromkeys(q["topic"] for q in QUESTIONS)
    for topic in topics:
        values = [attempt.topic_scores.get(topic) for attempt in attempts if attempt.topic_scores.get(topic) is not None]
        topics[topic] = round(sum(values) / len(values)) if values else None
    return topics


@app.get("/api/learn/overview")
def learn_overview(db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    key = learner_key(user)
    if key == "demo":
        seed_demo_learning(db)
    modules = db.query(LearningModule).order_by(LearningModule.order_index).all()
    lessons = db.query(LearningLesson).order_by(LearningLesson.order_index).all()
    progress = {p.lesson_id: p for p in db.query(LearnerProgress).filter(LearnerProgress.learner_key == key).all()}
    grouped = []
    for module in modules:
        module_lessons = [lesson for lesson in lessons if lesson.module_id == module.id]
        grouped.append({"id": module.id, "title": module.title, "description": module.description, "principle": module.principle, "lessons": [{"id": lesson.id, "title": lesson.title, "minutes": lesson.minutes, "completed": progress.get(lesson.id).completed if progress.get(lesson.id) else False, "understanding": progress.get(lesson.id).understanding if progress.get(lesson.id) else None} for lesson in module_lessons]})
    attempts = db.query(AssessmentAttempt).filter(AssessmentAttempt.learner_key == key).order_by(AssessmentAttempt.id.desc()).limit(8).all()
    topic_scores = topic_understanding(db, key)
    gaps = [{"topic": topic, "understanding": score, "priority": "Focus next" if score is not None and score < 60 else "Strengthen" if score is not None and score < 80 else "On track" if score is not None else "Not assessed"} for topic, score in topic_scores.items()]
    misconception_counts = Counter(
        response.get("misconception")
        for attempt in attempts
        for response in attempt.responses
        if response.get("misconception")
    )
    misconception_signals = [
        {"label": label, "occurrences": count}
        for label, count in misconception_counts.most_common(5)
    ]
    misconceptions = [signal["label"] for signal in misconception_signals]
    activity_dates = {p.updated_at.date() for p in progress.values()}
    activity_dates.update(
        created_at.date()
        for (created_at,) in db.query(AssessmentAttempt.created_at).filter(AssessmentAttempt.learner_key == key).all()
    )
    today = datetime.now(UTC).date()
    streak_day = today if today in activity_dates else today - timedelta(days=1)
    current_streak = 0
    while streak_day in activity_dates:
        current_streak += 1
        streak_day -= timedelta(days=1)
    recent = [{"id": attempt.id, "score": attempt.score, "understanding": attempt.understanding, "created_at": attempt.created_at.isoformat(), "topic_scores": attempt.topic_scores} for attempt in attempts]
    completed_count = sum(1 for p in progress.values() if p.completed)
    completed_module_ids = {lesson.module_id for lesson in lessons if progress.get(lesson.id) and progress[lesson.id].completed}
    challenge_count = db.query(ChallengeSubmission).filter(ChallengeSubmission.learner_key == key).count()
    has_reasoned_answer = any(
        response.get("rationale", "").strip()
        for attempt in attempts
        for response in attempt.responses
    )
    achievements = [
        {"id": "first-insight", "title": "First insight", "description": "Pass a lesson knowledge check.", "earned": completed_count >= 1},
        {"id": "foundation-explorer", "title": "Foundation explorer", "description": "Complete a lesson in all five foundations.", "earned": len(completed_module_ids) == len(modules)},
        {"id": "reasoned-learner", "title": "Reasoned learner", "description": "Record your reasoning in an assessment.", "earned": has_reasoned_answer},
        {"id": "applied-learner", "title": "Applied learner", "description": "Submit a practical learning challenge.", "earned": challenge_count > 0},
    ]
    assessed = [score for score in topic_scores.values() if score is not None]
    return {"learner_name": user.display_name if user else "Demo learner", "sample_data": key == "demo", "modules": grouped, "completed_lessons": completed_count, "lesson_count": len(lessons), "completion_percent": round(completed_count / len(lessons) * 100) if lessons else 0, "overall_understanding": round(sum(assessed) / len(assessed)) if assessed else None, "topic_scores": topic_scores, "knowledge_gaps": gaps, "misconceptions": misconceptions, "misconception_signals": misconception_signals, "current_streak": current_streak, "recent_assessments": recent, "assessment_count": len(attempts), "achievements": achievements}


@app.get("/api/learn/lessons/{lesson_id}")
def get_learning_lesson(lesson_id: str, db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    lesson = db.get(LearningLesson, lesson_id)
    if not lesson:
        raise HTTPException(404, "Lesson not found.")
    module = db.get(LearningModule, lesson.module_id)
    completion = db.query(LearnerProgress).filter(LearnerProgress.learner_key == learner_key(user), LearnerProgress.lesson_id == lesson_id).first()
    return {"id": lesson.id, "title": lesson.title, "minutes": lesson.minutes, "module": module.title if module else "Fashion fundamentals", "content": lesson.content, "completed": bool(completion and completion.completed), "understanding": completion.understanding if completion else None}


@app.post("/api/learn/lessons/{lesson_id}/complete")
def complete_learning_lesson(lesson_id: str, data: LessonCompletion, db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    lesson = db.get(LearningLesson, lesson_id)
    if not lesson:
        raise HTTPException(404, "Lesson not found.")
    check = lesson.content.get("check", {})
    if data.answer_index >= len(check.get("choices", [])):
        raise HTTPException(422, "Choose one of the lesson answers.")
    correct = data.answer_index == check.get("answer")
    understanding = 70 + data.confidence * 4 if correct else 25 + data.confidence * 3
    key = learner_key(user)
    record = db.query(LearnerProgress).filter(LearnerProgress.learner_key == key, LearnerProgress.lesson_id == lesson_id).first()
    if not record:
        record = LearnerProgress(learner_key=key, lesson_id=lesson_id)
        db.add(record)
    record.completed = correct
    record.understanding = min(100, understanding)
    db.commit()
    return {"correct": correct, "understanding": record.understanding, "explanation": check.get("why", "Review the example and try once more."), "completed": record.completed}


@app.get("/api/learn/assessment")
def get_learning_assessment(db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    scores = topic_understanding(db, learner_key(user))
    weakest = min(((score, topic) for topic, score in scores.items() if score is not None), default=(None, None))[1]
    visual_question = next(q for q in QUESTIONS if q["id"] == "q-colour-visual-palette")
    topics = dict.fromkeys(question["topic"] for question in QUESTIONS)
    selected = []
    for topic in topics:
        topic_questions = [question for question in QUESTIONS if question["topic"] == topic]
        selected.append(visual_question if topic == "Colour theory" else topic_questions[0])
    if weakest:
        focus_question = next((question for question in QUESTIONS if question["topic"] == weakest and question not in selected), None)
        if focus_question:
            selected.insert(0, focus_question)
    palette_options = [
        {"colors": ["#537a9b", "#4c8e86", "#747c62"], "description": "Blue, blue-green and green"},
        {"colors": ["#537a9b", "#d47745", "#ad6253"], "description": "Blue, orange and rust"},
        {"colors": ["#806894", "#ddb959", "#537a9b"], "description": "Purple, yellow and blue"},
    ]
    return {
        "adaptive_focus": weakest,
        "questions": [
            {
                "id": q["id"],
                "topic": q["topic"],
                "prompt": q["prompt"],
                "options": q["options"],
                "difficulty": q["difficulty"],
                **({"visual_options": palette_options} if q["id"] == "q-colour-visual-palette" else {}),
            }
            for q in selected
        ],
    }


@app.post("/api/learn/assessment")
def submit_learning_assessment(data: AssessmentSubmission, db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    question_map = {q.id: q for q in db.query(LearningQuestion).all()}
    if len({r.question_id for r in data.responses}) != len(data.responses):
        raise HTTPException(422, "Each assessment question can only be answered once.")
    results = []
    by_topic: dict[str, list[int]] = {}
    correct_count = 0
    misconceptions = []
    for response in data.responses:
        question = question_map.get(response.question_id)
        if not question:
            raise HTTPException(422, "One of the assessment questions is no longer available.")
        if response.answer_index >= len(question.options):
            raise HTTPException(422, "Choose one of the listed answer options.")
        correct = response.answer_index == question.correct_index
        rationale_words = [word for word in re.findall(r"[a-zA-Z]{3,}", response.rationale.lower())]
        reasoning_strength = min(100, 20 + len(rationale_words) * 5) if correct else min(50, len(rationale_words) * 4)
        score = (70 if correct else 0) + round(reasoning_strength * 0.3) + (10 if correct and response.confidence <= 3 else 0)
        by_topic.setdefault(question.topic, []).append(score)
        correct_count += int(correct)
        misconception = None if correct else question.misconception
        if misconception and misconception not in misconceptions:
            misconceptions.append(misconception)
        results.append({"question_id": question.id, "topic": question.topic, "prompt": question.prompt, "answer_index": response.answer_index, "correct_index": question.correct_index, "correct": correct, "confidence": response.confidence, "rationale": response.rationale, "explanation": question.explanation, "misconception": misconception, "reasoning_strength": reasoning_strength})
    topic_scores = {topic: round(sum(values) / len(values)) for topic, values in by_topic.items()}
    raw_score = round(correct_count / len(results) * 100) if results else 0
    understanding = round(sum(topic_scores.values()) / len(topic_scores)) if topic_scores else 0
    attempt = AssessmentAttempt(learner_key=learner_key(user), score=raw_score, understanding=understanding, topic_scores=topic_scores, responses=results, misconceptions=misconceptions)
    db.add(attempt)
    db.commit(); db.refresh(attempt)
    history = db.query(AssessmentAttempt).filter(AssessmentAttempt.learner_key == learner_key(user)).order_by(AssessmentAttempt.id.desc()).limit(12).all()
    repeated = []
    for item in history:
        for response in item.responses:
            label = response.get("misconception")
            if label:
                repeated.append(label)
    repeated_counts = Counter(repeated)
    repeated = [label for label, _ in repeated_counts.most_common(5)]
    return {"id": attempt.id, "score": raw_score, "understanding": understanding, "topic_scores": topic_scores, "responses": results, "knowledge_gaps": [{"topic": topic, "understanding": score, "priority": "Focus next" if score < 60 else "Strengthen" if score < 80 else "On track"} for topic, score in topic_scores.items()], "misconceptions": repeated, "improvement_note": "This score combines selected answer accuracy and the reasoning detail recorded in your explanation. Confidence is logged for reflection; it does not change correctness."}


@app.post("/api/learn/tutor")
async def ask_learning_tutor(data: TutorAsk, db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    key = learner_key(user)
    scores = topic_understanding(db, key)
    weak_topic = min(((score, topic) for topic, score in scores.items() if score is not None), default=(None, None))[1]
    misconception = None
    attempts = db.query(AssessmentAttempt).filter(AssessmentAttempt.learner_key == key).order_by(AssessmentAttempt.id.desc()).limit(3).all()
    for attempt in attempts:
        if attempt.misconceptions:
            misconception = attempt.misconceptions[0]
            break
    context = {"topic_understanding": scores, "focus_topic": weak_topic, "misconception_to_revisit": misconception}
    answer = await model_tutor(data.question, context)
    method = "OpenAI Responses API tutor" if answer and all(k in answer for k in ("answer", "follow_up", "check_question")) else "Rule-based educational demo tutor"
    if method != "OpenAI Responses API tutor":
        answer = demo_tutor(data.question, weak_topic, misconception)
    db.add(TutorMessage(learner_key=key, role="user", content=data.question, method=method))
    db.add(TutorMessage(learner_key=key, role="assistant", content=answer["answer"], method=method))
    db.commit()
    return {**answer, "method": method, "adapted_focus": weak_topic, "mode": "configured AI" if method.startswith("OpenAI") else "demonstration mode"}


@app.get("/api/learn/tutor/history")
def tutor_history(db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    messages = db.query(TutorMessage).filter(TutorMessage.learner_key == learner_key(user)).order_by(TutorMessage.id.desc()).limit(30).all()
    messages.reverse()
    return [{"role": message.role, "text": message.content, "method": message.method} for message in messages]


@app.post("/api/learn/lab/color")
def color_lab(data: LabColorRequest):
    try:
        return color_lesson(data.first, data.second)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/learn/lab/fabric")
def fabric_lab(data: LabFabricRequest):
    try:
        return compare_fabrics(data.first, data.second)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/learn/lab/outfit")
def outfit_lab(data: LabOutfitRequest, db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    if len(set(data.item_ids)) != len(data.item_ids):
        raise HTTPException(422, "Choose each wardrobe item once.")
    items = wardrobe_scope(db, user).filter(WardrobeItem.id.in_(data.item_ids)).all()
    if len(items) != len(data.item_ids):
        raise HTTPException(404, "One or more wardrobe pieces are unavailable.")
    return assess_outfit([serialize(item) for item in items])


@app.get("/api/learn/challenges")
def learning_challenges(db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    key = learner_key(user)
    attempts = db.query(ChallengeSubmission).filter(ChallengeSubmission.learner_key == key).order_by(ChallengeSubmission.id.desc()).all()
    completed = {attempt.challenge_id for attempt in attempts}
    return {"challenges": [{k: value for k, value in challenge.items() if k != "answer"} | {"completed": challenge["id"] in completed} for challenge in CHALLENGES], "recent": [{"id": item.id, "challenge_id": item.challenge_id, "score": item.score, "feedback": item.feedback, "created_at": item.created_at.isoformat()} for item in attempts[:5]]}


@app.post("/api/learn/challenges/{challenge_id}")
def submit_learning_challenge(challenge_id: str, data: ChallengeSubmissionInput, db: Session = Depends(db_session), user: User | None = Depends(current_user)):
    challenge = next((item for item in CHALLENGES if item["id"] == challenge_id), None)
    if not challenge:
        raise HTTPException(404, "Challenge not found.")
    selected = []
    if data.item_ids:
        if len(set(data.item_ids)) != len(data.item_ids):
            raise HTTPException(422, "Choose each wardrobe piece once.")
        selected = wardrobe_scope(db, user).filter(WardrobeItem.id.in_(data.item_ids)).all()
        if len(selected) != len(data.item_ids):
            raise HTTPException(404, "One or more selected pieces are unavailable.")
    if challenge_id in {"complementary-colours", "considered-purchase", "spot-the-misread"}:
        if data.option_index is None or data.option_index >= len(challenge["options"]):
            raise HTTPException(422, "Choose one of the challenge options.")
        decision_correct = data.option_index == challenge["answer"]
    else:
        if not selected:
            raise HTTPException(422, "Choose pieces from the wardrobe first.")
        if challenge_id == "five-piece-wardrobe":
            decision_correct = len(selected) <= 5 and len({item.category for item in selected}) >= 3
        else:
            groups = {category_group(item.category) for item in selected}
            decision_correct = {"tops", "bottoms", "shoes"}.issubset(groups) or {"onepiece", "shoes"}.issubset(groups)
    rationale_strength = min(30, len(re.findall(r"\b\w+\b", data.rationale)) * 2)
    score = (70 if decision_correct else 35) + rationale_strength
    principle = challenge["principle"]
    feedback = {"decision_supported": decision_correct, "score": min(100, score), "principle": principle, "message": ("Your choice fits the learning principle. " if decision_correct else "Try reconsidering the choice. ") + principle, "reasoning_note": "Your written explanation is stored as part of this challenge response. It is not semantically scored by a model in demonstration mode."}
    submission = ChallengeSubmission(learner_key=learner_key(user), challenge_id=challenge_id, score=feedback["score"], response={"option_index": data.option_index, "item_ids": data.item_ids, "rationale": data.rationale}, feedback=feedback)
    db.add(submission); db.commit(); db.refresh(submission)
    return {"id": submission.id, **feedback}
