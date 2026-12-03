"""e2e 2026-12-02: after the owner signed out and a member signed in, the member's Assistant offered "Add a card, first set
free" (the owner's answer, cached for a minute) instead of "Ask Olive Owner to add a card"."""
import ka_account


def test_signing_out_forgets_the_last_persons_billing(monkeypatch):
    monkeypatch.setattr(ka_account, "_billing", {"at": 123.0, "value": {"card_on_file": False, "can_add": True}})
    monkeypatch.setattr(ka_account, "status_view", lambda refresh=False: {})
    monkeypatch.setattr(ka_account, "set_prefs", lambda **_: None)

    class _Store:
        name = "memory"

        def load(self):
            return None

        def clear(self):
            pass

    monkeypatch.setattr(ka_account, "token_store", lambda: _Store())
    ka_account.sign_out()
    assert ka_account._billing == {"at": 0.0, "value": None}
    assert ka_account.billing_known() is None
