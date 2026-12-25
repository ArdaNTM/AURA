"""Bounded local export of editable search reports and non-verified references."""
from __future__ import annotations

import csv
from html import escape
import io
import re
from typing import Literal

from aura_core.research.evidence import collect_search_evidence
from aura_core.research.report_authoring import export_plain_docx

ResearchFormat = Literal["markdown", "csv", "docx", "html"]
_FORMATS = {
    "markdown": ("aura-arastirma.md", "text/markdown; charset=utf-8"),
    "csv": ("aura-kaynak-karsilastirmasi.csv", "text/csv; charset=utf-8"),
    "docx": ("aura-arastirma.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "html": ("aura-sunum.html", "text/html; charset=utf-8"),
}
_WARNING = "Taslak: arama alıntıları ve bunlardan yapılan çıkarımlar bağımsız olarak doğrulanmadı."


def _clean(text: str, limit: int) -> str:
    if len(text) > limit or any(
        ord(char) < 32 and char not in "\n\r\t" or ord(char) in {127, 0xFFFE, 0xFFFF}
        or 0xD800 <= ord(char) <= 0xDFFF for char in text
    ):
        raise ValueError("Çıktı metni sınırı aşıyor veya desteklenmeyen karakter içeriyor.")
    return text.strip()


def _cell(value: object) -> str:
    text = _clean(str(value or ""), 2048)
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def _slide_blocks(body: str) -> list[str]:
    parts = []
    remaining = body
    while remaining:
        if len(remaining) <= 680:
            parts.append(remaining)
            break
        cut = max(remaining.rfind("\n", 300, 680), remaining.rfind(" ", 300, 680))
        if cut < 1:
            cut = 680
        parts.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip()
    return parts


def render_research_export(
    form: ResearchFormat, report: str, raw_sources: list[dict[str, object]],
) -> tuple[str, str, bytes]:
    body = _clean(report, 18000)
    if len(raw_sources) > 10:
        raise ValueError("En fazla 10 kaynak dışa aktarılabilir.")
    sources = collect_search_evidence({"results": raw_sources}, limit=10)
    if not sources:
        raise ValueError("Dışa aktarmak için en az bir geçerli kaynak gerekli.")
    source_rows = [
        f"{source['title'] or source['host']} — {source['url']} "
        + (f"(bildirilen tarih: {source['published_on']})" if source["published_on"] else "(tarih bilinmiyor)")
        for source in sources
    ]
    content = ["AURA Araştırma Taslağı", _WARNING, "", *body.splitlines(), "", "Kaynaklar", *source_rows]
    filename, media = _FORMATS[form]
    if form == "docx":
        payload = export_plain_docx(content)
    elif form == "csv":
        data = io.StringIO(newline="")
        writer = csv.writer(data)
        writer.writerow(["Kaynak", "URL", "Bildirilen tarih", "Alıntı", "Doğrulama"])
        for src in sources:
            writer.writerow([_cell(src["title"] or src["host"]), _cell(src["url"]),
                             _cell(src["published_on"]), _cell(src["excerpt"]), "doğrulanmadı"])
        payload = data.getvalue().encode("utf-8-sig")
    elif form == "html":
        articles = [f'<section id="slide-{i}"><h2>Bölüm {i}</h2><p>{escape(part)}</p></section>'
                    for i, part in enumerate(_slide_blocks(body), 1)]
        source_links = "".join(f"<li>{escape(text)}</li>" for text in source_rows)
        payload = (
            '<!doctype html><html lang="tr"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>AURA Araştırma Sunumu</title><style>'
            'body{margin:0;background:#f3f5f8;color:#182130;font:20px/1.5 system-ui}'
            'section{box-sizing:border-box;min-height:90vh;padding:8vw;max-width:1000px;margin:auto}'
            'section+section{border-top:1px solid #c5d0da}p,li{white-space:pre-wrap;overflow-wrap:anywhere}'
            '@media print{section{break-after:page;min-height:0;padding:16mm}}</style>'
            '<main><section><h1>AURA Araştırma Sunumu</h1><p>' + escape(_WARNING) + '</p></section>'
            + "".join(articles) + "<section><h2>Kaynaklar</h2><ol>" + source_links
            + "</ol></section></main></html>"
        ).encode("utf-8")
    else:
        # Treat both edited notes and provider data as literal text.
        literal = body + "\n\nKAYNAKLAR\n" + "\n".join(f"- {row}" for row in source_rows)
        fence = "`" * max(3, max((len(x) for x in re.findall(r"`+", literal)), default=0) + 1)
        payload = ("# AURA Araştırma Taslağı\n\n" + _WARNING + "\n\n"
                   + fence + "text\n" + literal + "\n" + fence + "\n").encode("utf-8")
    return filename, media, payload
