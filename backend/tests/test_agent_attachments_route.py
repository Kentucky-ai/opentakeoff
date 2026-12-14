"""The agent may attach a proposal or bid sheet to a project (MCP upload_documents kind=attachment): the route stores
the file for the record, never parses it, and costs nothing. Demo 2026-12-02: it answered 403 "not given this route"."""
from agent_runtime import agent_routes


def test_the_agent_may_attach_files_for_the_record():
    assert agent_routes.allowed("/api/projects/p1/attachments", "POST")
    assert not agent_routes.allowed("/api/projects/p1/attachments", "DELETE")
    assert agent_routes.allowed("/api/projects/p1/upload", "POST")


def test_paid_and_person_only_routes_stay_closed():
    assert not agent_routes.allowed("/api/projects/p1/final-parse", "POST")
    assert not agent_routes.allowed("/api/agent/settings", "POST")
