"""Portable data-only archives. Stage a restore before moving any personal files."""

from datetime import date, datetime
import json
from pathlib import Path
import re
import shutil
from math import isfinite
from time import time
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

from curriculum import EXERCISES
from daily_plan import SKILLS, minutes_for
from practice_store import PracticeStore
from practice_recordings import RecordingLibrary
from repertoire import check_backing, event
from training_store import Journal
from skill_progress import Skill

TABLES = (
    'practice_day',
    'practice_item',
    'practice_sequence',
    'daily_plan',
    'completed_round',
    'milestone',
    'review',
    'exercise_attempt',
    'task_feedback',
)
KINDS = {'song', 'section', 'track', 'assignment', 'skill', 'log', 'proposal'}
FILES = ('practice.sqlite3', 'training.sqlite3', 'focus-keys.json', 'recordings', 'backing')
MEDIA = re.compile(
    r'(recordings/([a-f0-9]{32}\.(json|wav)|next-[1-5]-[a-z]+\.json)|backing/[a-f0-9]{32}\.wav)'
)
FORMAT = 1


def snapshot(root, media=False):
    root = Path(root)
    practice = PracticeStore(root / 'practice.sqlite3')
    journal = Journal(root)
    payload = dict(
        format=FORMAT,
        version='1.0.0',
        time=datetime.now().isoformat(timespec='seconds'),
        tables={},
        journal=[],
        media=media,
    )
    with practice.connect() as db:
        db.execute('BEGIN')
        for table in TABLES:
            payload['tables'][table] = [dict(r) for r in db.execute(f'SELECT * FROM {table}')]
        now = time()
        for day in payload['tables']['practice_day']:
            if day['active_since'] is not None:
                day['elapsed'] += max(0, now - day['active_since'])
            day['active_since'] = None
    files = {}
    with journal.connect() as db:
        for kind, uid, updated, raw in db.execute('SELECT kind,id,updated,data FROM entries'):
            if kind not in KINDS:
                continue
            value = json.loads(raw)
            if kind == 'song':
                path = Path(value.pop('path', ''))
                if (
                    media
                    and path.suffix.lower() == '.wav'
                    and path.is_file()
                    and re.fullmatch('[0-9a-f]{32}', uid)
                ):
                    files['backing/' + uid + '.wav'] = path
                value['linked'] = bool(path.name or value.get('linked'))
            payload['journal'].append([kind, uid, updated, value])
    if (root / 'focus-keys.json').exists():
        payload['keys'] = json.loads((root / 'focus-keys.json').read_text(encoding='utf8'))
    for path in (root / 'recordings').glob('*'):
        name = 'recordings/' + path.name
        if not MEDIA.fullmatch(name) or not path.is_file() or path.is_symlink():
            continue
        if path.name.startswith('next-') or (media and path.with_suffix('.json').is_file()):
            files[name] = path
    payload['files'] = sorted(files)
    return payload, files


