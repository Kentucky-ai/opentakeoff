"""Stable collaboration identity and picked-sheet scope must coexist after W7."""
import agent_tokens
import config


def test_turn_token_keeps_picked_sheets_and_stable_identity(monkeypatch):
    from collab import identity
    monkeypatch.setattr(identity, 'by_id', lambda uid: {'name': 'Pat Manager', 'user_id': 'u_stable'} if uid == 'u_stable' else None)
    token = agent_tokens.mint_turn('Pat Manager', sheets=['plan.pdf#2'], user_id='u_stable')
    try:
        assert agent_tokens.lookup_identity(token)['user_id'] == 'u_stable'
        assert agent_tokens.turn_sheets(token) == ['plan.pdf#2']
    finally:
        agent_tokens.revoke_turn(token)
