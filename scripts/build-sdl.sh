#!/usr/bin/env bash
# Build the SDL pair used by proton-g29 inside the matching Steam Runtime SDK.
# Based on s8n/proton-g29-pkg/slr/inject-sdl-incontainer.sh (ave), with pinned
# downloads, separate architecture builds, and output validation.
set -euo pipefail

project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
source_dir="$project_dir/upstream/sdl"
output_dir="$project_dir/build/sdl-install"
build_dir="$project_dir/build/sdl-build"
arch=
prepare_only=0
jobs=${JOBS:-$(getconf _NPROCESSORS_ONLN)}

usage() {
    cat <<'EOF'
Usage: build-sdl.sh --arch 64|32 [options]
       build-sdl.sh --prepare-only [--source-dir DIR]

Run builds inside the Steam Runtime SDK selected by the Proton source pin.
  --source-dir DIR   Download cache and extracted, pinned sources
  --output-dir DIR   Result: DIR/lib (64-bit), DIR/lib32 (32-bit)
  --build-dir DIR    CMake build directories and staging files
  --jobs N          Concurrent compilation jobs (default: available CPUs)
  --prepare-only    Download and verify sources; safe to run on the host

No installation into /usr or Steam is performed. For SDKs without container
marker files, the caller may explicitly set G29_BUILD_SDK=1.
EOF
}

while (($#)); do
    case "$1" in
        --source-dir|--output-dir|--build-dir|--arch|--jobs)
            (($# >= 2)) || { printf 'Missing value for %s\n' "$1" >&2; exit 2; }
            case "$1" in
                --source-dir) source_dir=$2 ;;
                --output-dir) output_dir=$2 ;;
                --build-dir) build_dir=$2 ;;
                --arch) arch=$2 ;;
                --jobs) jobs=$2 ;;
            esac
            shift 2 ;;
        --prepare-only) prepare_only=1; shift ;;
        --help|-h) usage; exit 0 ;;
        *) printf 'Unknown option: %s\n' "$1" >&2; usage >&2; exit 2 ;;
    esac
done
[[ $jobs =~ ^[1-9][0-9]*$ ]] || { printf 'Invalid job count\n' >&2; exit 2; }
if ((!prepare_only)); then
    [[ $arch == 64 || $arch == 32 ]] || { usage >&2; exit 2; }
    if [[ ${G29_BUILD_SDK:-0} != 1 && ! -f /.dockerenv && ! -f /run/.containerenv ]]; then
        printf 'Run the build inside the matching Steam Runtime SDK. Use --prepare-only for host downloads.\n' >&2
        exit 2
    fi
fi

sdl3_commit=1a2d8032c891a2eaa523c0666fd15ff04e81c932
sdl3_sha256=21ba89596c32dc14a717ecb89973175be62fac742f469818c56e8d6555a17f7e
sdl2_commit=a53b6ad90ecd2d0ccfe01d5cfd2059793acf8c12
sdl2_sha256=92a04d5e34f0200aeb504b643522d58491e345b1e6a8f23aeaf7b349f1d21dab
sdl3_url="https://codeload.github.com/s8n/SDL-g29/tar.gz/$sdl3_commit"
sdl2_url="https://codeload.github.com/libsdl-org/sdl2-compat/tar.gz/$sdl2_commit"

mkdir -p -- "$source_dir"
source_dir=$(cd -- "$source_dir" && pwd)

prepare_source() {
    local name=$1 commit=$2 checksum=$3 url=$4 archive tempdir
    archive="$source_dir/$name-$commit.tar.gz"
    if [[ ! -f $archive ]]; then
        local partial
        partial=$(mktemp "$source_dir/.download.XXXXXX")
        if ! curl --fail --location --retry 3 --output "$partial" "$url"; then
            rm -f -- "$partial"
            return 1
        fi
        if ! printf '%s  %s\n' "$checksum" "$partial" | sha256sum --check --status; then
            rm -f -- "$partial"
            printf 'Source archive checksum failed: %s\n' "$name" >&2
            return 1
        fi
        mv -- "$partial" "$archive"
    fi
    printf '%s  %s\n' "$checksum" "$archive" | sha256sum --check --status || {
        printf 'Cached source archive checksum failed: %s\n' "$archive" >&2
        return 1
    }
    if [[ -d $source_dir/$name-$commit ]]; then
        [[ -f $source_dir/$name-$commit/.g29-source-pin ]] &&
            [[ $(cat -- "$source_dir/$name-$commit/.g29-source-pin") == "$commit $checksum" ]] || {
            printf 'Existing source directory has no matching pin: %s\n' "$source_dir/$name-$commit" >&2
            return 1
        }
        return
    fi
    tempdir=$(mktemp -d "$source_dir/.extract.XXXXXX")
    if ! tar -xzf "$archive" --strip-components=1 -C "$tempdir"; then
        rm -rf -- "$tempdir"
        return 1
    fi
    printf '%s %s\n' "$commit" "$checksum" > "$tempdir/.g29-source-pin"
    mv -- "$tempdir" "$source_dir/$name-$commit"
}

