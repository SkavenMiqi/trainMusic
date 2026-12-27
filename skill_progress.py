"""Speed comparisons belong to one lesson or named passage in one metrical context."""
from dataclasses import dataclass
import json

from curriculum import EXERCISES, PRACTICE_TARGETS, STABLE_PASSES, suggested_bpm
from electric_lessons import lesson_for


METHODS = ('整句', '局部', '换位', '单手', '变式')
DIFFICULTIES = ('太吃力', '正好', '很轻松')
NAMES = {item.key: item.name for item in EXERCISES}


@dataclass(frozen=True)
class Skill:
    exercise: str
    stage: int
    passage: str
    method: str
    signature: str
    division: int

    @classmethod
    def make(cls, exercise, stage, passage='', method='整句', signature='4/4', division=None):
        if exercise not in PRACTICE_TARGETS:
            raise ValueError('该练习不支持速度记录。')
        passage = passage.strip()
        if len(passage) > 60:
            raise ValueError('曲名与片段请控制在 60 字以内。')
        if method not in METHODS:
            raise ValueError('请选择练法。')
        if division is None:
            division = PRACTICE_TARGETS[exercise].division
        if signature not in ('2/4', '3/4', '4/4', '5/4', '6/4', '6/8', '7/4', '7/8') or division not in (1, 2, 3, 4):
            raise ValueError('请检查拍号和细分。')
        # A named personal passage survives promotion to a different course stage.
        return cls(exercise, 0 if passage else stage, passage, method, signature, division)

    @property
    def id(self):
        return json.dumps([self.exercise, self.stage, self.passage, self.method,
                           self.signature, self.division], ensure_ascii=False)

    @classmethod
    def from_id(cls, identity):
        return cls(*json.loads(identity))

    @property
    def title(self):
        name = self.passage or lesson_for(self.stage, self.exercise).title
        return f'{name} · {self.method} · {self.signature} × {self.division}'


def attempt_title(row):
    if not row['skill_id']:
        return NAMES[row['exercise']] + ' · 旧记录'
    return Skill.from_id(row['skill_id']).title


def recent_practices(profiles, lesson):
    """Keep every saved variation distinct, including same-name passages."""
    choices = {}
    for profile in sorted(profiles.values(), key=lambda p: p['latest']['id'], reverse=True):
        latest = profile['latest']
        if not latest['skill_id']:
            continue
        skill = Skill.from_id(latest['skill_id'])
        if skill.exercise != lesson.exercise or skill == lesson:
            continue
        if not skill.passage and skill.stage != lesson.stage:
            continue
        name = ' '.join(skill.passage.split()) if skill.passage else '本课练法'
        if len(name) > 14:
            name = name[:7] + '…' + name[-6:]
        caption = (f'{len(choices)+1:02d}  {name}\n'
                   f'{skill.method}  ·  {skill.signature} × {skill.division}  ·  {latest["bpm"]} BPM')
        choices[caption] = skill
    return choices


def tempo_offer(key, profile):
    """A failed faster attempt can return to an established tempo by choice."""
    if not profile:
        return None
    latest, stable = profile['latest'], profile['stable']
    if not latest['clean'] and stable and latest['bpm'] > stable:
        return stable
    bpm = suggested_bpm(key, latest)
    return bpm if bpm > latest['bpm'] else None


def summarize(rows):
    """Rows are in capture order. A change of passage resets consecutive passes."""
    result, previous = {}, {}
    for row in rows:
        key = row['exercise']
        identity = row['skill_id'] or 'legacy:' + key
        if identity not in result:
            skill = Skill.from_id(identity) if row['skill_id'] else None
            result[identity] = dict(passage=skill.passage if skill else '', latest=None, best=None,
                                    stable=None, first=None, count=0)
        item = result[identity]
        item['count'] += 1
        last = previous.get(key)
        streak = 0
        if row['clean']:
            item['first'] = item['first'] or row['bpm']
            item['best'] = max(item['best'] or 0, row['bpm'])
            if row['skill_id']:
                streak = 1
                if last and last['skill_id'] == identity and last['bpm'] == row['bpm']:
                    streak += last['streak']
                if streak >= STABLE_PASSES:
                    item['stable'] = row['bpm']
        item['latest'] = dict(row, streak=streak)
        if last and last['skill_id'] != identity:
            last['streak'] = 0
        previous[key] = item['latest']
    return result
