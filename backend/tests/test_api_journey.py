from fastapi.testclient import TestClient
from app.main import app

def test_demo_wardrobe_to_purchase_and_ask_journey():
    client = TestClient(app)
    wardrobe = client.get("/api/wardrobe")
    assert wardrobe.status_code == 200
    items = wardrobe.json()
    assert len(items) >= 10
    assert any(item["is_demo"] for item in items)
    metrics = client.get("/api/metrics").json()
    assert metrics["item_count"] == len(items)
    assert metrics["modeled_outfit_count"] > 0
    recent = client.get("/api/purchase/recent").json()
    assert recent and any(entry["is_demo"] for entry in recent)
    candidate = {"name": "Black jacket", "category": "jacket", "color": "black", "style": "minimal", "occasions": ["office", "casual"], "expected_wears": 8}
    analysis = client.post("/api/purchase/analyze", json=candidate)
    assert analysis.status_code == 200
    assert 0 <= analysis.json()["score"] <= 100
    assert analysis.json()["components"]
    comparison = client.post("/api/purchase/what-if", json=candidate)
    assert comparison.status_code == 200
    assert comparison.json()["delta"]["outfits"] >= 0
    response = client.post("/api/ask", json={"question": "What should I wear to the office?"})
    assert response.status_code == 200
    assert response.json()["source_item_ids"]
    assert response.json()["method"].startswith("deterministic")
    shirt_outfit = client.post("/api/ask", json={"question":"Create an outfit using my white shirt"}).json()
    assert "white cotton shirt" in shirt_outfit["answer"].lower()
    travel = client.post("/api/ask", json={"question":"Show me five outfits for a trip"}).json()
    assert travel["suggestion_count"] == 5
    jeans_matches = client.post("/api/ask", json={"question":"Which clothing items match my blue jeans?"}).json()
    names = {item["id"]: item["name"].lower() for item in items}
    assert "relaxed blue jeans" in names[jeans_matches["source_item_ids"][0]]
    assert len(jeans_matches["source_item_ids"]) > 1
    similar_shirts = client.post("/api/ask", json={"question":"Do I own too many similar shirts?"}).json()
    assert len(similar_shirts["source_item_ids"]) == 3
    assert "metadata comparison" in similar_shirts["answer"]
    buy_next = client.post("/api/ask", json={"question":"What should I buy next?"}).json()
    assert "purchase intelligence" in buy_next["answer"].lower()

def test_wardrobe_creation_persists_and_image_upload_is_validated():
    from io import BytesIO
    from pathlib import Path
    from PIL import Image
    from app.main import UPLOAD_DIR
    client = TestClient(app)
    registered = client.post("/api/auth/register", json={"display_name":"Demo User", "email":"upload-"+__import__("uuid").uuid4().hex+"@example.test", "password":"ClosetIQ-Strong-Password-42"})
    assert registered.status_code == 201
    created = client.post("/api/wardrobe", json={"name":"Test linen top", "category":"top", "color":"cream", "style":"minimal", "occasions":["casual"]})
    assert created.status_code == 201
    item_id = created.json()["id"]
    assert any(item["id"] == item_id for item in client.get("/api/wardrobe?q=Test%20linen%20top").json())
    image = Image.new("RGB", (12, 8), (210, 200, 180))
    output = BytesIO(); image.save(output, format="PNG")
    uploaded = client.post("/api/images/inspect", files={"file":("sample.png", output.getvalue(), "image/png")})
    assert uploaded.status_code == 200
    assert uploaded.json()["dominant_colors"]
    assert uploaded.json()["visual_analysis"]["method"]
    assert "available" in uploaded.json()["visual_analysis"]
    file_path = UPLOAD_DIR / Path(uploaded.json()["image_url"]).name
    assert client.get(uploaded.json()["image_url"]).status_code == 200
    if file_path.exists(): file_path.unlink()
    assert client.delete(f"/api/wardrobe/{item_id}").status_code == 204

