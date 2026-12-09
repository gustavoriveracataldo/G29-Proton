#!/usr/bin/env python3
"""Assemble an isolated GE compatibility tool, retaining all original PE modules."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def copy_tree(source, destination):
    if destination.exists():
        raise RuntimeError(f"Destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["cp", "--archive", "--reflink=auto", "--", str(source), str(destination)], check=True)


def read_sdl_metadata(path):
    metadata = {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or not key or key in metadata:
            raise ValueError(f"Malformed or duplicate metadata entry: {line}")
        metadata[key] = value
    return metadata


def validate_sdl_builds(root):
    """Reject SDL builds whose source inputs or output libraries have changed.

    This preflight runs before any existing distribution is moved. In
    particular, an older build that predates the infinite-iteration fix has
    no haptic patch/source attestation and cannot accidentally replace it.
    """
    patch_fields = {
        "patches/sdl/0001-g29-initial-input-report.patch": (
            "SDL3_local_patch", "SDL3_patch_sha256"),
        "patches/sdl/0002-lg4ff-unsigned-effect-iterations.patch": (
            "SDL3_ffb_patch", "SDL3_ffb_patch_sha256"),
    }
    source_fields = {
        "src/joystick/hidapi/SDL_hidapi_lg4ff.c": "SDL3_lg4ff_source_sha256",
        "src/haptic/hidapi/SDL_hidapihaptic_lg4ff.c": "SDL3_haptic_lg4ff_source_sha256",
    }
    attestations, artifacts, bundled_sources = {}, {}, {}
    shared_inputs = None
    for arch, triplet, libdir, elf_class in (
            ("64", "x86_64", "lib", 2), ("32", "i386", "lib32", 1)):
        try:
            metadata = read_sdl_metadata(root / f"build/sdl-install/metadata/sdl-{arch}.txt")
            if metadata.get("architecture") != arch:
                raise ValueError("metadata architecture does not match its build")
            inputs = {}
            for relative, (path_key, hash_key) in patch_fields.items():
                if metadata.get(path_key) != relative or metadata.get(hash_key) != sha256(root / relative):
                    raise ValueError(f"patch changed or was not included: {relative}")
                inputs[relative] = metadata[hash_key]
            sources = {}
            for prefix, directory in (("SDL3", "SDL-g29"), ("sdl2_compat", "sdl2-compat")):
                commit = metadata[f"{prefix}_commit"]
                digest = metadata[f"{prefix}_archive_sha256"]
                if not re.fullmatch(r"[0-9a-f]{40}", commit) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                    raise ValueError(f"invalid {prefix} source pin")
                source = root / f"upstream/sdl/{directory}-{commit}"
                archive = source.with_name(source.name + ".tar.gz")
                if (source / ".g29-source-pin").read_text().split() != [commit, digest] or sha256(archive) != digest:
                    raise ValueError(f"{prefix} source archive or prepared source pin changed")
                inputs[str(archive.relative_to(root))] = digest
                sources[prefix] = source
            sdl_source = sources["SDL3"]
            for relative, hash_key in source_fields.items():
                path = sdl_source / relative
                digest = sha256(path)
                if metadata.get(hash_key) != digest:
                    raise ValueError(f"prepared SDL source changed or was not recorded: {relative}")
                inputs[str(path.relative_to(root))] = digest
                bundled_sources[path.name] = path
            for pin, patch_key, source_key in (
                    (".g29-patch-pin", "SDL3_patch_sha256", "SDL3_lg4ff_source_sha256"),
                    (".g29-ffb-patch-pin", "SDL3_ffb_patch_sha256", "SDL3_haptic_lg4ff_source_sha256")):
                if (sdl_source / pin).read_text().split() != [metadata[patch_key], metadata[source_key]]:
                    raise ValueError(f"prepared SDL patch pin changed: {pin}")
            build_artifacts = {}
            for soname, hash_key in (("libSDL2-2.0.so.0", "SDL2_artifact_sha256"),
                                     ("libSDL3.so.0", "SDL3_artifact_sha256")):
                library = root / f"build/sdl-install/{libdir}/{soname}"
                digest = sha256(library)
                if metadata.get(hash_key) != digest:
                    raise ValueError(f"library changed or was not recorded: {soname}")
                with library.open("rb") as binary:
                    if binary.read(5) != b"\x7fELF" + bytes([elf_class]):
                        raise ValueError(f"wrong ELF architecture: {soname}")
                relative = f"files/lib/{triplet}-linux-gnu/{soname}"
                artifacts[relative] = library
                build_artifacts[relative] = digest
            if shared_inputs is not None and shared_inputs != inputs:
                raise ValueError("32-bit and 64-bit SDL builds used different source inputs")
            shared_inputs = inputs
            attestations[arch] = {"metadata": metadata, "inputs": inputs, "artifacts": build_artifacts}
        except (OSError, KeyError, ValueError) as exc:
            raise RuntimeError(f"Stale or mismatched {arch}-bit SDL build: {exc}; rebuild first") from exc
    return attestations, artifacts, bundled_sources


def main():
    lock = json.loads((ROOT / "sources.json").read_text())
    name = lock["build_name"]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=Path.home() / ".steam/root/compatibilitytools.d/GE-Proton11-12-x86_64")
    parser.add_argument("--install", action="store_true", help="Install a separate tool into compatibilitytools.d")
    parser.add_argument("--archive", action="store_true", help="Create a portable .tar.gz with this tool")
    parser.add_argument("--replace", action="store_true", help="Back up and replace only an earlier build made by this project")
    args = parser.parse_args()
    base = args.base.resolve()
    if (base / "version").read_text().split()[-1] != lock["proton"]["tag"]:
        raise RuntimeError("Base must be the unmodified GE-Proton11-12 distribution")
    if (base / "g29-build.json").exists():
        raise RuntimeError("Use an unmodified GE distribution as the base")
    subprocess.run([sys.executable, str(ROOT / "scripts/prepare.py")], check=True)
    wine = ROOT / "upstream/proton/wine"
    prepared = json.loads((wine / ".g29-prepared.json").read_text())
    attestations = {}
    artifacts = {}
    for arch, triplet in (("64", "x86_64"), ("32", "i386")):
        binary = ROOT / f"build/wine{arch}/dlls/winebus.sys/winebus.so"
        attestation = json.loads((ROOT / f"build/wine{arch}/g29-build-source.json").read_text())
        if (attestation["inputs"] != prepared["inputs"] or attestation["outputs"] != prepared["outputs"]
                or attestation["artifact_sha256"] != sha256(binary) or attestation["sdk"] != lock["sdk"]):
            raise RuntimeError(f"Stale or mismatched {arch}-bit Wine build; rebuild first")
        attestations[arch] = attestation
        artifacts[f"files/lib/wine/{triplet}-unix/winebus.so"] = binary
    sdl_attestations, sdl_artifacts, sdl_sources = validate_sdl_builds(ROOT)
    artifacts.update(sdl_artifacts)
    for path in artifacts.values():
        if not path.is_file():
            raise RuntimeError(f"Missing build artifact: {path}")
    for path in artifacts.values():
        subprocess.run(["readelf", "-h", str(path)], stdout=subprocess.DEVNULL, check=True)
    destination = ROOT / "dist" / name
    install_dir = Path.home() / ".steam/root/compatibilitytools.d" / name
    existing = [path for path in [destination, *([install_dir] if args.install else [])] if path.exists()]
    for path in existing:
        metadata_file = path / "g29-build.json"
        if not args.replace:
            raise RuntimeError(f"Destination already exists: {path}; use --replace to back up a previous project build")
        if not metadata_file.is_file() or json.loads(metadata_file.read_text()).get("sources", {}).get("build_name") != name:
            raise RuntimeError(f"Refusing to replace a tool not created by this project: {path}")
    if existing:
        backup = ROOT / "build/backups" / str(time.time_ns())
        backup.mkdir(parents=True)
        for path in existing:
            saved = backup / ("dist" if path == destination else "installed")
            shutil.move(str(path), str(saved))
        print(f"Previous project build backed up in {backup}")
    copy_tree(base, destination)
    for relative, source in artifacts.items():
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        # Unlink before writing: the base can contain symlinks. Never follow
        # one to overwrite an original library or an unrelated installation.
        target.unlink(missing_ok=True)
        shutil.copy2(source.resolve(), target)
    (destination / "compatibilitytool.vdf").write_text(
        '"compatibilitytools"\n{\n  "compat_tools"\n  {\n'
        f'    "{name}"\n    {{\n      "install_path" "."\n'
        f'      "display_name" "{name}"\n'
        '      "from_oslist" "windows"\n      "to_oslist" "linux"\n    }\n  }\n}\n')
    metadata = {"sources": lock, "built_at_unix": int(time.time()),
                "base_version": (base / "version").read_text().strip(),
                "wine_builds": attestations,
                "sdl_builds": sdl_attestations,
                "artifacts": {relative: sha256(source) for relative, source in artifacts.items()},
                "manual_game_validation": "pending"}
    runtime_validation = ROOT / "build/logs/runtime-idle-validation.json"
    if runtime_validation.is_file():
        result = json.loads(runtime_validation.read_text())
        if (result.get("artifact_sha256") and all(result.get(mode, {}).get("passed") for mode in ("all", "off", "throttle"))
                and all(metadata["artifacts"].get(path) == digest for path, digest in result["artifact_sha256"].items())):
            metadata["runtime_idle_validation"] = result
    handbrake_validation = ROOT / "build/logs/handbrake-runtime-validation.json"
    if handbrake_validation.is_file():
        result = json.loads(handbrake_validation.read_text())
        if (result.get("passed") and result.get("artifact_sha256")
                and all(metadata["artifacts"].get(path) == digest for path, digest in result["artifact_sha256"].items())):
            metadata["handbrake_runtime_validation"] = result
    (destination / "g29-build.json").write_text(json.dumps(metadata, indent=2) + "\n")
    source_bundle = destination / "g29-source"
    source_bundle.mkdir()
    for relative in ("include", "patches", "scripts", "tests", "tools", "docs"):
        source = ROOT / relative
        if source.is_dir():
            shutil.copytree(source, source_bundle / relative, ignore=shutil.ignore_patterns("__pycache__"))
    for relative in ("README.md", "sources.json", "LICENSE"):
        if (ROOT / relative).exists():
            shutil.copy2(ROOT / relative, source_bundle / relative)
    # Include the exact modified Wine sources in addition to the reproducible
    # patch and source pins, along with the upstream LGPL notice.
    shutil.copytree(wine / "dlls/winebus.sys", source_bundle / "winebus.sys")
    (source_bundle / "wine-include/wine").mkdir(parents=True)
    shutil.copy2(wine / "include/wine/hid.h", source_bundle / "wine-include/wine/hid.h")
    shutil.copy2(wine / ".g29-prepared.json", source_bundle / "prepared-sources.json")
    for relative in prepared["ge_patches"]:
        target = source_bundle / "ge-patches" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / "upstream/proton" / relative, target)
    shutil.copy2(wine / "COPYING.LIB", source_bundle / "Wine-COPYING.LIB")
    shutil.copytree(ROOT / "build/sdl-install/share/licenses", destination / "files/share/licenses", dirs_exist_ok=True)
    shutil.copytree(ROOT / "build/sdl-install/metadata", source_bundle / "sdl-metadata")
    if "runtime_idle_validation" in metadata:
        shutil.copy2(runtime_validation, source_bundle / "runtime-idle-validation.json")
    if "handbrake_runtime_validation" in metadata:
        shutil.copy2(handbrake_validation, source_bundle / "handbrake-runtime-validation.json")
    for filename, source in sdl_sources.items():
        shutil.copy2(source, source_bundle / filename)
    if args.install:
        copy_tree(destination, install_dir)
        print(f"Installed separate compatibility tool: {install_dir}")
    if args.archive:
        archive = ROOT / "dist" / f"{name}.tar.gz"
        with archive.open("wb") as output:
            subprocess.run(["tar", "-I", "gzip -1", "-cf", "-", "-C", str(destination.parent), name],
                           stdout=output, check=True)
        checksum = sha256(archive)
        archive.with_suffix(archive.suffix + ".sha256").write_text(f"{checksum}  {archive.name}\n")
        print(f"Portable archive: {archive}")
    print(f"Assembled {destination}")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
