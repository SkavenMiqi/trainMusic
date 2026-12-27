from datetime import date

from curriculum import EXERCISES, STAGES, PRACTICE_TARGETS, suggested_bpm
from daily_plan import DURATIONS, minutes_for, mode_for
from guitar_guides import GUIDES, chord_catalog, chord_name


def practice_state(app):
    store, day, metro = app.store, app.day, app.metronome
    session, completed = store.get_day(day)
    mode = session['mode'] if session else None
    plan = store.plan_for(session) if session else None
    items = [dict(id=exercise.key, title=exercise.name, done=completed.get(exercise.key, False),
                  minutes=plan.minutes[exercise.key] if plan else None)
             for exercise in store.sequence(day)]
    milestones = store.milestones()
    progress = store.exercise_progress(plan.stage if plan else 1)
    for item in items:
        if plan:
            item['lesson'] = plan.lesson(item['id']).title
            item['phases'] = [vars(part) for part in plan.phases(item['id'])]
        if item['id'] in PRACTICE_TARGETS:
            record = progress.get(item['id'])
            item['speed_progress'] = record
            item['suggested_bpm'] = suggested_bpm(item['id'], record['latest'] if record else None)
    return {'day': day, 'page': app.page, 'deployed': session is not None, 'mode': mode,
            'available_minutes': list(DURATIONS), 'minutes': plan.total if plan else None,
            'focus': plan.focus if plan else None, 'stage': plan.stage if plan else None,
            'rest_minutes': plan.rest if plan else 0,
            'completed': sum(completed.values()), 'items': items,
            'next': next((item for item in items if not item['done']), None) if session else None,
            'seconds': store.round_elapsed(session) if session else 0,
            'timer_running': bool(session and session['active_since'] is not None),
            'note': session['note'] if session else '', 'statistics': store.statistics(day),
            'stages': [dict(stage=i, title=stage[0], criteria=stage[3], completed_on=milestones.get(i))
                       for i, stage in enumerate(STAGES, 1)],
            'metronome': {key: getattr(metro, key) for key in
                          ('bpm', 'signature', 'division', 'accents', 'volume', 'count_in', 'running', 'audio_error')}}


def exercise_for(key):
    exercise = next((item for item in EXERCISES if key in (item.key, item.name)), None)
    if exercise is None:
        raise ValueError('找不到该练习，请先读取今日计划。')
    return exercise


def set_metronome(metro, args):
    if (not 30 <= args.get('bpm', metro.bpm) <= 300 or not 1 <= args.get('division', metro.division) <= 4
            or not 0 <= args.get('volume', metro.volume * 100) <= 100):
        raise ValueError('BPM 必须为 30–300、细分 1–4、音量 0–100。')
    signature = args.get('signature', metro.signature)
    accents = args.get('accents')
    if accents is not None and (len(accents) != int(signature[0]) or any(value not in '012' for value in accents)):
        raise ValueError('重音字符数应匹配拍数，只能用 0、1、2。')
    was_running = metro.running
    settings_changed = any(key != 'running' for key in args)
    if (was_running or getattr(metro, 'paused', False)) and (settings_changed or not args.get('running', True)):
        metro.stop()
    if 'signature' in args:
        metro.set_signature(signature)
    for key in ('bpm', 'division', 'count_in'):
        if key in args:
            setattr(metro, key, args[key])
    if 'volume' in args:
        metro.volume = args['volume'] / 100
    if accents is not None:
        metro.accents = list(map(int, accents))
    if args.get('running', was_running) and not metro.running:
        metro.start(with_count_in=not was_running)


