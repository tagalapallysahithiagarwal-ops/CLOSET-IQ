"""Explainable purchase, counterfactual, outfit and wardrobe graph rules.

The engine uses only supplied wardrobe attributes and optional visual evidence.
No rule result is described as learned fashion judgment or guaranteed wearability.
"""
from __future__ import annotations

from itertools import product
from typing import Any

CATEGORY_GROUPS = {
    "tops": {"top", "shirt", "t-shirt", "blouse", "sweater", "knitwear"},
    "bottoms": {"bottom", "trousers", "jeans", "skirt", "shorts"},
    "shoes": {"shoes", "sneakers", "boots", "heels"},
    "outerwear": {"outerwear", "jacket", "coat", "blazer"},
    "one-piece": {"dress", "jumpsuit"},
    "accessories": {"accessory", "bag", "belt", "scarf"},
}
OCCASION_SET = {"college", "office", "travel", "party", "casual", "formal", "seasonal"}
OCCASION_TAGS = {
    "college": {"casual", "college", "travel"}, "office": {"office", "formal", "smart casual"},
    "travel": {"travel", "casual", "seasonal"}, "party": {"party", "formal", "casual"},
    "casual": {"casual", "college", "travel"}, "formal": {"formal", "office", "party"},
    "seasonal": {"seasonal", "travel", "casual"},
}
NEUTRALS = {"black", "white", "grey", "gray", "beige", "cream", "navy", "brown"}
COLOR_EQUIVALENTS = {"gray": "grey", "denim": "blue", "ivory": "cream", "tan": "beige"}
COMPATIBLE_COLOR_PAIRS = {
    frozenset(pair) for pair in [
        ("navy", "red"), ("navy", "green"), ("blue", "brown"), ("blue", "beige"),
        ("green", "brown"), ("green", "cream"), ("red", "brown"), ("red", "navy"),
        ("purple", "grey"), ("pink", "green"),
    ]
}
WEIGHTS = [0.18, 0.14, 0.12, 0.18, 0.12, 0.10, 0.08, 0.08]


def value(obj: Any, key: str, default: Any = None) -> Any:
    return getattr(obj, key, default) if not isinstance(obj, dict) else obj.get(key, default)


def category_group(category: str) -> str:
    c = (category or "").strip().lower()
    return next((group for group, names in CATEGORY_GROUPS.items() if c in names), c or "other")


def _canonical_color(color: str) -> str:
    lowered = (color or "unknown").strip().lower()
    return COLOR_EQUIVALENTS.get(lowered, lowered)


def color_pair_score(left: str, right: str) -> int:
    a, b = _canonical_color(left), _canonical_color(right)
    if a == b:
        return 96
    if a in NEUTRALS and b in NEUTRALS:
        return 88
    if a in NEUTRALS or b in NEUTRALS:
        return 80
    if frozenset((a, b)) in COMPATIBLE_COLOR_PAIRS:
        return 78
    if a == "unknown" or b == "unknown":
        return 50
    return 48


def _style_score(left: str, right: str) -> int:
    a, b = (left or "").lower(), (right or "").lower()
    if a == b:
        return 100
    soft_matches = {frozenset(pair) for pair in [
        ("minimal", "classic"), ("minimal", "smart casual"), ("classic", "smart casual"),
        ("contemporary", "smart casual"), ("contemporary", "classic"),
    ]}
    return 78 if frozenset((a, b)) in soft_matches else 48


def _occasion_fit(candidate: set[str], item: Any) -> int:
    item_tags = {str(o).lower() for o in (value(item, "occasions", []) or [])}
    if not candidate or not item_tags:
        return 55
    return min(100, round(45 + 55 * len(candidate & item_tags) / len(candidate)))


def _missing_categories(items: list[Any]) -> list[str]:
    present = {category_group(str(value(i, "category", ""))) for i in items}
    return sorted({"tops", "bottoms", "shoes"} - present)


def outfit_count(items: list[Any]) -> int:
    groups = {g: [] for g in ("tops", "bottoms", "shoes", "one-piece", "outerwear")}
    for item in items:
        group = category_group(str(value(item, "category", "")))
        if group in groups:
            groups[group].append(item)
    base = len(groups["tops"]) * len(groups["bottoms"]) * len(groups["shoes"]) + len(groups["one-piece"]) * len(groups["shoes"])
    return base * (len(groups["outerwear"]) + 1)


