#!/usr/bin/env python3
"""Prepare a guarded, reversible calibration edit for one captured JDM save.

Default: dry run, with a JSON plan and no writes. --apply creates a full,
unique adjacent backup and replaces the save atomically while JDM is closed.
Only the exact captured SHA-256 is accepted; this is not a generic GVAS editor.

The captured Offset=1 and Scale=-1/65536 resemble calibration for a raw axis.
Changing them to 0 and 1 tests whether JDM now receives a normalized 0..1
handbrake axis. That unit mismatch is an inference, not a proven cause.
RequiredValue, Clamp, bindings, input index and all other bytes are preserved.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import sys
import tempfile
from typing import Callable


EXPECTED_SHA256 = "df9fc9d0b4f7c72eb2ca6f0a0616c5514d69e53ad0167d714ca11b306cd09e40"
EXPECTED_SIZE = 806259
DEFAULT_SAVE = Path.home() / ".steam/root/steamapps/compatdata/3161445585/pfx/drive_c/users/steamuser/AppData/Local/JDM/Saved/SaveGames/JDMSlot_S.sav"
INPUT_INDEX_OFFSET = 749651
OFFSET_VALUE_OFFSET = 749912
SCALE_VALUE_OFFSET = 749953
GVAS_HEADER = bytes.fromhex("47564153030000000a020000f4030000")
PROPERTY_META_4_BYTES = bytes.fromhex("000000000400000000")


class SafetyError(ValueError):
    """The file or process state does not satisfy the captured-save guards."""


def fstring(text: str) -> bytes:
    encoded = text.encode("ascii") + b"\0"
    return struct.pack("<I", len(encoded)) + encoded


def typed_property(name: str, kind: str) -> bytes:
    return fstring(name) + fstring(kind) + PROPERTY_META_4_BYTES


# These offsets and serialized tags were inspected in the hash-pinned capture.
# The IsAxis BoolProperty's final 0x10 is preserved byte-for-byte; no generic
# interpretation of UE property flags is attempted.
GUARD_REGIONS = (
    ("GVAS header/version", 0, GVAS_HEADER),
    ("Arduino vendor string", 749009, fstring("0x2341")),
    ("Arduino product string", 749059, fstring("0x8036")),
    ("Arduino device name", 749110, fstring("LLC Arduino Leonardo")),
    ("Handbrake action", 749544, fstring("ETGInputAction::Handbrake")),
    ("IsAxis serialized true tag", 749574,
     fstring("IsAxis") + fstring("BoolProperty") + b"\0" * 8 + b"\x10"),
    ("InputIndex IntProperty tag", 749611, typed_property("InputIndex", "IntProperty")),
    ("InputIndex 7", INPUT_INDEX_OFFSET, struct.pack("<i", 7)),
    ("Offset FloatProperty tag", 749874, typed_property("Offset", "FloatProperty")),
    ("Scale FloatProperty tag", 749916, typed_property("Scale", "FloatProperty")),
)

EDITS = (
    ("Offset", OFFSET_VALUE_OFFSET, 1.0, 0.0),
    ("Scale", SCALE_VALUE_OFFSET, -1.0 / 65536.0, 1.0),
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def patch_save_bytes(data: bytes, *, expected_hash: str = EXPECTED_SHA256) -> tuple[bytes, dict]:
    """Validate a complete capture and prepare two float edits without I/O.

    expected_hash is injectable for synthetic tests only. The CLI provides no
    hash override and always supplies the pinned production capture hash.
    """
    if len(data) != EXPECTED_SIZE:
        raise SafetyError(f"save size differs from the captured {EXPECTED_SIZE} bytes")
    before_hash = sha256(data)
    if before_hash != expected_hash:
        raise SafetyError("SHA-256 differs from the exact supported capture; refusing to guess offsets")
    for label, position, expected in GUARD_REGIONS:
        if data[position:position + len(expected)] != expected:
            raise SafetyError(f"{label} differs at byte {position}")

    patched = bytearray(data)
    changes = []
    for name, position, before, after in EDITS:
        before_bytes, after_bytes = struct.pack("<f", before), struct.pack("<f", after)
        if data[position:position + 4] != before_bytes:
            raise SafetyError(f"{name} float32 value differs at byte {position}")
        patched[position:position + 4] = after_bytes
        changes.append({"property": name, "offset": position, "length": 4,
                        "before": before, "after": after,
                        "before_hex": before_bytes.hex(), "after_hex": after_bytes.hex()})
    output = bytes(patched)
    changed_offsets = [index for index, (before, after) in enumerate(zip(data, output)) if before != after]
    allowed = {position + byte for _, position, _, _ in EDITS for byte in range(4)}
    if len(output) != len(data) or any(position not in allowed for position in changed_offsets):
        raise SafetyError("unexpected change outside the two float32 values")
    return output, {
        "capture_only": True,
        "size": len(data),
        "before_sha256": before_hash,
        "after_sha256": sha256(output),
        "input_index": 7,
        "changes": changes,
        "targeted_bytes": 8,
        "changed_bytes": len(changed_offsets),
        "changed_byte_offsets": changed_offsets,
        "preserved": "RequiredValue, Clamp, InputIndex, bindings and every other byte",
        "inference": "Offset=1 and Scale=-1/65536 resemble raw-axis calibration; Offset=0/Scale=1 tests a normalized 0..1 input. This is not a proven cause.",
    }


def is_jdm_process(comm: str, arguments: list[str]) -> bool:
    """Recognize game executable names, not arbitrary save paths or this tool."""
    name = comm.strip().lower()
    if name in {"jdm", "jdm.exe"} or name.startswith("jdm-win64-"):
        return True
    for argument in arguments:
        executable = argument.strip('"').replace("\\", "/").rsplit("/", 1)[-1].lower()
        if executable in {"jdm.exe", "jdm-win64-shipping.exe", "jdm-win64-debuggame.exe"}:
            return True
    return False


def running_jdm_processes(proc_root: Path = Path("/proc")) -> list[dict]:
    matches = []
    try:
        processes = list(proc_root.iterdir())
    except OSError as error:
        raise SafetyError("cannot inspect process state through /proc") from error
    for process in processes:
        if not process.name.isdecimal():
            continue
        try:
            comm = (process / "comm").read_text(errors="replace").strip()
            if is_jdm_process(comm, []):
                matches.append({"pid": int(process.name), "comm": comm})
                continue
            arguments = [os.fsdecode(value) for value in (process / "cmdline").read_bytes().split(b"\0") if value]
        except (FileNotFoundError, ProcessLookupError):
            continue  # Process exited while enumerating.
        except PermissionError as error:
            try:
                owned = process.stat().st_uid == os.getuid()
            except FileNotFoundError:
                continue
            if owned:
                raise SafetyError(f"cannot inspect current user's process {process.name}") from error
            continue
        except OSError as error:
            raise SafetyError(f"cannot inspect process {process.name}") from error
        if is_jdm_process(comm, arguments):
            matches.append({"pid": int(process.name), "comm": comm})
    return sorted(matches, key=lambda process: process["pid"])


def read_save(path: Path) -> tuple[bytes, os.stat_result]:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as error:
        raise SafetyError("cannot open the save as a regular, non-symlink file") from error
    with os.fdopen(fd, "rb") as source:
        metadata = os.fstat(source.fileno())
        if not stat.S_ISREG(metadata.st_mode):
            raise SafetyError("save is not a regular file")
        if metadata.st_size != EXPECTED_SIZE:
            raise SafetyError(f"save size differs from the captured {EXPECTED_SIZE} bytes")
        data = source.read(EXPECTED_SIZE + 1)
    return data, metadata


def fsync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def require_jdm_closed(scanner: Callable[[], list[dict]]) -> None:
    if scanner():
        raise SafetyError("JDM is running; close the game before applying this save edit")


def apply_fix(path: Path, original: bytes, metadata: os.stat_result, patched: bytes, plan: dict,
              *, process_scanner: Callable[[], list[dict]] | None = None) -> Path:
    """Create a durable full backup and atomically replace a still-unchanged save."""
    scanner = process_scanner or running_jdm_processes
    require_jdm_closed(scanner)
    if metadata.st_uid != os.getuid():
        raise SafetyError("save must be owned by the current user to preserve its permissions")
    if sha256(original) != plan["before_sha256"] or sha256(patched) != plan["after_sha256"]:
        raise SafetyError("prepared bytes do not match the reviewed plan")

    backup_fd, backup_name = tempfile.mkstemp(prefix=path.name + ".before-handbrake-", suffix=".bak", dir=path.parent)
    backup = Path(backup_name)
    plan["backup"] = str(backup)
    with os.fdopen(backup_fd, "wb") as output:
        os.fchmod(output.fileno(), stat.S_IMODE(metadata.st_mode))
        output.write(original)
        output.flush()
        os.fsync(output.fileno())
    fsync_directory(path.parent)
    if sha256(backup.read_bytes()) != plan["before_sha256"]:
        raise SafetyError("full backup verification failed; original save was not replaced")
    plan["backup_sha256"] = plan["before_sha256"]

    temporary_fd, temporary_name = tempfile.mkstemp(prefix="." + path.name + ".handbrake-", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(temporary_fd, "wb") as output:
            os.fchmod(output.fileno(), stat.S_IMODE(metadata.st_mode))
            output.write(patched)
            output.flush()
            os.fsync(output.fileno())
        require_jdm_closed(scanner)
        current, current_metadata = read_save(path)
        if ((current_metadata.st_dev, current_metadata.st_ino, current_metadata.st_mode,
             current_metadata.st_uid, current_metadata.st_gid) !=
                (metadata.st_dev, metadata.st_ino, metadata.st_mode, metadata.st_uid, metadata.st_gid)
                or sha256(current) != plan["before_sha256"]):
            raise SafetyError("save changed while preparing the backup; original was not replaced")
        os.replace(temporary, path)
        fsync_directory(path.parent)
    finally:
        if temporary.exists():
            temporary.unlink()
    return backup


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path, default=DEFAULT_SAVE,
                        help="path to the exact captured save (SHA-256 remains mandatory)")
    parser.add_argument("--apply", action="store_true", help="create a full backup and apply the two guarded float edits")
    args = parser.parse_args(argv)
    path = args.save.expanduser().absolute()
    plan = {"action": "apply" if args.apply else "dry-run", "save": str(path), "backup": None}
    try:
        original, metadata = read_save(path)
        patched, details = patch_save_bytes(original, expected_hash=EXPECTED_SHA256)
        plan.update(details)
        plan["running_jdm"] = running_jdm_processes()
        if args.apply:
            if plan["running_jdm"]:
                raise SafetyError("JDM is running; close the game before applying this save edit")
            apply_fix(path, original, metadata, patched, plan)
            plan["status"] = "applied"
        else:
            plan["status"] = "planned"
            plan["written"] = False
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0
    except (OSError, SafetyError) as error:
        plan.update({"status": "refused", "error": str(error)})
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    sys.exit(main())
