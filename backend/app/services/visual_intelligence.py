"""Optional, cached CLIP visual analysis for real garment images.

CLIP similarities are used as visual evidence and near-duplicate signals. They
are not treated as outfit compatibility, calibrated probabilities, or fashion
judgments. When the optional model runtime or weights are unavailable, callers
receive an explicit metadata-fallback status.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
from collections import OrderedDict
from functools import lru_cache
from io import BytesIO
from threading import Lock
from typing import Any

from PIL import Image, ImageOps

MODEL_NAME = os.getenv("CLOSET_IQ_CLIP_MODEL", "openai/clip-vit-base-patch32")
CATEGORY_LABELS = [
    "shirt", "t-shirt", "blouse", "sweater", "jeans", "trousers", "skirt",
    "shorts", "dress", "jumpsuit", "jacket", "coat", "blazer", "sneakers",
    "shoes", "boots", "bag", "scarf", "belt",
]
PATTERN_LABELS = ["solid color", "striped", "plaid or checkered", "floral", "polka dot", "abstract print"]
MATERIAL_LABELS = ["denim", "knit", "leather", "wool", "cotton", "silk", "linen"]
STYLE_LABELS = ["casual", "formal", "business casual", "streetwear", "minimalist", "traditional"]
OCCASION_LABELS = ["college", "office", "wedding guest", "party", "casual outing"]

_model_lock = Lock()
_model: Any = None
_processor: Any = None
_load_error: str | None = None
_embedding_cache: OrderedDict[str, tuple[float, ...]] = OrderedDict()
_embedding_cache_lock = Lock()


def runtime_status() -> dict[str, Any]:
    installed = bool(importlib.util.find_spec("torch") and importlib.util.find_spec("transformers"))
    return {
        "model": MODEL_NAME,
        "runtime_installed": installed,
        "loaded": _model is not None,
        "available": installed and _load_error is None,
        "load_error": _load_error,
        "method": "CLIP image embeddings and text-image similarity" if installed else "metadata fallback; install backend/requirements-vision.txt to enable CLIP",
    }


def _load_model() -> tuple[Any, Any]:
    global _model, _processor, _load_error
    if _model is not None and _processor is not None:
        return _model, _processor
    with _model_lock:
        if _model is not None and _processor is not None:
            return _model, _processor
        if _load_error:
            raise RuntimeError(_load_error)
        try:
            import torch
            from transformers import CLIPModel, CLIPProcessor

            _processor = CLIPProcessor.from_pretrained(MODEL_NAME)
            _model = CLIPModel.from_pretrained(MODEL_NAME)
            _model.to("cpu")
            _model.eval()
            return _model, _processor
        except Exception as exc:  # missing optional deps, missing weights, or unavailable model host
            _load_error = f"CLIP is unavailable: {exc.__class__.__name__}"
            raise RuntimeError(_load_error) from exc


def _open_image(data: bytes) -> Image.Image:
    image = Image.open(BytesIO(data))
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((512, 512), Image.Resampling.LANCZOS)
    return image


def _cached_embedding(image_hash: str, data: bytes) -> tuple[float, ...]:
    with _embedding_cache_lock:
        cached = _embedding_cache.get(image_hash)
        if cached is not None:
            _embedding_cache.move_to_end(image_hash)
            return cached
    model, processor = _load_model()
    import torch
    image = _open_image(data)
    inputs = processor(images=image, return_tensors="pt")
    with torch.inference_mode():
        features = model.get_image_features(**inputs)
        features = torch.nn.functional.normalize(features, p=2, dim=-1)
    embedding = tuple(float(x) for x in features[0].cpu().tolist())
    with _embedding_cache_lock:
        _embedding_cache[image_hash] = embedding
        _embedding_cache.move_to_end(image_hash)
        while len(_embedding_cache) > 512:
            _embedding_cache.popitem(last=False)
    return embedding


@lru_cache(maxsize=1)
def _text_features() -> dict[str, tuple[tuple[str, ...], Any]]:
    model, processor = _load_model()
    import torch
    labels = {
        "category": tuple(CATEGORY_LABELS),
        "pattern": tuple(PATTERN_LABELS),
        "material": tuple(MATERIAL_LABELS),
        "style": tuple(STYLE_LABELS),
        "occasion": tuple(OCCASION_LABELS),
    }
    prompt_templates = {
        "category": "a catalog photograph of a fashion garment that is {choice}",
        "pattern": "a clothing item with a {choice} pattern",
        "material": "a clothing item made from or resembling {choice}",
        "style": "a fashion outfit with a {choice} style",
        "occasion": "an outfit that could suit a {choice}",
    }
    result = {}
    with torch.inference_mode():
        for kind, choices in labels.items():
            prompts = [prompt_templates[kind].format(choice=choice) for choice in choices]
            inputs = processor(text=prompts, padding=True, truncation=True, return_tensors="pt")
            features = torch.nn.functional.normalize(model.get_text_features(**inputs), p=2, dim=-1)
            result[kind] = (choices, features.cpu())
    return result


def _cosine(left: list[float] | tuple[float, ...], right: list[float] | tuple[float, ...]) -> float:
    return max(-1.0, min(1.0, sum(a * b for a, b in zip(left, right))))


def inspect_visual(data: bytes, db: Any = None) -> dict[str, Any]:
    """Return cached embedding and uncalibrated CLIP label similarities."""
    image_hash = hashlib.sha256(data).hexdigest()
    if db is not None:
        from ..models import VisualEmbedding
        cached = db.query(VisualEmbedding).filter_by(image_hash=image_hash, model_name=MODEL_NAME).first()
        if cached:
            return {"image_hash": image_hash, "embedding": cached.embedding, "attributes": cached.attributes, "model": MODEL_NAME, "cached": True}
    embedding = _cached_embedding(image_hash, data)
    model, processor = _load_model()
    import torch
    image = _open_image(data)
    inputs = processor(images=image, return_tensors="pt")
    with torch.inference_mode():
        image_feature = torch.nn.functional.normalize(model.get_image_features(**inputs), p=2, dim=-1)[0].cpu()
        attributes = {}
        for kind, (labels, text_features) in _text_features().items():
            scores = (image_feature @ text_features.T).tolist()
            ranked = sorted(zip(labels, scores), key=lambda pair: pair[1], reverse=True)[:3]
            attributes[kind] = [{"label": label, "similarity": round(float(score), 4)} for label, score in ranked]
    if db is not None:
        from ..models import VisualEmbedding
        db.add(VisualEmbedding(image_hash=image_hash, model_name=MODEL_NAME, embedding=list(embedding), attributes=attributes))
        db.flush()
    return {"image_hash": image_hash, "embedding": list(embedding), "attributes": attributes, "model": MODEL_NAME, "cached": False}


def compare_candidate_image(candidate_data: bytes | None, wardrobe_images: list[dict[str, Any]], db: Any = None) -> dict[str, Any]:
    """Compare a candidate image with real wardrobe photos; never infer outfit fit."""
    if not candidate_data:
        return {"available": False, "method": "metadata fallback", "reason": "No candidate garment photo was supplied.", "similarities": [], "attributes": None}
    try:
        candidate = inspect_visual(candidate_data, db)
        similarities = []
        for item in wardrobe_images:
            if not item.get("image"):
                continue
            existing = inspect_visual(item["image"], db)
            similarity = _cosine(candidate["embedding"], existing["embedding"])
            similarities.append({"item_id": item["id"], "name": item["name"], "category": item["category"], "similarity": round(similarity, 4)})
        similarities.sort(key=lambda row: row["similarity"], reverse=True)
        return {
            "available": True,
            "method": "CLIP image embedding cosine similarity",
            "model": candidate["model"],
            "attributes": candidate["attributes"],
            "similarities": similarities,
            "note": "Image similarity is evidence for visual resemblance and possible duplication. It does not measure whether two pieces form a good outfit.",
        }
    except Exception as exc:
        return {
            "available": False,
            "method": "metadata fallback",
            "reason": str(exc) if str(exc).startswith("CLIP is unavailable:") else "The image could not be processed by the optional vision model.",
            "similarities": [],
            "attributes": None,
        }