def _eligible(item: Any, occasion: str) -> bool:
    tags = {str(x).lower() for x in (value(item, "occasions", []) or [])}
    return not tags or bool(tags & OCCASION_TAGS.get(occasion.lower(), {occasion.lower()}))


def _base_looks(items: list[Any], occasion: str) -> list[list[Any]]:
    tops = [i for i in items if category_group(str(value(i, "category", ""))) == "tops" and _eligible(i, occasion)]
    bottoms = [i for i in items if category_group(str(value(i, "category", ""))) == "bottoms" and _eligible(i, occasion)]
    shoes = [i for i in items if category_group(str(value(i, "category", ""))) == "shoes" and _eligible(i, occasion)]
    layers = [i for i in items if category_group(str(value(i, "category", ""))) == "outerwear" and _eligible(i, occasion)]
    one_pieces = [i for i in items if category_group(str(value(i, "category", ""))) == "one-piece" and _eligible(i, occasion)]
    looks: list[list[Any]] = []
    for top, bottom, shoe in product(tops, bottoms, shoes):
        looks.append([top, bottom, shoe])
    for piece, shoe in product(one_pieces, shoes):
        looks.append([piece, shoe])
    base = list(looks)
    for look in base:
        for layer in layers:
            looks.append([*look, layer])
    return looks


def _look_score(look: list[Any]) -> int:
    colors = [_canonical_color(str(value(item, "color", "unknown"))) for item in look]
    pair_scores = [color_pair_score(a, b) for index, a in enumerate(colors) for b in colors[index + 1:]]
    color_score = round(sum(pair_scores) / len(pair_scores)) if pair_scores else 50
    styles = [str(value(item, "style", "")) for item in look]
    style_score = round(sum(_style_score(a, b) for index, a in enumerate(styles) for b in styles[index + 1:]) / max(1, len(styles) * (len(styles) - 1) / 2))
    wear_bonus = min(6, sum(2 for item in look if int(value(item, "wear_count", 0) or 0) <= 3))
    return max(40, min(99, round(color_score * 0.7 + style_score * 0.3 + wear_bonus)))


def generate_outfits(items: list[Any], occasion: str = "casual", limit: int = 6, around_item_id: int | None = None) -> list[dict[str, Any]]:
    looks = _base_looks(items, occasion)
    outfits = []
    seen: set[tuple[Any, ...]] = set()
    for look in looks:
        ids = tuple(value(item, "id") for item in look)
        if ids in seen:
            continue
        seen.add(ids)
        names = [value(item, "name", "Wardrobe item") for item in look]
        outfits.append({
            "item_ids": list(ids), "items": names, "score": _look_score(look), "occasion": occasion.title(),
            "reason": f"A modeled {occasion.lower()} combination from stored pieces. Color and style alignment use wardrobe labels; human styling judgment may differ.",
        })
    if around_item_id is not None:
        selected = next((item for item in items if value(item, "id") == around_item_id), None)
        if selected is None:
            return []
        selected_group = category_group(str(value(selected, "category", "")))
        if selected_group == "accessories":
            if not _eligible(selected, occasion):
                return []
            for outfit in outfits:
                outfit["item_ids"].append(value(selected, "id"))
                outfit["items"].append(value(selected, "name", "Wardrobe accessory"))
                outfit["reason"] += " Includes the selected accessory."
        else:
            outfits = [outfit for outfit in outfits if around_item_id in outfit["item_ids"]]
    return sorted(outfits, key=lambda outfit: outfit["score"], reverse=True)[:max(1, min(12, limit))]


