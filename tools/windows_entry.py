"""Entry point for the desktop bundle, including an offline installation check."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


def verify_installation():
    import tkinter

    import guitarpro
    import mido
    import sounddevice

    from guitar_audio import _sample
    from practice_backup import create_backup, restore_backup
    from practice_store import PracticeStore
    from repertoire import read_score
    from training_store import Journal

    # Loading the drivers here does not start any input or output stream.
    tkinter.Tcl().eval('info patchlevel')
    sounddevice.get_portaudio_version()
    if not _sample(40):
        raise RuntimeError('Missing guitar samples')
    with TemporaryDirectory(prefix='trainmusic-install-') as tmp:
        base = Path(tmp)
        store = PracticeStore(base / 'practice.sqlite3')
        store.deploy('2026-01-01', 'quick', short=True, focus_choice='picking')
        store.pause('2026-01-01')
        xml = base / '单音.musicxml'
        xml.write_text(
            '<score-partwise><part><measure><note><pitch><step>E</step><octave>4</octave>'
            '</pitch><duration>1</duration></note></measure></part></score-partwise>'
        )
        tempo, tracks = read_score(xml)
        song = Journal(base).save_song('单音', tempo, tracks)
        midi = mido.MidiFile()
        track = midi.add_track()
        track.append(mido.Message('note_on', note=64))
        track.append(mido.Message('note_off', note=64, time=480))
        midi.save(str(base / 'note.mid'))
        read_score(base / 'note.mid')
        guitarpro.write(guitarpro.models.Song(), str(base / 'empty.gp5'))
        guitarpro.parse(str(base / 'empty.gp5'))
        backup = create_backup(base, base / 'backup.zip')
        restore_backup(base / 'restored', backup)
        if Journal(base / 'restored').get('song', song['id'])['name'] != '单音':
            raise RuntimeError('Song data failed to round-trip')


if __name__ == '__main__':
    if sys.argv[1:] == ['--verify-install']:
        os.environ['KIVY_NO_ARGS'] = '1'
        os.environ['KIVY_NO_FILELOG'] = '1'
        verify_installation()
    else:
        from main import TrainMusicApp

        TrainMusicApp().run()
