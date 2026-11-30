from test_datasets import HIT

from cap_client.currency import check_current, page_title, superseded_message
from conftest import FakeClient


def test_page_title_strips_suffix_and_entities():
    assert page_title("<title>Human Adipose Tissue Atlas v1.0 &#8212; Lymphoid cells | CAP"
                      "</title>") == "Human Adipose Tissue Atlas v1.0 — Lymphoid cells"
    assert page_title("<html>no title</html>") is None
    assert page_title("<title> | CAP</title>") is None


def search_client(by_name, everything):
    def search(v):
        name = (v.get("search") or {}).get("name")
        return {"data": {"results": by_name if name else everything}}
    return FakeClient({"SearchDatasets": search})


def test_current_when_the_name_search_finds_it():
    c = search_client([HIT], [])
    assert check_current(c, "3400", HIT["name"])["current"] is True
    assert len(c.calls) == 1


def test_a_name_search_miss_is_confirmed_against_the_whole_catalogue():
    c = search_client([], [HIT])
    assert check_current(c, "3400", "odd name")["current"] is True
    assert len(c.calls) == 2


def test_superseded_lists_same_named_datasets_newest_first():
    old = {**HIT, "id": 3500, "project": {**HIT["project"], "createdAt": "2026-05-01"}}
    new = {**HIT, "id": 3548, "project": {**HIT["project"], "createdAt": "2026-10-16"}}
    other = {**HIT, "id": 3546, "name": "something else"}
    status = check_current(search_client([old, other, new], [old, other, new]),
                           "3400", HIT["name"])
    assert status["current"] is False
    assert [r["dataset_id"] for r in status["superseded_by"]] == ["3548", "3500"]
    assert "3548" in superseded_message("3400", status)


def test_superseded_with_no_title_or_match_points_at_search():
    status = check_current(search_client([], []), "3400", None)
    assert status == {"current": False, "title": None, "superseded_by": []}
    assert "cap datasets --name" in superseded_message("3400", status)