def test_clothsy_endpoint_does_not_fake_vendor_results():
    client = TestClient(app)
    status = client.get("/api/try-on/status")
    assert status.status_code == 200
    assert status.json()["docs_verified"] is True
    if not status.json()["configured"]:
        from io import BytesIO
        from PIL import Image
        image = Image.new("RGB", (12, 12), (180, 140, 120)); output = BytesIO(); image.save(output, format="PNG")
        client.post("/api/auth/register", json={"display_name":"Try On User", "email":"tryon-"+__import__("uuid").uuid4().hex+"@example.test", "password":"ClosetIQ-Strong-Password-42"})
        result = client.post("/api/try-on", data={"consent":"true", "title":"Test jacket", "idempotency_key":"test-no-key-1234"}, files={"person":("person.png", output.getvalue(), "image/png"), "garment":("garment.png", output.getvalue(), "image/png")})
        assert result.status_code == 503
        assert "CLOTHSY_API_KEY" in result.json()["detail"]

def test_tryon_upload_start_poll_and_cache_with_provider_test_double(monkeypatch):
    from io import BytesIO
    import uuid
    from PIL import Image
    from app import main as main_module
    unique = uuid.uuid4().hex
    key = "test-" + unique
    remote_id = "test-remote-tryon-" + unique

    class FakeClothsy:
        configured = True
        starts = 0
        async def account(self): return {"credits":99,"scope":"account"}
        async def start_tryon(self, person, garment, title, idempotency_key):
            self.starts += 1
            assert person.startswith(b"\xff\xd8") and garment.startswith(b"\xff\xd8")
            assert title == "Test jacket" and idempotency_key == key
            return {"id":remote_id, "status":"pending", "pollUrl":f"/api/v1/tryons/{remote_id}"}
        async def get_tryon(self, tryon_id):
            return {"id":tryon_id,"status":"success","resultUrl":"https://api.clothsyai.fabricvton.com/i/test-result.jpg"}

    fake = FakeClothsy(); monkeypatch.setattr(main_module, "client", fake)
    client = TestClient(app)
    assert client.post("/api/auth/register", json={"display_name":"Try On User", "email":"tryon-"+unique+"@example.test", "password":"ClosetIQ-Strong-Password-42"}).status_code == 201
    assert client.get("/api/try-on/status").json()["credits"] == 99
    seed=int(unique[:6],16); image = Image.new("RGB", (40, 64), (seed&255,(seed>>8)&255,(seed>>16)&255)); output=BytesIO(); image.save(output, format="PNG"); content=output.getvalue()
    form={"consent":"true", "title":"Test jacket", "idempotency_key":key}
    files={"person":("person.png",content,"image/png"),"garment":("garment.png",content,"image/png")}
    started=client.post("/api/try-on",data=form,files=files)
    assert started.status_code == 202 and started.json()["status"] == "pending"
    finished=client.get(f"/api/try-on/{remote_id}")
    assert finished.status_code == 200 and finished.json()["status"] == "success"
    cached=client.post("/api/try-on",data={**form,"idempotency_key":"cache-"+unique},files=files)
    assert cached.status_code == 202 and cached.json()["cache_hit"] is True
    assert fake.starts == 1
    assert client.get("/api/try-ons/history").json()[0]["title"] == "Test jacket"

