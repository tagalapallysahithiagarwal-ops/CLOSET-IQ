from app.services.wardrobe_value_engine import analyze_purchase, counterfactual, generate_outfits, outfit_count, wardrobe_graph
from app.services.image_service import inspect_image
from io import BytesIO
from PIL import Image

WARDROBE = [
    {"id": 1, "name": "White shirt", "category": "shirt", "color": "white", "style": "classic", "occasions": ["office", "casual"], "wear_count": 12},
    {"id": 2, "name": "Blue jeans", "category": "jeans", "color": "denim", "style": "minimal", "occasions": ["casual", "travel"], "wear_count": 8},
    {"id": 3, "name": "White sneakers", "category": "sneakers", "color": "white", "style": "minimal", "occasions": ["casual", "travel"], "wear_count": 20},
]

def test_purchase_score_is_deterministic_and_explained():
    candidate = {"name": "Black jacket", "category": "jacket", "color": "black", "style": "minimal", "occasions": ["casual", "office"], "expected_wears": 8}
    first = analyze_purchase(candidate, WARDROBE)
    assert first == analyze_purchase(candidate, WARDROBE)
    assert 0 <= first["score"] <= 100
    assert len(first["components"]) == 8
    assert all("basis" in component for component in first["components"])
    assert first["expanded_outfit_count"] > first["base_outfit_count"]

def test_counterfactual_uses_actual_category_and_occasion_counts():
    formal_wardrobe = [
        {"id": 1, "name": "White shirt", "category": "shirt", "color": "white", "style": "classic", "occasions": ["formal"], "wear_count": 4},
        {"id": 2, "name": "Black trousers", "category": "trousers", "color": "black", "style": "classic", "occasions": ["formal"], "wear_count": 3},
        {"id": 3, "name": "Black loafers", "category": "shoes", "color": "black", "style": "classic", "occasions": ["formal"], "wear_count": 2},
    ]
    candidate = {"name": "Black jacket", "category": "jacket", "color": "black", "occasions": ["formal"]}
    result = counterfactual(candidate, formal_wardrobe)
    assert result["with"]["outfits"] > result["without"]["outfits"]
    assert result["with"]["examples"]
    assert result["with"]["new_occasions"] == []  # A layer expands formal outfits already supported by the closet.


def test_category_outfit_count_requires_complete_core_categories():
    assert outfit_count(WARDROBE[:2]) == 0
    assert outfit_count(WARDROBE) == 1

def test_outfits_and_graph_reference_real_items():
    outfits = generate_outfits(WARDROBE, "casual")
    assert len(outfits) == 1
    assert set(outfits[0]["item_ids"]) == {1, 2, 3}
    graph = wardrobe_graph(WARDROBE)
    assert {node["id"] for node in graph["nodes"]} == {1, 2, 3}
    assert graph["edges"]


def test_image_similarity_changes_duplication_evidence_not_pairability():
    candidate = {"name": "Red shirt", "category": "shirt", "color": "red", "style": "classic", "occasions": ["casual"], "expected_wears": 8}
    metadata = analyze_purchase(candidate, WARDROBE)
    visual = analyze_purchase(candidate, WARDROBE, {
        "available": True,
        "method": "CLIP image embedding cosine similarity",
        "similarities": [{"item_id": 1, "name": "White shirt", "category": "shirt", "similarity": .91}],
    })
    component = lambda result, name: next(item for item in result["components"] if item["name"] == name)
    assert visual["similar_items"] == [1]
    assert component(visual, "Duplication risk")["score"] < component(metadata, "Duplication risk")["score"]
    assert component(visual, "Visual compatibility")["score"] == component(metadata, "Visual compatibility")["score"]

def test_image_inspection_extracts_real_dominant_pixels():
    image = Image.new("RGB", (24, 16), (180, 30, 40))
    output = BytesIO()
    image.save(output, format="PNG")
    result = inspect_image(output.getvalue())
    assert (result["width"], result["height"]) == (24, 16)
    assert result["dominant_colors"][0]["rgb"] == [180, 30, 40]
    assert result["method"] == "Pillow 5-color quantization"
