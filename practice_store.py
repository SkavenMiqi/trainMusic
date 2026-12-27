from contextlib import contextmanager
from dataclasses import asdict
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
import time

from curriculum import EXERCISES, PRACTICE_TARGETS
from daily_plan import DailyPlan, SKILLS, build_plan, legacy_plan, minutes_for
from skill_progress import DIFFICULTIES, Skill, summarize


class PracticeStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            columns = {row['name'] for row in db.execute('PRAGMA table_info(exercise_attempt)')}
            if 'skill_id' not in columns:
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='practice_day'").fetchone():
                    backup = self.path.with_suffix('.before-v04.sqlite3')
                    if not backup.exists():
                        tmp = backup.with_suffix('.tmp.sqlite3')
                        copy = sqlite3.connect(tmp)
                        try:
                            db.backup(copy)
                        finally:
                            copy.close()
                        tmp.replace(backup)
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
                CREATE TABLE IF NOT EXISTS task_feedback (
                    day TEXT REFERENCES practice_day(day), round_no INTEGER, exercise TEXT,
                    difficulty TEXT NOT NULL, PRIMARY KEY(day, round_no, exercise)
                );
            ''')
            db.execute('BEGIN IMMEDIATE')
            for table, name, definition in (
                ('exercise_attempt', 'skill_id', 'TEXT'),
                ('exercise_attempt', 'round_no', 'INTEGER'),
                ('practice_item', 'active', 'INTEGER NOT NULL DEFAULT 1'),
            ):
                if name not in {r['name'] for r in db.execute(f'PRAGMA table_info({table})')}:
                    db.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')
            db.execute('CREATE INDEX IF NOT EXISTS attempts_by_skill ON exercise_attempt(skill_id,id)')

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
        active = {r[0] for r in db.execute('SELECT exercise FROM practice_item WHERE day=? AND active=1', (slot,))}
        if active:
            by_key = {key: item for key, item in by_key.items() if key in active}
        keys = row[0].split(',') if row else []
        ordered = [by_key.pop(key) for key in keys if key in by_key]
        return tuple(ordered + list(by_key.values()))

    @staticmethod
    def _save_sequence(db, slot, keys, expected=None):
        expected = set(expected) if expected else {item.key for item in EXERCISES}
        if len(keys) != len(expected) or set(keys) != expected:
            raise ValueError('计划中的每项练习必须恰好出现一次。')
        db.execute('INSERT OR REPLACE INTO practice_sequence VALUES (?, ?)', (slot, ','.join(keys)))

    def save_template(self, mode, keys):
        minutes_for(mode)
        with self.connect() as db:
            self._save_sequence(db, mode, keys)

    @staticmethod
    def _plan(db, day, mode, *, short=False, focus_choice=''):
        milestones = {row[0] for row in db.execute('SELECT stage FROM milestone WHERE completed_on <= ?', (day,))}
        recent, gaps = {}, {}
        for key in SKILLS:
            rows = db.execute('''SELECT clean,day FROM exercise_attempt
                                 WHERE exercise=? AND day<=? AND skill_id IS NOT NULL
                                 ORDER BY day DESC,id DESC LIMIT 3''', (key, day)).fetchall()
            recent[key] = [bool(row['clean']) for row in rows]
            if rows:
                gaps[key] = (date.fromisoformat(day) - date.fromisoformat(rows[0]['day'])).days
        return build_plan(day, mode, milestones, recent, short=short, focus_choice=focus_choice, gaps=gaps)

    def preview(self, day, mode, *, short=False, focus_choice=''):
        with self.connect() as db:
            return self._plan(db, day, mode, short=short, focus_choice=focus_choice)

    @classmethod
    def _save_plan(cls, db, day, mode, keys, short, focus_choice):
        plan = cls._plan(db, day, mode, short=short, focus_choice=focus_choice)
        if keys is None:
            keys = list(plan.minutes) if short else [e.key for e in cls._sequence(db, mode)]
        cls._save_sequence(db, day, keys, plan.minutes)
        db.executemany('''INSERT INTO practice_item(day,exercise,active) VALUES (?,?,?)
                          ON CONFLICT(day,exercise) DO UPDATE SET active=excluded.active''',
                       ((day, e.key, int(e.key in plan.minutes)) for e in EXERCISES))
        db.execute('''INSERT INTO daily_plan(day, snapshot) VALUES (?, ?)
                      ON CONFLICT(day) DO UPDATE SET snapshot=excluded.snapshot''',
                   (day, json.dumps(asdict(plan))))

    @staticmethod
    def plan_for(session):
        if session['snapshot']:
            return DailyPlan(**json.loads(session['snapshot']))
        return legacy_plan(session['mode'])

    def deploy(self, day, mode, keys=None, *, short=False, focus_choice=''):
        minutes_for(mode)
        with self.connect() as db:
            added = db.execute('INSERT OR IGNORE INTO practice_day(day, mode, active_since) VALUES (?, ?, ?)',
                               (day, mode, time.time()))
            if added.rowcount:
                self._save_plan(db, day, mode, keys, short, focus_choice)

    def get_day(self, day):
        with self.connect() as db:
            session = db.execute('''SELECT practice_day.*, snapshot, COALESCE(item_start, 0) AS item_start,
                                    COALESCE((SELECT MAX(elapsed_end) FROM completed_round
                                              WHERE day=practice_day.day), 0) AS round_start
                                    FROM practice_day LEFT JOIN daily_plan USING(day)
                                    WHERE day = ?''', (day,)).fetchone()
            items = db.execute('SELECT exercise, done FROM practice_item WHERE day = ? AND active=1', (day,))
            return session, {item['exercise']: bool(item['done']) for item in items}

    def change_mode(self, day, mode, keys=None, *, short=False, focus_choice='', keep_plan=False):
        minutes_for(mode)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute('''SELECT practice_day.*, snapshot FROM practice_day
                                LEFT JOIN daily_plan USING(day) WHERE day=?''', (day,)).fetchone()
            if old is None:
                raise ValueError('请先部署今日练习。')
            previous = self._current(db, day)
            if keep_plan and previous and old['mode'] == mode:
                self._save_sequence(db, day, keys, self.plan_for(old).minutes)
                self._update_item_clock(db, day, previous)
                return
            if previous is None and db.execute(
                    'SELECT 1 FROM practice_item WHERE day=? AND active=1', (day,)).fetchone():
                order = ','.join(item.key for item in self._sequence(db, day))
                db.execute('''INSERT INTO completed_round
                              SELECT ?, COUNT(*)+1, ?, ?, ?, ? FROM completed_round WHERE day=?''',
                           (day, old['mode'], self.elapsed(old), old['snapshot'], order, day))
                db.execute('UPDATE practice_item SET done=0 WHERE day=?', (day,))
                db.execute('UPDATE practice_day SET active_since=? WHERE day=?', (time.time(), day))
            elif keys is None and not short and len(self._sequence(db, day)) == len(EXERCISES):
                keys = [item.key for item in self._sequence(db, day)]
            db.execute('UPDATE practice_day SET mode=? WHERE day=?', (mode, day))
            self._save_plan(db, day, mode, keys, short, focus_choice)
            self._update_item_clock(db, day, previous)
            if self._current(db, day) is None:
                self._pause(db, day)

    @classmethod
    def _current(cls, db, day):
        pending = {row[0] for row in db.execute('SELECT exercise FROM practice_item WHERE day=? AND done=0 AND active=1', (day,))}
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
            elif self._current(db, day):
                db.execute('UPDATE practice_day SET active_since = ? WHERE day = ?', (time.time(), day))

    def toggle_item(self, day, exercise):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            previous = self._current(db, day)
            self._toggle(db, day, exercise, previous)

    def _toggle(self, db, day, exercise, previous):
        changed = db.execute('UPDATE practice_item SET done=1-done WHERE day=? AND exercise=? AND active=1',
                             (day, exercise))
        if not changed.rowcount:
            raise ValueError('该项目不在本轮计划内。')
        self._update_item_clock(db, day, previous)
        if self._current(db, day) is None:
            self._pause(db, day)

    def save_note(self, day, note):
        with self.connect() as db:
            db.execute('UPDATE practice_day SET note = ? WHERE day = ?', (note.strip(), day))

    def round_elapsed(self, session):
        return self.elapsed(session) - session['round_start']

    def history(self):
        with self.connect() as db:
            rows = db.execute('''SELECT practice_day.*, COUNT(practice_item.exercise) AS total,
                                 COALESCE(SUM(practice_item.done), 0) AS done,
                                 (SELECT COUNT(*) FROM completed_round WHERE day=practice_day.day) AS previous_rounds,
                                 (SELECT exercise_keys FROM completed_round WHERE day=practice_day.day
                                  ORDER BY number DESC LIMIT 1) AS finished
                                 FROM practice_day LEFT JOIN practice_item ON
                                 practice_item.day=practice_day.day AND practice_item.active=1
                                 GROUP BY practice_day.day ORDER BY practice_day.day DESC''')
            history = []
            for row in rows:
                item = dict(row)
                item['current_done'], item['current_total'] = item['done'], item['total']
                # Preserve credit for the last completed round without claiming six
                # tasks were completed when only a three-task round was finished.
                if item['finished'] and item['done'] < item['total']:
                    item['done'] = item['total'] = len(item['finished'].split(','))
                history.append(item)
            return history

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

    @staticmethod
    def _round(db, day):
        return db.execute('SELECT COUNT(*)+1 FROM completed_round WHERE day=?', (day,)).fetchone()[0]

    def record_attempt(self, day, exercise, bpm, clean, note='', *, passage='', method='整句',
                       signature='4/4', division=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            return self._record(db, day, exercise, bpm, clean, note, passage=passage, method=method,
                                signature=signature, division=division)

    def _record(self, db, day, exercise, bpm, clean, note, **context):
        if exercise not in PRACTICE_TARGETS:
            raise ValueError('该练习不支持速度记录。')
        if type(bpm) is not int or not 30 <= bpm <= 300:
            raise ValueError('BPM 必须为 30–300 的整数。')
        if type(clean) is not bool:
            raise ValueError('请选择本轮是否达到自检标准。')
        note = note.strip()
        if len(note) > 1000:
            raise ValueError('练习记录请控制在 1000 字以内。')
        session = db.execute('''SELECT mode,snapshot FROM practice_day
                                LEFT JOIN daily_plan USING(day) WHERE day=?''', (day,)).fetchone()
        if not session:
            raise ValueError('请先开始今日练习，再保存本轮记录。')
        skill = Skill.make(exercise, self.plan_for(session).stage, **context)
        db.execute('''INSERT INTO exercise_attempt(day, exercise, bpm, clean, note, created_at, skill_id, round_no)
                      VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                   (day, exercise, bpm, clean, note, time.time(), skill.id, self._round(db, day)))
        return skill

    @classmethod
    def _recorded(cls, db, day, exercise):
        return db.execute('''SELECT 1 FROM exercise_attempt WHERE day=? AND exercise=? AND round_no=? LIMIT 1''',
                          (day, exercise, cls._round(db, day))).fetchone() is not None

    def recorded(self, day, exercise):
        with self.connect() as db:
            return self._recorded(db, day, exercise)

    def finish_task(self, day, exercise, difficulty, bpm, clean=None, *, signature='4/4', division=None):
        """End the active task once. An existing detailed attempt wins over the home shortcut."""
        if difficulty not in DIFFICULTIES:
            raise ValueError('请选择练习感受。')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if self._current(db, day) != exercise:
                raise ValueError('当前练习已改变。')
            if clean is not None and not self._recorded(db, day, exercise):
                self._record(db, day, exercise, bpm, clean, '首页自检', signature=signature, division=division)
            db.execute('INSERT OR REPLACE INTO task_feedback VALUES (?,?,?,?)',
                       (day, self._round(db, day), exercise, difficulty))
            self._toggle(db, day, exercise, exercise)

    def feedback(self, day):
        with self.connect() as db:
            return {r['exercise']: r['difficulty'] for r in db.execute(
                'SELECT * FROM task_feedback WHERE day=? AND round_no=?', (day, self._round(db, day)))}

    def skill_progress(self, exercise=None):
        with self.connect() as db:
            if exercise is not None:
                return summarize(db.execute('SELECT * FROM exercise_attempt WHERE exercise=? ORDER BY id',
                                            (exercise,)))
            return summarize(db.execute('SELECT * FROM exercise_attempt ORDER BY id'))

    def exercise_progress(self, stage=1):
        progress = self.skill_progress()
        return {key: progress[skill.id] for key in SKILLS
                if (skill := Skill.make(key, stage)).id in progress}

    def recent_attempts(self, limit=10):
        with self.connect() as db:
            return db.execute('SELECT * FROM exercise_attempt ORDER BY id DESC LIMIT ?', (limit,)).fetchall()

    def day_attempts(self, day):
        with self.connect() as db:
            return db.execute('SELECT * FROM exercise_attempt WHERE day = ? ORDER BY id DESC', (day,)).fetchall()

    def round_attempts(self, day):
        with self.connect() as db:
            return db.execute('''SELECT * FROM exercise_attempt WHERE day=? AND round_no=? ORDER BY id DESC''',
                              (day, self._round(db, day))).fetchall()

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
