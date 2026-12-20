"""Library drop: "waiting for your review" came back after Resume and Accept (tester 2026-12-15, fictional files).

A review that seemed lost on a reload was dropped again, so two drops of one price file were open. The notice offered
the newest; Resume and Accept settled it, and the next load brought the other one back as "waiting for your review",
asking for the same prices again. Accept now ends the person's other open reviews of the very same files (by content);
a review with any other file stays open. The client side: lib/libraryDrop.js restoreAs / pendingDrop.
"""
from test_library_drop import _drop, client  # noqa: F401  (fixture)


def _open_ids(client):
    r = client.get('/api/library/drops?open=1')
    assert r.status_code == 200, r.text
    return [d['id'] for d in r.json()['drops']]


def test_accept_ends_the_other_review_of_the_same_files(client):
    first = _drop(client, ['plumbing_hvac.csv'])               # the review that seemed lost on a reload
    second = _drop(client, ['plumbing_hvac.csv'])              # the same file dropped again
    other = _drop(client, ['plumbing_hvac.csv', 'labor_rates.xlsx'])   # a review with another file in it
    assert {first['id'], second['id'], other['id']} <= set(_open_ids(client))
    # Resume (the notice's newest) and Accept
    r = client.post(f'/api/library/drop/{second["id"]}/accept')
    assert r.status_code == 200, r.text
    assert r.json()['superseded'] == [first['id']]
    still = _open_ids(client)
    assert first['id'] not in still, 'the same file\'s older review no longer comes back as "waiting for your review"'
    assert other['id'] in still, 'a review with another file in it is the person\'s to finish'
    gone = client.get(f'/api/library/drop/{first["id"]}').json()
    assert gone['status'] == 'cancelled'
    # nothing of it was ever saved, and it cannot be accepted by a stale tab now
    assert client.post(f'/api/library/drop/{first["id"]}/accept').status_code == 409
