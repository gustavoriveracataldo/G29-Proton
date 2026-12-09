"""Synthetic captured-layout tests; never write or apply changes to real saves."""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import struct
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location("fix_jdm_handbrake", Path(__file__).parents[1] / "scripts" / "fix_jdm_handbrake.py")
fix = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fix)


def fixture() -> bytes:
    data = bytearray(b"\xa5" * fix.EXPECTED_SIZE)
    for _, position, value in fix.GUARD_REGIONS:
        data[position:position + len(value)] = value
    for _, position, before, _ in fix.EDITS:
        struct.pack_into("<f", data, position, before)
    # Protected fields exist after the edited calibration properties.
    protected = fix.typed_property("RequiredValue", "FloatProperty") + struct.pack("<f", 0.75)
    protected += fix.fstring("Clamp") + fix.fstring("StructProperty") + b"protected-range-data"
    data[750087:750087 + len(protected)] = protected
    return bytes(data)


class JdmHandbrakeTests(unittest.TestCase):
    def setUp(self):
        self.original = fixture()
        self.original_hash = fix.sha256(self.original)

    def prepare(self, data=None):
        data = self.original if data is None else data
        return fix.patch_save_bytes(data, expected_hash=fix.sha256(data))

    def test_two_float_fields_only_and_all_other_bytes_preserved(self):
        modified, plan = self.prepare()
        self.assertEqual(len(modified), fix.EXPECTED_SIZE)
        self.assertEqual(struct.unpack_from("<f", modified, fix.OFFSET_VALUE_OFFSET)[0], 0.0)
        self.assertEqual(struct.unpack_from("<f", modified, fix.SCALE_VALUE_OFFSET)[0], 1.0)
        self.assertEqual(struct.unpack_from("<i", modified, fix.INPUT_INDEX_OFFSET)[0], 7)
        expected = bytearray(self.original)
        struct.pack_into("<f", expected, fix.OFFSET_VALUE_OFFSET, 0.0)
        struct.pack_into("<f", expected, fix.SCALE_VALUE_OFFSET, 1.0)
        self.assertEqual(modified, bytes(expected))
        self.assertEqual(modified[749957:], self.original[749957:])
        self.assertEqual(plan["targeted_bytes"], 8)
        self.assertEqual(plan["changed_bytes"], 3)
        self.assertEqual(plan["changed_byte_offsets"], [749914, 749915, 749956])
        self.assertEqual(plan["before_sha256"], self.original_hash)
        self.assertEqual(plan["after_sha256"], fix.sha256(modified))

    def test_default_hash_rejects_synthetic_or_other_save(self):
        with self.assertRaisesRegex(fix.SafetyError, "SHA-256"):
            fix.patch_save_bytes(self.original)
        with self.assertRaisesRegex(fix.SafetyError, "size"):
            fix.patch_save_bytes(self.original[:-1], expected_hash=self.original_hash)

    def test_header_device_typed_tags_and_index_guards_fail_closed(self):
        for label, position, _ in fix.GUARD_REGIONS:
            with self.subTest(guard=label):
                corrupted = bytearray(self.original)
                corrupted[position] ^= 1
                # Inject the new hash to exercise the independent layout guard.
                with self.assertRaises(fix.SafetyError):
                    self.prepare(bytes(corrupted))

    def test_old_float_values_must_match_exactly(self):
        for _, position, _, _ in fix.EDITS:
            with self.subTest(position=position):
                corrupted = bytearray(self.original)
                struct.pack_into("<f", corrupted, position, 2.0)
                with self.assertRaisesRegex(fix.SafetyError, "float32 value"):
                    self.prepare(bytes(corrupted))

    def test_actual_game_names_detected_but_tool_and_save_paths_are_not(self):
        for comm, args in (("JDM.exe", []), ("JDM-Win64-Shipp", []),
                           ("wine64", [r"Z:\games\JDM\Binaries\Win64\JDM-Win64-Shipping.exe"]),
                           ("GameThread", ["/games/JDM.exe"])):
            with self.subTest(comm=comm, args=args):
                self.assertTrue(fix.is_jdm_process(comm, args))
        self.assertFalse(fix.is_jdm_process("python3", ["scripts/fix_jdm_handbrake.py", str(fix.DEFAULT_SAVE)]))
        self.assertFalse(fix.is_jdm_process("wine64", ["g29-probe64.exe"]))

    def test_process_scanner_uses_comm_and_cmdline_without_exposing_arguments(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for pid, comm, command in (("10", "JDM-Win64-Shipp", b"JDM-Win64-Shipping.exe\0-private\0"),
                                       ("9", "python3", b"fix_jdm_handbrake.py\0")):
                process = root / pid
                process.mkdir()
                (process / "comm").write_text(comm + "\n")
                # A matching comm alone must suffice even if cmdline cannot
                # be read (for example, a game owned by another user).
                if pid != "10":
                    (process / "cmdline").write_bytes(command)
            self.assertEqual(fix.running_jdm_processes(root), [{"pid": 10, "comm": "JDM-Win64-Shipp"}])

    def test_apply_creates_verified_full_backup_and_preserves_permissions(self):
        modified, plan = self.prepare()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.sav"
            path.write_bytes(self.original)
            path.chmod(0o640)
            _, metadata = fix.read_save(path)
            backup = fix.apply_fix(path, self.original, metadata, modified, plan, process_scanner=lambda: [])
            self.assertEqual(path.read_bytes(), modified)
            self.assertEqual(backup.read_bytes(), self.original)
            self.assertEqual(backup.parent, path.parent)
            self.assertEqual(plan["backup_sha256"], self.original_hash)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
            self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o640)
            self.assertEqual(len(list(Path(directory).iterdir())), 2)

    def test_apply_refuses_running_game_without_creating_any_backup(self):
        modified, plan = self.prepare()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.sav"
            path.write_bytes(self.original)
            _, metadata = fix.read_save(path)
            with self.assertRaisesRegex(fix.SafetyError, "JDM is running"):
                fix.apply_fix(path, self.original, metadata, modified, plan,
                              process_scanner=lambda: [{"pid": 10, "comm": "JDM.exe"}])
            self.assertEqual(path.read_bytes(), self.original)
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_game_starting_during_backup_refuses_replace_and_keeps_backup(self):
        modified, plan = self.prepare()
        scans = iter([[], [{"pid": 10, "comm": "JDM.exe"}]])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.sav"
            path.write_bytes(self.original)
            _, metadata = fix.read_save(path)
            with self.assertRaisesRegex(fix.SafetyError, "JDM is running"):
                fix.apply_fix(path, self.original, metadata, modified, plan, process_scanner=lambda: next(scans))
            self.assertEqual(path.read_bytes(), self.original)
            self.assertEqual(Path(plan["backup"]).read_bytes(), self.original)
            self.assertEqual(len(list(Path(directory).iterdir())), 2)

    def test_concurrently_modified_save_is_preserved_with_backup_of_initial_capture(self):
        modified, plan = self.prepare()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.sav"
            path.write_bytes(self.original)
            _, metadata = fix.read_save(path)
            changed = bytearray(self.original)
            changed[1000] ^= 1
            calls = 0

            def scanner():
                nonlocal calls
                calls += 1
                if calls == 2:
                    path.write_bytes(changed)
                return []

            with self.assertRaisesRegex(fix.SafetyError, "save changed"):
                fix.apply_fix(path, self.original, metadata, modified, plan, process_scanner=scanner)
            self.assertEqual(path.read_bytes(), bytes(changed))
            self.assertEqual(Path(plan["backup"]).read_bytes(), self.original)

    def test_unique_backup_names_do_not_overwrite_prior_backups(self):
        modified, _ = self.prepare()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.sav"
            backups = []
            for _ in range(2):
                path.write_bytes(self.original)
                _, metadata = fix.read_save(path)
                _, plan = self.prepare()
                backups.append(fix.apply_fix(path, self.original, metadata, modified, plan, process_scanner=lambda: []))
            self.assertNotEqual(backups[0], backups[1])
            self.assertTrue(all(backup.read_bytes() == self.original for backup in backups))

    def test_symlink_leaf_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "fixture.sav"
            source.write_bytes(self.original)
            link = Path(directory) / "link.sav"
            link.symlink_to(source)
            with self.assertRaises(fix.SafetyError):
                fix.read_save(link)

    def test_default_cli_is_read_only_even_when_game_is_running(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.sav"
            path.write_bytes(self.original)
            output = io.StringIO()
            with patch.object(fix, "EXPECTED_SHA256", self.original_hash), \
                    patch.object(fix, "running_jdm_processes", return_value=[{"pid": 10, "comm": "JDM.exe"}]), \
                    patch.object(fix, "apply_fix") as applying, contextlib.redirect_stdout(output):
                self.assertEqual(fix.main(["--save", str(path)]), 0)
            applying.assert_not_called()
            plan = json.loads(output.getvalue())
            self.assertEqual(plan["action"], "dry-run")
            self.assertFalse(plan["written"])
            self.assertIsNone(plan["backup"])
            self.assertEqual(path.read_bytes(), self.original)
            self.assertEqual(list(Path(directory).iterdir()), [path])


if __name__ == "__main__":
    unittest.main()
