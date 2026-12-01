"""python3 -m unittest desktop/scripts/test_check_artifacts.py"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_artifacts import check, main  # noqa: E402


def touch(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")


class ArtifactsTest(unittest.TestCase):
    def test_a_loose_app_folder_fails_with_the_fix(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            touch(root / "macos/OpenTakeoff.app/Contents/Resources/python/lib/PIL/.dylibs/libtiff.6.dylib")
            touch(root / "dmg/OpenTakeoff_0.2.0_aarch64.dmg")
            problems = check(root)
            self.assertEqual(len(problems), 1)
            self.assertIn("ditto -c -k --keepParent OpenTakeoff.app", problems[0])
            self.assertIn(".dmg", problems[0])
            self.assertEqual(main([str(root)]), 1)

    def test_the_dmg_and_the_updater_archive_pass(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            touch(root / "dmg/OpenTakeoff_0.2.0_aarch64.dmg")
            touch(root / "macos/OpenTakeoff.app.tar.gz")
            touch(root / "macos/OpenTakeoff.app.zip")        # a ditto archive is a file
            touch(root / "msi/OpenTakeoff_0.2.0_x64_en-US.msi")
            touch(root / "appimage/OpenTakeoff_0.2.0_amd64.AppImage")
            self.assertEqual(check(root), [])
            self.assertEqual(main([str(root)]), 0)

    def test_a_nested_or_upper_case_app_is_found_and_a_missing_folder_fails(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            touch(root / "a/b/Thing.APP/Contents/Info.plist")
            self.assertEqual(len(check(root)), 1)
            self.assertEqual(len(check(root / "nope")), 1)


if __name__ == "__main__":
    unittest.main()
