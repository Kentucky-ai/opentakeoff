"""python3 -m unittest desktop/scripts/test_make_update_manifest.py"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_update_manifest as m  # noqa: E402


class ManifestTest(unittest.TestCase):
    def _release(self, names):
        tmp = Path(tempfile.mkdtemp())
        for name in names:
            (tmp / name).write_bytes(b"x")
            (tmp / f"{name}.sig").write_text(f"sig-of-{name}\n")
        (tmp / "OpenTakeoff_0.2.0_x64_en-US.msi.zip").write_bytes(b"no signature: ignored")
        return tmp

    def test_all_platforms_and_installer_kinds(self):
        folder = self._release([
            "OpenTakeoff_0.2.0_amd64.AppImage", "OpenTakeoff_0.2.0_amd64.deb",
            "OpenTakeoff_0.2.0_aarch64.app.tar.gz", "OpenTakeoff_0.2.0_x86_64.app.tar.gz",
            "OpenTakeoff_0.2.0_x64-setup.exe", "OpenTakeoff_0.2.0_x64_en-US.msi",
        ])
        out = m.build_manifest("v0.2.0", "https://example.test/dl/v0.2.0/", [folder], "notes", "2026-01-01T00:00:00Z")
        self.assertEqual(out["version"], "0.2.0")
        self.assertEqual(sorted(out["platforms"]), [
            "darwin-aarch64", "darwin-aarch64-app", "darwin-x86_64", "darwin-x86_64-app",
            "linux-x86_64", "linux-x86_64-appimage", "linux-x86_64-deb",
            "windows-x86_64", "windows-x86_64-msi", "windows-x86_64-nsis",
        ])
        self.assertEqual(out["platforms"]["windows-x86_64"]["url"],
                         "https://example.test/dl/v0.2.0/OpenTakeoff_0.2.0_x64-setup.exe")
        self.assertEqual(out["platforms"]["linux-x86_64-deb"]["signature"], "sig-of-OpenTakeoff_0.2.0_amd64.deb")
        json.dumps(out)

    def test_stable_release_requires_both_disk_images_and_every_signed_format(self):
        folder = self._release([
            "OpenTakeoff_0.2.0_amd64.AppImage", "OpenTakeoff_0.2.0_amd64.deb",
            "OpenTakeoff_0.2.0_aarch64.app.tar.gz", "OpenTakeoff_0.2.0_x86_64.app.tar.gz",
            "OpenTakeoff_0.2.0_x64-setup.exe", "OpenTakeoff_0.2.0_x64_en-US.msi",
        ])
        for arch in ("x64", "aarch64"):
            (folder / f"OpenTakeoff_0.2.0_{arch}.dmg").write_bytes(b"x")
        args = ["--require-complete", "--version", "0.2.0", "--base-url", "https://example.test",
                "--out", str(folder / "latest.json"), str(folder)]
        self.assertEqual(m.main(args), 0)
        for path in list(folder.glob("*.sig")) + list(folder.glob("*.dmg")):
            with self.subTest(file=path.name):
                data = path.read_bytes()
                path.write_bytes(b"")
                with self.assertRaises(SystemExit):
                    m.main(args)
                path.write_bytes(data)
        (folder / "OpenTakeoff_0.2.0_x86_64.app.tar.gz.sig").unlink()
        with self.assertRaisesRegex(SystemExit, "darwin-x86_64"):
            m.main(args)

    def test_unsigned_builds_are_refused(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "OpenTakeoff_0.2.0_amd64.AppImage").write_bytes(b"x")
        with self.assertRaises(SystemExit):
            m.build_manifest("0.2.0", "https://x", [tmp])

    def test_macos_archives_must_name_their_arch(self):
        folder = self._release(["OpenTakeoff.app.tar.gz"])
        with self.assertRaises(SystemExit):
            m.build_manifest("0.2.0", "https://x", [folder])

    def test_duplicate_platforms_are_refused(self):
        folder = self._release(["A_0.2.0_amd64.AppImage", "B_0.2.0_amd64.AppImage"])
        with self.assertRaises(SystemExit):
            m.build_manifest("0.2.0", "https://x", [folder])

    def test_names_are_url_encoded(self):
        folder = self._release(["Open Takeoff_0.2.0_amd64.AppImage"])
        out = m.build_manifest("0.2.0", "https://x/r", [folder])
        self.assertTrue(out["platforms"]["linux-x86_64"]["url"].endswith("/Open%20Takeoff_0.2.0_amd64.AppImage"))


if __name__ == "__main__":
    unittest.main()
