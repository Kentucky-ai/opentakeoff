#!/usr/bin/env python3
"""Fail closed on resolved Python/Node licences and prohibited source dependencies.

Run in the runtime venv, with pip-licenses and license-checker-rseidelsohn on PATH.
Collectors must succeed; missing dependencies, malformed inventories and unknown
SPDX identifiers are errors. No substring matching (LGPL is not GPL; MIT AND
Commons-Clause is not MIT). Reports contain metadata, never document contents.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {
    "MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "ISC", "PSF-2.0",
    "Zlib", "Unlicense", "CC0-1.0", "HPND", "OFL-1.1",
    # Blue Oak Model License 1.0.0: OSI-approved permissive grant (isaacs glob stack, pulled in by cacache).
    "BlueOak-1.0.0",
    "GPL-2.0-only", "GPL-2.0-or-later", "GPL-3.0-only", "GPL-3.0-or-later",
    "CC-BY-4.0", "Unicode-3.0", "FTL", "IJG", "libpng-2.0", "AGG-2.3",
    "Apache-2.0 WITH LLVM-exception", "BlueOak-1.0.0",
}
# Equivalent permissive grants: EDL is Eclipse's BSD-3 distribution licence;
# MIT-0/0BSD omit attribution. MIT-CMU is Pillow's historical HPND-style grant.
ALIASES = {
    "MIT License": "MIT", "Apache Software License": "Apache-2.0",
    "Python Software Foundation License": "PSF-2.0",
    "3-Clause BSD License": "BSD-3-Clause", "CC0": "CC0-1.0",
    "EDL-1.0": "BSD-3-Clause", "0BSD": "BSD-2-Clause",
    "MIT-0": "MIT", "MIT-CMU": "HPND",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "Apache2.0": "Apache-2.0",  # rank-bm25 0.2.2 metadata; its LICENSE is the full Apache 2.0 text
    "Apache 2.0": "Apache-2.0",  # flatbuffers metadata writes "Apache 2.0" with a space
}
# "MPL-2.0 AND MIT" is tqdm's dual-file notice; like plain MPL-2.0 it is accepted only for an exact-version,
# unmodified, dynamically imported library.
LIBRARY_ONLY = {"MPL-2.0", "MPL-2.0 AND MIT", "LGPL-2.1-only", "LGPL-2.1-or-later",
                "LGPL-3.0-only", "LGPL-3.0-or-later"}
BANNED = {"pymupdf", "fitz", "ultralytics", "ghostscript", "pdftopng"}
LEGACY_REASON = "being removed by PDF-2..PDF-5"


def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def permitted(expression, allowed=ALLOWED):
    """Evaluate SPDX AND/OR with precedence, rejecting unsupported syntax."""
    expression = expression.strip()
    if expression in ALIASES:
        expression = ALIASES[expression]
    if expression in allowed:
        return True
    # pip classifiers separated by ';' describe simultaneous grants. A
    # tri-licensed library needs an explicit, evidenced licence selection.
    for long, short in sorted(ALIASES.items(), key=lambda x: -len(x[0])):
        expression = re.sub(rf"(?<![\w.-]){re.escape(long)}(?![\w.-])", short, expression)
    expression = expression.replace(";", " AND ")
    tokens = re.findall(r"\(|\)|[^\s()]+", expression)
    pos = 0

    def atom():
        nonlocal pos
        if pos >= len(tokens):
            raise ValueError("missing licence")
        token = tokens[pos]
        pos += 1
        if pos + 1 < len(tokens) and tokens[pos:pos + 2] == ["WITH", "GCC-exception-3.1"]:
            pos += 2
            return token in {"GPL-3.0-only", "GPL-3.0-or-later"}
        if token == "(":
            value = disjunction()
            if pos >= len(tokens) or tokens[pos] != ")":
                raise ValueError("unbalanced licence")
            pos += 1
            return value
        if token in {"AND", "OR", "WITH", ")"}:
            raise ValueError("invalid licence")
        return ALIASES.get(token, token) in allowed

    def conjunction():
        nonlocal pos
        value = atom()
        while pos < len(tokens) and tokens[pos] == "AND":
            pos += 1
            right = atom()
            value = value and right
        return value

    def disjunction():
        nonlocal pos
        value = conjunction()
        while pos < len(tokens) and tokens[pos] == "OR":
            pos += 1
            right = conjunction()
            value = value or right
        return value

    try:
        result = disjunction()
        return result and pos == len(tokens)
    except ValueError:
        return False


def collect(command, cwd):
    result = subprocess.run(command, cwd=cwd, check=True, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return json.loads(result.stdout)


def library_permitted(expression):
    """Accept reviewed library grants combined with permitted distribution grants."""
    tokens = set(re.findall(r"[^\s()]+", expression))
    return bool(tokens & LIBRARY_ONLY) and permitted(expression, ALLOWED | LIBRARY_ONLY)


def python_packages(python, root):
    rows = collect(["pip-licenses", "--python", python, "--format=json",
                    "--with-urls", "--with-license-file", "--with-system"], root)
    if not isinstance(rows, list) or not rows:
        raise ValueError("empty or invalid Python inventory")
    for row in rows:
        if row['Name'].lower() == 'pypdfium2':
            # pip-licenses cannot select one file for a multi-file License-File
            # bundle. Hash ALL installed notices using the target interpreter.
            bundle = collect([python, '-c', _PDFIUM_BUNDLE_SCRIPT], root)
            row['LicenseText'] = json.dumps(bundle, sort_keys=True, separators=(',', ':'))
    return [{"ecosystem": "python", "package": r["Name"], "version": r["Version"],
             "license": r["License"], "url": r["URL"],
             "license_text": r.get("LicenseText", "")} for r in rows]


def node_packages(root):
    packages = []
    for directory in ("frontend", "mcp"):
        folder = root / directory
        own = json.loads((folder / "package.json").read_text())
        collect(["npm", "ls", "--all", "--omit=dev", "--json"], folder)
        rows = collect(["license-checker-rseidelsohn", "--json", "--production"], folder)
        if not isinstance(rows, dict) or not rows:
            raise ValueError(f"empty or invalid {directory} inventory")
        for key, row in rows.items():
            # The repository's own (AGPL-3.0) root is not a third-party
            # dependency. Do not skip other private/unlicensed packages.
            if key == f"{own['name']}@{own['version']}" and Path(row["path"]).resolve() == folder.resolve():
                continue
            name, version = key.rsplit("@", 1)
            licence = row["licenses"]
            declared = json.loads((Path(row["path"]) / "package.json").read_text()).get("license")
            if isinstance(declared, str) and declared != "UNLICENSED":
                licence = declared
            if isinstance(licence, list):
                licence = " AND ".join(f"({v})" for v in licence)
            license_file = row.get("licenseFile")
            packages.append({"ecosystem": directory, "package": name, "version": version,
                             "license": licence, "url": row.get("repository", ""),
                             "license_text": Path(license_file).read_text() if license_file else ""})
    return packages


def validate_allowlist(entries):
    keys = set()
    for entry in entries:
        key = (entry["ecosystem"], canonical(entry["package"]), entry["version"])
        if key in keys or not entry["reason"].strip():
            raise ValueError("duplicate or unjustified licence exception")
        keys.add(key)
        legacy = (key[:2] == ("python", "pymupdf") and entry["reason"] == LEGACY_REASON
                  and entry["license"] == "AGPL-3.0-only")
        if not legacy and not library_permitted(entry["license"]):
            raise ValueError(f"forbidden allowlist entry: {entry['package']}")
        if not legacy and (not entry.get("unmodified_library") or not entry.get("evidence")):
            raise ValueError(f"library exception needs use and licence evidence: {entry['package']}")


def assess(packages, exceptions, evidence):
    errors = []
    for package in packages:
        name = canonical(package["package"])
        matches = [e for e in exceptions if e["ecosystem"] == package["ecosystem"]
                   and canonical(e["package"]) == name and e["version"] == package["version"]]
        raw = package["license"]
        selected = ALIASES.get(raw, raw)
        for item in evidence:
            if (item["ecosystem"], canonical(item["package"]), item["version"], item["reported"]) != (
                    package["ecosystem"], name, package["version"], raw):
                continue
            # Evidence can disambiguate BSD metadata or select Pyphen's
            # documented LGPL alternative. It cannot reclassify GPL/unknown
            # code as permissive just by supplying a matching hash.
            bsd = raw in {"BSD License", "BDS-3-Clause"} and item["license"] == "BSD-3-Clause"
            pyphen = (name == "pyphen" and item["license"] == "LGPL-2.1-or-later"
                      and raw == "GNU General Public License v2 or later (GPLv2+); GNU Lesser General Public License v2 or later (LGPLv2+); Mozilla Public License 1.1 (MPL 1.1)")
            dateutil = (name == "python-dateutil" and item["license"] == "Apache-2.0 AND BSD-3-Clause"
                        and raw == "Apache Software License; BSD License")
            # pyrage 1.4.0 dropped the License metadata field; the shipped file is the same MIT text as 1.3.0.
            pyrage = (name == "pyrage" and item["license"] == "MIT" and raw == "UNKNOWN")
            # Activepieces community pieces omit package.json "license"; upstream repo LICENSE is MIT.
            activepieces = (name.startswith("@activepieces/piece-") and item["license"] == "MIT" and raw == "UNKNOWN")
            pdfium_bundle = (name == 'pypdfium2' and raw == 'BSD-3-Clause, Apache-2.0, dependency licenses'
                             and item['license'] == 'BSD-3-Clause AND Apache-2.0'
                             and item.get('bundled_components')
                             and all(permitted(c['license']) for c in item['bundled_components']))
            if not (bsd or pyphen or dateutil or pyrage or activepieces or pdfium_bundle):
                errors.append(f"unsupported licence reclassification: {package['package']}")
                continue
            pinned = item["sha256"] if isinstance(item["sha256"], list) else [item["sha256"]]
            if hashlib.sha256(package["license_text"].encode()).hexdigest() not in pinned:
                errors.append(f"changed licence evidence: {package['package']}@{package['version']}")
            else:
                selected = item["license"]
        legacy = bool(matches and name == "pymupdf" and matches[0]["reason"] == LEGACY_REASON)
        library = bool(matches and matches[0]["license"] == selected and library_permitted(selected))
        if (name in BANNED and not legacy) or not (legacy or library or permitted(selected)):
            errors.append(f"{package['ecosystem']}: {package['package']}@{package['version']}: {raw}")
    return errors


UNSHIPPED_DIRS = {"eval"}


def source_violations(root, legacy):
    """Inspect syntax rather than matching comments, historical docs or strings."""
    files = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True,
                           stdout=subprocess.PIPE).stdout.decode().split("\0")
    # Include untracked edits too, without ever descending into virtualenvs.
    files += subprocess.run(["git", "ls-files", "-z", "--others", "--exclude-standard"],
                            cwd=root, check=True, stdout=subprocess.PIPE).stdout.decode().split("\0")
    errors = []
    for filename in sorted(set(files) - {""}):
        path = root / filename
        if not path.is_file():
            continue
        # eval/ is the research kit (indexer answer keys, scorers, archived reader copies): it is never shipped and the
        # public cut drops it, so its imports are not product dependencies (owner decision 2026-11-20). Everything
        # shipped (backend/, frontend/, mcp/, scripts/ ...) stays held to the gate.
        if filename.split("/", 1)[0] in UNSHIPPED_DIRS:
            continue
        if ("requirements" in path.name.lower() and path.suffix in {".txt", ".in"}) or path.name in {"pyproject.toml", "Pipfile"}:
            for line_no, line in enumerate(path.read_text().splitlines(), 1):
                line = line.split("#", 1)[0]
                for name in BANNED:
                    if re.search(rf"(?<![\w.-]){name}(?![\w.-])", line, re.I):
                        if not (legacy and name == "pymupdf" and filename == "backend/requirements.txt"):
                            errors.append(f"{filename}:{line_no}: prohibited dependency {name}")
        elif path.suffix == ".py":
            tree = ast.parse(path.read_text(), filename=filename)
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [(node.module or "").split(".")[0]]
                elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
                    fn = node.func
                    if (isinstance(fn, ast.Name) and fn.id == "__import__") or (
                            isinstance(fn, ast.Attribute) and fn.attr == "import_module"):
                        if isinstance(node.args[0].value, str):
                            names = [node.args[0].value.split(".")[0]]
                for name in names:
                    # PDF-5 completed the caller/fixture migration. The
                    # temporary package exception only permits the rollback
                    # adapter; a new consumer must not reintroduce AGPL use.
                    rollback = legacy and filename == 'backend/pdfdoc.py' and name.lower() in {'fitz', 'pymupdf'}
                    if canonical(name) in BANNED and not rollback:
                        errors.append(f"{filename}:{node.lineno}: prohibited import {name}")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--python", default=sys.executable, help="resolved runtime interpreter")
    parser.add_argument("--output", type=Path, help="write auditable metadata inventory")
    args = parser.parse_args()
    try:
        exceptions = json.loads((args.root / "scripts/license_allowlist.json").read_text())
        evidence = json.loads((args.root / "scripts/license_metadata.json").read_text())
        validate_allowlist(exceptions)
        packages = python_packages(args.python, args.root) + node_packages(args.root)
        errors = assess(packages, exceptions, evidence)
        legacy = any(e["ecosystem"] == "python" and canonical(e["package"]) == "pymupdf"
                     and e["reason"] == LEGACY_REASON for e in exceptions)
        errors += source_violations(args.root, legacy)
        if args.output:
            args.output.write_text(json.dumps({"packages": [{k: v for k, v in p.items()
                                    if k != "license_text"} for p in packages], "errors": errors}, indent=2) + "\n")
        print(f"Compared {len(packages)} resolved packages; {len(errors)} licence/source violations.")
        for error in errors:
            print(error, file=sys.stderr)
        return int(bool(errors))
    except (OSError, ValueError, KeyError, SyntaxError, subprocess.CalledProcessError) as exc:
        print(f"Licence audit incomplete: {exc}", file=sys.stderr)
        return 1


_PDFIUM_BUNDLE_SCRIPT = """
import hashlib, json
from importlib.metadata import distribution
x = distribution('pypdfium2')
result = []
for path in x.files:
    if '/licenses/' in str(path):
        result.append({'path': str(path).split('/licenses/', 1)[1],
                       'sha256': hashlib.sha256(x.locate_file(path).read_bytes()).hexdigest()})
print(json.dumps(sorted(result, key=lambda r: r['path'])))
"""

if __name__ == "__main__":
    raise SystemExit(main())
