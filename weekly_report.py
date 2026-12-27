"""Deterministic weekly findings. Only the minimal numeric summary is eligible for optional coaching."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from statistics import median

from skill_progress import attempt_title

AREAS = dict(picking='拨弦', rhythm='节奏', chords='和弦', fretboard='指板', song='曲目')
NODES = (
    (1, '单弦同步', 'picking', 2, '连续四轮交替拨弦，四个音均匀清楚。'),
    (1, '相邻跨弦', 'picking', 27, '连续八次换弦，没有碰响闲弦。'),
    (1, '双手制音', 'rhythm', 24, '连续四小节休止时没有多余弦声。'),
    (2, '和弦转换', 'chords', 28, '换和弦八次，全部对准第一拍。'),
    (2, '反拍重音', 'rhythm', 7, '连续四小节反拍清晰，强拍不抢。'),
    (3, '掌根闷音', 'rhythm', 8, '连续四轮闷音与放开切换，音高明确。'),
    (3, '力量和弦', 'chords', 20, '连续四小节换把，低音干净。'),
    (4, '全音推弦', 'fretboard', 16, '推到目标音保持半秒，回落后音准稳定。'),
    (4, '击勾弦', 'picking', 14, '三轮连奏，击弦和勾弦音量均匀。'),
    (5, '段落拼接', 'song', 30, '选段接回前后小节，连续三轮不停。'),
    (5, '问答即兴', 'fretboard', 19, '用两小节回应前句并按时收尾。'),
)


@dataclass
class Report:
    start: str
    end: str
    gain: str
    weakness: str
    focus: str
    records: list
    metrics: list
    payload: dict


def summarize_week(store, journal, monday):
    first, last = monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    with store.connect() as db:
        attempts = db.execute(
            'SELECT * FROM exercise_attempt WHERE day BETWEEN ? AND ? ORDER BY id', (first, last)
        ).fetchall()
    groups, failures = defaultdict(list), defaultdict(list)
    records = []
    for r in attempts:
        name = attempt_title(r)
        result = '达标' if r['clean'] else '待巩固'
        records.append(f'自检 #{r["id"]}  {r["day"]}  {name}  {r["bpm"]} BPM  {result}  {r["note"]}')
        if r['skill_id']:
            (groups if r['clean'] else failures)[r['skill_id']].append(r)
    gain = '同一内容的达标记录不足，暂不判断进步。'
    diffs = []
    for rows in groups.values():
        if len(rows) > 1:
            diffs.append((rows[-1]['bpm'] - rows[0]['bpm'], rows[0], rows[-1]))
    if diffs:
        diff, a, b = max(diffs, key=lambda it: it[0])
        change = f'提高 {diff} BPM' if diff > 0 else '没有提速'
        gain = f'{attempt_title(a)} 两次自检达标速度 {a["bpm"]} → {b["bpm"]}，{change}。见 #{a["id"]}、#{b["id"]}。'
    weakness = '没有重复出现的待巩固项。'
    focus = 'picking'
    if failures:
        weak = max(failures.values(), key=lambda g: (len(g), g[-1]['id']))
        focus = weak[-1]['exercise']
        refs = '、'.join(f'#{r["id"]}' for r in weak[-4:])
        weakness = f'{attempt_title(weak[0])} 有 {len(weak)} 次待巩固，见 {refs}。'
    logs = [r for r in journal.items('log') if first <= r['day'] <= last]
    metrics = []
    done = set()
    for r in logs:
        title = r['topic'], r['name'], r.get('section')
        records.append(
            f'{r["source"]}  {r["day"]}  {r["topic"]} · {r["name"]}  {r["value"]} {r["unit"]}  {r["detail"]}'
        )
        if title not in done:
            metrics.append(
                f'{r["topic"]}  ·  {r["name"]}  ·  {r["value"]} {r["unit"]}  ·  {r["source"]}\n{r["detail"]}'
            )
            done.add(title)
    timing = [r['value'] for r in logs if r['topic'] == '节奏']
    if not failures and timing and median(timing) > 40:
        focus = 'rhythm'
        weakness = f'已记录的起音偏差中位数 {median(timing):g} ms，见下方节奏实测。'
    days = [d for d in store.history() if first <= d['day'] <= last]
    total = sum(store.elapsed(d) for d in days) // 60
    payload = {
        '周起始': first,
        '训练分钟': total,
        '自检次数': len(attempts),
        '达标次数': sum(r['clean'] for r in attempts),
        '参考起音偏差毫秒': median(timing) if timing else None,
        '能力记录数': len(logs),
        '建议重点': AREAS[focus],
    }
    return Report(first, last, gain, weakness, focus, records, metrics, payload)
