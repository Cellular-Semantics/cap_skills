---
name: cap-degs
description: Pull CAP-computed differential expression (marker genes with logFC, score, p-value) per cell type from a celltype.info dataset, or between arbitrary sets of cells (a cell type within one tissue, against a region-matched background, a lasso selection), via CAP's public GraphQL endpoint. No browser, no authentication, and no h5ad download — the DE is computed server-side and fetched as JSON. Use when you need marker-gene evidence for the cell types in a CAP-hosted atlas.
---

# cap-degs

Fetch the differential expression CAP has computed for each cell type in a
labelset, or have it computed on demand — including between arbitrary cell sets.
Seconds, not a 476 MB download.

## When to invoke

- "get the DEGs / marker genes for the cell types in this CAP dataset"
- "what genes distinguish \<cell type\> in \<celltype.info URL\>"
- "pull differential expression from CAP for \<atlas\>"
- gathering marker-gene evidence for a CAS build from a CAP-hosted atlas
- "compare \<cell type\> in \<tissue A\> with the same cell type in \<tissue B\>"
- "\<cell type\> against the other cells from the same dissection"

**Not** for per-cell annotations (cell type assignments, ontology term ids,
curator rationale) — those live in the h5ad `obs` table; use `remote-h5ad-obs`, in the
[atlas-skills](https://github.com/Cellular-Semantics/atlas-skills) plugin.
**Not** for "is this gene expressed here?" — a DE list is ranked, so absence from
it is ambiguous; use `cap-gene-expression`.

## Command

```sh
uvx --from "git+https://github.com/Cellular-Semantics/cap_skills@pkg-cap-client--v0.5.0#subdirectory=packages/cap-client" \
    cap degs <cap-dataset-url> [options]
```

Define it once per shell as a **function**, not a variable — `CAP="uvx …"; $CAP degs`
does not work in zsh, because the string is not re-split into words:

```sh
cap() { uvx --from "git+https://github.com/Cellular-Semantics/cap_skills@pkg-cap-client--v0.5.0#subdirectory=packages/cap-client" cap "$@"; }
```


Needs `uv` and, on first run, network access to GitHub. Expects `cap-client`
0.5.0 or later (`cap --version`).

The full dataset URL is required (not a bare id): the labelset structure is read
from the dataset page. `cap-datasets` finds one if you have a name rather than a URL. Start with `cap labelsets <url>` when unsure which
annotation level you want.

**Use the current version of the dataset.** When an atlas is re-published, CAP
gives it a new project and dataset id. The old page still loads and its
precomputed DE still answers, but on-demand DE fails on it — so `--vs`, cell
sets and most cell types of a large labelset are unavailable. A URL from a paper,
an old report or an earlier session may well be an old version. `cap degs` checks
the catalogue before any on-demand work: on a superseded dataset, `--vs`, cell
sets and `--on-demand only` stop with the URL of the current version, and the
default `--on-demand auto` drops to precomputed only, with `superseded_by` in the
output. Rerun against the URL it gives rather than accepting the reduced result.
(Example: HGCA `project/1030/dataset/3400` is superseded by
`project/1070/dataset/3548`.)

**Options that change the answer, not just the volume:**

- `--labelset NAME` — default: the `cell-labels` labelset with the most labels,
  usually the finest level.
- `--vs CELL_TYPE` — compare against a named cell type instead of against all
  other cells. **This is the flag for sibling subtypes.** Run it in both
  directions: genes shared by the two populations cancel out, so each direction
  shows only what is specific to that side.
- `--sort-by {log_fold_change,score,p_value}` — default `log_fold_change`. See
  "Sorting" below; the two answer different questions.
- `--on-demand {auto,only,never}` — how to treat cell types CAP has no
  precomputed DE for. `auto` (default) computes them individually.
- `--only CELL_TYPE` — repeatable. **Use this for a cheap test run before
  pulling a whole labelset.**
- `--limit N` (200), `--max-pvalue P` (0.01), `--seed N` (42, what the web UI
  uses — changing it changes the results), `--delay SECONDS` (0.5).
- `--csv FILE` — also write the rows as CSV, for the record.

A labelset with a single label (e.g. `class` on a one-class dataset) has nothing
in the dataset to compare against, and `cap degs` says so rather than passing on
CAP's misleading `Cannot return null for non-nullable field` error. Use a finer
labelset, or compare slices of it as cell sets (`--where tissue=A --bg-where
tissue=B`). CAP computes DE within one dataset only: "against the rest of the
atlas" is not possible when the atlas is split across datasets, as WMB is.

## Cell sets: DE between arbitrary groups of cells

Instead of the labels of one labelset, give a foreground and optionally a
background as cell sets:

- `--where LABELSET=LABEL` / `--bg-where LABELSET=LABEL` — repeatable filters on
  any labelset, including metadata ones like `tissue` or `donor_id`.
- `--cells FILE` / `--bg-cells FILE` — obs ids, one per line, or a CSV/TSV with
  an `obs_id` column. These are CAP's **integer** obs ids (row positions), the
  same ones `cap expression --per-cell` writes — not barcodes.

Everything given for one side is **intersected**. With no background the
foreground is compared against all other cells. Cells in both sets are dropped
from the background, so "this cluster vs the rest of its dissection" is just:

```sh
# a cluster in one dissection vs the same cluster in another
cap degs <url> --where "cluster=0497 HPF CR Glut_1" --where "tissue=hippocampal formation" \
               --bg-where "cluster=0497 HPF CR Glut_1" --bg-where "tissue=striatum"
# a cluster vs other cells from its own dissection
cap degs <url> --where "cluster=0497 HPF CR Glut_1" --where "tissue=hippocampal formation" \
               --bg-where "tissue=hippocampal formation"
```

Always on-demand, so `--only`, `--vs` and `--on-demand never` do not combine with
it. Cost: one embedding call per filtered labelset, then three DE calls in total.
Run both directions for a tissue split, as with `--vs`.

**Tissue-split DE often detects contamination, not regional subtypes.** The
hippocampal-vs-striatal split above returns mostly the *surrounding tissue's*
genes — Slc17a7, Ddn, Cck on the hippocampal side — which is what ambient RNA or
doublets look like. Before reporting a regional subtype, check whether the genes
are markers of the neighbouring cell types in that dissection; if they are, say
that the split is probably contamination.

**Do not try to intersect with CAP's own label selections.** Two labels in one
CAP selection give the **union** of their cells, not the intersection — and the
website's tissue picker probably behaves the same way. That is why `--where` is
resolved to obs ids client-side. Going via ids is exact: the obs ids of every cell
in a label give the same selection as the label itself.

## Output

JSON on stdout; progress on stderr. One row per (cell type, gene):

```json
{"cell_type": "Paneth Cells", "n_cells": 468, "gene": "DEFA6",
 "logFC": 13.09, "score": 26.65, "pValue": 0.0,
 "method": "on-demand", "compared_to": "all other cells"}
```

`method` records which path produced the row; `compared_to` records the
comparator. Also in the payload: `fellback` (labels that had no precomputed DE)
and `missing` (labels that produced nothing, with the server's reason).
`cell_types_requested` and `cell_types_done` are **counts**, while `fellback` and
`missing` are **lists** of `{cell_type, n_cells[, error]}`. `mode` is `labelset`
or `cell-set`; in cell-set mode `labelset` is null, `cell_type` on each row is the
foreground's description (e.g. `cluster=X & tissue=Y`), and `foreground`,
`background` and `n_removed_from_background` describe the sets.

The full shape, with what each field does and does not mean, is declared in
[schemas/cap-degs-output.schema.json](schemas/cap-degs-output.schema.json).

**Never rank or threshold logFC across `method` values.** On-demand reports up to
~30 where precomputed tops out near 9. Filter on `method` first.

## Interpreting the result

**vs-rest DE describes lineage, not discriminating markers.** The default
comparator answers a different question than a curator did. Curated marker genes
are chosen to separate a subtype from its *siblings*; vs-rest DE returns what
separates it from the whole atlas, which is lineage identity. Between two members
of one lineage it returns what they *share* — which reads as evidence the two
labels are interchangeable when it is nothing of the kind. Use vs-rest to confirm
a label sits in the right family; use `--vs` to adjudicate between siblings, and
do not treat a curated marker's absence from a vs-rest top-N as evidence against
the annotation.

**Verify the comparator's identity before trusting a paired comparison.** A
`--vs` result is only as meaningful as the label you compared against. In the
HGCA gut atlas `Smooth Muscle Cells (SMC)` is *visceral* muscle, so it cannot
test a pericyte-vs-vascular-SMC question — and produced a confidently wrong
answer when used that way. Check what the comparator actually is, with the same
rigour as the label under test.

**Absence from a DE list is not absence of expression.** The list is ranked and
truncated. Confirm with `cap-gene-expression`'s `pct_detected` before concluding
a marker is missing. A gene shared with the comparator vanishes from both sides
of a paired comparison while being expressed in 60-97% of both populations.

**Near-ceiling logFC (~26-30) is an artefact.** In sibling comparisons the top of
the logFC ranking is often a block at ~26-29 followed by a sharp discontinuity
down to ~10 — very-low-expression genes with unstable fold changes and
correspondingly weak `score`. Read the tier below the discontinuity, and
cross-check with `score`.

**A curated marker that fails to discriminate is a finding, not a bad query.**
Report it.

**In a sibling comparison the ranking can change the biology, not just the
order.** Tuft Progenitors vs Tuft Cells returns, by `log_fold_change`, a
cell-cycle tier — CHEK1, CDCA3, AURKB, CKAP2L, E2F1, RAD51, CDC6, NEK2 — and by
`score`, a secretory/absorptive one — TSPAN8, PHGR1, PIGR, AGR2, KRT19, FABP1.
Both are true of the same comparison and they support different readings of the
label: the first supports the *progenitor* claim, the second places the
population in the epithelial hierarchy. Run both before concluding what separates
two siblings, and say which ranking a reported gene list came from.

## Sorting: logFC vs score

Neither is universally better.

For a transcriptionally distinctive lineage, `score` is cleaner. Paneth Cells by
logFC lead with KLK12, KLK11, FZD9, CABP7, CCL24 (canonical markers only from
rank 9); by `score` they lead DEFA6, DEFA5, REG3A, PLA2G2A, LYZ, ITLN2, REG1A,
TFF3 — textbook, in order.

For a subtype inside a larger lineage, `score` is actively misleading and **logFC
is what recovers curated markers**. Against a whole-atlas background `score`
rewards genes that are abundant across the parent lineage. Measured against the
HGCA curators' own marker lists:

| label | by `score` | by `log_fold_change` |
|---|---|---|
| Homeostatic Macrophages | FOLR2 not in top 40 | FOLR2 #38 |
| Contractile Pericytes | ACTA2 #2, RERGL #24, NTRK2 missed | RERGL #28, ACTA2 #33, NTRK2 #35 |
| Tuft Progenitors | POU2F3 and STMN1 both missed | POU2F3 #9 |

By `score`, Homeostatic Macrophages return C1QA/B/C, HLA-DRA, MS4A6A, AIF1 — a
correct but generic pan-macrophage signature that would fit any of the six
macrophage labels in that atlas.

## Known limitations

**Precomputed DE covers only the 10 largest labels of a labelset.** For every
other label the server raises rather than returning an empty list
(`ParquetService.setup_gene_list() missing 1 required positional argument`).
CAP's own heatmap omits the same groups. It is a flat 10, not a proportion:
across all 16 WMB datasets (project 803), class had 26/26 labels covered,
subclass 121/334, supertype 152/1,195 and cluster 160/5,313 (full class coverage
just reflects no class labelset there having more than 10 labels). The HGCA gut
atlas had 10/94.

`--on-demand auto` handles this; the result reports which labels took that path.
Budget for it: each fallback costs three requests, so on-demand DE for every WMB
cluster would be about 15,000 requests. Pull subclass level in bulk, and compute
clusters on demand only for the ones you need (`--only`).
Very small populations can still fail entirely — check `missing`. On the gut atlas
Eosinophils (16 cells) and Interstitial Cells of Cajal (13 cells) are the ones to
watch.

## Be gentle with the endpoint

Requests are serial and paced inside the client; 429s and 5xx are retried with
backoff honouring `Retry-After`. **Do not parallelise** — this is an
unauthenticated public API, and the on-demand path costs three requests per cell
type. A 94-label labelset is ~280 requests; budget a few minutes and test with
`--only` first.

No auth is sent and none is needed. If a dataset requires login the page fetch or
session creation fails; report that rather than attempting auth.

## When it breaks

`CustomDiff: 'NoneType' object has no attribute 'n_rows'` means CAP will not
compute on demand for that dataset. The usual cause is a superseded version
(above), which `cap degs` normally catches first; if the catalogue check could
not run, find the current version with `cap datasets --name "<dataset name>"`.
If the dataset is current and it still fails, report it, and fall back to
precomputed DE (`--on-demand never`) where that covers the labels you need.

`QUERY_NOT_IN_SAFELIST` means CAP redeployed and the persisted query bodies no
longer match. Regenerate them:

```sh
cap recover-queries
```

It validates its own transform against two known-good queries first and refuses
to emit anything if that check fails, in which case re-capture from browser
devtools (Network → graphql → request payload). Either way the fix is a change to
`cap-client`, not to this skill: open an issue or a PR against
`packages/cap-client/src/cap_client/queries.py`. `cap introspect <TypeName>`
dumps an input shape — introspection is enabled — rather than guessing.

## Verified against

Most of the checks below were made against dataset versions since superseded
(3016 by `project/1089/dataset/3606`, 3400 by `project/1070/dataset/3548`); the
findings stand, but rerun on the current version before quoting numbers. On 3546
(HGCA epithelial, current) Paneth Cells on demand returns DEFA5, DEFA6, REG3A,
ITLN2; the live tests run against 3548.

- `project/934/dataset/3016` (Human Adipose Tissue Atlas v1.0, Lymphoid cells):
  10/13 cell types, 2000 rows at `--limit 200`, ~8 s. B cells → PAX5, NIBAN3,
  COL19A1, CD22, BANK1; Treg → FOXP3, FANK1, LAYN, CTLA4. Matches the UI's
  "Top 3 genes in each group" heatmap. Same dataset `--labelset lvl2_cell_types`:
  2/2. `project/934/dataset/3012`: 5/5.
- `project/1030/dataset/3400` (HGCA gut v1), `--labelset hgca_celltype_v1`, 94
  labels. `--only "Paneth Cells"` (468 cells, no precomputed DE) returns all seven
  canonical Paneth markers within the top 15 by logFC.
- Cross-check across paths: Plasma Cells via `--on-demand only` returns JCHAIN,
  MZB1, DERL3 — the same leading markers as precomputed, at different magnitudes
  (JCHAIN 11.1 vs 9.4). The methods agree on gene identity, not on logFC scale.
- `--vs`: Contractile Pericytes vs Smooth Muscle Cells (SMC), both directions.
  The pericyte side returns RERGL, NOTCH3, NTRK2 and no SMC genes; the SMC side
  DES, CHRM3, TACR2, GREM1/2 and no pericyte genes. The shared contractile module
  (MYH11, MYOCD, ACTA2, TAGLN) cancels out and appears on neither side — expected,
  and the reason the flag exists.
- Cell sets: `project/803/dataset/2363`, cluster 0497 HPF CR Glut_1 in
  hippocampal formation (1,450 cells) vs striatum (323 cells), matching the
  counts found by hand in
  [cap_skills#11](https://github.com/Cellular-Semantics/cap_skills/issues/11). Hippocampal side: Pmepa1, Slc17a7, Fibin, Cck,
  Ddn — surrounding-tissue genes, as warned above. Covered by a live test.
- `--labelset class` on 2363 (one class) gives the plain single-label error.
- Tuft Progenitors vs Tuft Cells returns the proliferation programme (ASPM, AURKB,
  BIRC5 …), covered by a live test in `packages/cap-client/tests/test_live.py`.