def create_backup(root, destination, media=False):
    payload, files = snapshot(root, media)
    dest = Path(destination)
    if dest.exists():
        raise FileExistsError
    tmp = dest.with_name(uuid4().hex + '.tmp')
    try:
        with ZipFile(tmp, 'x', ZIP_DEFLATED) as archive:
            archive.writestr('trainmusic.json', json.dumps(payload, ensure_ascii=False, allow_nan=False))
            for name, path in files.items():
                archive.write(path, name)
        inspect_backup(tmp)
        tmp.rename(dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest


def _read(archive):
    entries = archive.infolist()
    if len(entries) > 20000 or sum(e.file_size for e in entries) > 4 * 1024**3:
        raise ValueError('备份超过 4 GB 或文件过多。')
    names = [e.filename for e in entries]
    if len(set(names)) != len(names) or 'trainmusic.json' not in names:
        raise ValueError('备份清单缺失或重复。')
    if archive.getinfo('trainmusic.json').file_size > 64 * 1024**2:
        raise ValueError('清单过大。')
    data = json.loads(archive.read('trainmusic.json'))
    if data['format'] != FORMAT or set(data['tables']) != set(TABLES):
        raise ValueError('备份版本不兼容，请使用导出该备份的版本。')
    if (
        any(not MEDIA.fullmatch(n) for n in data['files'])
        or len(data['files']) != len(names) - 1
        or set(data['files']) != set(names) - {'trainmusic.json'}
    ):
        raise ValueError('媒体清单不匹配。')
    for entry in entries:
        if (
            entry.filename != 'trainmusic.json'
            and entry.filename.endswith('.json')
            and entry.file_size > 1024**2
        ):
            raise ValueError('录音信息过大。')
    return data


def inspect_backup(path):
    with ZipFile(path) as archive:
        data = _read(archive)
    return dict(
        days=len(data['tables']['practice_day']),
        attempts=len(data['tables']['exercise_attempt']),
        songs=sum(row[0] == 'song' for row in data['journal']),
        audio=sum(n.endswith('.wav') for n in data['files']),
        time=data['time'],
    )


def _validate_journal(rows):
    """Reject unreadable references before any database or media is replaced."""
    songs = {row[1] for row in rows if row[0] == 'song'}
    sections = {row[1] for row in rows if row[0] == 'section'}

    def require(condition):
        if not condition:
            raise ValueError('备份中的曲目、技能或周报记录不完整。')

    def tempo(n):
        return type(n) is int and 30 <= n <= 300

    for kind, uid, updated, value in rows:
        require(kind in KINDS and isinstance(uid, str) and value.get('id') == uid)
        datetime.fromisoformat(updated)
        if kind in {'song', 'track', 'section', 'log'}:
            require(re.fullmatch('[a-f0-9]{32}', uid) and isinstance(value.get('name'), str))
        if kind in {'section', 'track'}:
            require(value['song'] in songs)
        if kind == 'song':
            require(tempo(value['bpm']) and type(value['offset']) is int)
        elif kind == 'section':
            a, b = value['first'], value['last']
            require(type(a) is int and type(b) is int and 1 <= a <= b <= 9999 and b - a < 64)
            require(tempo(value['bpm']) and tempo(value.get('last_bpm', value['bpm'])))
            require(isinstance(value['note'], str) and type(value.get('context', False)) is bool)
        elif kind == 'track':
            require(isinstance(value['events'], list) and len(value['events']) <= 50000)
            for note in value['events']:
                at, length, pitch, string, fret = note
                require(
                    isfinite(at) and isfinite(length) and all(type(i) is int for i in (pitch, string, fret))
                )
                require(event(at, length, pitch, string, fret) == note)
        elif kind == 'assignment':
            require(uid == 'song' and value['section'] in sections)
        elif kind == 'proposal':
            require(uid == 'next' and value['focus'] in SKILLS)
        elif kind == 'skill':
            date.fromisoformat(value['due'])
            require(type(value['streak']) is int and value['streak'] >= 0)
        elif kind == 'log':
            date.fromisoformat(value['day'])
            require(all(isinstance(value[k], str) for k in ('topic', 'detail', 'source', 'unit')))
            require(isfinite(value['value']) and ('section' not in value or value['section'] in sections))
    return songs


def _stage(archive, stage, root):
    data = _read(archive)
    try:
        songs = _validate_journal(data['journal'])
    except (KeyError, IndexError, TypeError, AttributeError, OverflowError) as error:
        raise ValueError('备份中的训练库损坏。') from error
    store = PracticeStore(stage / 'practice.sqlite3')
    valid = {e.key for e in EXERCISES}
    with store.connect() as db:
        for table in TABLES:
            cols = [r['name'] for r in db.execute(f'PRAGMA table_info({table})')]
            sql = f'INSERT INTO {table} ({",".join(cols)}) VALUES ({",".join("?" for _ in cols)})'
            for row in data['tables'][table]:
                if set(row) != set(cols):
                    raise ValueError('备份字段与当前版本不一致。')
                if 'day' in row:
                    date.fromisoformat(row['day'])
                if 'exercise' in row and row['exercise'] not in valid:
                    raise ValueError('未知练习。')
                if table == 'practice_day':
                    minutes_for(row['mode'])
                    row['active_since'] = None
                if row.get('skill_id'):
                    skill = Skill.from_id(row['skill_id'])
                    if skill.exercise != row['exercise'] or not skill.title:
                        raise ValueError('技能与练习不匹配。')
                db.execute(sql, [row[c] for c in cols])
        if (
            db.execute('PRAGMA foreign_key_check').fetchone()
            or db.execute('PRAGMA quick_check').fetchone()[0] != 'ok'
        ):
            raise ValueError('训练数据不完整。')
    for row in data['tables']['practice_day']:
        session, items = store.get_day(row['day'])
        plan = store.plan_for(session)
        if (
            not 1 <= plan.stage <= 5
            or not set(plan.minutes) <= valid
            or set(items) != set(plan.minutes)
            or plan.focus not in ('', *SKILLS)
            or plan.chosen not in ('', *SKILLS)
            or any(type(n) is not int or n < 1 for n in plan.minutes.values())
            or plan.total != minutes_for(session['mode'])
        ):
            raise ValueError('历史计划无法还原。')
    journal = Journal(stage)
    with journal.connect() as db:
        for kind, uid, updated, value in data['journal']:
            if kind == 'song':
                name = 'backing/' + uid + '.wav'
                value['path'] = str(root / name) if name in data['files'] else ''
            db.execute('INSERT INTO entries VALUES(?,?,?,?)', (kind, uid, updated, json.dumps(value)))
    if 'keys' in data:
        (stage / 'focus-keys.json').write_text(json.dumps(data['keys']), encoding='utf8')
    for name in data['files']:
        path = stage / name
        path.parent.mkdir(exist_ok=True)
        with archive.open(name) as src, path.open('xb') as out:
            shutil.copyfileobj(src, out)
        if name.startswith('backing/'):
            if path.stem not in songs or not check_backing(path):
                raise ValueError('无法匹配备份中的伴奏。')
    recordings = {p.stem for p in (stage / 'recordings').glob('*.wav')}
    if {take.path.stem for take in RecordingLibrary(stage).takes()} != recordings:
        raise ValueError('备份中的录音信息不完整。')


def recover(root):
    root = Path(root)
    pending = root / 'restore-pending.json'
    if not pending.exists():
        return
    info = json.loads(pending.read_text(encoding='utf8'))
    token = info['token']
    if not re.fullmatch('[a-f0-9]{32}', token):
        raise ValueError('无法识别恢复记录。')
    previous = root / ('previous-' + token)
    if previous.is_symlink() or not previous.is_dir():
        raise ValueError('原数据目录不可用。')
    for name in FILES:
        live, old = root / name, previous / name
        if old.exists() or name not in info['existing']:
            if live.exists():
                live.rename(previous / (uuid4().hex + '-' + name))
            if old.exists():
                old.rename(live)
    pending.unlink()


def restore_backup(root, source):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    recover(root)
    token = uuid4().hex
    stage, previous = root / ('stage-' + token), root / ('previous-' + token)
    stage.mkdir()
    try:
        with ZipFile(source) as archive:
            if shutil.disk_usage(root).free < sum(e.file_size for e in archive.infolist()) + 16 * 1024**2:
                raise OSError('空间不足。')
            _stage(archive, stage, root)
        if any((root / name).is_symlink() for name in FILES):
            raise ValueError('数据目录中存在重定向，无法原地替换。')
        existing = [name for name in FILES if (root / name).exists()]
        pending = root / 'restore-pending.json'
        previous.mkdir()
        marker = stage / 'pending.json'
        marker.write_text(json.dumps(dict(token=token, existing=existing)), encoding='utf8')
        marker.rename(pending)
        try:
            for name in existing:
                (root / name).rename(previous / name)
            for name in FILES:
                if (stage / name).exists():
                    (stage / name).rename(root / name)
            pending.unlink()
        except Exception:
            recover(root)
            raise
        return previous
    finally:
        if stage.parent == root and stage.name == 'stage-' + token and stage.resolve() == stage:
            shutil.rmtree(stage, ignore_errors=True)
