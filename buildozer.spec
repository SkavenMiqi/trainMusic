[app]
title = TrainMusic
package.name = trainmusic
package.domain = org.skaven
source.dir = .
source.include_exts = py,png,gif,ttf,json,txt,wav
source.exclude_dirs = fitness,__pycache__,bin,artifacts,tests,tools,dist,build,.venv,.venv-release
version = 1.0.0
requirements = python3,kivy==2.3.1,pyjnius,pygments,pillow,defusedxml,mido,packaging,PyGuitarPro,attrs
icon.filename = assets/brand/trainmusic.png
orientation = portrait
fullscreen = 0
android.permissions = INTERNET,RECORD_AUDIO
android.archs = arm64-v8a
android.api = 35
android.minapi = 26
android.allow_backup = False
android.accept_sdk_license = True
android.ndk = 28c
android.enable_androidx = True
p4a.branch = v2026.05.09

[buildozer]
log_level = 2
warn_on_root = 1
