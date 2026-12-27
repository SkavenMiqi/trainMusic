"""System pickers, with Android document access limited to the selected URI."""

from pathlib import Path
import shutil
import os
from uuid import uuid4

from kivy.utils import platform
from kivy.clock import Clock


def select_file(app, callback, error, *, title, extensions):
    if platform == 'android':
        _document(app, callback, error, extensions)
        return
    try:
        import tkinter as tk
        from tkinter.filedialog import askopenfilename

        root = tk.Tk()
        root.withdraw()
        try:
            path = askopenfilename(
                parent=root, title=title, filetypes=[(title, ' '.join('*.' + ext for ext in extensions))]
            )
        finally:
            root.destroy()
    except Exception:
        error('无法打开系统选择器，请检查桌面环境。')
        return
    if path:
        callback(Path(path))


def export_file(app, path, callback, error):
    if platform == 'android':
        _document(app, callback, error, ['zip'], path)
        return
    try:
        folder = Path.home() / 'Downloads' / 'TrainMusic'
        folder.mkdir(exist_ok=True, parents=True)
        dest = folder / path.name
        with path.open('rb') as src, dest.open('xb') as out:
            shutil.copyfileobj(src, out)
        callback(dest)
    except OSError:
        error('导出失败，请检查下载文件夹和可用空间。')


def _document(app, callback, error, extensions, source=None):
    from android import activity
    from jnius import autoclass

    host = autoclass('org.kivy.android.PythonActivity').mActivity
    Intent = autoclass('android.content.Intent')
    resolver = host.getContentResolver()
    code = 8127

    def receive(number, result, data):
        if code != number:
            return
        activity.unbind(on_activity_result=receive)
        if result != -1 or data is None:
            return
        try:
            uri = data.getData()
            if source is None:
                cursor = resolver.query(uri, None, None, None, None)
                try:
                    cursor.moveToFirst()
                    name = cursor.getString(cursor.getColumnIndexOrThrow('_display_name'))
                finally:
                    cursor.close()
                if Path(name).suffix.lower()[1:] not in extensions:
                    raise ValueError
                folder = Path(app.user_data_dir) / 'imports' / uuid4().hex
                folder.mkdir(parents=True)
                target = folder / Path(name).name
            descriptor = resolver.openFileDescriptor(uri, 'w' if source else 'r')
            try:
                with os.fdopen(os.dup(descriptor.getFd()), 'wb' if source else 'rb') as remote:
                    if source:
                        with source.open('rb') as file:
                            shutil.copyfileobj(file, remote)
                    else:
                        with target.open('xb') as file:
                            shutil.copyfileobj(remote, file)
            finally:
                descriptor.close()
            Clock.schedule_once(lambda _: callback(Path(source.name) if source else target))
        except Exception:
            Clock.schedule_once(lambda _: error('文件格式不支持或无法读写。'))

    intent = Intent(Intent.ACTION_CREATE_DOCUMENT if source else Intent.ACTION_OPEN_DOCUMENT)
    intent.addCategory(Intent.CATEGORY_OPENABLE)
    intent.setType('application/zip' if source else '*/*')
    if source:
        intent.putExtra(Intent.EXTRA_TITLE, source.name)
    activity.bind(on_activity_result=receive)
    try:
        host.startActivityForResult(intent, code)
    except Exception:
        activity.unbind(on_activity_result=receive)
        error('无法打开文件选择器。')
