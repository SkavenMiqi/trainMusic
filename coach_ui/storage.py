import sqlite3

from .output_modes import DEFAULT_MODE


class History:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys = ON')
        self.db.executescript(f'''
            CREATE TABLE IF NOT EXISTS chats (
                id INTEGER PRIMARY KEY, title TEXT NOT NULL, pinned INTEGER NOT NULL DEFAULT 0,
                draft TEXT NOT NULL DEFAULT '', output_mode INTEGER NOT NULL DEFAULT {DEFAULT_MODE},
                updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
                role TEXT NOT NULL, text TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS messages_chat ON messages(chat_id, id);
            CREATE TABLE IF NOT EXISTS active_chat (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                chat_id INTEGER REFERENCES chats(id) ON DELETE SET NULL
            );
        ''')

    def create(self):
        with self.db:
            return self.db.execute("INSERT INTO chats(title) VALUES ('新对话')").lastrowid

    def active(self):
        row = self.db.execute('SELECT chat_id FROM active_chat WHERE singleton = 1').fetchone()
        if row and row[0]:
            return row[0]
        chats = self.search()
        chat = chats[0]['id'] if chats else self.create()
        self.activate(chat)
        return chat

    def activate(self, chat):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO active_chat VALUES (1, ?)', (chat,))

    def search(self, query=''):
        pattern = '%' + query.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        return self.db.execute('''SELECT * FROM chats WHERE title LIKE ? ESCAPE '\\' OR EXISTS
            (SELECT 1 FROM messages WHERE chat_id = chats.id AND text LIKE ? ESCAPE '\\')
            ORDER BY pinned DESC, updated DESC, id DESC''', (pattern, pattern)).fetchall()

    def messages(self, chat, limit=30, offset=0):
        rows = self.db.execute('''SELECT * FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ? OFFSET ?''',
                               (chat, limit, offset)).fetchall()
        return list(reversed(rows))

    def matching_message(self, chat, query):
        return next((row for row in self.messages(chat, -1) if query.casefold() in row['text'].casefold()), None)

    def append(self, chat, role, text):
        with self.db:
            if role == 'user':
                self.db.execute('''UPDATE chats SET title = ? WHERE id = ? AND title = '新对话'
                    AND NOT EXISTS (SELECT 1 FROM messages WHERE chat_id = ?)''', (text[:24], chat, chat))
            self.db.execute('INSERT INTO messages(chat_id, role, text) VALUES (?, ?, ?)', (chat, role, text))
            self.db.execute('UPDATE chats SET updated = CURRENT_TIMESTAMP WHERE id = ?', (chat,))

    def draft(self, chat):
        return self.db.execute('SELECT draft FROM chats WHERE id = ?', (chat,)).fetchone()[0]

    def save_draft(self, chat, text):
        with self.db:
            self.db.execute('UPDATE chats SET draft = ? WHERE id = ?', (text, chat))

    def output_mode(self, chat):
        return self.db.execute('SELECT output_mode FROM chats WHERE id = ?', (chat,)).fetchone()[0]

    def set_output_mode(self, chat, mode):
        with self.db:
            self.db.execute('UPDATE chats SET output_mode = ? WHERE id = ?', (mode, chat))

    def pin(self, chat):
        with self.db:
            self.db.execute('UPDATE chats SET pinned = 1 - pinned WHERE id = ?', (chat,))

    def rename(self, chat, name):
        with self.db:
            self.db.execute('UPDATE chats SET title = ? WHERE id = ?', (name.strip()[:80] or '新对话', chat))

    def delete(self, chat):
        with self.db:
            self.db.execute('DELETE FROM chats WHERE id = ?', (chat,))

    def close(self):
        self.db.close()
