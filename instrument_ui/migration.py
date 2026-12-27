"""Export and preview a restore from the local practice center."""

from datetime import datetime
from pathlib import Path
from threading import Thread
from uuid import uuid4

from kivy.clock import Clock
from kivy.utils import platform

from file_exchange import select_file, export_file
from practice_backup import create_backup, inspect_backup, restore_backup
from .focus import _button
from .studio import StudioDialog, CYAN, ORANGE, paragraph, picker


class Migration(StudioDialog):
    def __init__(self, app):
        super().__init__('备份与恢复', 650)
        self.app = app
        self.root = Path(app.user_data_dir)
        self.source = None
        self.body.add_widget(paragraph('01    导出可迁移的 ZIP', CYAN, 15))
        self.body.add_widget(
            paragraph(
                '包含训练记录、技能、计划模板、段落、已导入的音符、卡点和个人笔记。密钥、私人聊天、周报记忆和设备校准不导出。'
            )
        )
        self.include = picker(['仅数据，不含音频', '包含已保存的录音和伴奏'], 0)
        self.line(self.include)
        self.line(_button('创建并导出备份', self.export, CYAN))
        self.body.add_widget(paragraph('02    从备份恢复', ORANGE, 15))
        self.body.add_widget(
            paragraph(
                '仅打开可信备份。确认后替换训练库和录音，原数据保存在 previous- 开头的目录。仅数据备份不恢复录音，伴奏需要重新关联。'
            )
        )
        self.line(_button('选择备份并预览', self.choose))
        self.summary = paragraph('', CYAN)
        self.body.add_widget(self.summary)
        self.confirm = _button('确认替换并恢复', self.restore, ORANGE)
        self.confirm.disabled = True
        self.actions(self.confirm)
        self.status.text = '跨设备传输时，请妥善保管含私人笔记的压缩包。'

    def error(self, text):
        self.status.text = text

    def export(self):
        self.app.save_today_note()
        self.app.save_weekly_review()
        filename = 'TrainMusic-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid4().hex[:5] + '.zip'
        dest = self.root / 'backups' / filename
        media = self.include.text == self.include.values[1]
        self.panel.disabled = True
        self.status.text = '正在打包，请保持应用运行…'

        def finish(message):
            self.panel.disabled = False
            self.status.text = message

        def export_copy():
            export_file(
                self.app,
                dest,
                lambda p: Clock.schedule_once(lambda _: finish('已导出  ' + str(p))),
                lambda e: Clock.schedule_once(lambda _: finish(e)),
            )

        def package():
            try:
                dest.parent.mkdir(exist_ok=True)
                create_backup(self.root, dest, media)
            except Exception:
                Clock.schedule_once(lambda _: finish('导出失败，请检查空间、伴奏文件与目录权限。'))
                return
            if platform == 'android':

                def choose_location(_):
                    finish('本地备份已完成。')
                    export_copy()

                Clock.schedule_once(choose_location)
            else:
                export_copy()

        Thread(target=package, daemon=True).start()

    def choose(self):
        select_file(self.app, self.preview, self.error, title='选择 TrainMusic 备份', extensions=['zip'])

    def preview(self, path):
        self.confirm.disabled = True
        self.source = None
        self.summary.text = ''
        try:
            info = inspect_backup(path)
            self.source = (path, path.stat().st_size, path.stat().st_mtime_ns)
            self.summary.text = (
                f'{info["time"]}  ·  {info["days"]} 天  ·  {info["attempts"]} 次自检\n'
                f'{info["songs"]} 首曲目  ·  {info["audio"]} 个音频文件'
            )
            self.confirm.disabled = False
            self.status.text = '请核对范围，关闭可取消。'
            self.scroll.scroll_y = 0
        except Exception:
            self.error('备份损坏、版本不符或不支持。当前数据未改动。')

    def restore(self):
        app = self.app
        if not self.source or app.recorder or app.draft or app.lab or app.active_tool or app.coach_busy:
            self.error('请先停止采集，保存录音草稿或等待助教完成。')
            return
        path, size, stamp = self.source
        self.confirm.disabled = True
        resume = False
        try:
            if (size, stamp) != (path.stat().st_size, path.stat().st_mtime_ns):
                self.error('备份文件已变化，请重新预览。')
                return
            app.metronome.stop()
            app.save_today_note()
            app.save_weekly_review()
            session, _ = app.store.get_day(app.day)
            app.store.pause(app.day)
            resume = session is not None and session['active_since'] is not None
            previous = restore_backup(self.root, path)
        except Exception:
            if resume and not (self.root / 'restore-pending.json').exists():
                app.store.toggle_timer(app.day)
                app.load_day()
            self.error('恢复失败，已停止替换。请检查备份内容和存储空间。')
            return
        app.note_editor = app.review_editor = None
        app.tempo_overrides.clear()
        app.preferred_mode = None
        app.show('today')
        self.source = None
        self.summary.text = '原数据保存在 ' + str(previous)
        self.status.text = '恢复已完成。原计划计时已暂停。'
