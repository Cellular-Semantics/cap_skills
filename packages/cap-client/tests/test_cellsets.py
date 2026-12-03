import pytest

from cap_client import cellsets
from cap_client.degs import fetch_cellset_degs
from cap_client.errors import CapError
from conftest import LABELSETS, SESSION_OK, FakeClient, de_payload, errors, gene

# Six cells. Cell type and tissue per obs id:
#   0 Tuft Cells        small intestine
#   1 Tuft Cells        colon
#   2 Tuft Progenitors  small intestine
#   3 Tuft Progenitors  colon
#   4 Rare Cells        small intestine
#   5 Tuft Cells        small intestine
OBS = [0, 1, 2, 3, 4, 5]
CELL_TYPE = ["1", "1", "2", "2", "3", "1"]
TISSUE = ["10", "11", "10", "11", "10", "10"]


def embedding(variables):
    name = variables["options"]["labelsets"]
    lids = {"hgca_celltype_v1": CELL_TYPE, "tissue": TISSUE}[name]
    return {"data": {"datasetSession": {"embeddingData": {
        "obsIds": OBS, "annotations": [{"name": name, "labelIds": lids}]}}}}


def vectors(client=None, cell_count=6):
    client = client or FakeClient({"EmbeddingData": embedding})
    return cellsets.LabelVectors(client, "3400", "s", "umap", cell_count)


# --- parsing ---------------------------------------------------------------

def test_parse_where_splits_on_the_first_equals_only():
    assert cellsets.parse_where("cluster=A=B") == ("cluster", "A=B")
    assert cellsets.parse_where(" tissue = colon ") == ("tissue", "colon")


@pytest.mark.parametrize("bad", ["tissue", "=colon", "tissue="])
def test_parse_where_rejects_malformed(bad):
    with pytest.raises(CapError, match="LABELSET=LABEL"):
        cellsets.parse_where(bad)


def test_cell_file_one_per_line(tmp_path):
    f = tmp_path / "cells.txt"
    f.write_text("# a comment\n3\n\n1\n3\n")
    assert cellsets.read_cell_file(str(f)) == [3, 1, 3]


def test_cell_file_csv_with_obs_id_column(tmp_path):
    f = tmp_path / "per_cell.csv"
    f.write_text("obs_id,cell_type,gene,value\n4,Rare Cells,X,1.0\n2,Tuft Progenitors,X,0\n")
    assert cellsets.read_cell_file(str(f)) == [4, 2]


def test_cell_file_tsv(tmp_path):
    f = tmp_path / "cells.tsv"
    f.write_text("cell_type\tobs_id\nA\t7\n")
    assert cellsets.read_cell_file(str(f)) == [7]


def test_cell_file_csv_without_obs_id_column(tmp_path):
    f = tmp_path / "cells.csv"
    f.write_text("cell_id,x\nAAAC-1,1\n")
    with pytest.raises(CapError, match="no `obs_id` column"):
        cellsets.read_cell_file(str(f))


def test_cell_file_rejects_barcodes(tmp_path):
    f = tmp_path / "cells.txt"
    f.write_text("AAACCTGAGAAGGCCT-1\n")
    with pytest.raises(CapError, match="not an integer obs id"):
        cellsets.read_cell_file(str(f))


def test_cell_file_rejects_negative_ids(tmp_path):
    f = tmp_path / "cells.txt"
    f.write_text("1\n-2\n")
    with pytest.raises(CapError, match="negative obs id"):
        cellsets.read_cell_file(str(f))


def test_cell_file_empty_or_missing(tmp_path):
    f = tmp_path / "cells.txt"
    f.write_text("# nothing\n\n")
    with pytest.raises(CapError, match="no obs ids"):
        cellsets.read_cell_file(str(f))
    with pytest.raises(CapError, match="Could not read"):
        cellsets.read_cell_file(str(tmp_path / "absent.txt"))


# --- resolving -------------------------------------------------------------

def test_filters_intersect_not_union():
    cs = cellsets.resolve(LABELSETS, ["hgca_celltype_v1=Tuft Cells", "tissue=small intestine"],
                          None, vectors())
    assert cs["obs_ids"] == [0, 5], "Tuft Cells AND small intestine; never the union"
    assert cs["description"] == "hgca_celltype_v1=Tuft Cells & tissue=small intestine"


def test_file_and_filter_intersect(tmp_path):
    f = tmp_path / "cells.txt"
    f.write_text("0\n1\n2\n")
    cs = cellsets.resolve(LABELSETS, ["tissue=colon"], str(f), vectors())
    assert cs["obs_ids"] == [1]
    assert cs["description"] == "cells from cells.txt & tissue=colon"
    assert cs["cells_file"] == str(f)


def test_file_only_needs_no_label_vectors(tmp_path):
    f = tmp_path / "cells.txt"
    f.write_text("5\n2\n2\n")
    cs = cellsets.resolve(LABELSETS, None, str(f), None)
    assert cs["obs_ids"] == [2, 5], "sorted and de-duplicated"