def _candidate_looks(candidate: dict[str, Any], wardrobe: list[Any], limit: int = 8) -> list[dict[str, Any]]:
    group = category_group(str(candidate.get("category", "")))
    occasions = candidate.get("occasions", []) or ["casual"]
    occasion = str(occasions[0]).lower()
    candidates: list[list[Any]] = []
    eligible = lambda i: _eligible(i, occasion)
    tops = [i for i in wardrobe if category_group(str(value(i, "category", ""))) == "tops" and eligible(i)]
    bottoms = [i for i in wardrobe if category_group(str(value(i, "category", ""))) == "bottoms" and eligible(i)]
    shoes = [i for i in wardrobe if category_group(str(value(i, "category", ""))) == "shoes" and eligible(i)]
    layers = [i for i in wardrobe if category_group(str(value(i, "category", ""))) == "outerwear" and eligible(i)]
    if group == "tops":
        candidates = [[candidate, bottom, shoe] for bottom, shoe in product(bottoms, shoes)]
    elif group == "bottoms":
        candidates = [[top, candidate, shoe] for top, shoe in product(tops, shoes)]
    elif group == "shoes":
        candidates = [[top, bottom, candidate] for top, bottom in product(tops, bottoms)]
    elif group == "one-piece":
        candidates = [[candidate, shoe] for shoe in shoes]
    elif group == "outerwear":
        candidates = [[*look, candidate] for look in _base_looks(wardrobe, occasion) if category_group(str(value(look[-1], "category", ""))) != "outerwear"]
    elif group == "accessories":
        candidates = [[*look, candidate] for look in _base_looks(wardrobe, occasion)[:limit]]
    output = []
    for look in candidates:
        named = [candidate.get("name", "New piece") if isinstance(item, dict) and item is candidate else value(item, "name", "Wardrobe item") for item in look]
        ids = [value(item, "id") for item in look if not (isinstance(item, dict) and item is candidate)]
        output.append({"candidate": candidate.get("name", "New piece"), "with": " + ".join(name for name in named if name != candidate.get("name", "New piece")), "items": named, "item_ids": ids, "reason": "Modeled from the selected piece and these actual wardrobe records; this is a possibility, not a guaranteed wearable outfit."})
        if len(output) >= limit:
            break
    return output


