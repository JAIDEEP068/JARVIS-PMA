import sqlite3, os, json, datetime


class Database:
    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.execute("""CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            created_at TEXT,
            messages TEXT
        )""")
        self.conn.commit()

    def close(self):
        self.conn.close()


class ConversationRepository:
    def __init__(self, db: Database):
        self.db = db

    def create(self, title="New Chat"):
        cur = self.db.conn.execute("INSERT INTO conversations (title, created_at, messages) VALUES (?,?,?)",
                                   (title, datetime.datetime.utcnow().isoformat(), "[]"))
        self.db.conn.commit()
        return cur.lastrowid

    def list(self):
        rows = self.db.conn.execute("SELECT id, title, created_at FROM conversations ORDER BY id DESC").fetchall()
        return [{"id": r[0], "title": r[1], "created_at": r[2]} for r in rows]

    def get_messages(self, conv_id):
        row = self.db.conn.execute("SELECT messages FROM conversations WHERE id=?", (conv_id,)).fetchone()
        return json.loads(row[0]) if row else []

    def save_messages(self, conv_id, messages):
        self.db.conn.execute("UPDATE conversations SET messages=? WHERE id=?", (json.dumps(messages), conv_id))
        self.db.conn.commit()

    def update_title(self, conv_id, title):
        self.db.conn.execute("UPDATE conversations SET title=? WHERE id=?", (title, conv_id))
        self.db.conn.commit()

    def delete(self, conv_id):
        self.db.conn.execute("DELETE FROM conversations WHERE id=?", (conv_id,))
        self.db.conn.commit()
