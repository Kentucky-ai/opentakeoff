"""Download the public-record part of the Library import test corpus.

The documents themselves are never committed (they are other people's files). This reads the manifests in
scripts/library_corpus/manifests/ and fetches each file from its public source into a folder outside the repository:

    python scripts/library_corpus/fetch.py /path/to/library_corpus            # every slice
    python scripts/library_corpus/fetch.py /path/to/library_corpus dot dot2   # some slices

Files already there are kept. A source that is gone is reported and skipped. The golden labels (truth files) and the
self-made, vendor and degraded slices are not in the repository: see docs/library-import/testing.md.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent / 'manifests'
AGENT = 'Mozilla/5.0 (library import test corpus)'


def fetch(url: str, dest: Path) -> bool:
    request = urllib.request.Request(url, headers={'User-Agent': AGENT})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read()
    except Exception as exc:   # noqa: BLE001 - a missing source is reported, not fatal
        print(f'  gone: {url} ({exc})')
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return True


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    root = Path(sys.argv[1])
    slices = sys.argv[2:] or sorted(p.stem for p in HERE.glob('*.jsonl'))
    got = missing = kept = 0
    for name in slices:
        manifest = HERE / f'{name}.jsonl'
        if not manifest.exists():
            print(f'no manifest for {name}')
            continue
        lines = [json.loads(line) for line in manifest.read_text().splitlines() if line.strip()]
        print(f'{name}: {len(lines)} files')
        for entry in lines:
            dest = root / name / entry['file']
            if dest.exists():
                kept += 1
                continue
            if fetch(entry['source_url'], dest):
                got += 1
            else:
                missing += 1
            time.sleep(0.5)   # gentle on public servers
        (root / name / 'manifest.jsonl').write_text(manifest.read_text())
    print(f'downloaded {got}, already there {kept}, gone {missing}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
