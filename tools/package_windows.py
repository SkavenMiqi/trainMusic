"""Build the local, offline Windows distribution in a clean virtual environment."""

from configparser import ConfigParser
from importlib.metadata import distributions
import os
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4


def build():
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    config = ConfigParser()
    config.read('buildozer.spec', encoding='utf8')
    version = config['app']['version']
    name = f'TrainMusic-{version}-win64'
    target = root / 'dist'
    work = root / 'build' / ('portable-' + uuid4().hex[:8])
    work.mkdir(parents=True)
    args = [
        sys.executable,
        '-m',
        'PyInstaller',
        '--windowed',
        '--onedir',
        '--noupx',
        '--name',
        'TrainMusic',
        '--paths',
        str(root),
        '--distpath',
        str(work / 'dist'),
        '--specpath',
        str(work),
        '--workpath',
        str(work / 'work'),
        '--icon',
        str(root / 'assets/brand/trainmusic.png'),
        '--add-data',
        str(root / 'assets') + ';assets',
        '--add-data',
        str(root / 'buildozer.spec') + ';.',
        '--hidden-import',
        'kivy.core.window.window_sdl2',
        '--hidden-import',
        'kivy.core.audio.audio_sdl2',
        '--hidden-import',
        'kivy.core.clipboard.clipboard_winctypes',
        '--collect-submodules',
        'guitarpro',
        '--collect-submodules',
        'defusedxml',
        '--copy-metadata',
        'PyGuitarPro',
        '--copy-metadata',
        'mido',
    ]
    for lib in ('glew', 'sdl2', 'angle'):
        args.extend(['--add-binary', str(Path(sys.prefix) / 'share' / lib / 'bin' / '*.dll') + ';.'])
    subprocess.run(args + [str(root / 'tools' / 'windows_entry.py')], check=True)
    folder = work / 'dist' / 'TrainMusic'
    for file in ('README.md', 'ROADMAP.md', 'RELEASE.md', 'LICENSE'):
        shutil.copy2(root / file, folder / file)
    for license_file in (root / 'assets').rglob('*LICENSE*.txt'):
        relative = license_file.relative_to(root)
        (folder / relative).parent.mkdir(exist_ok=True, parents=True)
        shutil.copy2(license_file, folder / relative)
    notices = folder / 'licenses'
    notices.mkdir()
    for dist in distributions():
        for item in dist.files or ():
            if item.name.lower().startswith(('license', 'copying', 'notice')) and '..' not in item.parts:
                source = Path(dist.locate_file(item))
                if source.is_file():
                    label = dist.metadata['Name'] + '-' + item.name
                    shutil.copy2(source, notices / label)
    python_license = Path(sys.base_prefix) / 'LICENSE.txt'
    if python_license.exists():
        shutil.copy2(python_license, notices / 'Python-LICENSE.txt')
    subprocess.run(
        [str(folder / 'TrainMusic.exe'), '--verify-install'],
        cwd=folder,
        check=True,
        timeout=45,
        env=dict(os.environ, KIVY_HOME=str(work / 'kivy')),
    )
    target.mkdir(exist_ok=True)
    dest = target / name
    if dest.exists() or Path(str(dest) + '.zip').exists():
        dest = target / (name + '-' + uuid4().hex[:6])
    folder.rename(dest)
    print(dest, flush=True)
    print(shutil.make_archive(str(dest), 'zip', dest.parent, dest.name), flush=True)


if __name__ == '__main__':
    build()
