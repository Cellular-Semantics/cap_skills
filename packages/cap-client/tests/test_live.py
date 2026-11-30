"""Smoke tests against the real celltype.info. Excluded from CI (-m 'not live').

These exist for one reason the offline suite cannot cover: CAP's persisted-query
safelist. A redeploy that changes the query bodies makes every call fail with
QUERY_NOT_IN_SAFELIST, and only a real request finds out.

    pytest -m live
"""
import pytest

from cap_client.datasets import consortium_tags, search_datasets
from cap_client.degs import fetch_degs
from cap_client.downloads import download_urls, resolve_h5ad_url
from cap_client.expression import detect_embedding, fetch_expression
from cap_client.labelsets import fetch_labelsets, select_labelset
from cap_client.session import create_session
from cap_client.targets import parse_target
from cap_client.transport import GraphQLClient

pytestmark = pytest.mark.live

# The Integrated Human Gut Cell Atlas: the best-evidenced slice of the CAP OLS
# report. The tuft-lineage review was written against 3400 (project 1030), since
# superseded by this version: CAP no longer computes on-demand DE for 3400.
TARGET = "https://celltype.info/project/1070/dataset/3548"
LABELSET = "hgca_celltype_v1"


@pytest.fixture(scope="module")
def dataset():
    project_id, dataset_id = parse_target(TARGET)
    labelsets = fetch_labelsets(project_id, dataset_id)
    return dataset_id, select_labelset(labelsets, LABELSET)


def test_labelset_is_reachable(dataset):
    _dataset_id, ls = dataset
    names = {lb["name"] for lb in ls["labels"]}
    assert {"Tuft Cells", "Tuft Progenitors"} <= names


def test_degs_paired_comparison_reproduces_the_review(dataset):
    """Tuft Progenitors vs Tuft Cells returns cell-cycle genes, not tuft genes.

    That is the finding in analysis/tuft_lineage_annotation_review.md (the
    CAP_reports_hacking repo): the progenitor claim rests on proliferation. The
    named markers there are MKI67 and TOP2A, but a logFC-ranked list favours
    restricted genes over abundant ones, so the assertion is against the
    proliferation programme rather than those two symbols.

    If the safelist or the paired-DE path breaks, this is where it shows.
    """
    dataset_id, ls = dataset
    client = GraphQLClient(min_interval=0.5, log=lambda m: None)
    r = fetch_degs(client, dataset_id, ls, only=["Tuft Progenitors"], vs="Tuft Cells",
                   limit=50)
    assert r["compared_to"] == "Tuft Cells"
    assert r["n_rows"] > 0
    assert {row["method"] for row in r["rows"]} == {"on-demand"}
    genes = {row["gene"] for row in r["rows"]}
    proliferation = {"MKI67", "TOP2A", "ASPM", "AURKB", "BIRC5", "CENPF", "CCNB1",
                     "UBE2C", "PLK1", "CDK1", "NUSAP1", "TYMS", "PCNA"}
    assert proliferation & genes, sorted(genes)[:20]


def test_expression_reproduces_stmn1_not_discriminating(dataset):
    """STMN1 is a curated marker of Tuft Progenitors that does not discriminate:
    ~54.5% of progenitors versus ~47.1% of tuft cells. IRAG2 does: ~97.9% vs low.

    Tolerances are wide because CAP may downsample; the point is the ordering and
    the order of magnitude, not the decimal.
    """
    dataset_id, ls = dataset
    client = GraphQLClient(min_interval=0.5, log=lambda m: None)
    session_id, cell_count = create_session(client, dataset_id, [ls])
    embedding, _cols = detect_embedding(client, dataset_id, session_id, ls["name"])
    r = fetch_expression(client, dataset_id, session_id, primary_labelset=ls,
                         group_labelsets=[], genes=["STMN1", "IRAG2"], embedding=embedding,
                         scale_max=float(cell_count),
                         cell_types=["Tuft Cells", "Tuft Progenitors"])
    pct = {(row["gene"], row["cell_type"]): row["pct_detected"] for row in r["rows"]}
    assert r["missing_genes"] == [], "IRAG2 is LRMP's current symbol and must resolve"
    assert pct[("STMN1", "Tuft Progenitors")] == pytest.approx(54.5, abs=8)
    assert pct[("STMN1", "Tuft Cells")] == pytest.approx(47.1, abs=8)
    assert pct[("IRAG2", "Tuft Cells")] > 85
    assert pct[("IRAG2", "Tuft Cells")] > pct[("STMN1", "Tuft Cells")]


def test_retired_symbol_does_not_resolve(dataset):
    """LRMP was retired in 2020. CAP matches the var index exactly, so a curated
    marker under its old symbol silently fails -- which is how this was found."""
    dataset_id, ls = dataset
    client = GraphQLClient(min_interval=0.5, log=lambda m: None)
    session_id, cell_count = create_session(client, dataset_id, [ls])
    embedding, _cols = detect_embedding(client, dataset_id, session_id, ls["name"])
    r = fetch_expression(client, dataset_id, session_id, primary_labelset=ls,
                         group_labelsets=[], genes=["IRAG2", "LRMP"], embedding=embedding,
                         scale_max=float(cell_count), cell_types=["Tuft Cells"])
    assert r["missing_genes"] == ["LRMP"]


def test_download_urls_query_is_still_safelisted(dataset):
    """This dataset exposes no annDataUrl -- many CAP datasets do not -- so the
    check is that the query itself still works, not that a URL comes back."""
    dataset_id, _ls = dataset
    urls = download_urls(GraphQLClient(log=lambda m: None), dataset_id)
    assert "annDataUrl" in urls and "isAnnDataUrlUpToDate" in urls


