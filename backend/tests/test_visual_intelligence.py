from app.services import visual_intelligence


def test_visual_adapter_returns_explicit_fallback_when_optional_runtime_missing(monkeypatch):
    monkeypatch.setattr(visual_intelligence, "_load_model", lambda: (_ for _ in ()).throw(RuntimeError("CLIP is unavailable: ModuleNotFoundError")))
    result = visual_intelligence.compare_candidate_image(b"image bytes", [], db=None)
    assert result["available"] is False
    assert result["method"] == "metadata fallback"
    assert result["attributes"] is None


def test_visual_adapter_uses_cosine_similarity_for_real_image_pairing(monkeypatch):
    calls = iter([
        {"embedding": [1.0, 0.0], "attributes": {"category": [{"label": "shirt", "similarity": .3}]}, "model": "test-clip", "cached": False},
        {"embedding": [.8, .6], "attributes": {}, "model": "test-clip", "cached": False},
    ])
    monkeypatch.setattr(visual_intelligence, "inspect_visual", lambda image, db=None: next(calls))
    result = visual_intelligence.compare_candidate_image(b"candidate", [{"id": 8, "name": "Blue shirt", "category": "shirt", "image": b"wardrobe"}])
    assert result["available"] is True
    assert result["similarities"][0]["item_id"] == 8
    assert result["similarities"][0]["similarity"] == .8
    assert "does not measure" in result["note"]
