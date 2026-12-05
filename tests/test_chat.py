import asyncio
from app.services.chat_service import ChatService
from models.omniroute_provider import OmniRouteProvider


def test_chat_service_history(monkeypatch):
    async def fake_post(self, url, json=None, headers=None):
        class R:
            status_code = 200
            def json(self):
                return {"choices": [{"message": {"content": "pong"}}]}
            def raise_for_status(self):
                pass
        return R()
    import httpx
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    p = OmniRouteProvider("http://127.0.0.1:20128", api_key="k")
    cs = ChatService(p)
    res = asyncio.get_event_loop().run_until_complete(cs.send("ping", "m", stream=False))
    assert res == "pong"
    assert len(cs.messages) == 2
