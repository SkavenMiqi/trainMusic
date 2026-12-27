from contextlib import contextmanager
from dataclasses import asdict
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
import time

from curriculum import EXERCISES, PRACTICE_TARGETS
from daily_plan import DailyPlan, SKILLS, build_plan, legacy_plan, minutes_for


class PracticeStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS practice_day (
                    day TEXT PRIMARY KEY, mode TEXT NOT NULL,
                    active_since REAL, elapsed REAL NOT NULL DEFAULT 0,
                    note TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS practice_item (
                    day TEXT NOT NULL REFERENCES practice_day(day),
                    exercise TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (day, exercise)
                );
                CREATE TABLE IF NOT EXISTS practice_sequence (
                    slot TEXT PRIMARY KEY, exercise_keys TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS daily_plan (
                    day TEXT PRIMARY KEY REFERENCES practice_day(day),
                    snapshot TEXT NOT NULL, item_start INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS completed_round (
                    day TEXT REFERENCES practice_day(day), number INTEGER, mode TEXT,
                    elapsed_end INTEGER, snapshot TEXT, exercise_keys TEXT,
                    PRIMARY KEY(day, number)
                );
                CREATE TABLE IF NOT EXISTS milestone (
                    stage INTEGER PRIMARY KEY, completed_on TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS review (
                    week TEXT PRIMARY KEY, note TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS exercise_attempt (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    day TEXT NOT NULL REFERENCES practice_day(day),
                    exercise TEXT NOT NULL, bpm INTEGER NOT NULL CHECK (bpm BETWEEN 30 AND 300),
                    clean INTEGER NOT NULL CHECK (clean IN (0, 1)),
                    note TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS attempt_exercise ON exercise_attempt(exercise, id);
            ''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            db.execute('PRAGMA foreign_keys = ON')
            with db:
                yield db
        finally:
            db.close()

    def sequence(self, slot):
        """Read a mode's template or a deployed day's independent sequence."""
        with self.connect() as db:
            return self._sequence(db, slot)

    @staticmethod
    def _sequence(db, slot):
        row = db.execute('SELECT exercise_keys FROM practice_sequence WHERE slot=?', (slot,)).fetchone()
        by_key = {item.key: item for item in EXERCISES}
        keys = row[0].split(',') if row else []
        ordered = [by_key.pop(key) for key in keys if key in by_key]
        return tuple(ordered + list(by_key.values()))

    @staticmethod
    def _save_sequence(db, slot, keys):
        if len(keys) != len(EXERCISES) or set(keys) != {item.key for item in EXERCISES}:
            raise ValueError('计划必须包含全部六项练习，各一次。')
        db.execute('INSERT OR REPLACE INTO practice_sequence VALUES (?, ?)', (slot, ','.join(keys)))

    def save_template(self, mode, keys):
        minutes_for(mode)
        with self.connect() as db:
            self._save_sequence(db, mode, keys)

    @staticmethod
    def _plan(db, day, mode):
        milestones = {row[0] for row in db.execute('SELECT stage FROM milestone WHERE completed_on <= ?', (day,))}
        recent = {}
        for key in SKILLS:
            rows = db.execute('''SELECT clean FROM exercise_attempt WHERE exercise=? AND day<=?
                                 ORDER BY id DESC LIMIT 3''', (key, day))
            recent[key] = [bool(row[0]) for row in rows]
        return build_plan(day, mode, milestones, recent)

    def preview(self, day, mode):
        with self.connect() as db:
            return self._plan(db, day, mode)

    @classmethod
    def _save_plan(cls, db, day, mode):
        plan = cls._plan(db, day, mode)
        db.execute('''INSERT INTO daily_plan(day, snapshot) VALUES (?, ?)
                      ON CONFLICT(day) DO UPDATE SET snapshot=excluded.snapshot''',
                   (day, json.dumps(asdict(plan))))

    @staticmethod
    def plan_for(session):
        if session['snapshot']:
            return DailyPlan(**json.loads(session['snapshot']))
        return legacy_plan(session['mode'])

    def deploy(self, day, mode, keys=None):
        minutes_for(mode)
        with self.connect() as db:
            added = db.execute('INSERT OR IGNORE INTO practice_day(day, mode, active_since) VALUES (?, ?, ?)',
                               (day, mode, time.time()))
            if added.rowcount:
                self._save_plan(db, day, mode)
                if keys is None:
                    db.execute('INSERT INTO practice_sequence SELECT ?, exercise_keys FROM practice_sequence WHERE slot=?',
                               (day, mode))
                else:
                    self._save_sequence(db, day, keys)
            db.executemany('INSERT OR IGNORE INTO practice_item(day, exercise) VALUES (?, ?)',
                           ((day, exercise.key) for exercise in EXERCISES))

    def get_day(self, day):
        with self.connect() as db:
            session = db.execute('''SELECT practice_day.*, snapshot, COALESCE(item_start, 0) AS item_start,
                                    COALESCE((SELECT MAX(elapsed_end) FROM completed_round
                                              WHERE day=practice_day.day), 0) AS round_start
                                    FROM practice_day LEFT JOIN daily_plan USING(day)
                                    WHERE day = ?''', (day,)).fetchone()
            items = db.execute('SELECT exercise, done FROM practice_item WHERE day = ?', (day,))
            return session, {item['exercise']: bool(item['done']) for item in items}

    def change_mode(self, day, mode, keys=None):
        minutes_for(mode)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute('''SELECT practice_day.*, snapshot FROM practice_day
                                LEFT JOIN daily_plan USING(day) WHERE day=?''', (day,)).fetchone()
            if old is None:
                raise ValueError('请先部署今日练习。')
            previous = self._current(db, day)
            if previous is None and db.execute(
                    'SELECT COUNT(*) FROM practice_item WHERE day=? AND done=1', (day,)).fetchone()[0] == len(EXERCISES):
                order = ','.join(item.key for item in self._sequence(db, day))
                db.execute('''INSERT INTO completed_round
                              SELECT ?, COUNT(*)+1, ?, ?, ?, ? FROM completed_round WHERE day=?''',
                           (day, old['mode'], self.elapsed(old), old['snapshot'], order, day))
                db.execute('UPDATE practice_item SET done=0 WHERE day=?', (day,))
                db.execute('UPDATE practice_day SET active_since=? WHERE day=?', (time.time(), day))
            db.execute('UPDATE practice_day SET mode=? WHERE day=?', (mode, day))
            self._save_plan(db, day, mode)
            if keys is not None:
                self._save_sequence(db, day, keys)
            self._update_item_clock(db, day, previous)

    @classmethod
    def _current(cls, db, day):
        pending = {row[0] for row in db.execute('SELECT exercise FROM practice_item WHERE day=? AND done=0', (day,))}
        return next((item.key for item in cls._sequence(db, day) if item.key in pending), None)

    def _update_item_clock(self, db, day, previous):
        # Offset against total active seconds so both clocks share pause/resume.
        if previous != self._current(db, day):
            session = db.execute('SELECT * FROM practice_day WHERE day=?', (day,)).fetchone()
            db.execute('UPDATE daily_plan SET item_start=? WHERE day=?', (self.elapsed(session), day))

    @staticmethod
    def elapsed(session):
        since = session['active_since']
        return int(session['elapsed'] + (max(0, time.time() - since) if since is not None else 0))

    def _pause(self, db, day):
        db.execute('''UPDATE practice_day SET elapsed = elapsed + MAX(0, ? - active_since),
                      active_since = NULL WHERE day = ? AND active_since IS NOT NULL''',
                   (time.time(), day))

    def pause(self, day):
        with self.connect() as db:
            self._pause(db, day)

    def toggle_timer(self, day):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            session = db.execute('SELECT active_since FROM practice_day WHERE day = ?', (day,)).fetchone()
            if session is None:
                return
            if session['active_since'] is not None:
                self._pause(db, day)
            elif db.execute('SELECT 1 FROM practice_item WHERE day = ? AND done = 0', (day,)).fetchone():
                db.execute('UPDATE practice_day SET active_since = ? WHERE day = ?', (time.time(), day))

    def toggle_item(self, day, exercise):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            previous = self._current(db, day)
            db.execute('UPDATE practice_item SET done = 1 - done WHERE day = ? AND exercise = ?',
                       (day, exercise))
            self._update_item_clock(db, day, previous)
            if not db.execute('SELECT 1 FROM practice_item WHERE day = ? AND done = 0', (day,)).fetchone():
                self._pause(db, day)

    def save_note(self, day, note):
        with self.connect() as db:
            db.execute('UPDATE practice_day SET note = ? WHERE day = ?', (note.strip(), day))

    def round_elapsed(self, session):
        return self.elapsed(session) - session['round_start']

    def history(self):
        with self.connect() as db:
            return db.execute('''SELECT practice_day.*, CASE WHEN EXISTS (
                                 SELECT 1 FROM completed_round WHERE day=practice_day.day)
                                 THEN COUNT(practice_item.exercise)
                                 ELSE COALESCE(SUM(practice_item.done), 0) END AS done
                                 FROM practice_day LEFT JOIN practice_item USING (day)
                                 GROUP BY day ORDER BY day DESC''').fetchall()

    def milestones(self):
        with self.connect() as db:
            return dict(db.execute('SELECT stage, completed_on FROM milestone'))

    def toggle_milestone(self, stage, day):
        with self.connect() as db:
            deleted = db.execute('DELETE FROM milestone WHERE stage = ?', (stage,))
            if not deleted.rowcount:
                db.execute('INSERT INTO milestone VALUES (?, ?)', (stage, day))

    def get_review(self, week):
        with self.connect() as db:
            row = db.execute('SELECT note FROM review WHERE week = ?', (week,)).fetchone()
            return row['note'] if row else ''

    def save_review(self, week, note):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO review VALUES (?, ?)', (week, note.strip()))

    def record_attempt(self, day, exercise, bpm, clean, note=''):
        if exercise not in PRACTICE_TARGETS:
            raise ValueError('该练习不支持速度记录。')
        if type(bpm) is not int or not 30 <= bpm <= 300:
            raise ValueError('BPM 必须为 30–300 的整数。')
        if type(clean) is not bool:
            raise ValueError('请选择本轮是否达到自检标准。')
        note = note.strip()
        if len(note) > 1000:
            raise ValueError('练习记录请控制在 1000 字以内。')
        with self.connect() as db:
            if not db.execute('SELECT 1 FROM practice_day WHERE day = ?', (day,)).fetchone():
                raise ValueError('请先部署今日练习，再保存本轮记录。')
            db.execute('''INSERT INTO exercise_attempt(day, exercise, bpm, clean, note, created_at)
                          VALUES (?, ?, ?, ?, ?, ?)''', (day, exercise, bpm, clean, note, time.time()))

    def exercise_progress(self):
        with self.connect() as db:
            rows = db.execute('SELECT * FROM exercise_attempt ORDER BY id').fetchall()
        result = {}
        for row in rows:
            item = result.setdefault(row['exercise'], dict(latest=None, best=None, first=None, count=0))
            item['latest'] = dict(row)
            item['count'] += 1
            if row['clean']:
                item['first'] = row['bpm'] if item['first'] is None else item['first']
                item['best'] = max(item['best'] or 0, row['bpm'])
        return result

    def recent_attempts(self, limit=10):
        with self.connect() as db:
            return db.execute('SELECT * FROM exercise_attempt ORDER BY id DESC LIMIT ?', (limit,)).fetchall()

    def day_attempts(self, day):
        with self.connect() as db:
            return db.execute('SELECT * FROM exercise_attempt WHERE day = ? ORDER BY id DESC', (day,)).fetchall()

    def statistics(self, today):
        today = date.fromisoformat(today)
        history = self.history()
        practiced = {row['day'] for row in history if row['done'] or self.elapsed(row) > 0}
        with self.connect() as db:
            practiced.update(row['day'] for row in db.execute('SELECT DISTINCT day FROM exercise_attempt'))
        cursor = today if today.isoformat() in practiced else today - timedelta(days=1)
        streak = 0
        while cursor.isoformat() in practiced:
            streak += 1
            cursor -= timedelta(days=1)
        week = (today - timedelta(days=today.weekday())).isoformat()
        weekly = [row for row in history if week <= row['day'] <= today.isoformat()]
        return dict(streak=streak, practiced_days=len(practiced),
                    week_days=sum(row['day'] in practiced for row in weekly),
                    week_seconds=sum(self.elapsed(row) for row in weekly))