def act(app, name, args):
    store, day = app.store, app.day
    session, items = store.get_day(day)
    if name == 'practice_state':
        return practice_state(app)
    if name == 'practice_history':
        target = date.fromisoformat(args['day']).isoformat() if 'day' in args else None
        week = date.fromisoformat(args['week']).isoformat() if 'week' in args else app.review_week.isoformat()
        entries = [dict(day=row['day'], mode=row['mode'], minutes=minutes_for(row['mode']),
                        completed=row['current_done'], total=row['current_total'],
                        previous_rounds=row['previous_rounds'], seconds=store.elapsed(row),
                        note=row['note'][:2400]) for row in store.history() if target is None or row['day'] == target]
        return {'days': entries[:14], 'week': week, 'review': store.get_review(week)[:3000]}
    if name == 'find_guides':
        query = args['query'].strip().casefold().replace('♯', '#').replace('♭', 'b')
        guides = [dict(id=key, title=guide.title, detail=guide.detail) for key, guide in GUIDES.items()
                  if query in f'{guide.title} {guide.detail}'.casefold()]
        chords = [dict(name=chord_name(chord), positions=len(chord['positions']), first=chord['positions'][0])
                  for chord in chord_catalog() if query in chord_name(chord).casefold()]
        chords.sort(key=lambda chord: chord['name'].casefold() != query)
        return {'guides': guides[:20], 'chords': chords[:20], 'chord_matches': len(chords)}
    if not app.coach_config.control:
        raise ValueError('AI 操控尚未开启。')
    if name == 'open_screen':
        screen = args['screen']
        if screen == 'guide':
            key = args.get('exercise')
            if key is None:
                key = next((item.key for item in store.sequence(day) if not items.get(item.key)), '')
            if key.startswith('drill-') and key in GUIDES:
                app.open_drill(int(key.split('-')[1]))
            else:
                app.open_exercise(exercise_for(key))
        elif screen == 'plan':
            app.open_deploy()
        elif screen == 'metronome':
            app.open_metronome()
        else:
            app.show(screen)
        return {'message': f'已打开：{screen}'}
    if name == 'deploy_plan':
        mode = mode_for(args['minutes']) if 'minutes' in args else args.get('mode')
        total = minutes_for(mode)
        if session:
            store.change_mode(day, mode)
        else:
            store.deploy(day, mode)
        app.preferred_mode = None
        message = (f'已开始新一轮 {total} 分钟电吉他训练。' if items and all(items.values())
                   else f'已安排 {total} 分钟电吉他训练，保留已有进度。')
    elif name == 'set_exercise':
        exercise = exercise_for(args['exercise'])
        if not session:
            raise ValueError('请先部署今日练习。')
        if exercise.key not in items:
            raise ValueError('该练习不在本轮计划中。')
        if items[exercise.key] != args['done']:
            store.toggle_item(day, exercise.key)
        message = f'{exercise.name}：' + ('已完成' if args['done'] else '待练习')
    elif name == 'practice_timer':
        if not session or all(items.values()):
            raise ValueError('今日没有待练习的计划。')
        if bool(session['active_since'] is not None) != args['running']:
            store.toggle_timer(day)
        message = '练习计时已继续。' if args['running'] else '练习计时已暂停。'
    elif name == 'set_metronome':
        set_metronome(app.metronome, args)
        message = f'节拍器已设置：{app.metronome.bpm} BPM，{app.metronome.signature}。'
    elif name == 'set_milestone':
        stage = args['stage']
        if not 1 <= stage <= len(STAGES):
            raise ValueError('阶段编号应为 1–5。')
        if (stage in store.milestones()) != args['done']:
            store.toggle_milestone(stage, day)
        message = f'阶段 {stage} 的达标状态已更新。'
    elif name == 'save_practice_note':
        text = args['text'].strip()
        if not text or len(text) > 3000:
            raise ValueError('笔记长度应为 1–3000 字。')
        if 'week' in args:
            week = date.fromisoformat(args['week'])
            if week.weekday() != 0:
                raise ValueError('周复盘日期必须为周一。')
            target = week.isoformat()
            old = store.get_review(target)
            store.save_review(target, f'{old}\n{text}'.strip())
        else:
            if not session:
                raise ValueError('请先部署今日练习。')
            store.save_note(day, f"{session['note']}\n{text}".strip())
        message = '已追加笔记。'
    else:
        raise ValueError('不支持的操作。')
    return {'message': message, **practice_state(app)}
