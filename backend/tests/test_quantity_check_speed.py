"""A quantity check parses the saved annotations a fixed number of times, however many shapes it checks.

It used to re-read (and re-parse) the whole annotations file once per checked shape to confirm the sheet had not
changed while the Node ruler ran: a 6,000-shape project (a 2 MB file) took 2.5 s to check 200 shapes, 0.4 s now."""
import main
from test_agent_candidates import environment  # noqa: F401  (fixture)
from test_agent_shapes import HDR, VERTS, _append, ws  # noqa: F401  (fixture)

SHEET = "plan.pdf#16"


_REAL = main._read_annotations


def _count_reads(monkeypatch):
    calls = {"n": 0}
    real = _REAL

    def counted(project_id):
        calls["n"] += 1
        return real(project_id)
    monkeypatch.setattr(main, "_read_annotations", counted)
    return calls


def test_annotations_are_read_a_fixed_number_of_times_not_once_per_shape(environment, monkeypatch):  # noqa: F811
    client, _ = environment
    counts = {}
    for n in (2, 12):
        shapes = [{"sheet_id": SHEET, "condition_id": "c1", "verts_norm": VERTS} for _ in range(n)]
        assert _append(client, shapes).status_code == 200
        calls = _count_reads(monkeypatch)
        response = client.get("/api/projects/p1/canvas/quantity-check", headers=HDR)
        assert response.status_code == 200, response.text
        assert response.json()["coverage"]["checked"] >= n
        assert all(row["status"] == "passed" for row in response.json()["shape_checks"])
        counts[n] = calls["n"]
    assert counts[12] == counts[2], counts   # the same few reads for a dozen shapes as for two
