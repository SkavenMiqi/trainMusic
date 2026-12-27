"""Safe, read-only snapshots for the floating electric guitar coach."""
from dataclasses import dataclass, replace
import re

from ai_coach import request_coach
from coach_ui.output_modes import DEFAULT_MODE, output_instruction
from curriculum import STAGES
from guitar_guides import CHORDS, DRILLS, GUIDES


@dataclass(frozen=True)
class PageGuide:
    title: str
    focus: str
    steps: tuple[str, ...]
    tip: str = ''
    check: str = ''
    following: str = ''
    strings: tuple[str, ...] = ()

    def explain(self, question='', mode=DEFAULT_MODE):
        """Answer common practice questions offline from the same snapshot."""
        q = re.sub(r'\s+', '', question).replace('执法', '指法')
        steps = '\n'.join(f'{i}. {step}' for i, step in enumerate(self.steps, 1))
        sections = [self.focus]
        string = re.search(r'([一二三四五六123456])(?:根)?弦', q)
        if string and self.strings:
            n = string.group(1)
            number = int(n) if n.isdigit() else '一二三四五六'.index(n) + 1
            sections.append(self.strings[6-number] + '。先单独试这一根，再检查两侧的弦。')
        elif self.strings and any(w in q for w in ('右手', '扫弦', '拨哪', '哪几根')):
            sections.append('从最粗的目标弦向细弦下扫，先缩小拨片移动幅度。\n' +
                            '，'.join(s for s in self.strings if '不弹' in s or '空弦' in s))
        elif self.strings and any(w in q for w in ('左手', '手指', '哪个指')):
            sections.append('按弦手  ·  ' + '，'.join(s for s in self.strings if '按' in s) + '。')
        elif self.following and any(w in q for w in ('下一步', '下一拍', '接下来')):
            sections.append('下一步  ·  ' + self.following)
        elif self.tip and any(w in q for w in ('杂音', '不响', '闷了', '错误', '纠错', '不清楚', '卡住')):
            sections.append('排查  ·  ' + self.tip)
        elif self.check and any(w in q for w in ('自检', '达标', '合格', '验收', '练对')):
            sections.append('自检  ·  ' + self.check)
            if self.tip and mode >= 1:
                sections.append('没通过时  ·  ' + self.tip)
            if mode >= 3:
                sections.append(steps)
            return '\n\n'.join(sections[1:] if mode == 0 else sections)
        else:
            if mode == 0:
                return self.focus.splitlines()[0] + '\n\n' + (self.steps[0] if self.steps else self.tip)
            sections.append(steps)
            if self.following and mode >= 2:
                sections.append('下一步  ·  ' + self.following)
            if self.tip and (mode >= 2 or not self.check):
                sections.append('要点  ·  ' + self.tip)
        if mode == 0:
            return sections[-1]
        if mode == 3 and steps not in sections:
            sections.append(steps)
        if self.check and mode >= 2:
            sections.append('自检  ·  ' + self.check)
        if mode == 3 and self.strings:
            sections.append('逐弦核对  ·  从粗到细\n' + '\n'.join(self.strings))
        elif mode == 3 and self.check:
            sections.append('练习安排  ·  先慢做一轮，再遮住步骤独立完成一轮。对照自检标准，把最不稳的那一步单独重复三次。')
        return '\n\n'.join(filter(None, sections))


def ask_model(config, page, question, history, mode=DEFAULT_MODE):
    instruction = (
        '你是 TrainMusic 的电吉他助教，用中文回答当前页面的问题。“执法”在此通常指指法。'
        '先回应用户问的具体动作，对照当前步骤、弦号、品位和手指，按需给出分步练法、容易出错的地方和听觉自检。'
        '涉及界面时只介绍本页实际有的功能。没有看到真人或听到演奏，不要臆测表现。'
        '你只能讲解，不执行操作。用短段落和编号，纯文本。')
    messages = [
        dict(role='system', content='\n'.join((config.system_prompt, instruction, output_instruction(mode),
             '当前页面：' + page.title, page.explain()))),
        *history[-6:], dict(role='user', content=question)]
    reply = request_coach(config, messages)
    answer = reply.get('content') if isinstance(reply, dict) else None
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError('模型未返回文字。')
    return answer.strip()[:4000]


