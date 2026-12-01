"""Record proven file identities for canvas-only model inputs, never certify quantities."""
import hashlib
import os
from pathlib import Path, PurePosixPath

from modules.estimator_guide.model import SourceInput


def missing_inputs(model, annotations, record, source_dir):
    """Append-only snapshots: never rebind an older parsed input to current bytes.

    Every contributing accepted shape must carry the same recorded hash, and
    both the current manifest and actual file must agree. Missing or mixed
    provenance stays missing. This records identity, not interpretation/geometry.
    """
    known = {PurePosixPath(row.path.replace('\\', '/')).name for row in model.source_inputs}
    claims = {}
    for shape in annotations.get('shapes', []):
        origin = shape.get('origin') or {}
        if origin.get('reviewed') is False:
            continue
        key = str(shape.get('sheet_id') or '')
        name, separator, page = key.rpartition('#')
        name = name if separator and page.isdigit() else key
        if name:
            claim = origin.get('source_hash')
            if not isinstance(claim, str) or len(claim) != 64 or any(char not in '0123456789abcdef' for char in claim):
                claim = None
            claims.setdefault(name, set()).add(claim)
    root = Path(source_dir).resolve()
    result = []
    for name, hashes in claims.items():
        if name in known or len(hashes) != 1 or None in hashes:
            continue
        sha = next(iter(hashes))
        sources = [row for row in record.get('source_files', [])
                   if isinstance(row, dict) and row.get('name') == name and not row.get('superseded_by')]
        if len(sources) != 1 or sources[0].get('sha256') != sha:
            continue
        path = (root / name).resolve()
        if path.parent != root or not path.is_file():
            continue
        try:
            with path.open('rb') as stream:
                before = os.fstat(stream.fileno())
                actual = hashlib.file_digest(stream, 'sha256').hexdigest()
                after = os.fstat(stream.fileno())
            identity = lambda stat: (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
            if identity(before) != identity(after) or identity(after) != identity(path.stat()) or actual != sha:
                continue
        except OSError:
            continue
        result.append(SourceInput(path=name, kind=sources[0].get('kind') or 'plan', sha256=sha))
    return result
