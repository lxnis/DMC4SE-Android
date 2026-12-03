#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Builds the Devil May Cry 4 Special Edition APK (debug) from dmc_android on Nobara:
#   1. dmc4_android_patch.py      DMC4 imports, Ngs2 sound, shader fix, run-bionic settings
#   2. dmc_android_apk.sh         SDK/NDK/JDK, Bionic deps and runtime (FEX, libgow3gpu, gow3-probe);
#                                 also refreshes DmC-android-debug.apk with the same runtime
#   3. dmc4_launcher.py           android-launcher-dmc4: app id com.lxnis.dmc4, names, icon, Nero
#   4. gradle :app:assembleDebug  in android-launcher-dmc4
#   bash dmc4_android_apk.sh            build -> Devil-May-Cry-4-SE-debug.apk next to this script
#   bash dmc4_android_apk.sh install    build and install over adb (next to DmC and Worms)
#   bash dmc4_android_apk.sh release    public build: neutral art from dmc4_assets_release/
#                                       -> Devil-May-Cry-4-SE-release.apk (also: release install)
#   DMC4_SKIP_RUNTIME=1 bash dmc4_android_apk.sh   launcher only (runtime from the last build)
# The APK contains no game code. The personal build's icon, wallpaper and profile picture come
# from dmc4_assets/ (your dump's artwork, a downloaded wallpaper): keep that one for yourself.
# The release build uses dmc4_assets_release/ (original, generated art) and can be shared.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
release=0 install=0
for arg in "$@"; do
    case $arg in
        release) release=1 ;;
        install) install=1 ;;
        *) echo "Argumen tidak dikenal: $arg (pakai: release, install)" >&2; exit 1 ;;
    esac
done
assets=$here/dmc4_assets apk_name=Devil-May-Cry-4-SE-debug.apk
[[ $release == 1 ]] && assets=$here/dmc4_assets_release apk_name=Devil-May-Cry-4-SE-release.apk
repo=${DMC4_REPO:-$here/dmc_android}
deps=$here/dmc_deps
for f in dmc4_android_patch.py dmc4_launcher.py dmc_android_apk.sh; do
    [[ -f $here/$f ]] || { echo "Tidak ada: $here/$f" >&2; exit 1; }
done
[[ -d $assets ]] || { echo "Tidak ada: $assets (ikon, wallpaper, foto profil)" >&2; exit 1; }

echo "== 1. Patch runtime DMC4"
(cd "$repo" && python3 "$here/dmc4_android_patch.py")

if [[ ${DMC4_SKIP_RUNTIME:-0} != 1 ]]; then
    echo "== 2. Runtime Android (lewat dmc_android_apk.sh; bagian yang sudah ada dilewati)"
    bash "$here/dmc_android_apk.sh" "$repo"
fi
[[ -x $repo/out/bionic/bin/gow3-probe ]] || { echo "Runtime belum di-build (out/bionic)." >&2; exit 1; }

echo "== 3. Launcher Devil May Cry 4 Special Edition"
python3 "$here/dmc4_launcher.py" "$repo" "$assets"

echo "== 4. APK"
export ANDROID_HOME=${ANDROID_HOME:-$HOME/Android/Sdk} ANDROID_SDK_ROOT=${ANDROID_HOME:-$HOME/Android/Sdk}
for jdk in /usr/lib/jvm/java-21-openjdk /usr/lib/jvm/java-21 "$deps/jdk-21"; do
    [[ -x $jdk/bin/javac ]] && { export JAVA_HOME=$jdk; break; }
done
[[ -n ${JAVA_HOME:-} ]] || { echo "JDK 21 belum ada: jalankan dmc_android_apk.sh dulu." >&2; exit 1; }
[[ -x $deps/bin/shasum ]] && export PATH=$deps/bin:$PATH
export PATH=$JAVA_HOME/bin:$PATH
cd "$repo/android-launcher-dmc4"
printf 'sdk.dir=%s\n' "$ANDROID_HOME" > local.properties
./gradlew --no-daemon :app:assembleDebug
apk=$(ls -t app/build/outputs/apk/debug/*.apk | head -1)
cp -f "$apk" "$here/$apk_name"
echo "Selesai: $here/$apk_name ($(du -h "$here/$apk_name" | cut -f1))"
if [[ $install == 1 ]]; then
    adb=$(command -v adb || echo "$ANDROID_HOME/platform-tools/adb")
    "$adb" install -r "$here/$apk_name"
fi
