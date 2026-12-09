"""Exercise the prepared SDL lg4ff algorithms without a wheel or SDL runtime.

The C fixture supplies time, locks and USB I/O; driver functions and SDL types
come from the actual prepared source. A signed-argument control reproduces the
GT4 failure, so an unrelated compile/runtime failure cannot count as success.
"""

import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
DRIVER = Path("src/haptic/hidapi/SDL_hidapihaptic_lg4ff.c")
FUNCTIONS = (
    "abs32", "abs64", "effect_is_periodic", "effect_is_condition",
    "to_linux_direction", "get_effect_direction", "get_effect_replay_length",
    "get_effect_replay_delay", "lg4ff_play_effect", "lg4ff_upload_effect",
    "lg4ff_update_state", "lg4ff_calculate_constant", "lg4ff_calculate_ramp",
    "lg4ff_calculate_periodic", "lg4ff_calculate_spring",
    "lg4ff_calculate_resistance", "lg4ff_update_slot", "lg4ff_init_slots",
    "lg4ff_timer", "lg4ff_effect_slot_valid_active",
    "SDL_HIDAPI_HapticDriverLg4ff_RunEffect",
    "SDL_HIDAPI_HapticDriverLg4ff_StopEffect",
)
INFINITE_FAILURES = {
    "infinite run starts effect (regression)",
    "infinite iteration count preserved",
    "infinite run produces expected motor command",
    "restart does not duplicate effects_used",
    "infinite length remains active without count decrement",
    "streamed force update reverses motor command",
    "high unsigned count starts and is preserved",
}


def prepared_source():
    override = os.environ.get("G29_SDL_SOURCE_DIR")
    if override:
        return Path(override)
    build_script = (ROOT / "scripts/build-sdl.sh").read_text()
    pin = re.search(r"^sdl3_commit=([0-9a-f]{40})$", build_script, re.MULTILINE)
    if pin is None:
        raise AssertionError("SDL3 source pin missing in scripts/build-sdl.sh")
    return ROOT / "upstream/sdl" / ("SDL-g29-" + pin[1])


def driver_function(source, name):
    # Functions in the pinned source have a column-zero closing brace. Keep the
    # entire body, including its real timer/force calculations and comments.
    pattern = r"^static [^\n]*\b" + re.escape(name) + r"\([^\n]*\)\s*\{.*?^\}"
    match = re.search(pattern, source, re.MULTILINE | re.DOTALL)
    if match is None:
        raise AssertionError("Cannot extract SDL driver function: " + name)
    return match[0]


def harness_source(source, signed_control=False):
    structures = source[
        source.index("#define LG4FF_MAX_EFFECTS"):
        source.index("static SDL_INLINE Uint64 get_time_ms")
    ]
    macros = source[
        source.index("#define test_bit"):
        source.index("static SDL_INLINE Sint32 abs32")
    ]
    functions = []
    for name in FUNCTIONS:
        function = driver_function(source, name)
        if signed_control and name == "lg4ff_play_effect":
            function, count = re.subn(
                r"(SDL_HapticEffectID effect_id, )(?:Uint32|int)( value\))",
                r"\1int\2", function, count=1,
            )
            if count != 1:
                raise AssertionError("Cannot reconstruct the signed iteration regression")
        functions.append(function)
    fixture = (ROOT / "tests/fixtures/sdl_haptics_harness.c").read_text()
    marker = "/* @LG4FF_SOURCE@ */"
    if fixture.count(marker) != 1:
        raise AssertionError("SDL regression fixture must contain one source insertion point")
    return fixture.replace(marker, structures + macros + "\n\n".join(functions))


class SdlHapticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tree = prepared_source()
        if not (cls.tree / DRIVER).is_file() or not (cls.tree / "include/SDL3/SDL.h").is_file():
            raise unittest.SkipTest(
                "Prepared SDL3 sources unavailable; run scripts/build-sdl.sh --prepare-only. "
                "For a custom source tree set G29_SDL_SOURCE_DIR to that tree."
            )
        cls.compiler = shlex.split(os.environ.get("CC", "cc"))
        if not cls.compiler or shutil.which(cls.compiler[0]) is None:
            raise unittest.SkipTest("SDL haptics regression needs a host C compiler (CC or cc)")
        cls.source = (cls.tree / DRIVER).read_text()

    def run_harness(self, signed_control=False):
        with tempfile.TemporaryDirectory(prefix="g29-sdl-haptics-") as directory:
            path = Path(directory)
            source = path / "regression.c"
            binary = path / "regression"
            source.write_text(harness_source(self.source, signed_control=signed_control))
            build = subprocess.run(
                self.compiler + [
                    "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                    "-I" + str(self.tree / "include"), str(source), "-lm", "-o", str(binary),
                ], capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            return subprocess.run([str(binary)], capture_output=True, text=True, timeout=10)

    def test_prepared_sdl_infinite_finite_update_and_stop(self):
        result = self.run_harness()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "35 checks, 0 failures")

    def test_signed_iteration_control_reproduces_only_infinite_failures(self):
        result = self.run_harness(signed_control=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        failures = {
            line.removeprefix("FAIL: ")
            for line in result.stdout.splitlines() if line.startswith("FAIL: ")
        }
        self.assertEqual(failures, INFINITE_FAILURES, result.stdout + result.stderr)
        self.assertTrue(result.stdout.endswith("35 checks, 7 failures\n"), result.stdout)


if __name__ == "__main__":
    unittest.main()