def chord_page(name, position=None, variant=''):
    if position is None:
        frets, fingers = CHORDS[name]
        position = dict(frets=frets, fingers=fingers, baseFret=1, barres=())
    offset = position['baseFret'] - 1
    frets = position['frets']
    notes, muted, opened, strings = [], [], [], []
    for i, (fret, finger) in enumerate(zip(frets, position['fingers'])):
        string = f'{6-i} 弦'
        if fret < 0:
            muted.append(string)
            strings.append(string + '不弹，轻触制音')
        elif fret == 0:
            opened.append(string)
            strings.append(string + '弹空弦，别让邻指碰到')
        else:
            digit = {1: '食指', 2: '中指', 3: '无名指', 4: '小指'}.get(finger, '按住')
            notes.append(f'{digit}按 {string} {fret+offset} 品' if finger in (1, 2, 3, 4)
                         else f'按住 {string} {fret+offset} 品')
            strings.append(notes[-1])
    barre = '、'.join(f'{value+offset} 品' for value in position['barres'])
    start = 6 - next(i for i, fret in enumerate(frets) if fret >= 0)
    actions = []
    if barre:
        actions.append(f'先在 {barre} 做横按，手指略侧转，贴近品丝。')
    if notes:
        actions.append('，'.join(notes) + '。')
    if opened:
        actions.append('、'.join(opened) + '保留空弦。')
    if muted:
        actions.append('、'.join(muted) + '不弹，轻触制音。')
    actions.append(f'选清音，从第 {start} 弦向细弦逐根检查，再轻扫一次。')
    return PageGuide(f'{name} 和弦' + (f' · {variant}' if variant else ''),
                     f'{name} 从第 {start} 弦起拨，图上从左到右是 6 到 1 弦。',
                     tuple(actions), '闷音时先单拨找出哪一弦不响。将邻指立起，指尖靠近品丝，给空弦留出空间。',
                     '每根目标弦都清晰，停下时没有闲弦跟响。松手后再落指，连续三次都能按准。', strings=tuple(strings))


_DRILL_CHECKS = {
    '调音': ('一次只拨一根空弦，关掉失真和延迟。', '从粗到细再复查一轮，六根弦都稳定在目标音。'),
    '拨弦': ('上拨卡住就少露一点拨片尖，缩小摆幅。换弦时先慢练衔接的两音。', '连续两轮音量均匀，左右手只有一次起音。'),
    '节奏': ('先在闷住的弦上数拍，右手保持摆动，休止时收住上一音。', '连弹四小节，重音位置一致，休止没有拖尾。'),
    '指板': ('每次只找一根弦，先唱再弹，换弦时止住上一音。', '遮住图也能说出弦号、品位和音名。'),
    '和弦': ('把换形前后两拍单独循环，先落好指再扫弦。', '连续四轮，第一拍都准时，没碰响闲弦。'),
    '技巧': ('先用慢速把最难的两个动作接起来，注意收音，再连回整句。', '连做三遍，目标音清楚，邻弦没有跟响。'),
    '曲目': ('截取接缝前后两拍循环，先保证下一小节第一拍落准。', '连续弹三轮，不停拍，休止处收得干净。'),
}
_SPECIFIC = {
    'drill-14': ('击弦偏弱时，缩短无名指离弦的距离，快速落在 7 品品丝后。勾弦时食指留在 5 品，避免勾到 2 弦。',
                 '只拨一次就听到 5、7、5 三个清楚的音，第四拍完全安静。'),
    'drill-16': ('推不到位先听 9 品的 E，回到 7 品用中指支撑无名指。回落前先止音。',
                 '把推到的音和直接弹的 9 品交替对比，音高一致，回落无邻弦噪声。'),
    'drill-8': ('太闷就往琴桥退一点，太长就往琴颈移一点。', '前两拍短促但有音高，后两拍自然延长。'),
}


def drill_page(key):
    group, title, _, detail = DRILLS[int(key.split('-')[1])]
    tip, check = _SPECIFIC.get(key, _DRILL_CHECKS[group])
    return PageGuide(title, f'{group}专项  ·  {title}', tuple(re.findall(r'[^。]+。?', detail)), tip, check)


def exercise_page(exercise, daily=None, *, phase='', bpm=None):
    key = exercise.key
    if not daily or key not in daily.minutes:
        return PageGuide(exercise.name, GUIDES[key].detail, exercise.steps, exercise.correction, exercise.check)
    lesson = daily.lesson(key)
    focus = f'第 {daily.stage} 阶段 · {daily.minutes[key]} 分钟'
    if phase:
        focus += ' · ' + phase
    if bpm:
        focus += f' · {bpm} BPM'
    steps = tuple(f'{p.name} {p.minutes} 分钟，{p.cue}' for p in daily.phases(key)
                  if p.name not in ('复查', '自检'))
    tip = drill_page(f'drill-{lesson.drill}').tip if lesson.drill is not None else exercise.correction
    return PageGuide(lesson.title, focus, steps, tip, lesson.check)


