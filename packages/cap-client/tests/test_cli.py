"""End-to-end CLI tests: the JSON on stdout is the contract skills depend on, so
it is checked against golden files."""
import json
import pathlib

import pytest
from test_degs import base_handlers
from test_expression import OBS_PROBE_ERROR
from test_expression import handler as expr_handler

from cap_client import cli
from conftest import LABELSETS

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
PAGE = "<html><head><title>Human Gut Cell Atlas (HGCA) v1 - All Cells | CAP</title></head></html>"


@pytest.fixture
def stub(monkeypatch):
    """Serve labelsets from the fixture and route every GraphQL call to a fake."""
    import copy

    def install(handlers, page=PAGE):
        monkeypatch.setattr(cli, "fetch_labelsets",
                            lambda p, d, **kw: copy.deepcopy(LABELSETS))
        monkeypatch.setattr(cli, "fetch_page", lambda url: page)
        from test_datasets import HIT

        from conftest import FakeClient
        # By default the target dataset (3400) is in the catalogue, i.e. current.
        handlers = {"SearchDatasets": {"data": {"results": [HIT]}}, **handlers}
        client = FakeClient(handlers)
        monkeypatch.setattr(cli, "GraphQLClient", lambda **kw: client)
        return client

    return install


TARGET = "https://celltype.info/project/1030/dataset/3400"


def run(capsys, argv):
    assert cli.main(argv) == 0
    return capsys.readouterr()


def golden(name, payload):
    """Compare against a golden file, writing it when CAP_UPDATE_GOLDEN is set."""
    import os

    path = FIXTURES / name
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if os.environ.get("CAP_UPDATE_GOLDEN"):
        path.write_text(text)
    assert json.loads(path.read_text()) == json.loads(text), f"{name} drifted"


def test_labelsets_json(capsys, stub):
    stub({})
    out = run(capsys, ["labelsets", TARGET])
    golden("labelsets.json", json.loads(out.out))


def test_labelsets_text(capsys, stub):
    stub({})
    out = run(capsys, ["labelsets", TARGET, "--format", "text"])
    assert "hgca_celltype_v1" in out.out and "3 labels" in out.out
    assert "tissue" in out.out


def test_degs_json_golden(capsys, stub):
    stub(base_handlers())
    out = run(capsys, ["degs", TARGET, "--labelset", "hgca_celltype_v1",
                       "--only", "Tuft Cells", "--on-demand", "never"])
    golden("degs.json", json.loads(out.out))


def test_degs_row_fields_are_stable(capsys, stub):
    stub(base_handlers())
    out = run(capsys, ["degs", TARGET, "--only", "Tuft Cells", "--on-demand", "never"])
    from cap_client.degs import ROW_FIELDS
    assert list(json.loads(out.out)["rows"][0]) == ROW_FIELDS


def test_degs_writes_csv(capsys, stub, tmp_path):
    stub(base_handlers())
    csv_path = tmp_path / "degs.csv"
    out = run(capsys, ["degs", TARGET, "--only", "Tuft Cells", "--on-demand", "never",
                       "--csv", str(csv_path)])
    header, first, *_ = csv_path.read_text().splitlines()
    assert header == "cell_type,n_cells,gene,logFC,score,pValue,method,compared_to"
    assert first.startswith("Tuft Cells,100,IRAG2,")
    assert json.loads(out.out)["csv"] == str(csv_path)


def test_progress_goes_to_stderr_only(capsys, stub):
    stub(base_handlers())
    out = run(capsys, ["degs", TARGET, "--only", "Tuft Cells", "--on-demand", "never"])
    json.loads(out.out)  # stdout must be parseable JSON and nothing else
    assert "labelset" in out.err and "diffKey" not in out.out


def test_degs_list_labelsets(capsys, stub):
    stub({})
    out = run(capsys, ["degs", TARGET, "--list-labelsets", "--format", "text"])
    assert "hgca_celltype_v1" in out.out


def test_expression_json_golden(capsys, stub):
    from conftest import SESSION_OK
    stub({"CreateDatasetSession": SESSION_OK,
          "EmbeddingData": expr_handler({"IRAG2": [0.0, 1.0, 3.0, 0.0, 0.0, 0.0]})})
    out = run(capsys, ["expression", TARGET, "--genes", "IRAG2"])
    golden("expression.json", json.loads(out.out))


def test_expression_needs_genes(capsys, stub):
    from conftest import SESSION_OK
    stub({"CreateDatasetSession": SESSION_OK, "EmbeddingData": OBS_PROBE_ERROR})
    assert cli.main(["expression", TARGET]) == 1
    assert "--genes is required" in capsys.readouterr().err


def test_list_obs_columns(capsys, stub):
    from conftest import SESSION_OK
    stub({"CreateDatasetSession": SESSION_OK, "EmbeddingData": OBS_PROBE_ERROR})
    out = run(capsys, ["expression", TARGET, "--list-obs-columns"])
    payload = json.loads(out.out)
    assert payload["obs_columns"][:3] == ["cell_id", "umap1", "umap2"]
    assert payload["embedding"] == "umap"


