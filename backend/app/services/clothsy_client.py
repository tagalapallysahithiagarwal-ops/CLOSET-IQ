"""Server-side client for Clothsy's documented Try-on API v1."""
from __future__ import annotations

import os
from typing import Any
import httpx

BASE_URL = "https://api.clothsyai.fabricvton.com/api/v1"

class ClothsyAPIError(RuntimeError):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code

class ClothsyClient:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self.api_key = os.getenv("CLOTHSY_API_KEY", "").strip()
        self.base_url = os.getenv("CLOTHSY_BASE_URL", BASE_URL).rstrip("/")
        self.transport = transport

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        if not self.configured:
            raise ClothsyAPIError(503, "NOT_CONFIGURED", "Set CLOTHSY_API_KEY in the backend environment and restart the API.")
        return {"Authorization": f"Bearer {self.api_key}"}

    @staticmethod
    def _parse(response: httpx.Response) -> dict[str, Any]:
        try:
            data = response.json()
        except Exception:
            data = {}
        if response.is_error:
            code = str(data.get("error", data.get("code", "CLOTHSY_ERROR")))
            message = str(data.get("message", code.replace("_", " ").title()))
            raise ClothsyAPIError(response.status_code, code, message)
        return data

    async def account(self) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=httpx.Timeout(12.0), transport=self.transport) as session:
            response = await session.get(f"{self.base_url}/account", headers=self._headers())
        return self._parse(response)

    async def upload_image(self, data: bytes, filename: str) -> dict[str, Any]:
        if len(data) > 4 * 1024 * 1024:
            raise ClothsyAPIError(413, "IMAGE_TOO_LARGE", "Clothsy accepts JPEG or PNG images up to 4 MB.")
        headers = self._headers()
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0), transport=self.transport) as session:
            response = await session.post(
                f"{self.base_url}/images",
                headers=headers,
                files={"file": (filename, data, "image/jpeg")},
            )
        return self._parse(response)

    async def start_tryon(self, person: bytes, garment: bytes, title: str, idempotency_key: str) -> dict[str, Any]:
        person_image, garment_image = await self.upload_image(person, "person.jpg"), await self.upload_image(garment, "garment.jpg")
        payload = {
            "personImageId": person_image["id"],
            "garmentImageId": garment_image["id"],
            "title": title[:120],
            "consent": True,
        }
        headers = {**self._headers(), "Idempotency-Key": idempotency_key}
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0), transport=self.transport) as session:
            response = await session.post(f"{self.base_url}/tryons", headers=headers, json=payload)
        return self._parse(response)

    async def get_tryon(self, tryon_id: str) -> dict[str, Any]:
        headers = self._headers()
        async with httpx.AsyncClient(timeout=httpx.Timeout(12.0), transport=self.transport) as session:
            response = await session.get(f"{self.base_url}/tryons/{tryon_id}", headers=headers)
        return self._parse(response)
