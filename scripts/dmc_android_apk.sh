#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Builds the DmC Android APK (debug) from dmc_android on a Linux host (Nobara/Fedora):
#   1. Android SDK command-line tools, NDK r29 (29.0.14206865), CMake 3.22.1, platform 37
#   2. header-only packages the runtime build expects (robin-map, VMA, magic_enum, Boost shim)
#   3. tools/android/build_bionic_deps.sh  (fmt, zydis, xxhash, SDL3, FFmpeg ... for arm64 Bionic)
#   4. tools/android/build_bionic.sh       (libgow3cpu = FEX, libgow3gpu, gow3-probe)
#   5. gradle :app:assembleDebug           (launcher + runtime payload)
#   bash dmc_android_apk.sh /path/to/dmc_android
# Output: <this folder>/DmC-android-debug.apk. Every step is resumable.
# Contains no game data: the player picks the game folder on the phone.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$(cd -- "${1:-$here/dmc_android}" && pwd)
deps=$here/dmc_deps
mkdir -p "$deps"
grep -q dmc-android "$repo/tools/android/device/run-bionic.sh" ||
    { echo "Jalankan dulu dmc_android_patch.py (bagian Android launcher)." >&2; exit 1; }

missing=()
for tool in git curl unzip tar cmake ninja make python3 clang; do
    command -v "$tool" >/dev/null || missing+=("$tool")
