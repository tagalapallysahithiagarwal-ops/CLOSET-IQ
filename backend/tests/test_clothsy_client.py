import asyncio
import json
import httpx
from app.services.clothsy_client import ClothsyClient, BASE_URL

def test_documented_clothsy_http_contract(monkeypatch):
    monkeypatch.setenv("CLOTHSY_API_KEY", "clothsy_live_test_only")
    requests = []
    uploaded = 0

    def handler(request: httpx.Request):
        nonlocal uploaded
        requests.append(request)
        assert request.headers["authorization"] == "Bearer clothsy_live_test_only"
        if request.url.path == "/api/v1/account":
            return httpx.Response(200, json={"credits": 99, "scope": "account"}, request=request)
        if request.url.path == "/api/v1/images":
            uploaded += 1
            assert request.method == "POST"
            assert "multipart/form-data" in request.headers["content-type"]
            assert b"name=\"file\"" in request.content
            return httpx.Response(201, json={"id": f"img_test_{uploaded}", "expiresAt": "2027-01-01T00:00:00Z"}, request=request)
        if request.url.path == "/api/v1/tryons" and request.method == "POST":
            assert request.headers["idempotency-key"] == "closet-iq-test-123"
            body = json.loads(request.content)
            assert body == {"personImageId":"img_test_1", "garmentImageId":"img_test_2", "title":"Linen jacket", "consent":True}
            return httpx.Response(202, json={"id":"remote-test-id", "status":"pending", "pollUrl":"/api/v1/tryons/remote-test-id"}, request=request)
        if request.url.path == "/api/v1/tryons/remote-test-id":
            return httpx.Response(200, json={"id":"remote-test-id", "status":"success", "resultUrl":"https://api.clothsyai.fabricvton.com/i/result.jpg"}, request=request)
        return httpx.Response(404, json={"error":"NOT_FOUND"}, request=request)

    async def exercise():
        client = ClothsyClient(transport=httpx.MockTransport(handler))
        account = await client.account()
        started = await client.start_tryon(b"person-jpeg", b"garment-jpeg", "Linen jacket", "closet-iq-test-123")
        finished = await client.get_tryon(started["id"])
        return account, started, finished

    account, started, finished = asyncio.run(exercise())
    assert account["credits"] == 99
    assert uploaded == 2
    assert started["status"] == "pending"
    assert finished["resultUrl"].endswith("result.jpg")
    assert all(request.url.host == "api.clothsyai.fabricvton.com" for request in requests)
