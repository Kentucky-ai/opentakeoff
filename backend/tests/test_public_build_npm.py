"""The public build leaves npm packages only private code uses out of the exported package.json and package-lock.json
(scripts/public_build.py: drop_from_package_json, drop_from_lock, clean_npm)."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("public_build_under_test", ROOT / "scripts" / "public_build.py")
pb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pb)

NAMES = ["tracker-js", "@tracker/common"]


def _lock():
    return {
        "name": "app", "lockfileVersion": 3, "requires": True,
        "packages": {
            "": {"dependencies": {"react": "^19", "tracker-js": "^1", "fflate": "^0.8"}, "devDependencies": {"vite": "^8"},
                 "overrides": {"@tracker/common": "0.1.0"}},
            "node_modules/react": {"version": "19.0.0"},
            "node_modules/fflate": {"version": "0.8.3"},
            "node_modules/vite": {"version": "8.0.0", "dev": True, "dependencies": {"esbuild": "^1"}},
            "node_modules/esbuild": {"version": "1.0.0", "dev": True},
            # the private package, its own nested copy of a shared name, a scoped dependency and one only it needs
            "node_modules/tracker-js": {"version": "1.0.0", "dependencies": {"@tracker/common": "^0.1", "fflate": "^0.4",
                                                                            "preact": "^10", "react": "^19"},
                                        "peerDependencies": {"react": ">=16"}},
            "node_modules/tracker-js/node_modules/fflate": {"version": "0.4.9"},
            "node_modules/@tracker/common": {"version": "0.1.0", "dependencies": {"preact": "^10"}},
            "node_modules/preact": {"version": "10.0.0"},
            # an entry nothing reaches today: not this step's business, left alone
            "node_modules/stray": {"version": "1.0.0"},
        },
    }


def test_package_json_loses_the_names_everywhere_and_keeps_the_rest():
    doc = {"dependencies": {"react": "^19", "tracker-js": "^1"}, "devDependencies": {"tracker-js": "^1", "vite": "^8"},
           "overrides": {"@tracker/common": "0.1.0", "adm-zip": "^0.6"}, "scripts": {"build": "vite build"}}
    out = pb.drop_from_package_json(doc, NAMES)
    assert out == {"dependencies": {"react": "^19"}, "devDependencies": {"vite": "^8"}, "overrides": {"adm-zip": "^0.6"},
                   "scripts": {"build": "vite build"}}


def test_the_lock_loses_the_package_and_only_what_it_alone_needed():
    doc = _lock()
    gone = pb.drop_from_lock(doc, NAMES)
    assert gone == ["node_modules/@tracker/common", "node_modules/preact", "node_modules/tracker-js",
                    "node_modules/tracker-js/node_modules/fflate"]
    left = doc["packages"]
    assert set(left) == {"", "node_modules/react", "node_modules/fflate", "node_modules/vite", "node_modules/esbuild",
                         "node_modules/stray"}
    assert left[""] == {"dependencies": {"react": "^19", "fflate": "^0.8"}, "devDependencies": {"vite": "^8"}, "overrides": {}}
    assert "tracker" not in json.dumps(doc)


def test_a_name_another_package_still_needs_is_refused_not_half_removed():
    doc = _lock()
    doc["packages"]["node_modules/react"]["dependencies"] = {"@tracker/common": "^0.1"}
    with pytest.raises(ValueError, match="still needed"):
        pb.drop_from_lock(doc, NAMES)


def test_a_lock_it_cannot_read_safely_is_refused():
    with pytest.raises(ValueError):
        pb.drop_from_lock({"lockfileVersion": 1, "dependencies": {}}, NAMES)
    doc = _lock()
    doc["dependencies"] = {}
    with pytest.raises(ValueError):
        pb.drop_from_lock(doc, NAMES)


def test_nested_lookup_walks_up_like_node():
    packages = {"": {}, "node_modules/a": {}, "node_modules/a/node_modules/b": {}, "node_modules/c": {}}
    assert pb._lock_resolve(packages, "node_modules/a/node_modules/b", "c") == "node_modules/c"
    assert pb._lock_resolve(packages, "node_modules/a", "b") == "node_modules/a/node_modules/b"
    assert pb._lock_resolve(packages, "node_modules/c", "b") is None


def test_this_repository_lockfile_is_cleaned_of_the_private_list(tmp_path):
    names = pb.private_npm_packages()
    if not names:
        pytest.skip("no private npm list in this tree (the public build has none to apply)")
    (tmp_path / "frontend").mkdir()
    for f in ("package.json", "package-lock.json"):
        (tmp_path / "frontend" / f).write_text((ROOT / "frontend" / f).read_text(encoding="utf-8"), encoding="utf-8")
    before = json.loads((tmp_path / "frontend" / "package-lock.json").read_text())
    assert pb.clean_npm(tmp_path, names) > 0
    pkg = json.loads((tmp_path / "frontend" / "package.json").read_text())
    lock = json.loads((tmp_path / "frontend" / "package-lock.json").read_text())
    for name in names:
        assert all(name not in (pkg.get(k) or {}) for k in ("dependencies", "devDependencies", "overrides"))
        assert not any(k.endswith(f"node_modules/{name}") for k in lock["packages"])
    # nothing the remaining packages need was removed: every remaining dependency still resolves
    packages = lock["packages"]
    for key, entry in packages.items():
        for kind in ("dependencies", "optionalDependencies"):
            for dep in entry.get(kind) or {}:
                assert pb._lock_resolve(packages, key, dep), f"{key} lost {dep}"
    assert len(packages) < len(before["packages"])
