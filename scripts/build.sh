#!/usr/bin/env bash
set -euo pipefail
project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd -- "$project_dir"
# Prepare SDL before the regression tests so an older verified cache also gets
# the current local FFB patch before any compilation starts.
./scripts/build-sdl.sh --prepare-only
./scripts/test.sh
python3 scripts/prepare.py
sdk_image=$(python3 -c 'import json; print(json.load(open("sources.json"))["sdk"])')
container_engine=${CONTAINER_ENGINE:-podman}
"$container_engine" pull "$sdk_image"
mkdir -p build/logs
container_args=(run --rm --security-opt label=disable
    -v "$project_dir:/work:rw" -v "$project_dir:$project_dir:rw" -w /work -e "JOBS=${JOBS:-8}")
if [[ $container_engine == podman ]]; then
    container_args+=(--userns=keep-id)
else
    container_args+=(--user "$(id -u):$(id -g)")
fi
"$container_engine" "${container_args[@]}" "$sdk_image" \
    bash scripts/build-wine-in-sdk.sh 2>&1 | tee build/logs/wine.log
for arch in 64 32; do
    "$container_engine" "${container_args[@]}" "$sdk_image" \
        bash scripts/build-sdl.sh --arch "$arch" --jobs "${JOBS:-8}" \
        --source-dir "$project_dir/upstream/sdl" --build-dir "$project_dir/build/sdl-build" \
        --output-dir "$project_dir/build/sdl-install" \
        2>&1 | tee "build/logs/sdl-$arch.log"
done
echo 'Build finished. Create a separate compatibility tool with scripts/package.py.'
