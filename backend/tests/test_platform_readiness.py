import importlib.util
from pathlib import Path
import json
import pytest
from fastapi.testclient import TestClient
import main

ROOT=Path(__file__).resolve().parents[2]


def test_workspace_health_exposes_components_without_workspace_or_secret_paths():
    response=TestClient(main.app).get('/api/health')
    assert response.status_code==200
    assert 'components' in response.json()
    assert 'password' not in response.text.lower() and 'token' not in response.text.lower()


