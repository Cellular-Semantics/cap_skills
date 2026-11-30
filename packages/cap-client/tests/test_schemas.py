"""The CLI's JSON output against the schemas the skills publish.

The schemas live with the skills (plugins/cap-tools/skills/*/schemas/), because
that is what a reader of the skill sees; the golden files here are what the CLI
actually emits. This test is what keeps the two from drifting apart.
"""
import json
import pathlib

import pytest

jsonschema = pytest.importorskip("jsonschema")

ROOT = pathlib.Path(__file__).resolve().parents[3]
SKILLS = ROOT / "plugins" / "cap-tools" / "skills"
FIXTURES = pathlib.Path(__file__).parent / "fixtures"

if not SKILLS.is_dir():  # pragma: no cover - package tested outside the repo
    pytest.skip("plugin directory not present", allow_module_level=True)


def validator(skill, name):
    schema = json.loads((SKILLS / skill / "schemas" / name).read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema)


@pytest.mark.parametrize("golden", ["degs.json", "degs_cellset.json"])
def test_degs_goldens_match_the_published_schema(golden):
    v = validator("cap-degs", "cap-degs-output.schema.json")
    doc = json.loads((FIXTURES / golden).read_text())
    errors = sorted(v.iter_errors(doc), key=str)
    assert not errors, "\n".join(e.message for e in errors)


@pytest.mark.parametrize("mutate, why", [
    (lambda d: d.update(cell_types_done=["Tuft Cells"]), "counts are integers, not lists"),
    (lambda d: d.update(mode="labelset"), "cell-set fields in labelset mode"),
    (lambda d: d["rows"][0].pop("method"), "every row says which method made it"),
    (lambda d: d["rows"][0].update(method="cached"), "method is one of two values"),
    (lambda d: d["foreground"].update(n_cells=0), "a cell set is never empty"),
    (lambda d: d.update(labelset="hgca_celltype_v1"), "no labelset in cell-set mode"),
])
def test_degs_schema_rejects(mutate, why):
    v = validator("cap-degs", "cap-degs-output.schema.json")
    doc = json.loads((FIXTURES / "degs_cellset.json").read_text())
    mutate(doc)
    assert list(v.iter_errors(doc)), why


def test_degs_schema_accepts_superseded_by():
    v = validator("cap-degs", "cap-degs-output.schema.json")
    doc = json.loads((FIXTURES / "degs.json").read_text())
    doc["superseded_by"] = [{"dataset_id": "3548", "created_at": "2026-10-16T00:00:00.000Z",
                             "url": "https://celltype.info/project/1070/dataset/3548"}]
    assert not list(v.iter_errors(doc))
    doc["superseded_by"][0]["dataset_id"] = 3548
    assert list(v.iter_errors(doc)), "dataset ids are strings"
