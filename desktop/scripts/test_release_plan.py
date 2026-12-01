"""python3 -m unittest desktop/scripts/test_release_plan.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_plan import plan  # noqa: E402


class PlanTest(unittest.TestCase):
    def test_stable_tag(self):
        p = plan("push", "tag", "v0.2.0", "0.2.0", 41)
        self.assertEqual((p["channel"], p["version"], p["tag"], p["prerelease"], p["manifest"], p["wix_version"]),
                         ("stable", "0.2.0", "v0.2.0", "false", "latest.json", "0.2.0"))

    def test_tag_must_match_the_app_version(self):
        with self.assertRaises(SystemExit):
            plan("push", "tag", "v0.3.0", "0.2.0", 1)

    def test_suffixed_tags_are_not_published(self):
        with self.assertRaises(SystemExit):
            plan("push", "tag", "v0.2.0-rc.1", "0.2.0", 1)

    def test_main_builds_are_stable_releases_that_auto_update(self):
        p = plan("push", "branch", "main", "0.2.0", 57)
        self.assertEqual((p["channel"], p["version"], p["manifest"], p["prerelease"]), ("stable", "0.2.57", "latest.json", "false"))
        self.assertEqual(p["wix_version"], "0.2.57")
        from semver_check import is_newer  # noqa: E402
        self.assertTrue(is_newer("0.2.57", "0.2.0"))
        self.assertTrue(is_newer("0.2.58", "0.2.57"))
        self.assertTrue(is_newer("0.3.0", "0.2.57"))        # a hand-made release bumps the minor version

    def test_dispatch(self):
        self.assertEqual(plan("workflow_dispatch", "branch", "main", "1.0.0", 3, "stable")["version"], "1.0.0")
        self.assertEqual(plan("workflow_dispatch", "branch", "main", "1.0.0", 3, "beta")["version"], "1.0.1-beta.3")

    def test_msi_limits(self):
        with self.assertRaises(SystemExit):
            plan("push", "branch", "main", "256.0.0", 1)
        with self.assertRaises(SystemExit):                 # a run number past the MSI patch limit: bump the minor version
            plan("push", "branch", "main", "1.0.0", 70000)
        self.assertEqual(plan("workflow_dispatch", "branch", "main", "1.0.0", 70000, "beta")["wix_version"], "1.0.1.4465")


if __name__ == "__main__":
    unittest.main()


def test_beta_tag_publishes_that_prerelease():
    out = plan("push", "tag", "v1.0.0-beta.1", "0.1.0", 7)
    assert out == {"channel": "beta", "version": "1.0.0-beta.1", "tag": "v1.0.0-beta.1", "prerelease": "true",
                   "manifest": "beta.json", "wix_version": "1.0.0.1"}


def test_a_merge_to_main_is_a_stable_release_the_installed_apps_update_to():
    from release_plan import plan
    a = plan("push", "branch", "main", "0.1.0", 41)
    b = plan("push", "branch", "main", "0.1.0", 42)
    assert a["channel"] == "stable" and a["manifest"] == "latest.json" and a["prerelease"] == "false"
    assert a["version"] == "0.1.41" and a["tag"] == "v0.1.41" and a["wix_version"] == "0.1.41"
    assert b["version"] == "0.1.42"                      # each merge is newer than the last
