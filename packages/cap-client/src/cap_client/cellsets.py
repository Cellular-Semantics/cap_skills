"""Cell sets: arbitrary groups of cells, named by obs id.

CAP identifies a cell by an integer obs id -- its row position in the dataset,
the same id `cap expression --per-cell` writes as `obs_id`. A cell set is a set
of those ids, built from either or both of:

  a file   one obs id per line, or a CSV/TSV with an `obs_id` column
  filters  LABELSET=LABEL, e.g. `tissue=hippocampal formation`

Everything given for one set is INTERSECTED: two filters mean cells carrying
both labels, a file plus a filter means the file's cells that carry the label.

The intersection has to happen here, client-side. Sending CAP two
`labelIdSelection`s in one selection gives their UNION, not their intersection
(checked by comparing singleSelectionKey values against the obs-id sets). So
filters are resolved to obs ids locally, from the per-cell label vectors the
embedding view returns, and the result is sent as one `obsIdsSelection`.
`obsIdsSelection` of every cell in a label gives the same key as
`labelIdSelection` of that label, so nothing is lost by going via ids.
"""
from __future__ import annotations

import csv
import io
import pathlib

from .errors import CapError
from .expression import embedding_call
from .labelsets import find_label, select_labelset
from .transport import first_error


def parse_where(spec: str) -> tuple[str, str]:
    """`LABELSET=LABEL` -> (labelset, label). Splits on the first `=` only."""
    name, sep, value = spec.partition("=")
    name, value = name.strip(), value.strip()
    if not sep or not name or not value:
        raise CapError(f"--where/--bg-where expects LABELSET=LABEL, got {spec!r}")
    return name, value


def read_cell_file(path: str) -> list[int]:
    """Obs ids from a file: one per line, or a CSV/TSV with an `obs_id` column.

    Blank lines and lines starting with `#` are skipped in the one-per-line form.
    Duplicates are kept here and collapsed by the caller.
    """
    p = pathlib.Path(path)
    try:
        text = p.read_text()
    except OSError as e:
        raise CapError(f"Could not read cell file {path}: {e}") from e

    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        raise CapError(f"Cell file {path} has no obs ids in it.")

    first = lines[0]
    if "," in first or "\t" in first:
        dialect = "excel-tab" if "\t" in first else "excel"
        reader = csv.DictReader(io.StringIO("\n".join(lines)), dialect=dialect)
        if "obs_id" not in (reader.fieldnames or []):
            raise CapError(f"Cell file {path} looks tabular but has no `obs_id` column "
                           f"(columns: {', '.join(reader.fieldnames or [])}).")
        raw = [row["obs_id"] for row in reader]
    else:
        raw = [ln.strip() for ln in lines]

    ids = []
    for i, v in enumerate(raw):
        try:
            n = int(v)
        except (TypeError, ValueError):
            raise CapError(f"Cell file {path}: {v!r} is not an integer obs id. CAP "
                           "identifies cells by integer row position (the `obs_id` "
                           "`cap expression --per-cell` writes), not by barcode.") from None
        if n < 0:
            raise CapError(f"Cell file {path}: negative obs id {n} (entry {i + 1}).")
        ids.append(n)
    return ids


def where_labelsets(labelsets: dict[str, dict], specs: list[str]) -> list[dict]:
    """The labelsets named by a list of filters, de-duplicated, in first-use order."""
    out, seen = [], set()
    for spec in specs:
        name, _ = parse_where(spec)
        ls = select_labelset(labelsets, name)
        if not ls.get("labels"):
            raise CapError(f"Labelset '{name}' has no labels to filter on.")
        if ls["id"] not in seen:
            seen.add(ls["id"])
            out.append(ls)
    return out


class LabelVectors:
    """Per-cell label ids for a labelset, fetched once and reused.

    One EmbeddingData call per labelset, no gene. `scale_max` must be at least
    the dataset's cell count or CAP downsamples and some cells are missing from
    the vector -- which would silently shrink every set built from it.
    """

    def __init__(self, client, dataset_id, session_id, embedding, cell_count, log=lambda m: None):
        self.client, self.dataset_id, self.session_id = client, dataset_id, session_id
        self.embedding, self.cell_count, self.log = embedding, cell_count, log
        self._cache: dict[str, dict[str, set[int]]] = {}

    def cells_by_label(self, labelset_name: str) -> dict[str, set[int]]:
        if labelset_name not in self._cache:
            r = embedding_call(self.client, self.dataset_id, self.session_id, self.embedding,
                               None, labelset_name, self.cell_count)
            err = first_error(r, limit=200)
            if err:
                raise CapError(f"Could not fetch cells for labelset '{labelset_name}': {err}")
            d = r["data"]["datasetSession"]["embeddingData"]
            obs = d.get("obsIds") or []
            if len(obs) < self.cell_count:
                raise CapError(f"CAP returned {len(obs)} of {self.cell_count} cells for "
                               f"'{labelset_name}' (downsampled?); refusing to build a cell "
                               "set from a partial vector.")
            lids = next(a["labelIds"] for a in d["annotations"] if a["name"] == labelset_name)
            groups: dict[str, set[int]] = {}
            for o, lid in zip(obs, lids, strict=True):
                groups.setdefault(str(lid), set()).add(int(o))
            self._cache[labelset_name] = groups
            self.log(f"  cells by label: {labelset_name} ({len(obs)} cells)")
        return self._cache[labelset_name]


def resolve(labelsets: dict[str, dict], wheres: list[str] | None, cells_file: str | None,
            vectors: LabelVectors | None) -> dict:
    """Build one cell set. Returns {description, where, cells_file, obs_ids}.

    `obs_ids` is sorted and de-duplicated. Raises if the set comes out empty,
    naming which criterion emptied it.
    """
    wheres = wheres or []
    if not wheres and not cells_file:
        raise CapError("A cell set needs --cells and/or --where.")

    current: set[int] | None = None
    parts = []
    if cells_file:
        current = set(read_cell_file(cells_file))
        parts.append(f"cells from {pathlib.Path(cells_file).name}")

    for spec in wheres:
        name, value = parse_where(spec)
        ls = select_labelset(labelsets, name)
        lb = find_label(ls, value)
        if vectors is None:  # pragma: no cover - caller error
            raise CapError("Filters need per-cell label vectors.")
        members = vectors.cells_by_label(ls["name"]).get(str(lb["id"]), set())
        current = set(members) if current is None else current & members
        parts.append(f"{name}={value}")
        if not current:
            raise CapError(f"Cell set is empty after {' & '.join(parts)}.")

    if not current:
        raise CapError(f"Cell set is empty: {' & '.join(parts)}.")
    return {"description": " & ".join(parts), "where": list(wheres),
            "cells_file": cells_file, "obs_ids": sorted(current)}
