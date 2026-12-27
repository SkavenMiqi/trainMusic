#!/usr/bin/env bash
# Reuse the local 16 KB SDL runtime, in a separate staging directory.
set -euo pipefail
src=$(cd "$(dirname "$0")/.." && pwd)
root=${TRAINMUSIC_TOOLCHAIN:-"$HOME/android-build"}
source "$root/venv/bin/activate"
export JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
export ANDROID_HOME="$root/sdk" ANDROID_SDK_ROOT="$root/sdk"
export ANDROID_NDK_HOME="$root/sdk/ndk/28.2.13676358"
export GRADLE_USER_HOME="$root/gradle" XDG_CACHE_HOME="$root/cache" TMPDIR="$root/tmp"
export PYTHONPATH="$root/python-for-android-2026.05.09"
dist=${TRAINMUSIC_RUNTIME:-"$root/fitness-project-16k/.buildozer/android/platform/build-arm64-v8a/dists/fitnessapp"}
test -f "$dist/build.py"
stage=$(mktemp -d "$root/tmp/trainmusic-16k-XXXXXX")
echo "$stage"
mkdir "$stage/app" "$stage/android"
rsync -a --exclude=__pycache__ "$src"/*.py "$src/assets" "$src/coach_ui" "$src/instrument_ui" "$stage/app/"
rsync -a --exclude=/build --exclude=/.gradle --exclude=/obj --exclude=/src/main/java/fitnessapp \
    --exclude=/src/main/assets/private.tar --exclude=__pycache__ "$dist/" "$stage/android/"
# p4a stores the shared PyJNIus proxy under the distribution name.
proxy=$(find "$dist/src/main/java" -path '*/org/jnius/NativeInvocationHandler.java' -print -quit)
test -f "$proxy"
install -Dm644 "$proxy" "$stage/android/src/main/java/org/jnius/NativeInvocationHandler.java"
lexers=${PYGMENTS_SOURCE:-"$root/project/.buildozer/android/platform/build-arm64-v8a/build/python-installs/talkapp/arm64-v8a/pygments"}
test -f "$lexers/__init__.py"
rsync -a --exclude=__pycache__ --exclude='*.pyc' "$lexers" "$stage/app/"
# The cached runtime predates score import. Copy the pure Python modules and
# metadata from the toolchain venv or an explicitly supplied site-packages.
readers=${TRAINMUSIC_READERS:-$(python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')}
for package in defusedxml mido packaging guitarpro attr attrs; do
    test -f "$readers/$package/__init__.py" || {
        echo "Missing $package. Install defusedxml, mido, packaging, PyGuitarPro and attrs in the build venv." >&2
        exit 1
    }
    rsync -a --exclude=__pycache__ --exclude='*.pyc' "$readers/$package" "$stage/app/"
done
for meta in "$readers"/{mido,pyguitarpro,PyGuitarPro,attrs}-*.dist-info; do
    if test -f "$meta/METADATA"; then
        install -Dm644 "$meta/METADATA" "$stage/app/$(basename "$meta")/METADATA"
    fi
done
version=$(sed -n 's/^version = //p' "$src/buildozer.spec" | tr -d '\r')
cd "$stage/android"
python build.py --private "$stage/app" --name TrainMusic --package org.skaven.trainmusic \
    --version "$version" --minsdk 26 --sdk 35 --permission INTERNET --permission RECORD_AUDIO \
    --android-entrypoint org.kivy.android.PythonActivity --android-apptheme @android:style/Theme.NoTitleBar \
    --icon "$stage/app/assets/brand/trainmusic.png" --orientation portrait --window --enable-androidx --allow-backup false
sed -i "s/buildToolsVersion .*/buildToolsVersion '37.0.0'/" build.gradle
# Make locally cached dependencies available even when Gradle's repository metadata expires.
python - <<'PY'
from pathlib import Path
import os
cache = Path(os.environ['GRADLE_USER_HOME']) / 'caches/modules-2/files-2.1'
for file in cache.glob('*/*/*/*/*'):
    group, module, version, _, name = file.relative_to(cache).parts
    link = Path('local-maven', *group.split('.'), module, version, name)
    link.parent.mkdir(parents=True, exist_ok=True)
    if not link.exists():
        link.symlink_to(file)
PY
sed -i '/repositories {/a\        maven { url = uri("local-maven") }' build.gradle
./gradlew --offline --console=plain assembleDebug </dev/null
apk=build/outputs/apk/debug/android-debug.apk
python - "$apk" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as apk:
    if not any(b'Lorg/jnius/NativeInvocationHandler;' in apk.read(name)
               for name in apk.namelist() if name.endswith('.dex')):
        raise SystemExit('Missing PyJNIus proxy in APK')
PY
python "$src/tools/verify_android_page_size.py" "$apk"
"$ANDROID_HOME/build-tools/37.0.0/zipalign" -c -P 16 4 "$apk"
"$ANDROID_HOME/build-tools/37.0.0/apksigner" verify "$apk"
mkdir -p "$src/bin"
cp "$apk" "$src/bin/TrainMusic-$version-arm64-v8a.apk"
