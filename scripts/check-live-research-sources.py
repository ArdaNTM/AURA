"""One real-source research acceptance through the existing Kernel/MCP fetch route."""
from __future__ import annotations

import argparse
import asyncio
from hashlib import sha256
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
from types import SimpleNamespace
import zipfile

from aura_core.config.backend import BackendConfig
from aura_core.config.kernel import KernelConfig
from aura_core.config.logging import LoggingConfig
from aura_core.config.runtime import RuntimeConfig
from aura_core.kernel.permissions import AuthorizationDecision, AuthorizationLevel, PermissionPolicy, RiskLevel
from aura_core.kernel.runtime import AuraKernel
from aura_core.learning.contracts import ResearchToolSpec
from aura_core.mcp.gateway import MCPGateway
from aura_core.mcp.tool_registry import MCPToolRegistry
from aura_core.research.chat_dossier import compose_chat_report
from aura_core.research.chat_export import render_research_export
from aura_core.research.config import ResearchMCPConfig
from aura_core.research.evidence import collect_search_evidence
from aura_core.research.mcp_source import MCPResearchSource
from aura_core.research.provider_bootstrap import register_research_mcp
from aura_core.research.source_comparison import compare_search_evidence

ROOT = Path(__file__).resolve().parents[1]
PAGES = (
    ("Python 3.13: Decimal", "https://docs.python.org/3.13/library/decimal.html",
     "Python Decimal, ondalık sayıları ikili kayan noktanın yaklaşık gösterimine dönüştürmeden temsil edebilir."),
    ("PostgreSQL 17: Numeric Types", "https://www.postgresql.org/docs/17/datatype-numeric.html",
     "PostgreSQL numeric, mali tutarlar gibi kesinliğin önemli olduğu veriler için önerilir."),
)


class Plain(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
    def handle_data(self, data):
        self.parts.append(data)


def page_data(result):
    if result.decision is not AuthorizationDecision.ALLOW or getattr(result.result, "is_error", False):
        raise RuntimeError("The live source was not authorized or available")
    if type(result.result) is dict:
        return result.result
    return getattr(result.result, "structured_content", None)


async def run(output: Path):
    # Explicit, fixed public references; no user input, credentials or discovered URLs.
    os.environ["AURA_RESEARCH_MCP_TRANSPORT"] = "stdio"
    os.environ["AURA_RESEARCH_MCP_COMMAND"] = __import__("sys").executable
    os.environ["AURA_RESEARCH_MCP_ARGS"] = str(ROOT / "core/scripts/local_research_mcp.py")
    cfg = ResearchMCPConfig.from_env()
    runtime = RuntimeConfig(model="unused", runtime="mock")
    kernel = AuraKernel(KernelConfig(runtime=runtime, backend=BackendConfig(), logging=LoggingConfig()))
    kernel.bootstrap()
    kernel.start()
    provider = None
    try:
        provider = await register_research_mcp(
            config=cfg, services=kernel.service_registry, providers=kernel.provider_registry,
            capabilities=kernel.capability_registry, tools=MCPToolRegistry(),
        )
        gateway = MCPGateway(kernel.capability_registry, kernel.provider_registry,
                             kernel.permission_engine, event_bus=kernel.event_bus)
        spec = ResearchToolSpec(cfg.capability_id, cfg.search_operation_id, cfg.search_tool_name,
                                cfg.fetch_capability_id, cfg.fetch_operation_id, cfg.fetch_tool_name)
        source = MCPResearchSource(gateway, spec)
        scope = "research/public-acceptance"
        opts = dict(principal_id="acceptance-local", resource_scope=scope, risk_level=RiskLevel.MEDIUM)
        first = await source.fetch(uri=PAGES[0][1], task_id="research-denied", **opts)
        assert first.decision is AuthorizationDecision.DENY
        kernel.permission_engine.add_policy(PermissionPolicy(
            "acceptance.public-fetch", "1", opts["principal_id"], cfg.fetch_capability_id,
            cfg.fetch_operation_id, scope, AuthorizationLevel.READ, AuthorizationDecision.ALLOW,
        ))
        results = []
        receipts = []
        for index, (title, url, observation) in enumerate(PAGES, 1):
            attempt = await source.fetch(uri=url, task_id=f"research-live-{index}", **opts)
            payload = page_data(attempt)
            if type(payload) is not dict or payload.get("status_code") != 200 or payload.get("url") != url:
                raise RuntimeError("Expected fixed public source was unavailable")
            html = payload["content"]
            parser = Plain()
            parser.feed(html)
            normalized = " ".join(" ".join(parser.parts).split()).casefold()
            evidence = ("decimal numbers can be represented exactly" if index == 1
                        else "monetary amounts and other quantities where exactness is required")
            assert evidence in normalized, title
            # Author's short paraphrase, not copied document text or model-generated assertion.
            results.append({"title": title, "url": url, "snippet": observation})
            receipts.append({"url": url, "status": 200, "received_excerpt_sha256": sha256(html.encode()).hexdigest()})

        collected = collect_search_evidence({"results": results})
        comparison = compare_search_evidence(list(collected))
        assert comparison["source_count"] == 2 and comparison["facts_verified"] is False
        steps = tuple(SimpleNamespace(step_id=f"deep-research-{i}", state="succeeded", result={"results": [row]})
                      for i, row in enumerate(results, 1))
        draft = compose_chat_report(("Python çalışma zamanı", "PostgreSQL depolama türü"), steps)
        assert draft["complete"] is True and draft["facts_verified"] is False
        note = ("Karşılaştırma: Python Decimal bir uygulama sayısal türü, PostgreSQL numeric bir depo türüdür. "
                "İkisi de kesin ondalık temsile yönelik seçenek sunar; uygulama bağlamı ile sütun ölçeği "
                "aynı ayar değildir. Bu iki kaynak, ortak bir performans ölçümü vermez.")
        for typ in ("markdown", "csv", "docx", "html"):
            name, _media, body = render_research_export(typ, draft["text"] + "\n\n" + note, results)
            with (output / name).open("xb") as file:
                file.write(body)
            if typ == "docx":
                with zipfile.ZipFile(output / name) as doc:
                    assert doc.testzip() is None
                    assert all(url.encode() in doc.read("word/document.xml") for _, url, _ in PAGES)
            else:
                assert all(url.encode() in body for _, url, _ in PAGES)
        print(json.dumps({"scope": "fixed-primary-source acceptance", "sources": receipts,
                          "exports": 4, "automated_fact_verification": False,
                          "unauthorized_fetch_denied": True, "open_web_search_ranking_tested": False}, indent=2))
    finally:
        if provider is not None:
            await provider.close()
        kernel.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir()
    asyncio.run(run(args.output))
