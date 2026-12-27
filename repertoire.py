"""Local user scores and backing tracks. Coordinates are quarter-note beats in 4/4."""

from array import array
from dataclasses import dataclass
from pathlib import Path
import wave

from guitar_audio import OPEN, RATE, _sample
from lesson_tabs import Column


def positions(midi):
    return sorted(
        ((6 - i, midi - root) for i, root in enumerate(OPEN) if 0 <= midi - root <= 24), key=lambda x: x[1]
    )


def event(at, length, pitch, string=0, fret=-1):
    if at < 0 or length <= 0 or not 0 <= pitch <= 127 or at > 40000:
        raise ValueError('谱面时间或音高超出范围。')
    available = positions(pitch)
    if (string, fret) not in available:
        string, fret = available[0] if available else (0, -1)
    return [round(float(at), 6), round(float(length), 6), int(pitch), int(string), int(fret)]


def _xml(path):
    from defusedxml.ElementTree import parse

    score = parse(path).getroot()
    for node in score.iter():
        node.tag = node.tag.split('}')[-1]
    if score.tag != 'score-partwise':
        raise ValueError('请选择未压缩的分谱式 MusicXML 文件。')
    names = {p.get('id'): p.findtext('part-name') for p in score.findall('./part-list/score-part')}
    tempo = score.find('.//sound[@tempo]')
    bpm = round(float(tempo.get('tempo'))) if tempo is not None else 90
    tracks = []
    for part in score.findall('part'):
        events, divisions = [], 1
        for index, measure in enumerate(part.findall('measure')):
            cursor = previous = index * 4
            for e in measure:
                if e.tag == 'attributes':
                    divisions = int(e.findtext('divisions', str(divisions)))
                    if e.findtext('time/beats', '4') != '4' or e.findtext('time/beat-type', '4') != '4':
                        raise ValueError('目前仅支持 4/4 拍。')
                    continue
                if e.tag not in ('note', 'forward', 'backup'):
                    continue
                duration = float(e.findtext('duration', '0')) / divisions
                if e.tag != 'note':
                    cursor += duration if e.tag == 'forward' else -duration
                    continue
                if e.find('chord') is None:
                    previous = cursor
                    cursor += duration
                p = e.find('pitch')
                if p is None or not duration:
                    continue
                midi = (
                    (int(p.findtext('octave')) + 1) * 12
                    + 'C D EF G A B'.index(p.findtext('step'))
                    + int(p.findtext('alter', '0'))
                )
                string = int(e.findtext('.//technical/string', '0'))
                fret = int(e.findtext('.//technical/fret', '-1'))
                events.append(event(previous, duration, midi, string, fret))
        if events:
            tracks.append(dict(name=names.get(part.get('id')) or '声部', events=events))
    return bpm, tracks


def _midi(path):
    import mido

    song = mido.MidiFile(str(path))
    if song.type == 2 or song.ticks_per_beat <= 0:
        raise ValueError('暂不支持异步或时间码 MIDI。')
    div, bpm, tracks = song.ticks_per_beat, None, []
    for i, track in enumerate(song.tracks):
        tick, starts, events = 0, {}, []
        for msg in track:
            tick += msg.time
            if msg.type == 'set_tempo' and bpm is None:
                bpm = round(mido.tempo2bpm(msg.tempo))
            if msg.type == 'time_signature' and (msg.numerator, msg.denominator) != (4, 4):
                raise ValueError('目前仅支持 4/4 拍。')
            if msg.type not in ('note_on', 'note_off') or msg.channel == 9:
                continue
            key = msg.channel, msg.note
            if msg.type == 'note_on' and msg.velocity:
                starts[key] = tick
            elif key in starts:
                start = starts.pop(key)
                events.append(event(start / div, max(1, tick - start) / div, msg.note))
        if events:
            tracks.append(dict(name=track.name or f'轨道 {i + 1}', events=events))
    return bpm or 120, tracks


def _gp(path):
    import guitarpro

    score = guitarpro.parse(str(path))
    tracks = []
    for track in score.tracks:
        if track.isPercussionTrack:
            continue
        events = []
        for i, measure in enumerate(track.measures):
            ts = measure.header.timeSignature
            if ts.numerator != 4 or ts.denominator.value != 4:
                raise ValueError('目前仅支持 4/4 拍。')
            for voice in measure.voices:
                for beat in voice.beats:
                    for note in beat.notes:
                        if note.type.name in ('dead', 'rest'):
                            continue
                        events.append(
                            event(
                                i * 4 + beat.startInMeasure / 960,
                                beat.duration.time / 960,
                                note.realValue,
                                note.string,
                                note.value,
                            )
                        )
        if events:
            tracks.append(dict(name=track.name, events=events))
    return score.tempo, tracks


def read_score(path):
    path = Path(path)
    if path.stat().st_size > 5_000_000:
        raise ValueError('谱文件需小于 5 MB。')
    ext = path.suffix.lower()
    reader = {
        '.xml': _xml,
        '.musicxml': _xml,
        '.mid': _midi,
        '.midi': _midi,
        '.gp3': _gp,
        '.gp4': _gp,
        '.gp5': _gp,
    }.get(ext)
    if not reader:
        raise ValueError('支持未压缩 MusicXML、MIDI 和 GP3–GP5。')
    try:
        bpm, tracks = reader(path)
    except ImportError as exc:
        raise ValueError('当前安装缺少对应的读谱组件。') from exc
    except Exception as exc:
        if '4/4' in str(exc):
            raise ValueError('目前仅支持 4/4 拍。') from exc
        raise ValueError('谱文件损坏或格式不支持，原曲目未改变。') from exc
    if not tracks or len(tracks) > 32 or sum(len(t['events']) for t in tracks) > 50000:
        raise ValueError('没有可读音符，或超出 32 轨、5 万音的限制。')
    for t in tracks:
        t['events'].sort()
    return min(300, max(30, bpm)), tracks