def test_accounts_keep_personal_wardrobes_and_saved_outfits_separate():
    import uuid
    first = TestClient(app)
    second = TestClient(app)
    suffix = uuid.uuid4().hex
    first_registration = first.post("/api/auth/register", json={"display_name":"First Person", "email":f"first-{suffix}@example.test", "password":"ClosetIQ-Strong-Password-42"})
    second_registration = second.post("/api/auth/register", json={"display_name":"Second Person", "email":f"second-{suffix}@example.test", "password":"ClosetIQ-Strong-Password-42"})
    assert first_registration.status_code == second_registration.status_code == 201
    csrf_block = first.post("/api/wardrobe", headers={"Origin":"https://untrusted.example"}, json={"name":"Cross site item", "category":"top", "color":"red", "style":"classic"})
    assert csrf_block.status_code == 403
    created = first.post("/api/wardrobe", json={"name":"First private jacket", "category":"jacket", "color":"navy", "style":"classic", "occasions":["office"]})
    assert created.status_code == 201
    item_id = created.json()["id"]
    first_items = first.get("/api/wardrobe").json()
    second_items = second.get("/api/wardrobe").json()
    assert any(item["id"] == item_id for item in first_items)
    assert all(item["id"] != item_id for item in second_items)
    assert first.post("/api/outfits/save", json={"name":"Private saved look", "item_ids":[item_id], "occasion":"office", "score":70}).status_code == 201
    assert len(first.get("/api/outfits/saved").json()) == 1
    assert second.get("/api/outfits/saved").json() == []
    assert second.delete(f"/api/wardrobe/{item_id}").status_code == 404
    assert first.post("/api/auth/logout").status_code == 200
    assert all(item["id"] != item_id for item in first.get("/api/wardrobe").json())
    assert first.post("/api/auth/login", json={"email":f"first-{suffix}@example.test", "password":"ClosetIQ-Strong-Password-42"}).status_code == 200
    assert any(item["id"] == item_id for item in first.get("/api/wardrobe").json())

def test_private_uploads_and_outfit_around_item():
    import uuid
    from io import BytesIO
    from PIL import Image
    first, second = TestClient(app), TestClient(app)
    suffix = uuid.uuid4().hex
    first.post("/api/auth/register", json={"display_name":"Image Owner", "email":f"image-{suffix}@example.test", "password":"ClosetIQ-Strong-Password-42"})
    second.post("/api/auth/register", json={"display_name":"Other User", "email":f"other-{suffix}@example.test", "password":"ClosetIQ-Strong-Password-42"})
    image = Image.new("RGB", (16, 20), (50, 90, 130)); output = BytesIO(); image.save(output, format="PNG")
    upload = first.post("/api/images/inspect", files={"file":("shirt.png", output.getvalue(), "image/png")})
    assert upload.status_code == 200
    image_path = upload.json()["image_url"]
    assert first.get(image_path).status_code == 200
    assert second.get(image_path).status_code == 404
    assert second.delete(image_path).status_code == 404
    assert first.delete(image_path).status_code == 204
    assert first.get(image_path).status_code == 404
    demo = first.get("/api/wardrobe").json()
    jeans = next(item for item in demo if item["category"] == "jeans")
    around = first.get(f"/api/outfits?occasion=casual&item_id={jeans['id']}")
    assert around.status_code == 200
    assert around.json() and all(jeans["id"] in outfit["item_ids"] for outfit in around.json())
    assert first.post("/api/outfits/save", json={"name":"Denim travel look", "item_ids":around.json()[0]["item_ids"], "occasion":"casual", "score":around.json()[0]["score"]}).status_code == 201
    history = first.get("/api/outfits/saved").json()
    assert history[0]["created_at"] and history[0]["name"] == "Denim travel look"


