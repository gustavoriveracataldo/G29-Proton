#!/usr/bin/env python3
"""Run a read-only Windows HID probe in Steam Runtime with an isolated prefix."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def device_id(value):
    if not re.fullmatch(r"[0-9a-fA-F]{4}:[0-9a-fA-F]{4}", value):
        raise argparse.ArgumentTypeError("Device must be VVVV:PPPP, using four hexadecimal digits each")
    return value.lower()


def handbrake_selector(value):
    if value != "off" and not re.fullmatch(
            r"[0-9a-fA-F]{4}:[0-9a-fA-F]{4}:[0-9]+(?::(?:normal|invert))?", value):
        raise argparse.ArgumentTypeError("Use VVVV:PPPP:N[:normal|:invert] or off")
    return value.lower()


def find_runtime(steam):
    libraries = [steam]
    listing = steam / "steamapps/libraryfolders.vdf"
    if listing.exists():
        libraries.extend(Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s*"([^"]+)"', listing.read_text()))
    for library in libraries:
        runtime = library / "steamapps/common/SteamLinuxRuntime_4"
        if (runtime / "run").is_file():
            return runtime.resolve()
    raise RuntimeError("Steam Runtime 4 not found; pass --runtime PATH")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", type=device_id, default="046d:c24f",
                        help="Raw Input VID:PID to inspect (default: 046d:c24f)")
    parser.add_argument("--handbrake-axis", type=handbrake_selector,
                        help="Optional HANDBRAKE_AXIS=VVVV:PPPP:N[:normal|:invert]; disabled when omitted")
    parser.add_argument("--pedals", default="all", choices=("all", "off", "throttle", "brake", "clutch", "brake,clutch"))
    parser.add_argument("--arch", default="64", choices=("64", "32"))
    parser.add_argument("--seconds", type=int, default=3, choices=range(1, 11))
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--tool", type=Path, default=ROOT / "dist/GE-Proton11-12-G29-pedals")
    args = parser.parse_args()
    steam = (Path.home() / ".steam/root").resolve()
    runtime = args.runtime.resolve() if args.runtime else find_runtime(steam)
    tool = args.tool.resolve()
    probe = ROOT / f"build/g29-probe{args.arch}.exe"
    if not probe.is_file() or not (tool / "proton").is_file():
        raise RuntimeError("Build the probe and assemble the compatibility tool first")
    label = f"probe-{args.pedals.replace(',', '-')}-{args.arch}"
    if args.device != "046d:c24f" or args.handbrake_axis is not None:
        handbrake = (args.handbrake_axis or "off").replace(":", "-")
        label = f"probe-{args.device.replace(':', '-')}-{args.pedals.replace(',', '-')}-{args.arch}-hb-{handbrake}"
    logdir = ROOT / "build/logs" / label
    logdir.mkdir(parents=True, exist_ok=True)
    prefix = ROOT / "build" / f"{label}-prefix"
    prefix.mkdir(exist_ok=True)
    output = logdir / "values.txt"
    output.unlink(missing_ok=True)
    env = os.environ.copy()
    env.pop("HANDBRAKE_AXIS", None)
    if args.handbrake_axis is not None:
        env["HANDBRAKE_AXIS"] = args.handbrake_axis
    env.update({"STEAM_COMPAT_CLIENT_INSTALL_PATH": str(steam),
                "STEAM_COMPAT_DATA_PATH": str(prefix), "STEAM_COMPAT_INSTALL_PATH": str(ROOT / "build"),
                "SteamAppId": "0", "SteamGameId": "0", "G29_INVERT_PEDALS": args.pedals,
                "PROTON_PREFER_SDL": "1", "PROTON_LOG": "1", "PROTON_LOG_DIR": str(logdir),
                "WINEDEBUG": "-all", "PROTON_USE_XALIA": "0"})
    # 'run' initializes the isolated prefix. Steam's shim can detach a console
    # program, so the probe itself writes results to an explicit Windows path.
    command = [str(runtime / "run"), "--", str(tool / "proton"), "run", str(probe),
               "--device", args.device, "--seconds", str(args.seconds), "--output", "Z:" + str(output)]
    maps = set()
    started = time.monotonic()
    with (logdir / "launcher.txt").open("w") as launcher:
        process = subprocess.Popen(command, env=env, stdout=launcher, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            while process.poll() is None:
                if time.monotonic() - started > 90:
                    # Only terminate the process group started for this test.
                    import signal
                    os.killpg(process.pid, signal.SIGTERM)
                    raise RuntimeError(f"Probe timed out; logs: {logdir}")
                for proc in Path("/proc").glob("[0-9]*"):
                    try:
                        if (proc / "comm").read_text().strip() != "winedevice.exe":
                            continue
                        # Other games or simultaneous probes can use the same
                        # tool. Attribute maps only to this isolated prefix.
                        variables = (proc / "environ").read_bytes().split(b"\0")
                        actual_prefix = next((value.split(b"=", 1)[1] for value in variables
                                              if value.startswith(b"WINEPREFIX=")), None)
                        if (actual_prefix is None or Path(os.fsdecode(actual_prefix)).resolve()
                                != (prefix / "pfx").resolve()):
                            continue
                        for line in (proc / "maps").read_text().splitlines():
                            if str(tool) in line and any(name in line for name in ("winebus.so", "libSDL2", "libSDL3")):
                                maps.add(line.split()[-1])
                    except (OSError, ProcessLookupError):
                        pass
                time.sleep(.2)
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=10)
    (logdir / "maps.txt").write_text("\n".join(sorted(maps)) + "\n")
    if output.exists():
        print(output.read_text())
    else:
        raise RuntimeError(f"Probe did not produce output; logs: {logdir}")
    print(f"Runtime library maps: {logdir / 'maps.txt'}")
    print(f"Raw Input/HID results: {output}")
    if process.returncode:
        raise RuntimeError(f"Probe returned {process.returncode}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
