import asyncio
import pytest
import httpx
from models.omniroute_provider import OmniRouteProvider


def test_health_ok(monkeypatch):
    async def fake_get(self, url):
        class R:
            status_code = 200
        return R()
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    p = OmniRouteProvider("http://127.0.0.1:20128")
    assert asyncio.get_event_loop().run_until_complete(p.health()) is True
