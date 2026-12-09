"""Tests of evdev structure handling and device scoping, without hardware."""

import argparse
import errno
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location("diagnose", Path(__file__).parents[1] / "scripts" / "diagnose.py")
diagnose = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(diagnose)


class DiagnosticsTests(unittest.TestCase):
    def test_ioctl_numbers_match_linux_evdev_abi(self):
        self.assertEqual(diagnose.evdev_read_request(0x02, 8), 0x80084502)
        self.assertEqual(diagnose.evdev_read_request(0x41, 24), 0x80184541)

    def test_signed_absolute_range_is_decoded_without_normalizing(self):
        payload = struct.pack("=6i", -1, -32768, 32767, 2, 3, 4)
        with patch.object(diagnose, "ioctl_bytes", return_value=payload):
            self.assertEqual(diagnose.read_axis(7, 1), {
                "value": -1, "minimum": -32768, "maximum": 32767,
                "fuzz": 2, "flat": 3, "resolution": 4,
            })

    def test_ioctl_uses_mutable_fixed_width_buffer(self):
        def ioctl(fd, request, buffer, mutate):
            self.assertEqual((fd, request, mutate), (7, 0x80084502, True))
            buffer[:] = struct.pack("=4H", 3, 0x046d, 0xc24f, 0x1234)

        with patch.object(diagnose.fcntl, "ioctl", side_effect=ioctl):
            self.assertEqual(diagnose.read_identity(7), (3, 0x046d, 0xc24f, 0x1234))

    def test_sysfs_filter_accepts_only_g29_and_sorts_numerically(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, vendor, product in (("event12", "046d", "c24f"), ("event2", "046d", "c24f"),
                                           ("event3", "046d", "c262"), ("event4", "9999", "c24f"),
                                           ("eventBAD", "046d", "c24f"), ("event8", "bad-value", "c24f")):
                identity = root / name / "device" / "id"
                identity.mkdir(parents=True)
                (identity / "vendor").write_text(vendor + "\n")
                (identity / "product").write_text(product + "\n")
            self.assertEqual(diagnose.candidate_events(root), ["event2", "event12"])

    def test_identity_is_rechecked_and_fd_closed_when_it_changed(self):
        with patch.object(diagnose.os, "open", return_value=7) as opening, \
                patch.object(diagnose.os, "close") as closing, \
                patch.object(diagnose, "read_identity", return_value=(3, 0x046d, 0xc262, 1)), \
                patch.object(diagnose, "read_axis") as reading:
            device, warning = diagnose.probe_event("event8")
        self.assertIsNone(device)
        self.assertIn("identity changed", warning)
        reading.assert_not_called()
        opening.assert_called_once_with("/dev/input/event8", diagnose.os.O_RDONLY | diagnose.os.O_NONBLOCK)
        closing.assert_called_once_with(7)

    def test_permission_error_omits_exception_details_and_private_paths(self):
        with patch.object(diagnose.os, "open", side_effect=PermissionError("/home/private-user/secret")):
            device, warning = diagnose.probe_event("event8")
        self.assertIsNone(device)
        self.assertIn("permission denied", warning)
        self.assertNotIn("private-user", warning)

    def test_missing_axis_is_skipped_and_actual_values_preserved(self):
        axis = {"value": 255, "minimum": 0, "maximum": 255, "fuzz": 0, "flat": 0, "resolution": 0}
        def read(fd, code):
            if code == 0:
                raise OSError(errno.EINVAL, "unsupported axis")
            return axis.copy()

        with patch.object(diagnose.os, "open", return_value=7), \
                patch.object(diagnose.os, "close"), \
                patch.object(diagnose, "read_identity", return_value=(3, 0x046d, 0xc24f, 1)), \
                patch.object(diagnose, "read_axis", side_effect=read):
            device, warning = diagnose.probe_event("event8")
        self.assertIsNone(warning)
        self.assertEqual(set(device["axes"]), {"ABS_Y", "ABS_Z", "ABS_RZ"})
        self.assertEqual(device["axes"]["ABS_Y"]["value"], 255)
        self.assertEqual(device["axes"]["ABS_Y"]["standard_function"], "clutch")
        self.assertEqual(device["axes"]["ABS_Z"]["standard_function"], "throttle")
        self.assertEqual(device["axes"]["ABS_RZ"]["standard_function"], "brake")

    def test_invalid_ranges_are_rejected(self):
        with patch.object(diagnose, "ioctl_bytes", return_value=struct.pack("=6i", 5, 10, 0, 0, 0, 0)):
            with self.assertRaises(ValueError):
                diagnose.read_axis(7, 1)

    def test_watch_limits_reject_unbounded_and_non_finite_input(self):
        for value in ("0", "-1", "301", "inf", "nan", "forever"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                diagnose.watch_duration(value)
        self.assertEqual(diagnose.watch_duration("15"), 15)
        for value in ("0", "61", "inf", "nan"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                diagnose.poll_interval(value)

    def test_snapshot_format_labels_raw_values_without_claiming_pedal_position(self):
        data = {"captured_at": "2026-11-11T18:00:00+00:00", "reading": "current raw values",
                "mapping": "verify each pedal", "warnings": [], "devices": [{
                    "device": "/dev/input/event8", "vendor": "046d", "product": "c24f", "axes": {
                        "ABS_Y": {"standard_function": "clutch", "value": 255, "minimum": 0, "maximum": 255}}}]}
        output = diagnose.format_snapshot(data)
        self.assertIn("current=255 range=[0, 255]", output)
        self.assertNotIn("100%", output)


if __name__ == "__main__":
    unittest.main()
