import asyncio, os, tempfile
import httpx
from memory.database import Database, ConversationRepository
from app.services.chat_service import ChatService
from models.omniroute_provider import OmniRouteProvider


def test_persistence_and_context():
    fd, path = tempfile.mkstemp(suffix=".db"); os.close(fd)
    db = Database(path); repo = ConversationRepository(db)
    prov = OmniRouteProvider("http://127.0.0.1:20128", api_key="k")
    cs = ChatService(prov, repo)
    cs.new_conversation(); cid = repo.create("t")
    cs.messages = [{"role": "user", "content": "ZEBRA-UNIQUE-42"}, {"role": "assistant", "content": "noted"}]
    repo.save_messages(cid, cs.messages)
    # restart
    cs2 = ChatService(prov, repo)
    cs2.messages = repo.get_messages(cid)
    assert cs2.messages[0]["content"] == "ZEBRA-UNIQUE-42"
    captured = {}
    async def fake_post(self, url, json=None, headers=None):
        captured["payload"] = json
        class R:
            status_code = 200
            def json(self): return {"choices": [{"message": {"content": "ok"}}]}
            def raise_for_status(self): pass
        return R()
    httpx.AsyncClient.post = fake_post
    asyncio.get_event_loop().run_until_complete(cs2.send("recall?", "m", stream=False))
    assert len(captured["payload"]["messages"]) == 4
    db.close(); os.remove(path)