def test_constructed_learning_journey_persists_progress_and_explanations():
    client = TestClient(app)

    overview = client.get("/api/learn/overview")
    assert overview.status_code == 200
    assert overview.json()["sample_data"] is True
    assert {badge["id"] for badge in overview.json()["achievements"]} == {
        "first-insight", "foundation-explorer", "reasoned-learner", "applied-learner"
    }
    assert {module["title"] for module in overview.json()["modules"]} == {
        "Colour theory", "Clothing styles", "Fabric intelligence", "Occasion styling", "Sustainable fashion"
    }
    assert overview.json()["lesson_count"] == 11

    lesson = client.get("/api/learn/lessons/colour-wheel").json()
    answer = lesson["content"]["check"]["answer"]
    completion = client.post(
        "/api/learn/lessons/colour-wheel/complete",
        json={"answer_index": answer, "confidence": 4},
    )
    assert completion.status_code == 200
    assert completion.json()["completed"] is True
    assert completion.json()["understanding"] >= 80
    context_lesson = client.get("/api/learn/lessons/style-context")
    assert context_lesson.status_code == 200
    assert "context-specific" in context_lesson.json()["content"]["check"]["why"]

    assessment = client.get("/api/learn/assessment").json()
    questions = assessment["questions"]
    assert {question["topic"] for question in questions} == {
        "Colour theory", "Clothing styles", "Fabric knowledge", "Occasion styling", "Sustainable fashion"
    }
    visual = next(question for question in questions if question.get("visual_options"))
    assert len(visual["visual_options"]) == len(visual["options"])
    responses = [
        {
            "question_id": question["id"],
            "answer_index": 0,
            "confidence": 4,
            "rationale": "I compared the visible colour relationship with the occasion and garment properties.",
        }
        for question in questions
    ]
    report = client.post("/api/learn/assessment", json={"responses": responses})
    assert report.status_code == 200
    assert report.json()["id"]
    assert len(report.json()["topic_scores"]) == 5
    assert "knowledge_gaps" in report.json() and "misconceptions" in report.json()
    updated = client.get("/api/learn/overview").json()
    assert updated["assessment_count"] >= 2
    assert updated["recent_assessments"][0]["id"] == report.json()["id"]
    assert updated["misconception_signals"][0]["occurrences"] >= 1

    tutor = client.post("/api/learn/tutor", json={"question": "Why do blue and orange complement each other?"})
    assert tutor.status_code == 200
    assert tutor.json()["answer"] and tutor.json()["check_question"]
    assert tutor.json()["mode"] in {"demonstration mode", "configured AI"}
    assert client.get("/api/learn/tutor/history").json()[-1]["role"] == "assistant"

    colour_result = client.post("/api/learn/lab/color", json={"first": "blue", "second": "orange"})
    assert colour_result.status_code == 200
    assert colour_result.json()["relationship"] == "complementary"
    fabric_result = client.post("/api/learn/lab/fabric", json={"first": "linen", "second": "cotton"})
    assert fabric_result.status_code == 200
    assert [fabric["name"] for fabric in fabric_result.json()["fabrics"]] == ["Linen", "Cotton"]
    assert "weave" in fabric_result.json()["explanation"].lower()
    wardrobe = client.get("/api/wardrobe").json()
    outfit = client.post("/api/learn/lab/outfit", json={"item_ids": [item["id"] for item in wardrobe[:4]]})
    assert outfit.status_code == 200
    assert outfit.json()["signals"]

    challenge = client.post(
        "/api/learn/challenges/complementary-colours",
        json={"option_index": 0, "rationale": "Opposite hues add contrast, while proportion can make it quieter."},
    )
    assert challenge.status_code == 200
    assert challenge.json()["principle"]
    assert client.get("/api/learn/challenges").json()["challenges"][0]["completed"] is True


def test_learning_progress_is_saved_per_account():
    import uuid
    first, second = TestClient(app), TestClient(app)
    suffix = uuid.uuid4().hex
    for client, name in ((first, "Learner One"), (second, "Learner Two")):
        response = client.post(
            "/api/auth/register",
            json={"display_name": name, "email": f"learn-{name[-3:].lower()}-{suffix}@example.test", "password": "ClosetIQ-Strong-Password-42"},
        )
        assert response.status_code == 201
    assert first.get("/api/learn/overview").json()["sample_data"] is False
    assert second.get("/api/learn/overview").json()["completed_lessons"] == 0
    lesson = first.get("/api/learn/lessons/colour-wheel").json()
    completion = first.post(
        "/api/learn/lessons/colour-wheel/complete",
        json={"answer_index": lesson["content"]["check"]["answer"], "confidence": 3},
    )
    assert completion.status_code == 200 and completion.json()["completed"] is True
    assert first.get("/api/learn/overview").json()["completed_lessons"] == 1
    assert second.get("/api/learn/overview").json()["completed_lessons"] == 0
