"""Small offline library. Personal songs, measurement logs and skills stay separate from grades."""

from contextlib import contextmanager
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sqlite3
from uuid import uuid4


class Journal:
    def __init__(self, root):
        self.path = Path(root) / 'training.sqlite3'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS entries(kind TEXT,id TEXT,updated TEXT,data TEXT,PRIMARY KEY(kind,id))'
            )

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path)
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def put(db, kind, value):
        record = dict(value)
        key = record.setdefault('id', uuid4().hex)
        db.execute(
            'INSERT OR REPLACE INTO entries VALUES(?,?,?,?)',
            (kind, key, datetime.now().isoformat(), json.dumps(record, ensure_ascii=False)),
        )
        return record

    def save(self, kind, **value):
        with self.connect() as db:
            return self.put(db, kind, value)

    def get(self, kind, key):
        with self.connect() as db:
            row = db.execute('SELECT data FROM entries WHERE kind=? AND id=?', (kind, key)).fetchone()
            return json.loads(row[0]) if row else None

    def items(self, kind):
        with self.connect() as db:
            return [
                json.loads(row[0])
                for row in db.execute(
                    'SELECT data FROM entries WHERE kind=? ORDER BY updated DESC', (kind,)
                )
            ]

    def remove(self, kind, key):
        with self.connect() as db:
            db.execute('DELETE FROM entries WHERE kind=? AND id=?', (kind, key))

    def log(self, topic, name, value, unit, detail, *, source='自检', day=None, **extra):
        return self.save(
            'log',
            day=day or date.today().isoformat(),
            topic=topic,
            name=name,
            value=value,
            unit=unit,
            detail=detail,
            source=source,
            **extra,
        )

    def save_song(self, name, bpm, tracks, path=''):
        if not name.strip() or not 30 <= bpm <= 300:
            raise ValueError('请填写曲名和 30–300 的速度。')
        with self.connect() as db:
            song = self.put(db, 'song', dict(name=name.strip(), bpm=bpm, path=path, offset=0))
            for track in tracks:
                self.put(db, 'track', dict(track, song=song['id']))
            return song

    def sections(self, song):
        return sorted(
            (s for s in self.items('section') if s['song'] == song), key=lambda s: (s['first'], s['last'])
        )

    def section(self, song, name, first, last, bpm, note='', **options):
        if not self.get('song', song) or not name.strip() or not 1 <= first <= last <= 9999:
            raise ValueError('请填写段落名及正确的起止小节。')
        if not 30 <= bpm <= 300 or last - first >= 64:
            raise ValueError('每段最多 64 小节，速度 30–300 BPM。')
        return self.save(
            'section',
            song=song,
            name=name.strip(),
            first=first,
            last=last,
            bpm=bpm,
            note=note.strip(),
            **options,
        )

    def schedule(self, section, day=None):
        # One active song section, independent of the day's frozen order and timer.
        return self.save(
            'assignment', id='song', section=section['id'], day=day or date.today().isoformat()
        )

    def assigned(self):
        assignment = self.get('assignment', 'song')
        return self.get('section', assignment['section']) if assignment else None

    def skill(self, key, passed, day=None):
        today = day or date.today()
        prior = self.get('skill', key) or {}
        streak = prior.get('streak', 0) + 1 if passed else 0
        due = today + timedelta(days=(1, 2, 4, 7, 14)[min(streak, 4)])
        item = self.save(
            'skill', id=key, day=today.isoformat(), passed=passed, streak=streak, due=due.isoformat()
        )
        self.log('技能', key, int(passed), '次通过', '到期复习 ' + item['due'], day=today.isoformat())
        return item
