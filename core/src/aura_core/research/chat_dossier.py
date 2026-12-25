"""Small, explicit deep-research plans and editable reports from existing search results."""
from __future__ import annotations

import re

from aura_core.research.evidence import collect_search_evidence

_TRIGGER = re.compile(r"^(?:lütfen\s+)?derin\s+araştır(?:ma)?\s*:\s*(?P<body>.+)$", re.I | re.S)
_ACTION = re.compile(r"\b(?:gönder\w*|sil\w*|çalıştır\w*|yükle\w*|satın al\w*)\b", re.I)


def chat_research_queries(text: str) -> tuple[str, ...] | None:
    match = _TRIGGER.fullmatch(text.strip())
    if not match:
        return None
    parts = [" ".join(x.split()).strip(" ?!.") for x in re.split(r"[;?\n]+", match["body"])]
    parts = [part for part in parts if part]
    if not 1 <= len(parts) <= 3 or any(not 3 <= len(x) <= 160 or _ACTION.search(x) for x in parts):
        raise ValueError("Derin araştırma için en çok üç kısa araştırma konusu yaz.")
    if len(parts) == 1:
        topic = parts[0]
        parts = [topic, f"{topic} güncel durum", f"{topic} farklı görüşler ve sınırlamalar"]
    else:
        topic = parts[0]
        parts = [topic, *(x if len(x.split()) >= 5 else f"{topic} — {x}" for x in parts[1:])]
    if len(set(part.casefold() for part in parts)) != len(parts):
        raise ValueError("Her alt araştırma konusu farklı olmalı.")
    return tuple(parts)


def compose_chat_report(queries: tuple[str, ...], step_results) -> dict[str, object]:
    results = {step.step_id: step for step in step_results}
    sections = []
    lines = ["DERİN ARAŞTIRMA TASLAĞI", "Alıntılar arama motorundan gelir; sayfalar veya iddialar doğrulanmadı.", ""]
    for index, query in enumerate(queries, 1):
        step = results.get(f"deep-research-{index}")
        found = collect_search_evidence(step.result, limit=3) if step and step.state == "succeeded" else ()
        status = "sources" if found else "no_sources" if step and step.state == "succeeded" else "not_completed"
        sections.append({"topic": query, "status": status, "source_refs": [x["source_ref"] for x in found]})
        lines.extend((f"{index}. {query}", ""))
        if found:
            for source in found:
                lines.append(f"- {source['title'] or source['host']} — {source['url']}")
                if source["excerpt"]:
                    lines.append(f"  Alıntı: {source['excerpt']}")
        else:
            lines.append("Gösterilebilir kaynak yok." if status == "no_sources" else "Bu alt araştırma tamamlanamadı.")
        lines.append("")
    return {"text": "\n".join(lines).strip(), "sections": sections,
            "complete": all(section["status"] == "sources" for section in sections),
            "facts_verified": False}
