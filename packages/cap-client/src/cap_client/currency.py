"""Is this dataset the current version on CAP?

When a dataset is re-published CAP gives the new version a new project and
dataset id. The old page stays up and its precomputed DE still answers, but
on-demand DE fails with `CustomDiff: 'NoneType' object has no attribute
'n_rows'`: the server no longer holds the data it would compute from. Seen on
HGCA 3400 (superseded by 3544-3548) and adipose 3016 (superseded by 3606).

The sign of a superseded dataset is that it is missing from CAP's public
catalogue (`lookupDatasets`) while its page still loads. The new version keeps
the dataset's name, so the name read from the page's <title> finds it.
"""
from __future__ import annotations

import html as htmllib
import re

from .datasets import search_datasets

_TITLE = re.compile(r"<title>(.*?)</title>", re.S | re.I)
_SUFFIX = re.compile(r"\s*\|\s*CAP\s*$")

#: Larger than the public catalogue (135 datasets, November 2026), so one page
#: covers it.
CATALOGUE_LIMIT = 1000


def page_title(page: str) -> str | None:
    """The dataset name from a dataset page's <title>, minus the ` | CAP` suffix."""
    m = _TITLE.search(page)
    if not m:
        return None
    title = _SUFFIX.sub("", htmllib.unescape(m.group(1)).strip())
    return title or None


def check_current(client, dataset_id: str, title: str | None) -> dict:
    """Returns {current, title, superseded_by}.

    `superseded_by` lists catalogue datasets with exactly the same name, newest
    first; empty when current or when no same-named dataset exists. Searches by
    name first (small response); only when that misses does it read the whole
    catalogue before declaring the dataset superseded, so a name the search
    matches oddly cannot produce a false alarm.
    """
    by_name = search_datasets(client, name=title, limit=200) if title else []
    if any(r["dataset_id"] == str(dataset_id) for r in by_name):
        return {"current": True, "title": title, "superseded_by": []}

    everything = search_datasets(client, limit=CATALOGUE_LIMIT)
    if any(r["dataset_id"] == str(dataset_id) for r in everything):
        return {"current": True, "title": title, "superseded_by": []}

    same = [r for r in by_name if title and r["dataset_name"] == title]
    same.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return {"current": False, "title": title,
            "superseded_by": [{"dataset_id": r["dataset_id"], "url": r["url"],
                               "created_at": r.get("created_at")} for r in same]}


def superseded_message(dataset_id: str, status: dict) -> str:
    name = f" ('{status['title']}')" if status.get("title") else ""
    msg = (f"Dataset {dataset_id}{name} is not in CAP's current catalogue: it has been "
           "superseded, and CAP no longer computes on-demand DE for it.")
    if status["superseded_by"]:
        msg += " Current version: " + ", ".join(r["url"] for r in status["superseded_by"]) + "."
    else:
        msg += " Find the current version with `cap datasets --name ...`."
    return msg