def test_datasets_json_golden(capsys, stub, monkeypatch):
    from test_datasets import HIT, TAGS_OK
    stub({"SearchDatasets": {"data": {"results": [HIT]}},
          "SetProjectTagsDialogQuery": TAGS_OK})
    out = run(capsys, ["datasets", "--consortium", "Human Cell Atlas"])
    golden("datasets.json", json.loads(out.out))


def test_datasets_text_format(capsys, stub):
    from test_datasets import HIT, TAGS_OK
    stub({"SearchDatasets": {"data": {"results": [HIT]}},
          "SetProjectTagsDialogQuery": TAGS_OK})
    out = run(capsys, ["datasets", "--format", "text"])
    assert "3400" in out.out and "944,502" in out.out
    assert "Human Gut Cell Atlas" in out.out


def test_datasets_warns_when_the_page_is_full(capsys, stub):
    """Exactly --limit rows back means there are probably more, and a silent
    truncation would look like a complete catalogue."""
    from test_datasets import HIT
    stub({"SearchDatasets": {"data": {"results": [HIT, HIT]}}})
    out = run(capsys, ["datasets", "--limit", "2"])
    assert "there may be more" in out.err


def test_datasets_csv_flattens_tags(capsys, stub, tmp_path):
    from test_datasets import HIT
    stub({"SearchDatasets": {"data": {"results": [HIT]}}})
    csv_path = tmp_path / "d.csv"
    run(capsys, ["datasets", "--csv", str(csv_path)])
    header, row = csv_path.read_text().splitlines()[:2]
    assert header.startswith("dataset_id,dataset_name,cell_count")
    assert "Human Cell Atlas" in row


def test_consortia_listing(capsys, stub):
    from test_datasets import HIT, TAGS_OK
    stub({"SearchDatasets": {"data": {"results": [HIT]}},
          "SetProjectTagsDialogQuery": TAGS_OK})
    out = run(capsys, ["consortia", "--format", "text"])
    assert "Human Cell Atlas" in out.out


def test_unknown_consortium_exits_nonzero(capsys, stub):
    from test_datasets import HIT, TAGS_OK
    stub({"SearchDatasets": {"data": {"results": [HIT]}},
          "SetProjectTagsDialogQuery": TAGS_OK})
    assert cli.main(["datasets", "--consortium", "Nope"]) == 1
    assert "Unknown consortium" in capsys.readouterr().err


def test_download_urls(capsys, stub):
    stub({"DownloadUrls": {"data": {"downloadUrls": {
        "annDataUrl": "https://example.org/a.h5ad", "seuratUrl": None,
        "isAnnDataUrlUpToDate": True, "__typename": "DownloadUrls"}}}})
    out = run(capsys, ["h5ad-url", TARGET])
    assert json.loads(out.out)["h5ad_url"] == "https://example.org/a.h5ad"


def test_errors_exit_nonzero_with_a_message(capsys, monkeypatch):
    assert cli.main(["degs", "nonsense"]) == 1
    assert "error: Cannot parse" in capsys.readouterr().err


def test_version(capsys):
    from cap_client import __version__
    with pytest.raises(SystemExit) as e:
        cli.main(["--version"])
    assert e.value.code == 0
    assert __version__ in capsys.readouterr().out


# --- cap degs with cell sets -----------------------------------------------

def cellset_handlers():
    """153 cells, matching the fixture's label counts. Cell type: 0-99 Tuft Cells,
    100-149 Tuft Progenitors, 150-152 Rare Cells. Tissue: 0-89 small intestine,
    90-149 colon, 150-152 unlabelled."""
    from conftest import SESSION_OK, de_payload, gene
    obs = list(range(153))
    vectors = {"hgca_celltype_v1": ["1"] * 100 + ["2"] * 50 + ["3"] * 3,
               "tissue": ["10"] * 90 + ["11"] * 60 + [None] * 3}

    def embedding(v):
        opts = v["options"]
        if opts["embedding"] == "__cap_probe__":
            return OBS_PROBE_ERROR
        name = opts["labelsets"]
        return {"data": {"datasetSession": {"embeddingData": {
            "obsIds": obs, "annotations": [{"name": name, "labelIds": vectors[name]}]}}}}

    def key_for(v):
        ids = v["options"]["selection"][0]["obsIdsSelection"]["obsIds"]
        return {"data": {"datasetSession": {"id": "s",
                "singleSelectionKey": f"key-{len(ids)}-{ids[0]}"}}}

    return {"CreateDatasetSession": SESSION_OK, "EmbeddingData": embedding,
            "Selection": key_for,
            "CustomDiff": {"data": {"datasetSession": {"id": "s",
                           "differentialExpressions": "diff"}}},
            "DEGenes": lambda v: de_payload([gene("Slc17a7", 4.2, 30.0)])}


