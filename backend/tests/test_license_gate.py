"""The commercial licence gate must fail closed, including transitive grants."""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("licence_gate", ROOT / "scripts/check_licenses.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


@pytest.mark.parametrize("licence", [
    "MIT", "Apache-2.0 OR BSD-3-Clause", "(MIT OR Apache-2.0) AND BSD-2-Clause",
    "BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0", "Apache Software License; MIT License",
    "EDL-1.0 OR EPL-1.0", "MIT-CMU", "BlueOak-1.0.0", "BlueOak-1.0.0 OR MIT", "GPL-2.0-or-later",
    "GPL-3.0-only OR Commercial", "GPL-3.0-or-later WITH GCC-exception-3.1",
    "Apache 2.0", "Apache2.0",
])
def test_permissive_spdx_and_reviewed_equivalents(licence):
    assert gate.permitted(licence)


@pytest.mark.parametrize("licence", [
    "AGPL-3.0-only", "LGPL-3.0-only", "MPL-2.0", "UNKNOWN",
    "UNLICENSED", "MIT AND Commons-Clause", "MIT AND CC-BY-NC-4.0", "SSPL-1.0",
    "BUSL-1.1", "Elastic-2.0", "MIT-ish", "BSD License", "MIT WITH imaginary-exception",
    "(MIT", "MIT OR", "research only", "MIT AND",
])
def test_restrictive_unknown_or_malformed_licences_fail(licence):
    assert not gate.permitted(licence)


def test_forbidden_licence_cannot_be_allowlisted():
    with pytest.raises(ValueError, match="forbidden allowlist"):
        gate.validate_allowlist([{"ecosystem": "python", "package": "bad", "version": "1",
                                 "license": "AGPL-3.0-only", "reason": "convenient"}])


def test_library_exception_needs_use_evidence_and_exact_version():
    entry = {"ecosystem": "python", "package": "psycopg", "version": "3.3.6",
             "license": "LGPL-3.0-only", "reason": "dynamic import"}
    with pytest.raises(ValueError, match="evidence"):
        gate.validate_allowlist([entry])
    entry.update(unmodified_library=True, evidence="https://www.psycopg.org/license/")
    gate.validate_allowlist([entry])
    package = {"ecosystem": "python", "package": "psycopg", "version": "3.3.7", "license": "LGPL-3.0-only"}
    assert gate.assess([package], [entry], [])
    package["version"] = "3.3.6"
    assert not gate.assess([package], [entry], [])


def test_unknown_metadata_requires_unchanged_reviewed_evidence():
    package = {"ecosystem": "python", "package": "example", "version": "1",
               "license": "BSD License", "license_text": "changed bytes"}
    proof = {"ecosystem": "python", "package": "example", "version": "1",
             "reported": "BSD License", "license": "BSD-3-Clause", "sha256": "wrong"}
    assert any("changed licence evidence" in x for x in gate.assess([package], [], [proof]))


def test_mixed_library_grants_require_reviewed_use_and_reject_forbidden_terms():
    entry = {"ecosystem": "python", "package": "example", "version": "1",
             "license": "MPL-2.0 AND MIT", "reason": "unmodified dynamic library",
             "unmodified_library": True, "evidence": "https://example.com/LICENSE"}
    package = {"ecosystem": "python", "package": "example", "version": "1",
               "license": "MPL-2.0 AND MIT"}
    gate.validate_allowlist([entry])
    assert not gate.assess([package], [entry], [])
    assert gate.assess([package], [], [])
    with pytest.raises(ValueError, match="evidence"):
        gate.validate_allowlist([{**entry, "unmodified_library": False}])
    with pytest.raises(ValueError, match="forbidden allowlist"):
        gate.validate_allowlist([{**entry, "license": "MPL-2.0 AND AGPL-3.0-only"}])


def test_banned_package_fails_even_with_mit_metadata():
    assert gate.assess([{"ecosystem": "python", "package": "ultralytics", "version": "1", "license": "MIT"}], [], [])


def test_evidence_cannot_reclassify_a_forbidden_licence():
    import hashlib
    package = {"ecosystem": "python", "package": "bad", "version": "1",
               "license": "AGPL-3.0-only", "license_text": "GPL bytes"}
    proof = {"ecosystem": "python", "package": "bad", "version": "1",
             "reported": "AGPL-3.0-only", "license": "MIT",
             "sha256": hashlib.sha256(b"GPL bytes").hexdigest()}
    assert gate.assess([package], [], [proof])


def test_source_scan_finds_lazy_dynamic_and_requirements_imports(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "requirements-extra.txt").write_text("GhostScript>=1\n# pymupdf is a historical comment\n")
    (tmp_path / "code.py").write_text("def lazy():\n import fitz\n\n__import__('ultralytics')\nfrom pymupdf import open\n")
    violations = gate.source_violations(tmp_path, legacy=False)
    assert len(violations) == 4
    assert any("GhostScript".lower() in v for v in violations)
    assert len(gate.source_violations(tmp_path, legacy=True)) == 4
    (tmp_path / 'backend').mkdir()
    (tmp_path / 'backend/pdfdoc.py').write_text('import fitz\n')
    (tmp_path / 'backend/requirements.txt').write_text('pymupdf>=1.24\n')
    assert len(gate.source_violations(tmp_path, legacy=True)) == 4
    assert len(gate.source_violations(tmp_path, legacy=False)) == 6


def test_allowlist_has_only_explicit_temporary_and_library_exceptions():
    entries = json.loads((ROOT / "scripts/license_allowlist.json").read_text())
    gate.validate_allowlist(entries)


def test_tqdm_combined_library_grant_stays_pinned_and_unmodified():
    entry = {"ecosystem": "python", "package": "tqdm", "version": "4.70.1",
             "license": "MPL-2.0 AND MIT", "unmodified_library": True,
             "reason": "Pinned unmodified library", "evidence": "https://github.com/tqdm/tqdm/blob/v4.70.1/LICENCE"}
    gate.validate_allowlist([entry])
    package = {"ecosystem": "python", "package": "tqdm", "version": "4.70.1",
               "license": "MPL-2.0 AND MIT", "license_text": "fixture"}
    assert not gate.assess([package], [entry], [])
    assert gate.assess([{**package, "version": "4.70.2"}], [entry], [])
    for change in ({"license": "MPL-2.0 AND AGPL-3.0-only"}, {"unmodified_library": False}, {"evidence": ""}):
        with pytest.raises(ValueError):
            gate.validate_allowlist([{**entry, **change}])


def test_dateutil_mixed_permissive_licence_requires_exact_pinned_evidence():
    import hashlib
    text='Fixture: Apache-2.0 contributions AND older BSD-3-Clause code.'
    package={'ecosystem':'python','package':'python-dateutil','version':'2.9.0.post0','license':'Apache Software License; BSD License','license_text':text}
    evidence={'ecosystem':'python','package':'python-dateutil','version':'2.9.0.post0','reported':package['license'],'license':'Apache-2.0 AND BSD-3-Clause','sha256':hashlib.sha256(text.encode()).hexdigest()}
    assert not gate.assess([package],[],[evidence])
    assert gate.assess([{**package,'license_text':text+' changed'}],[],[evidence])
    assert gate.assess([{**package,'license':'AGPL-3.0-only'}],[],[{**evidence,'reported':'AGPL-3.0-only'}])


def test_pyrage_unknown_metadata_needs_exact_pinned_mit_evidence():
    import hashlib
    text = 'The MIT License (MIT)\nFixture text.'
    package = {'ecosystem': 'python', 'package': 'pyrage', 'version': '1.4.0', 'license': 'UNKNOWN', 'license_text': text}
    evidence = {'ecosystem': 'python', 'package': 'pyrage', 'version': '1.4.0', 'reported': 'UNKNOWN',
                'license': 'MIT', 'sha256': hashlib.sha256(text.encode()).hexdigest()}
    assert not gate.assess([package], [], [evidence])
    # no evidence, changed licence text, another version or another package stays a violation
    assert gate.assess([package], [], [])
    assert gate.assess([{**package, 'license_text': text + ' changed'}], [], [evidence])
    assert gate.assess([{**package, 'version': '1.5.0'}], [], [evidence])
    assert gate.assess([{**package, 'package': 'unknownlib'}], [], [{**evidence, 'package': 'unknownlib'}])


def test_numpy_and_shapely_wheels_pass_only_with_pinned_evidence():
    import hashlib
    evidence = json.loads((ROOT / "scripts/license_metadata.json").read_text())
    for name, version in (("shapely", "2.1.2"), ("numpy", "2.3.5")):
        row = next(e for e in evidence if e["package"] == name)
        assert row["reported"] == "BSD License" and row["version"] == version
        package = {"ecosystem": "python", "package": name, "version": version,
                   "license": "BSD License", "license_text": name + " bytes"}
        assert gate.assess([package], [], evidence)   # unknown bytes never pass
        proof = [{**row, "sha256": [hashlib.sha256(package["license_text"].encode()).hexdigest()]}]
        assert gate.assess([package], [], proof) == []


def test_tqdm_mpl_and_mit_is_accepted_only_as_an_exact_version_library_exception():
    package = {"ecosystem": "python", "package": "tqdm", "version": "4.70.1",
               "license": "MPL-2.0 AND MIT", "license_text": ""}
    entries = json.loads((ROOT / "scripts/license_allowlist.json").read_text())
    gate.validate_allowlist(entries)
    assert gate.assess([package], entries, []) == []
    assert gate.assess([{**package, "version": "4.70.2"}], entries, [])
    assert gate.assess([package], [], [])
