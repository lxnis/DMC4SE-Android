#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Desktop (x86-64 Linux) build of dmc_android: the game's code runs on the host CPU
# (GUEST_CPU_NATIVE, no FEX), the same runtime and GPU library as the Android build.
# gow3_android ships no desktop build.sh; this follows tools/android/build_bionic.sh without the NDK.
#   bash dmc_android_build.sh /path/to/dmc_android
# Output: <repo>/out/desktop/dmc-probe and <repo>/out/desktop/gpu-clang/libgow3gpu.so
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$(cd -- "${1:-.}" && pwd)
cd "$repo"
[[ -f src/runtime_dmc.c ]] || { echo "src/runtime_dmc.c missing: run dmc_android_patch.py first" >&2; exit 1; }
grep -q dmc-android gpu/shadps4/shader_recompiler/ir/passes/flatten_extended_userdata_pass.cpp ||
    { echo "Patch lama: jalankan dmc_android_patch.py lagi (perbaikan build desktop)" >&2; exit 1; }
out=out/desktop
J=${DMC_JOBS:-$(nproc)}
mkdir -p "$out"

missing=()
for p in vulkan sdl3 libavcodec libavformat libavutil libswscale libswresample libxxhash x11; do
    pkg-config --exists "$p" || missing+=("$p")
done
command -v clang++ >/dev/null || missing+=(clang)
if ((${#missing[@]})); then
    echo "Tidak ditemukan: ${missing[*]}" >&2
    echo "Nobara: sudo dnf install clang vulkan-loader-devel vulkan-headers SDL3-devel ffmpeg-devel xxhash-devel libX11-devel boost-devel fmt-devel robin-map-devel VulkanMemoryAllocator-devel zydis-devel glslang cmake ninja-build" >&2
    exit 1
fi

# Clang, as upstream (NDK): the sources use C++23 (deducing this) and were only ever built with it.
# magic_enum: Fedora's package lacks the magic_enum/ directory the sources include -> submodule.
# xbyak: the x86-64 shader paths include <xbyak/xbyak.h> -> submodule.
# Vulkan-Headers: the sources use extensions newer than distribution headers
# (VK_VALVE_shader_mixed_float_dot_product is missing in Nobara's 1.4.341); v1.4.366 is tested.
vkh=$here/dmc_deps/Vulkan-Headers-1.4.366
if [[ ! -f $vkh/include/vulkan/vulkan.hpp ]]; then
    rm -rf "$vkh"
    git clone -q --depth 1 -b v1.4.366 https://github.com/KhronosGroup/Vulkan-Headers "$vkh"
fi
cmake_extra=(-DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ "-DVulkan_INCLUDE_DIR=$vkh/include"
             -DCMAKE_DISABLE_FIND_PACKAGE_magic_enum=ON "-DCMAKE_CXX_FLAGS=-I$repo/gpu/third_party/xbyak")
if [[ -d $here/cmake-shims/lib/cmake ]]; then
    cmake_extra+=("-DCMAKE_PREFIX_PATH=$here/cmake-shims")   # zydis-config.cmake of the bbport build
fi
gpu_dir=$out/gpu-clang
# Configured every time (cheap; ninja keeps the objects already built).
cmake -S gpu -B "$gpu_dir" -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo -DGOW3_PGO=off -DGOW3_LTO=OFF \
    "${cmake_extra[@]}" > "$out/cmake.log" 2>&1 || { tail -30 "$out/cmake.log" >&2; exit 1; }
echo "Build libgow3gpu ($J job, log: $repo/$out/gpu-build.log)..."
if ! ninja -C "$gpu_dir" -j "$J" gow3gpu > "$out/gpu-build.log" 2>&1; then
    grep -E 'error|FAILED' "$out/gpu-build.log" | head -40 >&2
    exit 1
fi

cc=clang
if [[ ! -f $out/libatrac9.a ]]; then
    mkdir -p "$out/atrac9"
    for source in third_party/LibAtrac9/C/src/*.c; do
        "$cc" -std=c99 -O2 -g -w -fPIC -c "$source" -o "$out/atrac9/$(basename "${source%.c}").o"
    done
    ar rcs "$out/libatrac9.a" "$out"/atrac9/*.o
fi
# -no-pie: host objects handed to the guest live in the brk heap below 1 TiB (src/probe.c main).
# -rdynamic: libgow3gpu resolves runtime_* against the executable.
echo "Build dmc-probe..."
read -r -a cflags <<< "$(pkg-config --cflags libavcodec libavutil libswscale libswresample sdl3 vulkan)"
read -r -a libs <<< "$(pkg-config --libs libavcodec libavutil libswscale libswresample sdl3 vulkan)"
"$cc" -std=c11 -O2 -g -Wall -Wextra -pthread -I. -Isrc -I"$vkh/include" "${cflags[@]}" \
    src/probe.c src/runtime*.c src/vulkan_smoke.c "$out/libatrac9.a" -lm \
    -L"$gpu_dir" -lgow3gpu -Wl,-rpath,'$ORIGIN/gpu-clang' -rdynamic -no-pie "${libs[@]}" \
    -o "$out/dmc-probe" 2> "$out/probe-build.log" || { grep -E 'error' "$out/probe-build.log" | head -30 >&2; exit 1; }
echo "Selesai: $repo/$out/dmc-probe"