def test_degs_cell_sets_json_golden(capsys, stub):
    client = stub(cellset_handlers())
    out = run(capsys, ["degs", TARGET,
                       "--where", "hgca_celltype_v1=Tuft Cells", "--where", "tissue=colon",
                       "--bg-where", "tissue=colon"])
    result = json.loads(out.out)
    golden("degs_cellset.json", result)
    # Tuft Cells & colon = 90..99; colon minus those = 100..149.
    custom, = [v for op, v in client.calls if op == "CustomDiff"]
    assert custom["options"] == {"currentSelectionKey": "key-10-90",
                                 "backgroundSelectionsKey": "key-50-100",
                                 "downsamplingAllowed": True, "randomSeed": 42}
    session, = [v for op, v in client.calls if op == "CreateDatasetSession"]
    registered = session["data"]["dataset"]["labelsets"]
    assert [ls["name"] for ls in registered] == ["hgca_celltype_v1", "tissue"]
    assert "10 cells in both sets were dropped" in out.err


def test_degs_cells_file_only_skips_label_vectors(capsys, stub, tmp_path):
    client = stub(cellset_handlers())
    f = tmp_path / "lasso.txt"
    f.write_text("3\n1\n2\n")
    out = run(capsys, ["degs", TARGET, "--cells", str(f)])
    result = json.loads(out.out)
    assert result["foreground"] == {"description": "cells from lasso.txt", "n_cells": 3,
                                    "where": [], "cells_file": str(f)}
    assert result["compared_to"] == "all other cells"
    assert "EmbeddingData" not in client.ops()


@pytest.mark.parametrize("argv, message", [
    (["--bg-where", "tissue=colon"], "need a foreground"),
    (["--where", "tissue=colon", "--vs", "Tuft Cells"], "--vs cannot be combined"),
    (["--where", "tissue=colon", "--only", "Tuft Cells"], "--only cannot be combined"),
    (["--where", "tissue=colon", "--on-demand", "never"], "--on-demand never cannot"),
    (["--where", "tissue"], "LABELSET=LABEL"),
])
def test_degs_cell_set_argument_errors(capsys, stub, argv, message):
    stub(cellset_handlers())
    assert cli.main(["degs", TARGET, *argv]) == 1
    assert message in capsys.readouterr().err


# --- superseded datasets ---------------------------------------------------

def newer_version():
    from test_datasets import HIT
    return {**HIT, "id": 3548, "project": {**HIT["project"], "id": 1070,
                                           "createdAt": "2026-10-16T00:00:00.000Z"}}


def superseded(handlers):
    """The catalogue holds a same-named newer version, and not 3400."""
    other = {**newer_version(), "id": 3546, "name": "Human Gut Cell Atlas (HGCA) v1 - Epithelial"}
    return {**handlers, "SearchDatasets": {"data": {"results": [other, newer_version()]}}}


@pytest.mark.parametrize("argv", [
    ["--only", "Tuft Progenitors", "--vs", "Tuft Cells"],
    ["--on-demand", "only"],
    ["--where", "tissue=colon"],
])
def test_superseded_dataset_fails_fast_for_on_demand_work(capsys, stub, argv):
    client = stub(superseded(cellset_handlers()))
    assert cli.main(["degs", TARGET, *argv]) == 1
    err = capsys.readouterr().err
    assert "not in CAP's current catalogue" in err
    assert "https://celltype.info/project/1070/dataset/3548" in err
    assert "dataset/3546" not in err, "only an exact name match is a replacement"
    assert {"CreateDatasetSession", "CustomDiff"}.isdisjoint(client.ops())


def test_superseded_dataset_narrows_auto_to_precomputed(capsys, stub):
    client = stub(superseded(base_handlers()))
    out = run(capsys, ["degs", TARGET])
    result = json.loads(out.out)
    assert [m["cell_type"] for m in result["missing"]] == ["Rare Cells"]
    assert result["fellback"] == []
    assert result["superseded_by"] == [{
        "dataset_id": "3548", "url": "https://celltype.info/project/1070/dataset/3548",
        "created_at": "2026-10-16T00:00:00.000Z"}]
    assert "CustomDiff" not in client.ops()
    assert "Falling back to precomputed DE only" in out.err


def test_never_mode_skips_the_currency_check(capsys, stub):
    client = stub(superseded(base_handlers()))
    run(capsys, ["degs", TARGET, "--only", "Tuft Cells", "--on-demand", "never"])
    assert "SearchDatasets" not in client.ops()


def test_current_dataset_found_by_name_costs_one_search(capsys, stub):
    client = stub(base_handlers())
    run(capsys, ["degs", TARGET, "--only", "Tuft Cells"])
    searches = [v for op, v in client.calls if op == "SearchDatasets"]
    assert len(searches) == 1


def test_currency_check_failure_only_warns(capsys, stub):
    from conftest import errors
    stub({**base_handlers(), "SearchDatasets": errors("catalogue down")})
    out = run(capsys, ["degs", TARGET, "--only", "Tuft Cells"])
    assert "could not check whether dataset 3400 is current" in out.err
    assert json.loads(out.out)["n_rows"] == 2