prepare_source SDL-g29 "$sdl3_commit" "$sdl3_sha256" "$sdl3_url"
prepare_source sdl2-compat "$sdl2_commit" "$sdl2_sha256" "$sdl2_url"

# Keep each local patch and its prepared source separate from the archive pin.
sdl3_source="$source_dir/SDL-g29-$sdl3_commit"
sdl3_driver="$sdl3_source/src/joystick/hidapi/SDL_hidapi_lg4ff.c"
sdl3_patch="$project_dir/patches/sdl/0001-g29-initial-input-report.patch"
sdl3_patch_sha256=$(sha256sum "$sdl3_patch" | cut -d ' ' -f 1)
sdl3_haptic_driver="$sdl3_source/src/haptic/hidapi/SDL_hidapihaptic_lg4ff.c"
sdl3_ffb_patch="$project_dir/patches/sdl/0002-lg4ff-unsigned-effect-iterations.patch"
sdl3_ffb_patch_sha256=$(sha256sum "$sdl3_ffb_patch" | cut -d ' ' -f 1)

apply_verified_patch() {
    local driver=$1 patch=$2 original_sha256=$3 pin=$4
    local patch_sha256 recorded_patch_sha256 recorded_driver_sha256
    patch_sha256=$(sha256sum "$patch" | cut -d ' ' -f 1)
    if [[ -f $pin ]]; then
        if ! read -r recorded_patch_sha256 recorded_driver_sha256 < "$pin" ||
            [[ $recorded_patch_sha256 != "$patch_sha256" ]] ||
            [[ ! $recorded_driver_sha256 =~ ^[0-9a-f]{64}$ ]] ||
            ! printf '%s  %s\n' "$recorded_driver_sha256" "$driver" | sha256sum --check --status; then
            printf 'SDL patch or prepared source changed; move the cached SDL-g29 source directory aside and prepare again.\n' >&2
            return 1
        fi
        return
    fi
    # Reject edits to the unprepared driver instead of silently incorporating
    # them into a build attributed to the pinned upstream source and patch.
    printf '%s  %s\n' "$original_sha256" "$driver" |
        sha256sum --check --status || { printf 'Unexpected original SDL lg4ff source\n' >&2; exit 1; }
    # The extracted sources live inside this project's Git worktree. Stop Git
    # discovery at their parent so apply operates on this source tree alone.
    GIT_CEILING_DIRECTORIES="$source_dir" git -C "$sdl3_source" apply --check "$patch"
    GIT_CEILING_DIRECTORIES="$source_dir" git -C "$sdl3_source" apply "$patch"
    printf '%s %s\n' "$patch_sha256" "$(sha256sum "$driver" | cut -d ' ' -f 1)" > "$pin"
}

apply_verified_patch "$sdl3_driver" "$sdl3_patch" \
    1d76f4c204ca8335d258340d12cec6083d1a0401149fea204351121401a4b189 \
    "$sdl3_source/.g29-patch-pin"
apply_verified_patch "$sdl3_haptic_driver" "$sdl3_ffb_patch" \
    d626d0f830a521b446ba1d1dc9cab716d08f8809819a475c561a8e48e2b88a93 \
    "$sdl3_source/.g29-ffb-patch-pin"
sdl3_driver_sha256=$(sha256sum "$sdl3_driver" | cut -d ' ' -f 1)
sdl3_haptic_driver_sha256=$(sha256sum "$sdl3_haptic_driver" | cut -d ' ' -f 1)
if ((prepare_only)); then
    printf 'Verified SDL sources in %s\n' "$source_dir"
    exit 0
fi

for program in cmake gcc g++ pkg-config readelf; do
    command -v "$program" >/dev/null || { printf 'Missing SDK tool: %s\n' "$program" >&2; exit 2; }
done
mkdir -p -- "$build_dir" "$output_dir"
build_dir=$(cd -- "$build_dir" && pwd)
output_dir=$(cd -- "$output_dir" && pwd)
if [[ $arch == 64 ]]; then
    triplet=x86_64-linux-gnu
    libdir=lib
    machine_flag=-m64
else
    triplet=i386-linux-gnu
    libdir=lib32
    machine_flag=-m32
fi

# Avoid finding 64-bit pkg-config dependencies during a 32-bit configure.
export PKG_CONFIG_LIBDIR="/usr/lib/$triplet/pkgconfig:/usr/lib/pkgconfig:/usr/share/pkgconfig"
export PKG_CONFIG_PATH=
export CC=gcc CXX=g++
printf 'int main(void) { return 0; }\n' |
    gcc "$machine_flag" -x c - -o "$build_dir/compiler-probe-$arch"
rm -f -- "$build_dir/compiler-probe-$arch"

