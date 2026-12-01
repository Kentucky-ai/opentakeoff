"""The plan index cache key covers what the reader runs, not every canvas library file."""
from pathlib import Path

import plan_index

ROOT = Path(__file__).resolve().parents[2]


def test_a_reader_tree_that_cannot_be_walked_hashes_everything(tmp_path):
    lib = tmp_path / "frontend/src/lib"
    lib.mkdir(parents=True)
    (lib / "a.js").write_text("export const a = 1")
    assert [p.name for p in plan_index._reader_library_files(tmp_path)] == ["a.js"]