def analyze_purchase(candidate: dict[str, Any], wardrobe: list[Any], visual_evidence: dict[str, Any] | None = None) -> dict[str, Any]:
    if not wardrobe:
        return {"score": 0, "components": [], "matching_items": [], "similar_items": [], "outfit_combinations": [], "missing_categories": [], "recommendation": "Add wardrobe pieces before evaluating a purchase.", "explanation": "Add a few wardrobe pieces to get a grounded purchase analysis."}
    group = category_group(str(candidate.get("category", "top")))
    color = str(candidate.get("color", "unknown"))
    style = str(candidate.get("style", "minimal"))
    occasions = {str(o).lower() for o in candidate.get("occasions", [])}
    complementary = {
        "tops": {"bottoms", "shoes", "outerwear", "accessories"}, "bottoms": {"tops", "shoes", "outerwear", "accessories"},
        "shoes": {"tops", "bottoms", "outerwear", "accessories", "one-piece"}, "outerwear": {"tops", "bottoms", "shoes", "one-piece"},
        "one-piece": {"shoes", "outerwear", "accessories"}, "accessories": {"tops", "bottoms", "shoes", "outerwear", "one-piece"},
    }.get(group, set(CATEGORY_GROUPS))
    scored = []
    for item in wardrobe:
        item_group = category_group(str(value(item, "category", "")))
        col = color_pair_score(color, str(value(item, "color", "unknown")))
        sty = _style_score(style, str(value(item, "style", "")))
        occ = _occasion_fit(occasions, item)
        fit = round(col * .42 + sty * .33 + occ * .25)
        scored.append((fit, item, item_group in complementary))
    related = sorted((row for row in scored if row[2]), key=lambda row: row[0], reverse=True)
    scored.sort(key=lambda row: row[0], reverse=True)
    comparison_set = related or scored
    matches = [item for score, item, _ in comparison_set if score >= 65][:6]
    color_compat = round(sum(color_pair_score(color, str(value(item, "color", "unknown"))) for _, item, _ in comparison_set) / max(1, len(comparison_set)))
    style_compat = round(sum(_style_score(style, str(value(item, "style", ""))) for _, item, _ in comparison_set) / max(1, len(comparison_set)))
    visual = round(sum(score for score, _, _ in comparison_set[:min(4, len(comparison_set))]) / max(1, min(4, len(comparison_set))))

    same_group = [item for item in wardrobe if category_group(str(value(item, "category", ""))) == group]
    same_color = [item for item in same_group if _canonical_color(str(value(item, "color", ""))) == _canonical_color(color)]
    metadata_risk = min(88, (35 + 15 * len(same_color) + 5 * max(0, len(same_group) - 1))) if same_color else (12 if same_group else 0)
    visual_similarities = []
    if visual_evidence and visual_evidence.get("available"):
        visual_similarities = [entry for entry in visual_evidence.get("similarities", []) if category_group(str(entry.get("category", ""))) == group]
    visual_similarities.sort(key=lambda row: row.get("similarity", -1), reverse=True)
    strongest_visual = visual_similarities[0] if visual_similarities else None
    image_risk = max(0, min(100, round(((strongest_visual["similarity"] - .55) / .35) * 100))) if strongest_visual else 0
    duplication_risk = max(metadata_risk, image_risk)
    similar_ids = list(dict.fromkeys([value(item, "id") for item in same_color] + [entry["item_id"] for entry in visual_similarities if entry.get("similarity", 0) >= .72]))

    base_outfits = outfit_count(wardrobe)
    expanded_outfits = outfit_count([*wardrobe, candidate])
    expansion = max(0, min(100, round(35 + min(65, max(0, expanded_outfits - base_outfits) * 1.5))))
    supported_occasions = sorted(occasions & OCCASION_SET)
    versatility = round(30 + 70 * len(supported_occasions) / len(OCCASION_SET))
    missing = _missing_categories(wardrobe)
    gap_contribution = 92 if group in missing else max(28, 70 - 10 * len(same_group))
    avg_wear = sum(int(value(item, "wear_count", 0) or 0) for item in wardrobe) / len(wardrobe)
    expected_wears = int(candidate.get("expected_wears", 8))
    utilization = max(25, min(100, round(100 - max(0, avg_wear - expected_wears) * 3)))
    image_basis = (
        f"CLIP visual similarity found a strongest same-category resemblance of {strongest_visual['similarity']:.2f} to {strongest_visual['name']}. This affects duplication evidence only; it is not outfit compatibility."
        if strongest_visual else
        f"Metadata pairability against complementary categories uses color, style and occasion tags. Image similarity is {'unavailable, so duplicate risk uses category/color metadata' if not visual_evidence or not visual_evidence.get('available') else 'not available for same-category wardrobe photos'}; it is not used as outfit compatibility."
    )
    components = [
        {"name": "Visual compatibility", "score": visual, "weight": WEIGHTS[0], "weight_percent": 18, "weighted_points": round(visual * WEIGHTS[0], 2), "basis": image_basis},
        {"name": "Colour compatibility", "score": color_compat, "weight": WEIGHTS[1], "weight_percent": 14, "weighted_points": round(color_compat * WEIGHTS[1], 2), "basis": "Average color-pair rule score against complementary wardrobe pieces; canonical color aliases are normalized."},
        {"name": "Style compatibility", "score": style_compat, "weight": WEIGHTS[2], "weight_percent": 12, "weighted_points": round(style_compat * WEIGHTS[2], 2), "basis": "Average style-label agreement against complementary wardrobe pieces."},
        {"name": "Outfit expansion", "score": expansion, "weight": WEIGHTS[3], "weight_percent": 18, "weighted_points": round(expansion * WEIGHTS[3], 2), "basis": f"Adds {expanded_outfits - base_outfits} modeled combinations from complete category products; combinations are not guaranteed wearable outfits."},
        {"name": "Duplication risk", "score": 100 - duplication_risk, "weight": WEIGHTS[4], "weight_percent": 12, "weighted_points": round((100 - duplication_risk) * WEIGHTS[4], 2), "basis": f"Estimated duplication risk is {duplication_risk}/100 from {len(same_color)} same-group same-color piece(s){' and CLIP image similarity' if strongest_visual else ' and stored category/color metadata'}."},
        {"name": "Occasion versatility", "score": versatility, "weight": WEIGHTS[5], "weight_percent": 10, "weighted_points": round(versatility * WEIGHTS[5], 2), "basis": f"Candidate is tagged for {len(supported_occasions)} of {len(OCCASION_SET)} supported occasions."},
        {"name": "Wardrobe gap contribution", "score": gap_contribution, "weight": WEIGHTS[6], "weight_percent": 8, "weighted_points": round(gap_contribution * WEIGHTS[6], 2), "basis": f"Category gap status: {group} is {'missing' if group in missing else 'already represented'} in the core wardrobe."},
        {"name": "Utilization fit", "score": utilization, "weight": WEIGHTS[7], "weight_percent": 8, "weighted_points": round(utilization * WEIGHTS[7], 2), "basis": f"Current average recorded wear count is {avg_wear:.1f}; candidate expectation is {expected_wears} wears. This is a user-provided estimate, not a forecast."},
    ]
    score = round(sum(component["score"] * component["weight"] for component in components))
    if duplication_risk >= 75:
        recommendation = "Highly repetitive purchase"
    elif score >= 85:
        recommendation = "Excellent addition"
    elif score >= 70:
        recommendation = "Good addition"
    elif score >= 55:
        recommendation = "Consider carefully"
    else:
        recommendation = "Low wardrobe value"
    examples = _candidate_looks(candidate, wardrobe)
    positives = [f"{c['name']} contributes {c['weighted_points']:.1f} points at {c['weight_percent']}% weight." for c in components if c["score"] >= 75]
    limitations = [f"{c['name']} scores {c['score']}/100." for c in components if c["score"] < 55]
    if not (visual_evidence and visual_evidence.get("available")):
        limitations.append("No CLIP comparison was available; visual duplication falls back to category and color metadata.")
    if not examples:
        limitations.append("The closet does not currently contain enough compatible core categories to model a complete outfit with this piece.")
    explanation = f"{recommendation}: {len(matches)} complementary wardrobe pieces pass the metadata compatibility threshold, and the category model adds {expanded_outfits - base_outfits} combinations. These are modeled possibilities, not guarantees."
    return {
        "score": score, "recommendation": recommendation, "components": components,
        "positive_contributions": positives, "negative_contributions": limitations,
        "matching_items": [value(item, "id") for item in matches], "similar_items": [item_id for item_id in similar_ids if item_id is not None],
        "outfit_combinations": examples, "missing_categories": missing,
        "base_outfit_count": base_outfits, "expanded_outfit_count": expanded_outfits,
        "visual_evidence": {key: val for key, val in (visual_evidence or {"available": False, "method": "metadata fallback"}).items() if key != "similarities"} | {"similarities": visual_similarities[:5]},
        "explanation": explanation,
    }


