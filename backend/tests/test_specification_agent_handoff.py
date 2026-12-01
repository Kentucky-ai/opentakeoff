"""Specification evidence survives the actual tool transport and model context guards."""
import json
from copy import deepcopy
from types import SimpleNamespace as Block

from fastapi.testclient import TestClient
from fastapi import HTTPException
import pytest

import agent_tools
import main
from agent_runtime.source_history import retains_evidence
from agent_runtime.transport import backend_transport
from specifications import quotes, service
from specifications.contracts import Generation
from test_specification_api import project


def request_context(text):
    return {'messages': [
        {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 'source', 'content': text}]},
        {'role': 'user', 'content': 'Keep every source qualification and review warning.'}]}


def test_single_metadata_row_that_cannot_fit_is_explicitly_refused(project, monkeypatch):
    _, sha, generation = project
    data = generation.model_dump()
    data['pages'][0]['errors'] = ['Fictional oversized diagnostic ' * 1000]
    generation = Generation.model_validate(data)
    monkeypatch.setattr(service, 'require_generation', lambda *args: generation)
    with pytest.raises(HTTPException, match='One specification metadata record') as error:
        service.coverage('fictional', sha)
    assert error.value.status_code == 422
