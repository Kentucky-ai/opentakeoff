"""A configured price-list path that is missing or names a directory reads as "no file", never a crash."""
import pricing


def test_missing_path_is_no_file(tmp_path):
    assert pricing._load_file(tmp_path / "absent.json") is None


def test_directory_path_is_no_file(tmp_path):
    assert pricing._load_file(tmp_path) is None


def test_load_pricing_with_directory_falls_back_to_stub(tmp_path, monkeypatch):
    monkeypatch.delenv("SPLINE_PRICING_URL", raising=False)
    monkeypatch.setenv("SPLINE_PRICING_FILE", str(tmp_path))
    got = pricing.load_pricing(offline=True)
    assert isinstance(got, dict) and "note" in got