common=(
    -DCMAKE_BUILD_TYPE=Release
    -DCMAKE_INSTALL_PREFIX=/usr
    -DCMAKE_INSTALL_LIBDIR=lib
    "-DCMAKE_C_FLAGS=$machine_flag -march=x86-64 -mtune=generic"
    "-DCMAKE_CXX_FLAGS=$machine_flag -march=x86-64 -mtune=generic"
    -DCMAKE_SKIP_RPATH=ON
)
# -march=x86-64 is only meaningful for the 64-bit library.
if [[ $arch == 32 ]]; then
    common+=("-DCMAKE_C_FLAGS=$machine_flag -march=i686 -mtune=generic"
             "-DCMAKE_CXX_FLAGS=$machine_flag -march=i686 -mtune=generic")
fi
sdl3_build="$build_dir/sdl3-$arch"
sdl2_build="$build_dir/sdl2-compat-$arch"
stage="$build_dir/stage-$arch"

cmake -S "$source_dir/SDL-g29-$sdl3_commit" -B "$sdl3_build" "${common[@]}" \
    -DSDL_SHARED=ON -DSDL_STATIC=OFF -DSDL_RPATH=OFF \
    -DSDL_TEST_LIBRARY=OFF -DSDL_TESTS=OFF \
    -DSDL_JOYSTICK=ON -DSDL_HAPTIC=ON -DSDL_HIDAPI=ON -DSDL_HIDAPI_JOYSTICK=ON
cmake --build "$sdl3_build" --parallel "$jobs"
DESTDIR="$stage" cmake --install "$sdl3_build"

cmake -S "$source_dir/sdl2-compat-$sdl2_commit" -B "$sdl2_build" "${common[@]}" \
    "-DCMAKE_PREFIX_PATH=$stage/usr" -DSDL2COMPAT_TESTS=OFF -DSDL2COMPAT_STATIC=OFF
cmake --build "$sdl2_build" --parallel "$jobs"

# Fail if CMake silently omitted the backend containing the four FFB fixes.
[[ -f $sdl3_build/CMakeFiles/SDL3-shared.dir/src/haptic/hidapi/SDL_hidapihaptic_lg4ff.c.o ]] || {
    printf 'The lg4ff haptic object was not built\n' >&2; exit 1;
}
for library in "$sdl3_build/libSDL3.so.0" "$sdl2_build/libSDL2-2.0.so.0"; do
    readelf -h "$library" | awk -v expected="ELF$arch" '
        /Class:/ { if ($2 == expected) found=1 }
        END { exit !found }' || { printf 'Wrong ELF architecture: %s\n' "$library" >&2; exit 1; }
done
if readelf -d "$sdl2_build/libSDL2-2.0.so.0" | awk '
    /NEEDED/ && /libSDL3/ { found=1 }
    END { exit !found }'; then
    printf 'sdl2-compat must load SDL3 dynamically, not link to it\n' >&2; exit 1
fi

mkdir -p -- "$output_dir/$libdir" "$output_dir/metadata" "$output_dir/share/licenses/g29-sdl"
cp -a -- "$sdl3_build"/libSDL3.so.0* "$sdl2_build"/libSDL2-2.0.so.0* "$output_dir/$libdir/"
cp -- "$source_dir/SDL-g29-$sdl3_commit/LICENSE.txt" "$output_dir/share/licenses/g29-sdl/SDL3.txt"
cp -- "$source_dir/sdl2-compat-$sdl2_commit/LICENSE.txt" "$output_dir/share/licenses/g29-sdl/sdl2-compat.txt"
{
    printf 'architecture=%s\n' "$arch"
    printf 'SDL3_commit=%s\nSDL3_archive_sha256=%s\nSDL3_source=%s\n' "$sdl3_commit" "$sdl3_sha256" "$sdl3_url"
    printf 'SDL3_local_patch=%s\nSDL3_patch_sha256=%s\nSDL3_lg4ff_source_sha256=%s\n' \
        patches/sdl/0001-g29-initial-input-report.patch "$sdl3_patch_sha256" "$sdl3_driver_sha256"
    printf 'SDL3_ffb_patch=%s\nSDL3_ffb_patch_sha256=%s\nSDL3_haptic_lg4ff_source_sha256=%s\n' \
        patches/sdl/0002-lg4ff-unsigned-effect-iterations.patch "$sdl3_ffb_patch_sha256" "$sdl3_haptic_driver_sha256"
    printf 'SDL3_artifact_sha256=%s\nSDL2_artifact_sha256=%s\n' \
        "$(sha256sum "$output_dir/$libdir/libSDL3.so.0" | cut -d ' ' -f 1)" \
        "$(sha256sum "$output_dir/$libdir/libSDL2-2.0.so.0" | cut -d ' ' -f 1)"
    printf 'sdl2_compat_commit=%s\nsdl2_compat_archive_sha256=%s\nsdl2_compat_source=%s\n' "$sdl2_commit" "$sdl2_sha256" "$sdl2_url"
    printf 'compiler=%s\n' "$(gcc -dumpfullversion)"
} > "$output_dir/metadata/sdl-$arch.txt"
printf 'Built and verified %s-bit SDL libraries in %s/%s\n' "$arch" "$output_dir" "$libdir"
