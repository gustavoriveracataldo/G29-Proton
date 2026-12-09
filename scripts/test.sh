#!/usr/bin/env bash
set -euo pipefail

project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
test_directory="$(mktemp -d "${TMPDIR:-/tmp}/g29-pedals-tests.XXXXXXXX")"
trap 'rm -rf -- "$test_directory"' EXIT
test_compiler="${CC:-cc}"

"$test_compiler" -std=c99 -Wall -Wextra -Werror -pedantic -O2 \
    -I"$project_root/include" "$project_root/tests/test_g29_pedals.c" \
    -o "$test_directory/test_g29_pedals"
"$test_directory/test_g29_pedals"
"$test_compiler" -std=c99 -Wall -Wextra -Werror -pedantic -O2 \
    -I"$project_root/include" "$project_root/tests/test_handbrake_axis.c" \
    -o "$test_directory/test_handbrake_axis"
"$test_directory/test_handbrake_axis"
python3 -m unittest discover -s "$project_root/tests" -p 'test_*.py' -v
