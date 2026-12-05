import httpx
import json
import logging
from typing import List

logger = logging.getLogger("jarvis.omniroute")


class OmniRouteProvider:
    def __init__(self, base_url, api_key=None, connection_timeout=10, request_timeout=120):
        self.base_url = base_url.rstrip("/")
        # Normalize: strip a trailing /v1 so endpoints are built consistently
        if self.base_url.endswith("/v1"):
            self.base_url = self.base_url[:-3].rstrip("/")
        self.api_key = api_key
        self.connection_timeout = connection_timeout
        self.request_timeout = request_timeout
        self._cancel = False

    def _headers(self):
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    async def health(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=self.connection_timeout) as c:
                r = await c.get(f"{self.base_url}/api/monitoring/health")
                return r.status_code == 200
        except Exception as e:
            logger.error("health check failed: %s", e)
            return False

    async def list_models(self) -> List[str]:
        async with httpx.AsyncClient(timeout=self.connection_timeout) as c:
            r = await c.get(f"{self.base_url}/v1/models", headers=self._headers())
            if r.status_code == 401:
                raise PermissionError("Authentication required (401). Configure API key in Settings.")
            if r.status_code == 403:
                raise PermissionError("Access forbidden (403).")
            r.raise_for_status()
            try:
                data = r.json()
            except Exception as e:
                raise ValueError(f"Invalid JSON response: {e}")
            if not isinstance(data, dict):
                raise ValueError("Unexpected response structure")
            models_data = data.get("data")
            if not isinstance(models_data, list):
                # Some servers return {"models": [...]}
                models_data = data.get("models", [])
            if not isinstance(models_data, list):
                raise ValueError("Models list missing")
            ids = []
            for m in models_data:
                if isinstance(m, dict):
                    mid = m.get("id") or m.get("name")
                    if mid:
                        ids.append(str(mid))
                elif isinstance(m, str):
                    ids.append(m)
            return ids

    async def chat_complete(self, messages, model, tools=None):
        self._cancel = False
        payload = {"model": model, "messages": messages, "stream": False}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        async with httpx.AsyncClient(timeout=self.request_timeout) as c:
            r = await c.post(f"{self.base_url}/v1/chat/completions", json=payload, headers=self._headers())
            if r.status_code == 401:
                raise PermissionError("Authentication required (401).")
            r.raise_for_status()
            try:
                data = r.json()
            except Exception as e:
                raise ValueError(f"Invalid JSON: {e}")
            if not isinstance(data, dict):
                raise ValueError("Unexpected response structure")
            choices = data.get("choices")
            if not isinstance(choices, list) or not choices:
                raise ValueError("No choices in response")
            msg = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
            content = msg.get("content")
            tool_calls = msg.get("tool_calls") or []
            return content, tool_calls

    async def chat_stream(self, messages, model):
        self._cancel = False
        payload = {"model": model, "messages": messages, "stream": True}
        async with httpx.AsyncClient(timeout=self.request_timeout) as c:
            async with c.stream("POST", f"{self.base_url}/v1/chat/completions", json=payload, headers=self._headers()) as resp:
                if resp.status_code == 401:
                    raise PermissionError("Authentication required (401).")
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if self._cancel:
                        break
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except Exception:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    choices = obj.get("choices")
                    if not isinstance(choices, list) or not choices:
                        continue
                    first = choices[0]
                    if not isinstance(first, dict):
                        continue
                    delta = first.get("delta", {}) or {}
                    content = delta.get("content")
                    if content:
                        yield content

    def cancel(self):
        self._cancel = True
