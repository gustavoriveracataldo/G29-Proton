#!/usr/bin/env bash
# Rebuild only Wine's Unix winebus backends. Keep GE's PE drivers and ntdll.
set -euo pipefail
project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
wine_dir="$project_dir/upstream/proton/wine"
jobs=${JOBS:-8}
[[ -f /run/.containerenv || -f /.dockerenv || ${G29_BUILD_SDK:-0} == 1 ]] || {
    echo 'Run this script in the SDK pinned in sources.json.' >&2; exit 2;
}
[[ -f $wine_dir/.g29-prepared.json ]] || { echo 'Run scripts/prepare.py first.' >&2; exit 2; }
cd -- "$wine_dir"
autoreconf -f
./dlls/winevulkan/make_vulkan
./tools/make_specfiles
./tools/make_requests
common=(--disable-tests --without-x --without-freetype --without-wayland
    --without-vulkan --without-gstreamer --without-oss --without-pulse
    --without-alsa --without-cups --without-dbus --without-opengl)
for arch in 64 32; do
    mkdir -p -- "$project_dir/build/wine$arch"
    cd -- "$project_dir/build/wine$arch"
    if [[ $arch == 64 ]]; then
        CC=gcc CXX=g++ PKG_CONFIG_LIBDIR=/usr/lib/x86_64-linux-gnu/pkgconfig:/usr/share/pkgconfig \
            "$wine_dir/configure" --enable-win64 "${common[@]}"
    else
        CC='gcc -m32' CXX='g++ -m32' PKG_CONFIG_LIBDIR=/usr/lib/i386-linux-gnu/pkgconfig:/usr/share/pkgconfig \
            "$wine_dir/configure" "${common[@]}"
    fi
    # Fail if optional dependency discovery silently omitted a real backend.
    rg_pattern='^#define SONAME_LIBSDL2 '
    grep -q "$rg_pattern" include/config.h
    grep -q '^#define HAVE_LIBUDEV_H 1' include/config.h
    make -j"$jobs" dlls/winebus.sys/winebus.so
    readelf -h dlls/winebus.sys/winebus.so
    python3 "$project_dir/scripts/attest.py" "$arch"
done
x86_64-w64-mingw32-gcc -std=c99 -Wall -Wextra -Werror -O2 \
    "$project_dir/tools/g29_probe.c" -o "$project_dir/build/g29-probe64.exe" -lhid -luser32
i686-w64-mingw32-gcc -std=c99 -Wall -Wextra -Werror -O2 \
    "$project_dir/tools/g29_probe.c" -o "$project_dir/build/g29-probe32.exe" -lhid -luser32
