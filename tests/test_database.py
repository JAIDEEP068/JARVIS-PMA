import os, tempfile
from memory.database import Database, ConversationRepository


def test_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db = Database(path)
    repo = ConversationRepository(db)
    cid = repo.create("t")
    repo.save_messages(cid, [{"role":"user","content":"hi"}])
    assert repo.get_messages(cid) == [{"role":"user","content":"hi"}]
    assert len(repo.list()) == 1
    db.close()
    os.remove(path)
