"""Regressions from the 2026-10-14 platform audit; no live provider calls."""
import pytest
from fastapi.testclient import TestClient

import main
import product


def test_shutdown_only_cancels_background_tasks_from_its_own_event_loop():
    import asyncio

    foreign_loop = asyncio.new_event_loop()
    foreign_task = foreign_loop.create_task(asyncio.sleep(0))
    main._background_sweeps.add(foreign_task)
    try:
        async def shutdown():
            local_task = asyncio.create_task(asyncio.sleep(60))
            main._background_sweeps.add(local_task)
            await main._stop_background_sweeps()
            assert local_task.cancelled()
            assert not foreign_task.cancelled()
            assert foreign_task in main._background_sweeps

        asyncio.run(shutdown())
    finally:
        foreign_loop.run_until_complete(foreign_task)
        foreign_loop.close()
        main._background_sweeps.discard(foreign_task)


def test_hosted_models_without_a_working_route_never_request_a_key(monkeypatch, paid):
    import llm
    paid("hosted_models")
    monkeypatch.setattr(llm, "assistant_configured", lambda: False)
    assert product.public_info()["ai_included"] is True
    response = TestClient(main.app).post("/api/assistant/chat", json={"message": "hello"})
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "ai_unavailable"
    assert "key" not in response.json()["detail"]["message"].lower()


