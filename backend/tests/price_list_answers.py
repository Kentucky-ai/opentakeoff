"""Kentucky AI's hosted price-list reader, replayed: its recorded answers (fixtures/price_list_answers/<sha256>.json, made
by the Plan Indexer service's POST /v1/documents/price-list on the committed fixture scans) stand in for the service, the
way served_answers.py stands in for the Plan Indexer. A document with no recording is "unreachable", so the import reads
it offline (os_ocr.py), as it would with the service down."""
import hashlib
import json
from pathlib import Path

ANSWERS = Path(__file__).parent / "fixtures" / "price_list_answers"


def replay(monkeypatch, asked=None):
    import price_list_reader

    def read(data, suffix, max_pages):
        sha = hashlib.sha256(data).hexdigest()
        if asked is not None:
            asked.append(sha)
        path = ANSWERS / f"{sha}.json"
        if not path.is_file():
            raise price_list_reader.Unreachable("no recorded answer")
        return {**json.loads(path.read_text()), "reader": "kentucky_ai"}

    monkeypatch.setattr(price_list_reader, "read", read)