def player_page(player, base):
    """Capture only authored instructions and the visible cursor, never input fields."""
    key, mode, index = player.key, player.mode, player.index
    current, following = player.coach_cues()
    if mode == 'diagram' and key in ('chords', 'drill-28', 'drill-20', 'drill-21'):
        shape = chord_page(player.diagram.chord, player.diagram.position)
        base = replace(shape, steps=(*shape.steps, '换形时先松压止音，下一拍再落指。'))
    elif mode == 'lesson' and key == 'chords':
        column = player.lesson.columns[index // 4 * 4]
        if column.mark in CHORDS:
            # Movable power chords on string 6 differ from open A5 and string-5 C5.
            position = None
            if column.mark.endswith('5') and column.notes[0][0] == 6 and column.notes[0][1] > 0:
                position = dict(baseFret=column.notes[0][1], barres=(),
                                frets=(1, 3, 3, -1, -1, -1), fingers=(1, 3, 4, 0, 0, 0))
            shape = chord_page(column.mark, position)
            base = replace(base, focus=shape.focus + '\n' + base.focus,
                           steps=(*shape.steps, *base.steps), strings=shape.strings)
    elif mode == 'chords':
        _, name = player.nearest_chord()
        # The demonstration uses middle, ring and little fingers for G.
        pos = (dict(frets=CHORDS['G'][0], fingers=(3, 2, 0, 0, 0, 4), baseFret=1, barres=())
               if name == 'G' else None)
        base = chord_page(name, pos, '换形动图')
        current = f'离当前画面最近的完整指型是 {name}。点「逐弦听」可停在这个指型。'
    elif mode == 'diagram' and not key.startswith('drill-'):
        # The basic diagram can differ from today's stage-specific tab.
        from curriculum import EXERCISES
        base = exercise_page(next(item for item in EXERCISES if item.key == key))
    elif mode not in ('lesson', 'diagram'):
        clip = {'palm_mute': 8, 'mute': 24, 'hammer': 14, 'pull': 14, 'vibrato': 17,
                'sweep': 22, 'harmonic': 23, 'scale': 13}.get(mode)
        if clip is not None:
            base = drill_page(f'drill-{clip}')
    if key == 'drill-23':
        current += '\n点「对比听」，先听普通拨弦，再听移调后的泛音实录。留意起音后的高频鸣叫。'
    return replace(base, focus=current + '\n' + base.focus, following=following)


def plan_page(title, daily, exercises, hint):
    focus = f'{daily.total} 分钟 · 第 {daily.stage} 阶段 · 重点练习「{daily.lesson(daily.focus).title}」'
    order = tuple(f'{daily.lesson(ex.key).title}，{daily.minutes[ex.key]} 分钟' for ex in exercises)
    return PageGuide(title, focus, order, hint + f'休息已计入总时长，共 {daily.rest} 分钟。')


def main_page(app):
    if app.page == 'today':
        if not app.plan:
            home = getattr(app.shell._warmup, 'planner', None)
            if home:
                return plan_page('今日训练', home.plan, home.sequence, home.plan.reason + '。')
            mode = app.next_mode()
            return plan_page('今日训练', app.store.preview(app.day, mode), app.store.sequence(mode),
                             '拖动滑条选择 15 到 120 分钟，每档 15 分钟。点「开始练习」执行当前顺序。')
        current = next((item for item in app.plan if not item['completed']), None)
        if current:
            return active_exercise(app, current['exercise'])
        return PageGuide('今日训练', '本轮训练已完成。', ('打开「今日任务」，记下最卡的两拍和速度。', '去练习复盘比较最近几次的稳定速度。'))
    if app.page == 'archive':
        tab = app.shell._library_view.current
        panel = app.shell._library_panels[tab]
        title = '和弦指法库' if tab == 'chords' else '基本功 · 技巧'
        names = panel._render_signature[-1] if panel._render_signature else ()
        return PageGuide(title, f'{panel._active_filter or "全部"} · 第 {panel._page+1} 页\n' + '、'.join(names),
                         ('点开卡片，选择要练的指法。', '可切换不同按法。X 不弹，O 是空弦，数字代表手指。'
                          if tab == 'chords' else '点「动图」看演示，或在步骤图中逐步练习。', '停在具体动作上再点右上角 AI，可逐步讲解。'))
    if app.page == 'course':
        done = app.store.milestones()
        steps = tuple(f'{s[0]}  ·  {"已验收" if i in done else "待验收"}\n{s[2]}\n验收要求为{s[3]}' for i, s in enumerate(STAGES, 1))
        return PageGuide('五阶段路线', f'已验收 {len(done)}/{len(STAGES)}。点阶段内的练习名进入图解。', steps)
    if app.page == 'history':
        return PageGuide('练习复盘', f'已有 {len(app.entries)} 天练习记录。', ('点日历上的训练日期查看完成情况和速度。', '对比同一练习的达标速度，先解决反复出现的卡点，再提高速度。'))
    return PageGuide('吉他助教', '这里可以设置模型、提问和查看历史对话。', (
        '在 AI 设置里选择服务商和模型，保存后即可追问。', '点任何页面右上角的 AI，就能专门讲解那个页面。', '需要修改计划时，请在主对话中明确提出，并先开启控制权限。'))


def active_exercise(app, exercise):
    current = next((item['id'] for item in app.plan if not item['completed']), None)
    phase_name = ''
    if current == exercise.key:
        session = app.timer_session
        phase, _ = app.daily_plan.phase_at(current, app.store.elapsed(session) - session['item_start'])
        phase_name = '当前' + phase.name if phase else '本项到时'
    bpm = app.target_bpm(exercise.key) if exercise.key != 'setup' else None
    return exercise_page(exercise, app.daily_plan, phase=phase_name, bpm=bpm)