def _distribution(items: list[Any], key: str) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for item in items:
        if key == "category":
            label = category_group(str(value(item, "category", "other")))
        else:
            label = _canonical_color(str(value(item, "color", "unknown")))
        counts[label] = counts.get(label, 0) + 1
    total = len(items)
    return [{"name": name, "count": count, "share": round(count * 100 / max(1, total))} for name, count in sorted(counts.items(), key=lambda entry: (-entry[1], entry[0]))]


def _occasion_coverage(items: list[Any]) -> list[str]:
    return [occasion for occasion in sorted(OCCASION_SET) if generate_outfits(items, occasion, 1)]


def counterfactual(candidate: dict[str, Any], wardrobe: list[Any]) -> dict[str, Any]:
    after = [*wardrobe, candidate]
    before_outfits, after_outfits = outfit_count(wardrobe), outfit_count(after)
    before_coverage, after_coverage = _occasion_coverage(wardrobe), _occasion_coverage(after)
    group = category_group(str(candidate.get("category", "")))
    same_group = [item for item in wardrobe if category_group(str(value(item, "category", ""))) == group]
    same_color = sum(1 for item in same_group if _canonical_color(str(value(item, "color", ""))) == _canonical_color(str(candidate.get("color", ""))))
    average_before = round(sum(int(value(item, "wear_count", 0) or 0) for item in wardrobe) / max(1, len(wardrobe)), 1)
    expected = int(candidate.get("expected_wears", 8))
    average_after = round((sum(int(value(item, "wear_count", 0) or 0) for item in wardrobe) + expected) / max(1, len(wardrobe) + 1), 1)
    before_missing, after_missing = _missing_categories(wardrobe), _missing_categories(after)
    examples = _candidate_looks(candidate, wardrobe, limit=8)
    delta_outfits = max(0, after_outfits - before_outfits)
    reason = f"The category model adds {delta_outfits} combinations" if delta_outfits else "The category model adds no new complete core outfits"
    if examples:
        candidate_name = candidate.get("name", "New piece")
        existing_names = [name for name in examples[0]["items"] if name != candidate_name]
        reason += f". Example: {candidate_name} with " + ", ".join(existing_names) + "."
    return {
        "without": {
            "outfits": before_outfits, "occasions": before_coverage, "duplicate_risk": 0,
            "versatility": min(100, round(len(before_coverage) * 100 / len(OCCASION_SET))), "utilization": average_before,
            "colors": _distribution(wardrobe, "color"), "categories": _distribution(wardrobe, "category"), "missing_categories": before_missing,
            "examples": generate_outfits(wardrobe, "casual", 4),
        },
        "with": {
            "outfits": after_outfits, "new_outfits": delta_outfits, "occasions": after_coverage,
            "new_occasions": sorted(set(after_coverage) - set(before_coverage)), "duplicate_risk": min(100, 25 + 45 * same_color) if same_color else 0,
            "versatility": min(100, round(len(after_coverage) * 100 / len(OCCASION_SET))), "utilization": average_after,
            "colors": _distribution(after, "color"), "categories": _distribution(after, "category"), "missing_categories": after_missing,
            "examples": examples,
        },
        "delta": {
            "outfits": delta_outfits, "occasions": len(set(after_coverage) - set(before_coverage)),
            "colors": len({row["name"] for row in _distribution(after, "color")}) - len({row["name"] for row in _distribution(wardrobe, "color")}),
            "missing_categories": sorted(set(before_missing) - set(after_missing)),
        },
        "explanation": reason,
        "method": "Modeled complete outfits use stored tops, bottoms, shoes, one-pieces, and optional outerwear. Occasion coverage requires at least one generated combination whose stored tags match. Possibilities are not guaranteed wearable outfits.",
    }