done
[[ -f /usr/include/boost/version.hpp ]] || missing+=(boost-devel)
if ((${#missing[@]})); then
    echo "Tidak ditemukan: ${missing[*]}" >&2
    echo "Nobara: sudo dnf install git curl unzip tar cmake ninja-build make python3 clang boost-devel" >&2
    exit 1
fi
# JDK 21: Gradle 9.5 / AGP 9.3 need 17+, and Kotlin 2.2.10 (the launcher's) predates JDK 25, the
# only one current Fedora packages. A system JDK 21 is used when present; otherwise Eclipse
# Temurin 21 (GPL-2.0 with Classpath Exception) is fetched once into dmc_deps/jdk-21.
for jdk in /usr/lib/jvm/java-21-openjdk /usr/lib/jvm/java-21 "$deps/jdk-21"; do
    [[ -x $jdk/bin/javac ]] && { export JAVA_HOME=$jdk; break; }
done
if [[ -z ${JAVA_HOME:-} ]]; then
    echo "== JDK 21 (Eclipse Temurin) -> $deps/jdk-21"
    tags=$(git ls-remote --tags https://github.com/adoptium/temurin21-binaries |
           grep -o 'refs/tags/jdk-21\.0\.[0-9]*+[0-9]*$' | sed 's#refs/tags/##' | sort -V | tail -3 | tac)
    for tag in $tags; do
        v=${tag#jdk-}
        url="https://github.com/adoptium/temurin21-binaries/releases/download/${tag/+/%2B}/OpenJDK21U-jdk_x64_linux_hotspot_${v/+/_}.tar.gz"
        if curl -fL "$url" -o "$deps/jdk21.tar.gz"; then
            rm -rf "$deps/jdk-21" && mkdir -p "$deps/jdk-21"
            tar -xzf "$deps/jdk21.tar.gz" -C "$deps/jdk-21" --strip-components=1 && rm -f "$deps/jdk21.tar.gz"
            break
        fi
    done
    [[ -x $deps/jdk-21/bin/javac ]] || { echo "JDK 21 tidak bisa diunduh (cek internet)." >&2; exit 1; }
    export JAVA_HOME=$deps/jdk-21
fi
export PATH=$JAVA_HOME/bin:$PATH
echo "JDK: $("$JAVA_HOME/bin/javac" -version 2>&1)"
# shasum (Perl) is not installed on Fedora by default; the upstream scripts call "shasum -a 256".
if ! command -v shasum >/dev/null; then
    mkdir -p "$deps/bin"
    printf '#!/bin/sh\n[ "$1" = -a ] && shift 2\nexec sha256sum "$@"\n' > "$deps/bin/shasum"
    chmod +x "$deps/bin/shasum"
    export PATH=$deps/bin:$PATH
fi
jobs=${DMC_JOBS:-$(nproc)}

# ---- 1. Android SDK ----------------------------------------------------------------------------
export ANDROID_HOME=${ANDROID_HOME:-$HOME/Android/Sdk}
export ANDROID_SDK_ROOT=$ANDROID_HOME
sdkmanager=$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager
if [[ ! -x $sdkmanager ]]; then
    echo "== Android SDK command-line tools -> $ANDROID_HOME"
    zip=$(curl -fsSL https://dl.google.com/android/repository/repository2-3.xml |
          grep -o 'commandlinetools-linux-[0-9]*_latest\.zip' | sort -t- -k3 -n | tail -1)
    [[ -n $zip ]] || zip=commandlinetools-linux-13114758_latest.zip
    curl -fL "https://dl.google.com/android/repository/$zip" -o "$deps/$zip"
    rm -rf "$deps/cmdline-tools"
    unzip -q "$deps/$zip" -d "$deps"
    mkdir -p "$ANDROID_HOME/cmdline-tools"
    rm -rf "$ANDROID_HOME/cmdline-tools/latest"
    mv "$deps/cmdline-tools" "$ANDROID_HOME/cmdline-tools/latest"
    rm -f "$deps/$zip"
fi
ndk=$ANDROID_HOME/ndk/29.0.14206865
if [[ ! -f $ndk/build/cmake/android.toolchain.cmake || ! -d $ANDROID_HOME/cmake/3.22.1 || ! -d $ANDROID_HOME/platforms/android-37 ]]; then
    echo "== SDK: lisensi, NDK r29, CMake 3.22.1, platform 37"
    yes | "$sdkmanager" --licenses >/dev/null || true
    "$sdkmanager" --install "ndk;29.0.14206865" "cmake;3.22.1" "platform-tools" "platforms;android-37"
fi
export GOW3_NDK=$ndk

# ---- 2. header-only packages -------------------------------------------------------------------
headers=$deps/android-headers
clone_install() { # name url tag cmake-args...
    local name=$1 url=$2 tag=$3; shift 3
    [[ -f $headers/.done-$name ]] && return
    rm -rf "$deps/src-$name"
    git clone -q --depth 1 -b "$tag" "$url" "$deps/src-$name"
    cmake -S "$deps/src-$name" -B "$deps/src-$name/b" -G Ninja -DCMAKE_INSTALL_PREFIX="$headers" "$@" >/dev/null
    cmake --install "$deps/src-$name/b" >/dev/null
    touch "$headers/.done-$name"
}
mkdir -p "$headers"
clone_install robin-map https://github.com/Tessil/robin-map v1.4.0
clone_install vma https://github.com/GPUOpen-LibrariesAndSDKs/VulkanMemoryAllocator v3.3.0
clone_install magic_enum https://github.com/Neargye/magic_enum v0.9.7 \
    -DMAGIC_ENUM_OPT_BUILD_EXAMPLES=OFF -DMAGIC_ENUM_OPT_BUILD_TESTS=OFF
# Boost: only Boost::headers is used. A CMake package over the host's boost/ directory alone, so
# the Android build never sees /usr/include (host glibc headers would break the cross build).
boost_ver=$(sed -n 's/^#define BOOST_LIB_VERSION "\(.*\)"/\1/p' /usr/include/boost/version.hpp | tr _ .)
[[ $boost_ver == *.*.* ]] || boost_ver=$boost_ver.0
boost_dir=$headers/lib/cmake/Boost-$boost_ver
boost_headers_dir=$headers/lib/cmake/boost_headers-$boost_ver
mkdir -p "$headers/include" "$boost_dir" "$boost_headers_dir"
ln -sfn /usr/include/boost "$headers/include/boost"
cat > "$boost_headers_dir/boost_headers-config.cmake" <<CFG
# dmc-android: Boost headers only (Boost::headers), from the host's boost/ directory alone.
if(NOT TARGET Boost::headers)
  add_library(Boost::headers INTERFACE IMPORTED)
  set_target_properties(Boost::headers PROPERTIES INTERFACE_INCLUDE_DIRECTORIES "$headers/include")
endif()
set(boost_headers_FOUND TRUE)
set(boost_headers_VERSION $boost_ver)
CFG
cat > "$boost_dir/BoostConfig.cmake" <<CFG
# dmc-android: header-only Boost $boost_ver (see boost_headers-config.cmake).
include("$boost_headers_dir/boost_headers-config.cmake")
if(NOT TARGET Boost::boost)
  add_library(Boost::boost INTERFACE IMPORTED)
  set_target_properties(Boost::boost PROPERTIES INTERFACE_LINK_LIBRARIES Boost::headers)
endif()
set(Boost_FOUND TRUE)
set(Boost_VERSION $boost_ver)
set(Boost_INCLUDE_DIRS "$headers/include")
CFG
printf 'set(PACKAGE_VERSION %s)\nset(PACKAGE_VERSION_COMPATIBLE TRUE)\n' "$boost_ver" > "$boost_dir/BoostConfigVersion.cmake"
export GOW3_ARM64_HEADERS=$headers GOW3_BOOST_DIR=$boost_dir GOW3_BOOST_HEADERS_DIR=$boost_headers_dir
export GOW3_JOBS=$jobs

# ---- 3./4. Bionic runtime ----------------------------------------------------------------------
cd "$repo"
echo "== Dependensi Bionic (sekali saja; FFmpeg paling lama)"
bash tools/android/build_bionic_deps.sh
echo "== Runtime Bionic: FEX, libgow3gpu, gow3-probe (log: $repo/out/bionic/*-build.log)"
bash tools/android/build_bionic.sh

# ---- 5. APK ------------------------------------------------------------------------------------
echo "== APK (Gradle; unduhan pertama butuh waktu)"
cd android-launcher
printf 'sdk.dir=%s\n' "$ANDROID_HOME" > local.properties
./gradlew --no-daemon :app:assembleDebug
apk=$(ls -t app/build/outputs/apk/debug/*.apk | head -1)
cp -f "$apk" "$here/DmC-android-debug.apk"
echo "Selesai: $here/DmC-android-debug.apk ($(du -h "$here/DmC-android-debug.apk" | cut -f1))"
