"""Remembered constraints beyond initial context remain recoverable verbatim."""
import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
import main
import store
from agent_runtime.project_notes import page


def test_unicode_notes_pages_recover_every_character_and_reject_changed_source(tmp_path):
    path=tmp_path/'notes.md';text=('é😀 "quoted" \\ notes\n'*400)+'Do not include excluded work.';path.write_text(text)
    found='';offset=0;sha=None
    while True:
        reply=page(path,'p1',offset=offset,expected_sha256=sha if offset else None)
        assert len(json.dumps(reply))<=6500
        found+=reply['text'];sha=reply['source_sha256']
        if not reply['has_more']:break
        assert reply['next_offset']>offset
        offset=reply['next_offset']
    assert found==text
    path.write_text(text+'New constraint')
    with pytest.raises(RuntimeError,match='changed'):page(path,'p1',offset=2000,expected_sha256=sha)
    with pytest.raises(ValueError,match='expected_sha256'):page(path,'p1',offset=1)


def test_missing_notes_are_empty_saved_notes_not_missing_project(tmp_path):
    result=page(tmp_path/'not-there','p1')
    assert result['text']=='' and result['text_length']==0 and not result['has_more']