def test_resolve_h5ad_passes_through_a_plain_url():
    plain = "https://example.org/atlas.h5ad"
    assert resolve_h5ad_url(GraphQLClient(log=lambda m: None), plain) == plain


def test_dataset_search_is_still_safelisted():
    """The whole public catalogue. 127 datasets as of 2026-09-28; the assertion is
    loose because CAP adds datasets, but zero or a truncation would mean breakage."""
    rows = search_datasets(GraphQLClient(min_interval=0.5, log=lambda m: None))
    assert len(rows) > 100
    assert all(r["dataset_id"] and r["url"].startswith("https://celltype.info/") for r in rows)


def test_hca_filter_matches_the_known_set():
    """HCA-tagged datasets, including the current HGCA. 61 on 2026-09-28 (checked
    against an independent Playwright scrape of the search page); 45 on 2026-11-29,
    after re-published atlases replaced their old versions in the catalogue."""
    client = GraphQLClient(min_interval=0.5, log=lambda m: None)
    rows = search_datasets(client, consortium_tag_ids=["1"])
    assert len(rows) >= 40, len(rows)
    assert all("Human Cell Atlas" in r["consortium_tags"] for r in rows)
    assert TARGET.rsplit("/", 1)[-1] in {r["dataset_id"] for r in rows}


def test_labelsets_are_suppressed_in_the_default_search():
    """The payload guard: without the sentinel this response is ~2.4 MB."""
    import json as _json
    rows = search_datasets(GraphQLClient(min_interval=0.5, log=lambda m: None),
                           consortium_tag_ids=["1"])
    assert all("labelsets" not in r for r in rows)
    assert len(_json.dumps(rows)) < 200_000, "labelset suppression has stopped working"


def test_consortium_tags_resolve():
    tags = consortium_tags(GraphQLClient(min_interval=0.5, log=lambda m: None))
    assert any(t["title"] == "Human Cell Atlas" and t["id"] == "1" for t in tags)


def test_feedback_reads_filed_refinements():
    """Dataset 1242 carries five `refine` entries moving trabecular-meshwork
    labels off generic `fibroblast` onto the beam/JCT/Schlemm terms. It is the
    canonical example of feedback that exists but has not reached the label.

    Also pins the quirk that matters most when reading this data: a `refine`
    carries no score, so a label with a filed correction still reads 0/0/0.
    Never rank labels by score alone."""
    from cap_client.feedback import fetch_feedback, with_feedback

    labels = fetch_feedback("574", "1242")
    assert len(labels) > 400
    hits = with_feedback(labels)
    assert {lb["label"] for lb in hits} >= {"BeamA", "JCT", "Schlemm_Endothelium"}

    beam = next(lb for lb in hits if lb["label"] == "BeamA")
    assert beam["agree"] == beam["disagree"] == beam["idk"] == 0
    fb = beam["feedbacks"][0]
    assert fb["type"] == "refine"
    assert any(c["to"] == "beam A cell" for c in fb["changes"])
    assert fb["user"] and "email" not in fb["user"]



def test_cell_set_de_tissue_split():
    """#11's evidence: one WMB cluster split by dissection, hippocampal formation
    vs striatum. Both selections go as obsIdsSelection; filters intersect
    client-side. The genes are the surrounding tissue's (likely ambient RNA), so
    only the shape and the set sizes are asserted, not the biology."""
    from cap_client import cellsets
    from cap_client.degs import fetch_cellset_degs

    project_id, dataset_id = parse_target("https://celltype.info/project/803/dataset/2363")
    labelsets = fetch_labelsets(project_id, dataset_id)
    client = GraphQLClient(min_interval=0.5)
    fg_where = ["cluster=0497 HPF CR Glut_1", "tissue=hippocampal formation"]
    bg_where = ["cluster=0497 HPF CR Glut_1", "tissue=striatum"]
    register = cellsets.where_labelsets(labelsets, fg_where + bg_where)
    session_id, cell_count = create_session(client, dataset_id, register)
    embedding, _ = detect_embedding(client, dataset_id, session_id, register[0]["name"])
    vectors = cellsets.LabelVectors(client, dataset_id, session_id, embedding, cell_count)
    fg = cellsets.resolve(labelsets, fg_where, None, vectors)
    bg = cellsets.resolve(labelsets, bg_where, None, vectors)
    assert (len(fg["obs_ids"]), len(bg["obs_ids"])) == (1450, 323)

    r = fetch_cellset_degs(client, dataset_id, session_id, fg, bg, limit=20)
    assert r["n_rows"] > 0 and r["n_removed_from_background"] == 0
    assert {row["method"] for row in r["rows"]} == {"on-demand"}


def test_superseded_dataset_is_detected():
    """3400 is the old HGCA: its page loads, but it has left the catalogue and
    on-demand DE fails on it. The same-named current version is 3548."""
    from cap_client.currency import check_current, page_title
    from cap_client.transport import fetch_page

    client = GraphQLClient(min_interval=0.5)
    old = check_current(client, "3400", page_title(
        fetch_page("https://celltype.info/project/1030/dataset/3400")))
    assert old["current"] is False
    assert "3548" in {r["dataset_id"] for r in old["superseded_by"]}
    new = check_current(client, "3548", page_title(fetch_page(TARGET)))
    assert new["current"] is True
