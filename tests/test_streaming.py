import asyncio
import httpx
from models.omniroute_provider import OmniRouteProvider


def test_streaming_chunks():
    lines = [
        "data: {\"choices\":[{\"delta\":{\"content\":\"Hel\"}}]}",
        "data: {\"choices\":[{\"delta\":{\"content\":\"lo\"}}]}",
        "data: [DONE]",
    ]
    async def fake_aiter_lines(self):
        for l in lines:
            yield l
    def fake_stream(self, method, url, json=None, headers=None):
        class Resp:
            status_code = 200
            def raise_for_status(self): pass
            async def aiter_lines(self):
                for l in lines:
                    yield l
        class CM:
            async def __aenter__(self): return Resp()
            async def __aexit__(self, *a): return False
        return CM()
    httpx.AsyncClient.stream = fake_stream
    p = OmniRouteProvider("http://127.0.0.1:20128", api_key="k")

    async def main():
        chunks = []
        async for c in p.chat_stream([{"role":"user","content":"x"}], "m"):
            chunks.append(c)
        return chunks
    res = asyncio.get_event_loop().run_until_complete(main())
    assert res == ["Hel", "lo"]


def test_streaming_401():
    def fake_stream(self, method, url, json=None, headers=None):
        class Resp:
            status_code = 401
            def raise_for_status(self): pass
            async def aiter_lines(self):
                if False: yield None
        class CM:
            async def __aenter__(self): return Resp()
            async def __aexit__(self, *a): return False
        return CM()
    httpx.AsyncClient.stream = fake_stream
    p = OmniRouteProvider("http://127.0.0.1:20128", api_key="k")
    async def main():
        try:
            async for _ in p.chat_stream([{"role":"user","content":"x"}], "m"):
                pass
            return None
        except PermissionError as e:
            return str(e)
    res = asyncio.get_event_loop().run_until_complete(main())
    assert "401" in (res or "")
