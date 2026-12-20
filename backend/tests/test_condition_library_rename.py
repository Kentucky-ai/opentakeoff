"""A condition renamed on its job renames the company condition it made, never leaves its former name behind (tester
W14: "Your conditions" listed RF-7, then RF-7A and RF-7B after two renames on one job). Fictional names only."""
import condition_library as conditions
from conftest import put_ann
from test_condition_library import client, job_condition  # noqa: F401  (fixture)


def _tags(client):
    return sorted(r["tag"] for r in client.get("/api/library/conditions").json()["conditions"])


def test_a_rename_on_the_job_renames_the_saved_condition(client):
    assert put_ann(client, {"conditions": [job_condition()], "shapes": []}).status_code == 200
    [first] = client.get("/api/library/conditions").json()["conditions"]
    assert put_ann(client, {"conditions": [job_condition(finish_tag="RF-7A")], "shapes": []}).status_code == 200
    assert put_ann(client, {"conditions": [job_condition(finish_tag="RF-7B")], "shapes": []}).status_code == 200
    assert _tags(client) == ["RF-7B"]
    [entry] = client.get("/api/library/conditions").json()["conditions"]
    assert entry["id"] == first["id"] and entry["name"] == "RF-7B"


def test_a_rename_onto_a_tag_the_library_has_keeps_that_one_and_drops_the_former_name(client):
    other = {**job_condition(id="cnd-2", finish_tag="RF-8")}
    assert put_ann(client, {"conditions": [job_condition(), other], "shapes": []}).status_code == 200
    assert _tags(client) == ["RF-7", "RF-8"]
    assert put_ann(client, {"conditions": [job_condition(finish_tag="RF-8"), other], "shapes": []}).status_code == 200
    assert _tags(client) == ["RF-8"]


def test_an_entry_added_from_the_library_is_not_renamed_by_one_job(client):
    """Another job's copy came from the Library; renaming it there is that job's business."""
    assert put_ann(client, {"conditions": [job_condition()], "shapes": []}).status_code == 200
    copy = job_condition(id="cnd-9", created_via="library")
    assert put_ann(client, {"conditions": [copy], "shapes": []}, project_id="p2").status_code == 200
    assert put_ann(client, {"conditions": [{**copy, "finish_tag": "RF-70"}], "shapes": []}, project_id="p2").status_code == 200
    assert _tags(client) == ["RF-7", "RF-70"]
