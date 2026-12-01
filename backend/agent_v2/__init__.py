"""The project record's reading front: the request classifier (``record.classify``), the record composites with their
relevance gate (``record.answer``), the bounded full-text search (``textsearch``) and the hand-off retrieval
(``retrieval``). The record tools' route, the reply checks (reply_checks.py) and the previous chat agent use them.

The rest of what was agent v2 (its chat turn, semantic router, DBOS jobs, guards, pipelines and tracing) was removed
after the agent evaluation (docs/AGENT_ARCHITECTURE.md): it scored below agent_core on every axis measured.
"""