def limits(section, context=False):
    first, last = section['first'], section['last']
    if context:
        first, last = max(1, first - 1), last + 1
    return (first - 1) * 4, last * 4


def length_seconds(section, context=False):
    begin, end = limits(section, context)
    return (end - begin) * 60 / section['bpm']


@dataclass(frozen=True)
class ScorePage:
    bar: int
    starts: tuple
    columns: tuple
    beat_labels: tuple
    division: int = 1


def tab_pages(track, section, context=False):
    """Keep exact onset times including tuplets. Bars with over eight slots wrap."""
    lo, hi = limits(section, context)
    slots = {beat: {} for beat in range(lo, hi)}
    conflicts = set()
    for start, _, _, string, fret in track['events']:
        if lo <= start < hi:
            notes = slots.setdefault(start, {})
            if string == 0 or string in notes:
                conflicts.add(start)
            else:
                notes[string] = fret
    pages = []
    bar_slots = {}
    for t in sorted(slots):
        bar_slots.setdefault(int(t // 4) + 1, []).append(t)
    for bar, times in bar_slots.items():
        for i in range(0, len(times), 8):
            group = times[i : i + 8]
            columns = tuple(
                Column(tuple(slots[t].items()), '!' if t in conflicts else '', '') for t in group
            )
            labels = tuple(
                str(int(t % 4) + 1) if t % 1 == 0 else '+' if t % 1 == 0.5 else '·' for t in group
            )
            pages.append(ScorePage(bar, tuple(t - lo for t in group), columns, labels))
    return pages


def _wav(path, pcm, rate):
    with wave.open(str(path), 'wb') as out:
        out.setparams((1, 2, rate, 0, 'NONE', ''))
        out.writeframes(pcm.tobytes())


def score_audio(tracks, section, path, context=False):
    """Audition only the notes in the user's score using the bundled CC BY guitar samples."""
    lo, hi = limits(section, context)
    factor = RATE * 60 / section['bpm']
    if (hi - lo) * factor > RATE * 120:
        raise ValueError('请把播放段落缩短至 2 分钟内。')
    solo = any(t.get('solo') for t in tracks)
    mix = array('i', [0]) * round((hi - lo) * factor)
    used = 0
    for track in tracks:
        if track.get('mute') or (solo and not track.get('solo')):
            continue
        for start, duration, midi, *_ in track['events']:
            if not lo <= start < hi or not 40 <= midi <= 79:
                continue
            offset = round((start - lo) * factor)
            note = _sample(midi)
            length = min(len(note), len(mix) - offset, round(duration * factor))
            used += length
            if used > RATE * 900:
                raise ValueError('同时发声过多，请缩短片段或独奏一轨。')
            for i in range(length):
                mix[offset + i] += int(note[i] * min(1, (length - i) / 160))
    if not used:
        raise ValueError('选段没有可播放的吉他音，请检查小节、音域和静音设置。')
    gain = 25000 / max(25000, max(mix), -min(mix))
    _wav(path, array('h', (int(v * gain) for v in mix)), RATE)


def check_backing(path):
    with wave.open(str(path), 'rb') as src:
        if (
            src.getsampwidth() != 2
            or src.getnchannels() not in (1, 2)
            or not 8000 <= src.getframerate() <= 96000
        ):
            raise ValueError('请选择 16 位单声道或立体声 PCM WAV。')
        return src.getnframes() / src.getframerate()


def backing_audio(song, section, path, context=False):
    """Overlap-add short grains so practice speed does not transpose the backing."""
    check_backing(song['path'])
    lo, hi = limits(section, context)
    start = lo * 60 / song['bpm'] + song['offset'] / 1000
    duration = (hi - lo) * 60 / song['bpm']
    if duration > 120 or length_seconds(section, context) > 120:
        raise ValueError('请把播放段落缩短至 2 分钟内。')
    with wave.open(song['path'], 'rb') as src:
        rate = src.getframerate()
        if start >= src.getnframes() / rate or start + duration <= 0:
            raise ValueError('同步位置在文件之外，请调整第一拍。')
        src.setpos(max(0, round(start * rate)))
        raw = array('h', src.readframes(round(duration * rate)))
        if src.getnchannels() == 2:
            raw = array('h', ((a + b) // 2 for a, b in zip(raw[::2], raw[1::2])))
    data = array('h', [0]) * max(0, round(-start * rate)) + raw
    expected = round(length_seconds(section, context) * rate)
    hop = round(rate * 0.025)
    scale = section['bpm'] / song['bpm']
    data.extend(array('h', [0]) * max(0, round(expected * scale) + hop * 4 - len(data)))
    if scale == 1:
        _wav(path, data[:expected], rate)
        return
    out = array('h', [0]) * (expected + 2 * hop)
    for j in range(0, expected, hop):
        pos = round(j * scale)
        for i in range(hop):
            out[j + i] = (out[j + i] * (hop - i) + data[pos + i] * i) // hop
        out[j + hop : j + 2 * hop] = data[pos + hop : pos + 2 * hop]
    _wav(path, out[:expected], rate)
