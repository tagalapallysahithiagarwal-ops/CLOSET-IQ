"""Optional, backend-only wardrobe answer phrasing through the OpenAI Responses API."""
from __future__ import annotations

import os
from typing import Any

import httpx


def llm_configured() -> bool:
    return bool(os.getenv("OPENAI_API_KEY", "").strip())


async def phrase_wardrobe_answer(question: str, deterministic_answer: str, items: list[dict[str, Any]]) -> str | None:
    """Use retrieved records only; return None on missing credentials or provider errors."""
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("OPENAI_MODEL", "gpt-6.2-sol").strip()
    context = [
        {"id": item.get("id"), "name": item.get("name"), "category": item.get("category"), "color": item.get("color"), "style": item.get("style"), "occasions": item.get("occasions", []), "wear_count": item.get("wear_count", 0)}
        for item in items[:40]
    ]
    payload = {
        "model": model,
        "store": False,
        "max_output_tokens": 220,
        "reasoning": {"effort": "low"},
        "instructions": (
            "You are CLOSET IQ, a concise wardrobe assistant. Use only the wardrobe records in the supplied context. "
            "Never invent a garment, outfit, wear count, or purchase score. If the deterministic answer says the wardrobe cannot support a complete outfit, keep that limitation. "
            "Do not calculate or change purchase scores. Phrase the provided deterministic answer clearly and add useful styling explanation only when the records support it."
        ),
        "input": f"Question: {question}\n\nRetrieved wardrobe records (JSON): {context}\n\nVerified deterministic result: {deterministic_answer}",
    }
    try:
        async with httpx.AsyncClient(timeout=18) as client:
            response = await client.post(f"{base_url}/responses", headers={"Authorization": f"Bearer {api_key}"}, json=payload)
        response.raise_for_status()
        body = response.json()
        text = body.get("output_text")
        if not text:
            text = "\n".join(
                block.get("text", "")
                for output in body.get("output", [])
                if output.get("type") == "message"
                for block in output.get("content", [])
                if block.get("type") == "output_text"
            )
        return text.strip()[:2000] if text and text.strip() else None
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None
