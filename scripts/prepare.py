#!/usr/bin/env python3
"""Fetch pinned sources and prepare only the Wine modules rebuilt by this project."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def run(*args, cwd=ROOT, capture=False):
    return subprocess.run(args, cwd=cwd, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    lock = json.loads((ROOT / "sources.json").read_text())
    proton = ROOT / "upstream/proton"
    wine = proton / "wine"
    if not (proton / ".git").exists():
        proton.parent.mkdir(exist_ok=True)
        run("git", "clone", "--depth", "1", "--branch", lock["proton"]["tag"],
            lock["proton"]["url"], str(proton))
    if run("git", "rev-parse", "HEAD", cwd=proton, capture=True).strip() != lock["proton"]["commit"]:
        raise RuntimeError("Proton checkout does not match sources.json")
    if run("git", "status", "--porcelain", "--untracked-files=no", "--ignore-submodules=all",
           cwd=proton, capture=True).strip():
        raise RuntimeError("Proton has local changes; pinned GE patch inputs must remain unmodified")
    if not (wine / ".git").exists():
        run("git", "submodule", "update", "--init", "--depth", "1", "wine", cwd=proton)
    if run("git", "rev-parse", "HEAD", cwd=wine, capture=True).strip() != lock["wine"]["commit"]:
        raise RuntimeError("Wine checkout does not match sources.json")

    patches = sorted((ROOT / "patches/wine").glob("*.patch"))
    headers = [ROOT / "include/g29_pedals.h", ROOT / "include/handbrake_axis.h"]
    marker = wine / ".g29-prepared.json"
    inputs = {str(p.relative_to(ROOT)): digest(p) for p in patches + headers}
    if marker.exists():
        state = json.loads(marker.read_text())
        if state["inputs"] != inputs:
            raise RuntimeError("Patch inputs changed; use a fresh upstream/proton/wine checkout")
        for path, expected in state["outputs"].items():
            if digest(wine / path) != expected:
                raise RuntimeError(f"Prepared source changed: {path}")
        print("Pinned Wine sources already prepared and verified")
        return
    if run("git", "diff", "--name-only", "--", "dlls/winebus.sys", "include/wine/hid.h", cwd=wine, capture=True).strip():
        raise RuntimeError("Wine has changes; refusing to overwrite them")

    # Reproduce GE's winebus sources and shared HID headers, including its
    # Unix/PE device_desc ABI, before layering our patch. No unrelated Wine
    # modules are rebuilt or substituted in the binary GE distribution.
    base = proton / "patches"
    ge_patches = sorted((base / "wine-hotfixes/wine-wayland").glob("*.patch"))
    ge_patches += sorted((base / "proton-ds5-haptic").glob("*.patch"))
    ge_patches += [base / "wine-hotfixes/pending" / name for name in (
        "winebus-switch-pro-xinput-identity.patch",
        "winebus-diablo-iv-dualsense-edge-identity.patch")]
    applied = []
    for patch in ge_patches:
        content = patch.read_text()
        if "diff --git a/dlls/winebus.sys/" not in content and "diff --git a/include/wine/hid.h" not in content:
            continue
        run("git", "apply", "--allow-empty", "--exclude=dlls/winebus.sys/main.c",
            "--include=dlls/winebus.sys/*", "--include=include/wine/hid.h",
            str(patch), cwd=wine)
        applied.append(str(patch.relative_to(proton)))
    for patch in patches:
        run("git", "apply", "--check", str(patch), cwd=wine)
        run("git", "apply", str(patch), cwd=wine)
    for header in headers:
        (wine / "dlls/winebus.sys" / header.name).write_bytes(header.read_bytes())
    changed = run("git", "diff", "--name-only", "--", "dlls/winebus.sys", "include/wine/hid.h", cwd=wine, capture=True).splitlines()
    changed.extend("dlls/winebus.sys/" + header.name for header in headers)
    marker.write_text(json.dumps({"inputs": inputs, "ge_patches": applied,
                                 "outputs": {p: digest(wine / p) for p in changed}}, indent=2) + "\n")
    print(f"Prepared GE Winebus with {len(applied)} upstream patches and the G29 patch")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
