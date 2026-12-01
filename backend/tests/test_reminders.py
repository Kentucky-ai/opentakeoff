"""Follow-up reminder: stamp on submit, fire once when due, idempotent."""
import reminders


def test_submission_fields_sets_follow_up_a_week_after_due():
    f = reminders.submission_fields({"bid": {"bid_due_date": "2026-06-02"}})
    assert f["follow_up_date"] == "2026-06-09"        # due + 7 days
    assert f["follow_up_reminded"] is False
    assert f["submitted_at"]


def test_submission_fields_uses_earliest_gc_due_when_no_primary():
    f = reminders.submission_fields({"bid": {"gcs": [
        {"bid_due_date": "2026-07-10"}, {"bid_due_date": "2026-07-01"}]}})
    assert f["follow_up_date"] == "2026-07-08"        # earliest (07-01) + 7


def test_submission_fields_no_due_date_skips_followup():
    f = reminders.submission_fields({"bid": {}})
    assert "follow_up_date" not in f                  # nothing to remind off of
    assert f["follow_up_reminded"] is False


def test_sweep_fires_once_for_due_submitted_project(monkeypatch):
    sent = []
    updated = []
    projects = [{
        "id": "p1", "name": "Lego", "status": "submitted", "gc": "Messer",
        "bid": {"bid_due_date": "2026-06-02"},
        "follow_up_date": "2026-06-09", "follow_up_reminded": False,
    }]
    monkeypatch.setattr(reminders.store, "list_projects", lambda: projects)
    monkeypatch.setattr(reminders.store, "update_project",
                        lambda pid, **f: (updated.append((pid, f)), projects[0].update(f))[0])
    monkeypatch.setattr(reminders.notify, "send", lambda title, msg: sent.append((title, msg)))

    assert reminders.sweep() == 1                      # follow_up_date is in the past → fires
    assert len(sent) == 1 and "Messer" in sent[0][1] and "Lego" in sent[0][0]
    assert projects[0]["follow_up_reminded"] is True
    assert reminders.sweep() == 0                      # idempotent — already reminded


def test_sweep_ignores_unsubmitted_and_future(monkeypatch):
    projects = [
        {"id": "a", "status": "in_review", "follow_up_date": "2020-01-01", "follow_up_reminded": False},
        {"id": "b", "status": "submitted", "follow_up_date": "2999-01-01", "follow_up_reminded": False},
    ]
    monkeypatch.setattr(reminders.store, "list_projects", lambda: projects)
    monkeypatch.setattr(reminders.notify, "send", lambda *a: None)
    assert reminders.sweep() == 0
