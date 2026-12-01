import json
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
import httpx
import pytest
from fastapi import HTTPException
import claude
import config
import llm


def test_a_trial_has_no_workspace_model_call_counter():
    """Owner, 2026-10-18: a trial is limited only by its lifetime AI cap (the 50 credits, enforced by the control-plane
    gateway). The workspace's own 60-calls-a-day counter blocked trials with most of their credits unused, so it is gone."""
    import importlib.util
    assert importlib.util.find_spec("trial_limits") is None
