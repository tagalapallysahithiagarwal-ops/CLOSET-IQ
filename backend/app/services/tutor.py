"""Educational tutor demo responses with an optional server-side Responses API."""
from __future__ import annotations

import os
from typing import Any

import httpx


def demo_tutor(question: str, weak_topic: str | None = None, misconception: str | None = None) -> dict[str, str]:
    q = question.lower()
    if any(word in q for word in ("blue", "orange", "complement", "warm", "cool", "colour", "color")):
        answer = "Blue and orange sit opposite each other on a traditional colour wheel, so their hues create strong contrast. The pair can feel balanced when one colour takes more space and the other acts as an accent. Warm and cool describe the cast a colour tends to show; they do not decide which colours a person is allowed to wear."
        check = "If you wanted a quieter blue and orange outfit, what would you change about the amount of each colour?"
    elif any(word in q for word in ("linen", "cotton", "silk", "wool", "polyester", "fabric", "material")):
        answer = "Start with the job the garment needs to do. Linen is often breathable and naturally creases; cotton is commonly easy to care for; wool can insulate; silk often drapes smoothly. Fibre is only one clue, because weave, weight and finishing also affect the feel. Check the garment label for care."
        check = "Which two fabric clues would you compare before choosing a shirt for a hot day?"
    elif any(word in q for word in ("unbalanced", "balance", "proportion", "silhouette", "look")):
        answer = "Try finding the visual anchor first: which piece do you want noticed? If several pieces have strong volume, colour or detail, let one quieter piece support them. Balance is not a fixed body rule; the outfit should also feel comfortable when you move."
        check = "Which piece in the combination is meant to lead, and what could give it more space?"
    elif any(word in q for word in ("sustain", "rewear", "fewer", "closet", "wardrobe", "buy", "purchase")):
        answer = "Begin with what you already own. Check whether the piece fills a real need, then try a new layer, colour relationship or occasion for an item you underuse. For a new purchase, think about likely use, fit, care and repair rather than treating price or a label as proof of impact."
        check = "Name one existing piece and a different context or layer you could test with it."
    elif any(word in q for word in ("office", "formal", "college", "wedding", "party", "occasion", "style")):
        answer = "Read the context before choosing pieces: setting, weather, comfort and the stated dress code. Pick one anchor at the right formality, then support it with pieces whose fabric, fit and finish make sense together. A blazer can read differently with tailored trousers than it does with jeans and sneakers."
        check = "What is one context clue that would change how formal you make the outfit?"
    else:
        answer = "Let's reason from the visible choices. Identify the occasion, then name the garment's colour, shape or fabric that is doing the most work. Compare one alternative and explain what changed. That gives us a way to test the idea instead of memorizing a styling rule."
        check = "What is one detail you can change, and what effect do you predict it will have?"
    if weak_topic:
        answer += f" We can practise this through {weak_topic.lower()} examples because that is currently one of your growth areas."
    if misconception:
        answer += f" One idea to revisit: {misconception.lower()}."
    return {"answer": answer, "follow_up": "Tell me your reasoning and I will help you check the idea.", "check_question": check}


async def model_tutor(question: str, performance: dict[str, Any]) -> dict[str, str] | None:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("OPENAI_MODEL", "gpt-6.2-sol").strip()
    prompt = {
        "model": model,
        "store": False,
        "max_output_tokens": 360,
        "instructions": (
            "You are CLOSET IQ LEARN, an educational fashion tutor. Teach the reason behind ideas with plain language and a practical example. "
            "Do not make body judgements, universal style rules, unsupported environmental claims or fake image observations. "
            "Adapt gently to the supplied learner performance context. Ask one short question to check reasoning. Return JSON with answer, follow_up and check_question strings."
        ),
        "input": f"Learner question: {question}\nLearner performance context: {performance}",
    }
    try:
        async with httpx.AsyncClient(timeout=18) as client:
            response = await client.post(f"{base_url}/responses", headers={"Authorization": f"Bearer {api_key}"}, json=prompt)
        response.raise_for_status()
        body = response.json()
        text = body.get("output_text", "")
        if not text:
            text = "\n".join(block.get("text", "") for output in body.get("output", []) if output.get("type") == "message" for block in output.get("content", []) if block.get("type") == "output_text")
        import json
        parsed = json.loads(text)
        return {key: str(parsed[key])[:1200] for key in ("answer", "follow_up", "check_question") if key in parsed}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None
