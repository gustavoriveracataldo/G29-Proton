"""Packaging must reject stale SDL inputs before replacing a distribution."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location("package_g29", Path(__file__).parents[1] / "scripts/package.py")
package = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(package)


class SdlPackageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.sdl3 = self.root / ("upstream/sdl/SDL-g29-" + "a" * 40)
        self.sdl2 = self.root / ("upstream/sdl/sdl2-compat-" + "b" * 40)
        self.patch1 = "patches/sdl/0001-g29-initial-input-report.patch"
        self.patch2 = "patches/sdl/0002-lg4ff-unsigned-effect-iterations.patch"
        self.joystick = self.sdl3 / "src/joystick/hidapi/SDL_hidapi_lg4ff.c"
        self.haptic = self.sdl3 / "src/haptic/hidapi/SDL_hidapihaptic_lg4ff.c"
        self.put(self.root / self.patch1, b"initial input report patch\n")
        self.put(self.root / self.patch2, b"unsigned iteration parameter patch\n")
        self.put(self.joystick, b"prepared joystick driver\n")
        self.put(self.haptic, b"prepared haptic driver with unsigned count\n")
        common = {
            "SDL3_local_patch": self.patch1,
            "SDL3_patch_sha256": package.sha256(self.root / self.patch1),
            "SDL3_ffb_patch": self.patch2,
            "SDL3_ffb_patch_sha256": package.sha256(self.root / self.patch2),
            "SDL3_lg4ff_source_sha256": package.sha256(self.joystick),
            "SDL3_haptic_lg4ff_source_sha256": package.sha256(self.haptic),
        }
        for prefix, source, commit in (("SDL3", self.sdl3, "a" * 40),
                                        ("sdl2_compat", self.sdl2, "b" * 40)):
            archive = source.with_name(source.name + ".tar.gz")
            self.put(archive, (prefix + " pinned archive").encode())
            digest = package.sha256(archive)
            self.put(source / ".g29-source-pin", f"{commit} {digest}\n".encode())
            common[f"{prefix}_commit"] = commit
            common[f"{prefix}_archive_sha256"] = digest
        self.put(self.sdl3 / ".g29-patch-pin",
                 f"{common['SDL3_patch_sha256']} {common['SDL3_lg4ff_source_sha256']}\n".encode())
        self.put(self.sdl3 / ".g29-ffb-patch-pin",
                 f"{common['SDL3_ffb_patch_sha256']} {common['SDL3_haptic_lg4ff_source_sha256']}\n".encode())
        self.metadata = {}
        for arch, directory, elf_class in (("64", "lib", 2), ("32", "lib32", 1)):
            metadata = dict(common, architecture=arch)
            for soname, key in (("libSDL2-2.0.so.0", "SDL2_artifact_sha256"),
                                ("libSDL3.so.0", "SDL3_artifact_sha256")):
                library = self.root / f"build/sdl-install/{directory}/{soname}"
                self.put(library, b"\x7fELF" + bytes([elf_class]) + soname.encode())
                metadata[key] = package.sha256(library)
            self.metadata[arch] = metadata
            self.write_metadata(arch)

    @staticmethod
    def put(path, contents):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)

    def metadata_path(self, arch):
        return self.root / f"build/sdl-install/metadata/sdl-{arch}.txt"

    def write_metadata(self, arch):
        self.put(self.metadata_path(arch), "".join(
            f"{key}={value}\n" for key, value in self.metadata[arch].items()).encode())

    def validate(self):
        return package.validate_sdl_builds(self.root)

    def test_both_architectures_are_attested_and_exact_prepared_sources_selected(self):
        attestations, artifacts, sources = self.validate()
        self.assertEqual(set(attestations), {"64", "32"})
        self.assertEqual(len(artifacts), 4)
        self.assertEqual(sources, {self.joystick.name: self.joystick, self.haptic.name: self.haptic})
        for arch, attestation in attestations.items():
            self.assertEqual(attestation["inputs"][self.patch2], package.sha256(self.root / self.patch2))
            self.assertEqual(attestation["metadata"], self.metadata[arch])
            for relative, digest in attestation["artifacts"].items():
                self.assertEqual(digest, package.sha256(artifacts[relative]))

    def test_legacy_build_without_ffb_patch_attestation_is_rejected(self):
        del self.metadata["64"]["SDL3_ffb_patch"]
        del self.metadata["64"]["SDL3_ffb_patch_sha256"]
        self.write_metadata("64")
        with self.assertRaisesRegex(RuntimeError, "64-bit SDL.*0002-lg4ff"):
            self.validate()

    def test_editing_either_patch_requires_rebuild(self):
        for relative in (self.patch1, self.patch2):
            path = self.root / relative
            original = path.read_bytes()
            with self.subTest(patch=relative):
                try:
                    path.write_bytes(original + b"changed\n")
                    with self.assertRaisesRegex(RuntimeError, "patch changed"):
                        self.validate()
                finally:
                    path.write_bytes(original)

    def test_editing_either_prepared_driver_requires_rebuild(self):
        for path in (self.joystick, self.haptic):
            original = path.read_bytes()
            with self.subTest(driver=path.name):
                try:
                    path.write_bytes(original + b"unrecorded edit\n")
                    with self.assertRaisesRegex(RuntimeError, "prepared SDL source changed"):
                        self.validate()
                finally:
                    path.write_bytes(original)

    def test_replacing_any_library_requires_rebuild(self):
        for arch, directory in (("64", "lib"), ("32", "lib32")):
            for soname in ("libSDL2-2.0.so.0", "libSDL3.so.0"):
                path = self.root / f"build/sdl-install/{directory}/{soname}"
                original = path.read_bytes()
                with self.subTest(architecture=arch, library=soname):
                    try:
                        path.write_bytes(original + b"stale replacement")
                        with self.assertRaisesRegex(RuntimeError, f"{arch}-bit SDL.*library changed"):
                            self.validate()
                    finally:
                        path.write_bytes(original)

    def test_32_bit_build_requires_new_haptic_source_digest_too(self):
        del self.metadata["32"]["SDL3_haptic_lg4ff_source_sha256"]
        self.write_metadata("32")
        with self.assertRaisesRegex(RuntimeError, "32-bit SDL.*haptic"):
            self.validate()

    def test_recorded_library_digest_cannot_hide_wrong_architecture(self):
        path = self.root / "build/sdl-install/lib32/libSDL3.so.0"
        path.write_bytes(b"\x7fELF\x02wrong architecture")
        self.metadata["32"]["SDL3_artifact_sha256"] = package.sha256(path)
        self.write_metadata("32")
        with self.assertRaisesRegex(RuntimeError, "32-bit SDL.*wrong ELF architecture"):
            self.validate()

    def test_source_archive_and_preparation_pins_are_checked(self):
        paths = (self.sdl3.with_name(self.sdl3.name + ".tar.gz"),
                 self.sdl2 / ".g29-source-pin", self.sdl3 / ".g29-ffb-patch-pin")
        for path in paths:
            original = path.read_bytes()
            with self.subTest(path=path.name):
                try:
                    path.write_bytes(original + b"changed")
                    with self.assertRaises(RuntimeError):
                        self.validate()
                finally:
                    path.write_bytes(original)

    def test_missing_or_duplicate_metadata_is_rejected(self):
        path = self.metadata_path("32")
        path.unlink()
        with self.assertRaisesRegex(RuntimeError, "32-bit SDL"):
            self.validate()
        self.write_metadata("32")
        path.write_text(path.read_text() + "architecture=32\n")
        with self.assertRaisesRegex(RuntimeError, "duplicate metadata"):
            self.validate()

    def test_legacy_sdl_preflight_preserves_existing_distribution(self):
        self.metadata["64"].pop("SDL3_ffb_patch")
        self.write_metadata("64")
        name = "GE-Proton11-12-G29-fixture"
        lock = {"build_name": name, "proton": {"tag": "GE-Proton11-12"}, "sdk": "pinned-sdk"}
        self.put(self.root / "sources.json", json.dumps(lock).encode())
        base = self.root / "base"
        self.put(base / "version", b"123 GE-Proton11-12\n")
        prepared = {"inputs": {"patch": "digest"}, "outputs": {"wine-source": "digest"}}
        self.put(self.root / "upstream/proton/wine/.g29-prepared.json", json.dumps(prepared).encode())
        for arch in ("64", "32"):
            binary = self.root / f"build/wine{arch}/dlls/winebus.sys/winebus.so"
            self.put(binary, b"wine fixture")
            attestation = dict(prepared, sdk=lock["sdk"], artifact_sha256=package.sha256(binary))
            self.put(self.root / f"build/wine{arch}/g29-build-source.json", json.dumps(attestation).encode())
        marker = self.root / "dist" / name / "existing.txt"
        self.put(marker, b"keep existing distribution")
        with patch.object(package, "ROOT", self.root), \
                patch.object(package.sys, "argv", ["package.py", "--base", str(base), "--replace"]), \
                patch.object(package.subprocess, "run"), patch.object(package, "copy_tree") as copy:
            with self.assertRaisesRegex(RuntimeError, "Stale or mismatched 64-bit SDL"):
                package.main()
        self.assertEqual(marker.read_bytes(), b"keep existing distribution")
        self.assertFalse((self.root / "build/backups").exists())
        copy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