def test_label_vectors_are_fetched_once_per_labelset():
    client = FakeClient({"EmbeddingData": embedding})
    v = vectors(client)
    cellsets.resolve(LABELSETS, ["tissue=colon"], None, v)
    cellsets.resolve(LABELSETS, ["tissue=small intestine", "hgca_celltype_v1=Rare Cells"],
                     None, v)
    assert [c[1]["options"]["labelsets"] for c in client.calls] == ["tissue",
                                                                     "hgca_celltype_v1"]
    assert all("selectionGene" not in c[1]["options"] for c in client.calls)
    assert all(c[1]["options"]["scaleMaxPlan"] == 6.0 for c in client.calls)


def test_empty_intersection_names_the_filters():
    with pytest.raises(CapError, match=r"empty after .*Rare Cells & tissue=colon"):
        cellsets.resolve(LABELSETS, ["hgca_celltype_v1=Rare Cells", "tissue=colon"],
                         None, vectors())


def test_unknown_labelset_and_label():
    with pytest.raises(CapError, match="No labelset named 'region'"):
        cellsets.resolve(LABELSETS, ["region=colon"], None, vectors())
    with pytest.raises(CapError, match="No cell type named 'liver'"):
        cellsets.resolve(LABELSETS, ["tissue=liver"], None, vectors())


def test_needs_some_criterion():
    with pytest.raises(CapError, match="needs --cells and/or --where"):
        cellsets.resolve(LABELSETS, [], None, None)


def test_refuses_a_downsampled_vector():
    with pytest.raises(CapError, match="6 of 10 cells"):
        cellsets.resolve(LABELSETS, ["tissue=colon"], None, vectors(cell_count=10))


def test_embedding_error_is_fatal():
    v = vectors(FakeClient({"EmbeddingData": errors("no such embedding")}))
    with pytest.raises(CapError, match="Could not fetch cells for labelset 'tissue'"):
        cellsets.resolve(LABELSETS, ["tissue=colon"], None, v)


def test_where_labelsets_dedupes_and_rejects_empty():
    got = cellsets.where_labelsets(LABELSETS, ["tissue=colon", "tissue=small intestine",
                                               "hgca_celltype_v1=Rare Cells"])
    assert [ls["name"] for ls in got] == ["tissue", "hgca_celltype_v1"]
    empty = {**LABELSETS, "79": {"id": "79", "name": "donor", "mode": "unused", "labels": []}}
    with pytest.raises(CapError, match="no labels"):
        cellsets.where_labelsets(empty, ["donor=D1"])


# --- DE between cell sets --------------------------------------------------

def cs(ids, description="fg", where=None, cells_file=None):
    return {"description": description, "obs_ids": ids, "where": where or [],
            "cells_file": cells_file}


def de_client(**over):
    def key_for(v):
        ids = v["options"]["selection"][0]["obsIdsSelection"]["obsIds"]
        return {"data": {"datasetSession": {"id": "s",
                "singleSelectionKey": "key-" + ",".join(map(str, ids))}}}

    h = {"CreateDatasetSession": SESSION_OK, "Selection": key_for,
         "CustomDiff": {"data": {"datasetSession": {"id": "s",
                        "differentialExpressions": "diff"}}},
         "DEGenes": lambda v: de_payload([gene("Slc17a7", 4.2, 30.0)])}
    h.update(over)
    return FakeClient(h)


def test_cellset_vs_rest_sends_no_background():
    client = de_client()
    r = fetch_cellset_degs(client, "3400", "s", cs([0, 5], "Tuft in SI"))
    custom, = [v for op, v in client.calls if op == "CustomDiff"]
    assert custom["options"]["currentSelectionKey"] == "key-0,5"
    assert "backgroundSelectionsKey" not in custom["options"]
    assert r["mode"] == "cell-set" and r["background"] is None
    assert r["compared_to"] == "all other cells"
    assert r["rows"] == [{"cell_type": "Tuft in SI", "n_cells": 2, "gene": "Slc17a7",
                          "logFC": 4.2, "score": 30.0, "pValue": 0.001,
                          "method": "on-demand", "compared_to": "all other cells"}]
    assert next(v["options"]["selectionNames"]
                                 for op, v in client.calls if op == "DEGenes") == ["selection"]


def test_cellset_background_drops_foreground_cells():
    client = de_client()
    r = fetch_cellset_degs(client, "3400", "s", cs([0, 5], "fg"),
                           cs([0, 2, 4, 5], "tissue=small intestine",
                              where=["tissue=small intestine"]))
    custom, = [v for op, v in client.calls if op == "CustomDiff"]
    assert custom["options"]["backgroundSelectionsKey"] == "key-2,4"
    assert r["n_removed_from_background"] == 2
    assert r["background"] == {"description": "tissue=small intestine", "n_cells": 2,
                               "where": ["tissue=small intestine"], "cells_file": None}
    assert r["foreground"]["n_cells"] == 2
    assert r["compared_to"] == "tissue=small intestine"


def test_cellset_background_entirely_inside_foreground():
    with pytest.raises(CapError, match="Background is empty"):
        fetch_cellset_degs(de_client(), "3400", "s", cs([0, 5]), cs([5], "bg"))


def test_cellset_de_failures_are_fatal():
    with pytest.raises(CapError, match="foreground selection"):
        fetch_cellset_degs(de_client(Selection=errors("bad ids")), "3400", "s", cs([0]))
    with pytest.raises(CapError, match="On-demand DE failed: CustomDiff"):
        fetch_cellset_degs(de_client(CustomDiff=errors("n_rows")), "3400", "s", cs([0]))