def wardrobe_graph(items: list[Any]) -> dict[str, Any]:
    nodes = [{"id": value(i, "id"), "name": value(i, "name"), "category": value(i, "category"), "color": value(i, "color"), "wear_count": value(i, "wear_count", 0)} for i in items]
    edges = []
    for index, a in enumerate(items):
        for b in items[index + 1:]:
            group_a = category_group(str(value(a, "category", "")))
            group_b = category_group(str(value(b, "category", "")))
            if group_a == group_b or group_a == "other" or group_b == "other":
                continue
            color = color_pair_score(str(value(a, "color", "")), str(value(b, "color", ""))) / 100
            style = _style_score(str(value(a, "style", "")), str(value(b, "style", ""))) / 100
            tags_a, tags_b = set(value(a, "occasions", []) or []), set(value(b, "occasions", []) or [])
            occasion = 1.0 if not tags_a or not tags_b or tags_a & tags_b else .35
            weight = round(color * .45 + style * .35 + occasion * .20, 2)
            if weight >= .66:
                edges.append({"source": value(a, "id"), "target": value(b, "id"), "weight": weight, "relation": "rule-based outfit possibility", "signals": {"color": round(color, 2), "style": round(style, 2), "occasion": round(occasion, 2)}})
    degrees = {node["id"]: 0 for node in nodes}
    for edge in edges:
        degrees[edge["source"]] += 1
        degrees[edge["target"]] += 1
    ranked = sorted(nodes, key=lambda node: (-degrees[node["id"]], node["name"]))
    return {
        "nodes": [{**node, "compatibility_degree": degrees[node["id"]], "underutilized": int(node["wear_count"] or 0) <= 2} for node in nodes],
        "edges": edges,
        "insights": {"most_versatile": ranked[0]["name"] if ranked and degrees[ranked[0]["id"]] else None, "underutilized_ids": [node["id"] for node in nodes if int(node["wear_count"] or 0) <= 2], "missing_pairs": max(0, len(nodes) * (len(nodes) - 1) // 2 - len(edges))},
        "method": "An edge is included only when color, style, and occasion metadata reach the compatibility threshold. It indicates a modeled pairing, not a guaranteed outfit.",
    }
