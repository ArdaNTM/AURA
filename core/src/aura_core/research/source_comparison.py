"""Compare narrowly structured, unverified source reports without fact promotion."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
import re
from typing import Any

_TAGS = ("subject", "metric", "scope", "unit", "value")
_LABEL = re.compile(r"[\wÀ-žğışçöüĞİŞÇÖÜ .:/%+\-]{1,120}\Z")
_ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")


def reported_publication_date(raw: object) -> str | None:
    if type(raw) is not str or not _ISO.fullmatch(raw):
        return None
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError:
        return None


def reported_claims(raw: object) -> list[dict[str, str]]:
    """Only explicit publisher-supplied claim fields, not free-text inference."""
    if type(raw) is not list:
        return []
    found = []
    for item in raw[:8]:
        if type(item) is not dict:
            continue
        row = {tag: item.get(tag) for tag in _TAGS}
        if all(type(value) is str and _LABEL.fullmatch(value) and value.strip()
               for value in row.values()):
            found.append({tag: value.strip() for tag, value in row.items()})
    return found


def compare_search_evidence(sources: list[dict[str, object]]) -> dict[str, Any]:
    grouped: dict[tuple[str, ...], list[dict[str, str]]] = defaultdict(list)
    for source in sources[:10]:
        ref = source.get("source_ref")
        host = source.get("host")
        if type(ref) is not str or type(host) is not str:
            continue
        for claim in reported_claims(source.get("reported_claims")):
            key = tuple(" ".join(claim[tag].casefold().split()) for tag in _TAGS[:-1])
            grouped[key].append({
                "source_ref": ref, "host": host, "value": claim["value"],
                "published_on": str(source.get("published_on") or ""),
            })
    differences = []
    for (subject, metric, scope, unit), values in grouped.items():
        distinct_values = {item["value"].casefold() for item in values}
        distinct_hosts = {item["host"] for item in values}
        if len(distinct_values) > 1 and len(distinct_hosts) > 1:
            differences.append({"subject": subject, "metric": metric, "scope": scope, "unit": unit,
                                "reports": list({(item["source_ref"], item["value"]): item for item in values}.values())})
        if len(differences) >= 10:
            break
    return {
        "source_count": min(len(sources), 10),
        "status": "reported_differences" if differences else "no_comparable_difference_verified",
        "differences": differences,
        "facts_verified": False,
    }
