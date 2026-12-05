import asyncio
import pytest
import httpx
import json
from models.omniroute_provider import OmniRouteProvider
from models.model_discovery import ModelDiscovery


def test_model_discovery(monkeypatch):
    async def fake_get(self, url, headers=None):
        class R:
            status_code = 200
            def json(self):
                return {"data": [{"id": "m1"}, {"id": "m2"}]}
            def raise_for_status(self):
                pass
        return R()
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    p = OmniRouteProvider("http://127.0.0.1:20128", api_key="k")
    md = ModelDiscovery(p)
    models = asyncio.get_event_loop().run_until_complete(md.discover())
    assert models == ["m1", "m2"]


def test_chat_nonstream(monkeypatch):
    async def fake_post(self, url, json=None, headers=None):
        class R:
            status_code = 200
            def json(self):
                return {"choices": [{"message": {"content": "hi"}}]}
            def raise_for_status(self):
                pass
        return R()
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    p = OmniRouteProvider("http://127.0.0.1:20128", api_key="k")
    res = asyncio.get_event_loop().run_until_complete(p.chat_complete([{"role":"user","content":"x"}], "m1"))
    assert res == ("hi", [])
