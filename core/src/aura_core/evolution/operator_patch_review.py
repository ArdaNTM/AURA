"""Private, read-only source review and non-authorizing disposition records.

No AURA endpoint invokes this operator CLI. Suggested source and test plans
are untrusted data; inspecting/recording a packet never executes the proposal.
"""
from __future__ import annotations

import argparse
import json
from base64 import b64encode
from difflib import unified_diff
from hashlib import sha256
from html import escape
from pathlib import Path
import unicodedata

from aura_core.evolution.self_patch_review import (
    PatchRejected,
    SelfPatchReview,
    SourceSnapshot,
    _canonical,
    _checked,
    _create,
    _document,
    _hash,
    _HEX,
    _MAX_DRAFT,
    _parse_document,
    _private,
    _read,
    _snapshot,
)

_NO_AUTHORITY = {
    "authorization_granted": False,
    "execution_performed": False,
    "tests_passed": False,
}


_STYLE = (
    "body{font:1rem system-ui;max-width:70rem;margin:2rem auto;padding:0 1rem}"
    "pre{background:#edf1f4;padding:1rem;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere}"
    "code{overflow-wrap:anywhere}dt{font-weight:bold}dd{margin:0 0 .65rem}"
    "table{width:100%;table-layout:fixed}td{vertical-align:top}th{text-align:left}"
    "@media(max-width:50rem){table,tbody,tr,th,td{display:block;width:auto}}"
)
_CSP = (
    "default-src 'none'; script-src 'none'; connect-src 'none'; form-action 'none'; "
    "base-uri 'none'; object-src 'none'; style-src 'sha256-"
    + b64encode(sha256(_STYLE.encode("ascii")).digest()).decode("ascii") + "'"
)


def _literal(value: str) -> str:
    # Render source, not markup; visible escapes expose invisible directional/control characters.
    return escape("".join(
        f"⟦U+{ord(ch):04X}⟧" if unicodedata.category(ch) in {"Cf", "Cc"} and ch not in "\n\t" else ch
        for ch in value
    ))


def _html(packet: dict) -> bytes:
    proposal = packet["untrusted_proposal"]
    before, after = proposal["before"], proposal["after"]
    # A display-only diff fragment; it is not an executable or applicable patch artifact.
    changes = "\n".join(unified_diff(before.split("\n"), after.split("\n"),
                                     "Önce", "Sonra", n=4, lineterm=""))
    identity = "".join("<dt>" + label + "</dt><dd><code>" + _literal(packet[key]) + "</code></dd>"
                       for label, key in (
                           ("Dosya", "path"), ("İnceleme paketi", "packet_id"), ("Öneri", "draft_id"),
                           ("Temel sürüm", "base_release_digest"), ("Temel dosya", "base_source_sha256"),
                           ("Aday dosya", "candidate_sha256"),
                       ))
    return ("<!doctype html><html lang=tr><head><meta charset=utf-8>"
            f'<meta http-equiv="Content-Security-Policy" content="{_CSP}">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="referrer" content="no-referrer">'
            "<title>AURA yerel kod incelemesi</title>"
            f"<style>{_STYLE}</style></head><body>"
            "<h1>AURA yerel kod incelemesi</h1>"
            "<p>Bu belge onay, uygulanmış değişiklik veya test sonucu değildir. "
            "Öneri ve test metni güvenilmez içeriktir; kontrol karakterleri görünür işaretlerle gösterilir.</p>"
            f"<dl>{identity}</dl><h2>Önerinin özeti</h2><pre>{_literal(proposal['summary'])}</pre>"
            f"<h2>Satır farkı</h2><pre dir=ltr><code>{_literal(changes)}</code></pre>"
            "<h2>İncelenen kod bölümü</h2><table><thead><tr><th>Önce</th><th>Sonra</th></tr></thead>"
            f"<tbody><tr><td><pre dir=ltr><code>{_literal(before)}</code></pre></td>"
            f"<td><pre dir=ltr><code>{_literal(after)}</code></pre></td></tr></tbody></table>"
            f"<h2>Önerilen, çalıştırılmamış testler</h2><pre>{_literal(proposal['suggested_test_plan'])}</pre>"
            "</body></html>\n").encode("utf-8")


def _from_document(base: SourceSnapshot, doc: dict, draft_id: str) -> dict:
    change = doc["change"]
    body = {
        "schema": "aura.operator-patch-review.v1",
        "draft_id": draft_id,
        "path": base.path,
        "base_release_digest": base.release_digest,
        "base_source_sha256": base.source_sha256,
        "candidate_sha256": doc["candidate_sha256"],
        # Treat all four fields as untrusted text, not Markdown, shell or Python.
        "untrusted_proposal": {
            "summary": change["summary"],
            "before": change["old"],
            "after": change["new"],
            "suggested_test_plan": change["test_plan"],
        },
        "state": "NEEDS_OWNER_REVIEW",
        **_NO_AUTHORITY,
    }
    return {**body, "packet_id": _hash(_canonical(body))}

_HANDOFF_SCHEMA = "aura.operator-patch-handoff.v1"
_HANDOFF_LIMIT = _MAX_DRAFT + 128
_HTML_LIMIT = 96_000
_REVISION_LIMIT = 8192


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise PatchRejected("Duplicate revision field")
        result[key] = value
    return result


def _handoff_locations(checkout: Path, records: Path, incoming: Path, expected_digest: str,
                       *other_checkouts: Path) -> tuple[Path, Path, tuple[Path, ...]]:
    if (not _HEX.fullmatch(expected_digest) or not incoming.is_absolute() or not records.is_absolute()
            or incoming.name != expected_digest + ".operator-handoff.json"):
        raise PatchRejected("Expected an absolute digest-named private handoff")
    tree, inbox, out = _checked(checkout), _checked(incoming.parent), _checked(records)
    others = tuple(_checked(path) for path in other_checkouts)
    roots = (tree, inbox, out, *others)
    if any(not a.is_dir() for a in roots) or any(
        a.is_relative_to(b) or b.is_relative_to(a) for i, a in enumerate(roots) for b in roots[i + 1:]
    ):
        raise PatchRejected("Handoff input, output and checkouts must be separate")
    _private(inbox, directory=True)
    _private(incoming, directory=False)
    _private(out, directory=True)
    return tree, out, others


def _verified_handoff(tree: Path, incoming: Path, *, expected_digest: str,
                      expected_draft: str, expected_release: str, expected_packet: str) -> tuple[SourceSnapshot, dict, dict]:
    if (not all(_HEX.fullmatch(pin) for pin in (expected_digest, expected_draft, expected_packet))
            or not expected_release.startswith("sha256:") or not _HEX.fullmatch(expected_release[7:])):
        raise PatchRejected("Full out-of-band review identities are required")
    payload = _read(incoming, _HANDOFF_LIMIT)
    if _hash(payload) != expected_digest:
        raise PatchRejected("Selected handoff checksum differs")
    envelope = json.loads(payload)
    if (type(envelope) is not dict or set(envelope) != {"schema", "packet"}
            or envelope["schema"] != _HANDOFF_SCHEMA
            or payload != _canonical(envelope) + b"\n"):
        raise PatchRejected("Invalid handoff document")
    packet = envelope["packet"]
    if (type(packet) is not dict or packet.get("packet_id") != expected_packet
            or packet.get("draft_id") != expected_draft or packet.get("base_release_digest") != expected_release):
        raise PatchRejected("Selected review identities differ")
    base = _snapshot(tree, packet["path"])
    if base.release_digest != expected_release:
        raise PatchRejected("Independent release differs")
    proposal = packet["untrusted_proposal"]
    if type(proposal) is not dict or set(proposal) != {"summary", "before", "after", "suggested_test_plan"}:
        raise PatchRejected("Invalid untrusted proposal fields")
    doc, _ = _document(base, {"summary": proposal["summary"], "old": proposal["before"],
                             "new": proposal["after"], "test_plan": proposal["suggested_test_plan"]})
    verified = _from_document(base, doc, doc["draft_id"])
    if _canonical(packet) != _canonical(verified):
        raise PatchRejected("Handoff does not match reconstructed review")
    return base, doc, verified


def inspect_handoff(checkout: Path, records: Path, incoming: Path, *, expected_digest: str,
                    expected_draft: str, expected_release: str, expected_packet: str) -> str:
    """Reconstruct review against a verifier's own pinned release, without a draft queue."""
    tree, out, _ = _handoff_locations(checkout, records, incoming, expected_digest)
    _, _, verified = _verified_handoff(
        tree, incoming, expected_digest=expected_digest, expected_draft=expected_draft,
        expected_release=expected_release, expected_packet=expected_packet,
    )
    html = _html(verified)
    _create(out / (expected_digest + ".operator-handoff.html"), html, limit=_HTML_LIMIT)
    return _hash(html)


def carry_handoff(checkout: Path, records: Path, incoming: Path, *, expected_digest: str,
                  expected_draft: str, expected_release: str, expected_packet: str,
                  next_checkout: Path, expected_next_release: str) -> dict:
    """Carry one review to a different verified release only when its target is unchanged."""
    if (not expected_next_release.startswith("sha256:") or not _HEX.fullmatch(expected_next_release[7:])
            or expected_next_release == expected_release):
        raise PatchRejected("An independently pinned different target release is required")
    tree, out, (next_tree,) = _handoff_locations(checkout, records, incoming, expected_digest, next_checkout)
    base, previous, _ = _verified_handoff(
        tree, incoming, expected_digest=expected_digest, expected_draft=expected_draft,
        expected_release=expected_release, expected_packet=expected_packet,
    )
    destination = _snapshot(next_tree, base.path)
    if destination.release_digest != expected_next_release:
        raise PatchRejected("Independent target release differs")
    if destination.source_sha256 != base.source_sha256 or destination.source != base.source:
        raise PatchRejected("Target source changed; request a fresh proposal")
    change, _ = _document(destination, previous["change"])
    if change["candidate_sha256"] != previous["candidate_sha256"]:
        raise PatchRejected("Candidate bytes changed; request a fresh proposal")
    packet = _from_document(destination, change, change["draft_id"])
    payload = _canonical({"schema": _HANDOFF_SCHEMA, "packet": packet}) + b"\n"
    identity = _hash(payload)
    _private(out, directory=True)
    _create(out / (identity + ".operator-handoff.json"), payload, limit=_HANDOFF_LIMIT)
    return {
        "handoff_sha256": identity, "draft_id": packet["draft_id"], "packet_id": packet["packet_id"],
        "previous_packet_id": expected_packet, "previous_handoff_sha256": expected_digest,
        "base_release_digest": expected_next_release, "state": "NEEDS_OWNER_REVIEW", **_NO_AUTHORITY,
    }


class OperatorPatchReview:
    def __init__(self, checkout: Path, drafts: Path, records: Path):
        self._queue = SelfPatchReview(checkout, drafts)
        if not records.is_absolute():
            raise PatchRejected("Absolute preprovisioned review records directory required")
        self.records = _checked(records)
        for directory in (self._queue.checkout, self._queue.directory):
            if self.records.is_relative_to(directory) or directory.is_relative_to(self.records):
                raise PatchRejected("Review records must be separate from source and drafts")
        _private(self.records, directory=True)

    def _packet(self, draft_id: str, expected_release: str) -> dict:
        if not _HEX.fullmatch(draft_id):
            raise PatchRejected("Expected full selected draft digest")
        if not expected_release.startswith("sha256:") or not _HEX.fullmatch(expected_release[7:]):
            raise PatchRejected("Expected independently selected base release digest")
        _private(self._queue.directory, directory=True)
        doc = _parse_document(self._queue.directory / (draft_id + ".patch-review.json"))
        base = self._queue.read_target(doc["path"])
        if base.release_digest != expected_release:
            raise PatchRejected("Operator-selected release differs")
        checked, _ = _document(base, doc["change"])
        if checked != doc:
            raise PatchRejected("Review is stale or candidate identity changed")
        return _from_document(base, doc, draft_id)

    def prepare(self, draft_id: str, *, expected_release: str) -> str:
        packet = self._packet(draft_id, expected_release)
        packet_id = packet["packet_id"]
        _private(self.records, directory=True)
        _create(self.records / (packet_id + ".operator-review.json"), _canonical(packet) + b"\n")
        return packet_id

    def _checked_packet(self, draft_id: str, expected_release: str, expected_packet: str) -> dict:
        if not _HEX.fullmatch(expected_packet):
            raise PatchRejected("Expected full operator-selected review packet digest")
        packet = self._packet(draft_id, expected_release)
        if packet["packet_id"] != expected_packet:
            raise PatchRejected("Operator-selected packet differs")
        _private(self.records, directory=True)
        path = self.records / (expected_packet + ".operator-review.json")
        _private(path, directory=False)
        if _read(path, _MAX_DRAFT) != _canonical(packet) + b"\n":
            raise PatchRejected("Stored review packet does not match the proposal and release")
        return packet

    def render(self, draft_id: str, *, expected_release: str, expected_packet: str) -> str:
        packet = self._checked_packet(draft_id, expected_release, expected_packet)
        payload = _html(packet)
        _private(self.records, directory=True)
        _create(self.records / (expected_packet + ".operator-review.html"), payload, limit=_HTML_LIMIT)
        return _hash(payload)

    def handoff(self, draft_id: str, *, expected_release: str, expected_packet: str) -> str:
        packet = self._checked_packet(draft_id, expected_release, expected_packet)
        payload = _canonical({"schema": _HANDOFF_SCHEMA, "packet": packet}) + b"\n"
        identity = _hash(payload)
        _private(self.records, directory=True)
        _create(self.records / (identity + ".operator-handoff.json"), payload, limit=_HANDOFF_LIMIT)
        return identity

    def revise(self, draft_id: str, *, expected_release: str, expected_packet: str,
               revision: Path, expected_revision: str) -> dict:
        """Create a fresh, inert review handoff for a human correction, not an approval."""
        selected = self._checked_packet(draft_id, expected_release, expected_packet)
        if not revision.is_absolute() or not _HEX.fullmatch(expected_revision):
            raise PatchRejected("Expected an absolute local revision and its full SHA-256")
        inbox = _checked(revision.parent)
        roots = (self._queue.checkout, self._queue.directory, self.records)
        if any(inbox.is_relative_to(root) or root.is_relative_to(inbox) for root in roots):
            raise PatchRejected("Revision inbox must be separate from source, drafts and output")
        _private(inbox, directory=True)
        _private(revision, directory=False)
        raw = _read(revision, _REVISION_LIMIT)
        if _hash(raw) != expected_revision:
            raise PatchRejected("Selected revision bytes changed")
        edit = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
        if (type(edit) is not dict or set(edit) != {"summary", "replacement", "test_plan"}
                or any(type(value) is not str for value in edit.values())):
            raise PatchRejected("Expected only the revision summary, replacement and test plan")
        previous = selected["untrusted_proposal"]
        if edit["replacement"] == previous["after"]:
            raise PatchRejected("No change to the selected replacement")
        base = self._queue.read_target(selected["path"])
        if base.release_digest != expected_release or base.source_sha256 != selected["base_source_sha256"]:
            raise PatchRejected("Selected source changed")
        corrected, _ = _document(base, {
            "summary": edit["summary"], "old": previous["before"],
            "new": edit["replacement"], "test_plan": edit["test_plan"],
        })
        if self._checked_packet(draft_id, expected_release, expected_packet) != selected:
            raise PatchRejected("Selected review changed")
        revised = _from_document(base, corrected, corrected["draft_id"])
        payload = _canonical({"schema": _HANDOFF_SCHEMA, "packet": revised}) + b"\n"
        identity = _hash(payload)
        _private(self.records, directory=True)
        _create(self.records / (identity + ".operator-handoff.json"), payload, limit=_HANDOFF_LIMIT)
        return {
            "handoff_sha256": identity, "draft_id": revised["draft_id"], "packet_id": revised["packet_id"],
            "previous_packet_id": expected_packet, "revision_sha256": expected_revision,
            "base_release_digest": expected_release, "state": "NEEDS_OWNER_REVIEW", **_NO_AUTHORITY,
        }

    def record(
        self, draft_id: str, *, expected_release: str, expected_packet: str,
        decision: str, reason: str,
    ) -> str:
        if decision not in ("REJECTED", "DEFERRED"):
            raise PatchRejected("Only reject and defer are supported; no approval")
        if (not reason.strip() or len(reason) > 400
                or any(not c.isprintable() for c in reason)):
            raise PatchRejected("A short, printable review reason is required")
        self._checked_packet(draft_id, expected_release, expected_packet)
        body = {
            "schema": "aura.operator-patch-disposition.v1",
            "packet_id": expected_packet,
            "draft_id": draft_id,
            "base_release_digest": expected_release,
            "state": decision,
            "operator_reason": reason,
            **_NO_AUTHORITY,
        }
        record = {**body, "record_id": _hash(_canonical(body))}
        # One non-overwritable disposition per exact packet; no approval state.
        _create(self.records / (expected_packet + ".disposition.json"), _canonical(record) + b"\n")
        return record["record_id"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Review a model proposal without applying it")
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--drafts", type=Path)
    parser.add_argument("--records", type=Path, required=True)
    parser.add_argument("--expected-draft", required=True)
    parser.add_argument("--expected-release", required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("prepare")
    actions.add_parser("render").add_argument("--expected-packet", required=True)
    actions.add_parser("handoff").add_argument("--expected-packet", required=True)
    revise = actions.add_parser("revise")
    revise.add_argument("--expected-packet", required=True)
    revise.add_argument("--revision", type=Path, required=True)
    revise.add_argument("--expected-revision", required=True)
    for action in ("inspect-handoff", "carry-handoff"):
        transfer = actions.add_parser(action)
        transfer.add_argument("--incoming", type=Path, required=True)
        transfer.add_argument("--expected-digest", required=True)
        transfer.add_argument("--expected-packet", required=True)
        if action == "carry-handoff":
            transfer.add_argument("--next-checkout", type=Path, required=True)
            transfer.add_argument("--expected-next-release", required=True)
    for action in ("reject", "defer"):
        decision = actions.add_parser(action)
        decision.add_argument("--expected-packet", required=True)
        decision.add_argument("--reason", required=True)
    args = parser.parse_args()
    try:
        if args.action in {"inspect-handoff", "carry-handoff"} and args.drafts is not None:
            parser.error("Teslim incelemesinde --drafts kullanılmaz.")
        if args.action == "carry-handoff":
            result = carry_handoff(
                args.checkout, args.records, args.incoming, expected_digest=args.expected_digest,
                expected_draft=args.expected_draft, expected_release=args.expected_release,
                expected_packet=args.expected_packet, next_checkout=args.next_checkout,
                expected_next_release=args.expected_next_release,
            )
            print(json.dumps(result, sort_keys=True))
            return 0
        if args.action == "inspect-handoff":
            digest = inspect_handoff(
                args.checkout, args.records, args.incoming, expected_digest=args.expected_digest,
                expected_draft=args.expected_draft, expected_release=args.expected_release,
                expected_packet=args.expected_packet,
            )
            print(f"Yerel teslim incelemesi: {args.expected_digest}.operator-handoff.html | SHA-256: {digest}")
            return 0
        if args.drafts is None:
            parser.error("Bu işlem için --drafts gerekli.")
        workflow = OperatorPatchReview(args.checkout, args.drafts, args.records)
        if args.action == "prepare":
            packet_id = workflow.prepare(args.expected_draft, expected_release=args.expected_release)
            print(f"İnceleme paketi: {packet_id}. Onay veya test sonucu değildir.")
        elif args.action == "render":
            digest = workflow.render(args.expected_draft, expected_release=args.expected_release,
                                     expected_packet=args.expected_packet)
            print(f"Yerel HTML incelemesi: {args.expected_packet}.operator-review.html | SHA-256: {digest}")
        elif args.action == "handoff":
            digest = workflow.handoff(args.expected_draft, expected_release=args.expected_release,
                                       expected_packet=args.expected_packet)
            print(f"Özel teslim dosyası: {digest}.operator-handoff.json | SHA-256: {digest}. Onay değildir.")
        elif args.action == "revise":
            result = workflow.revise(
                args.expected_draft, expected_release=args.expected_release, expected_packet=args.expected_packet,
                revision=args.revision, expected_revision=args.expected_revision,
            )
            print(json.dumps(result, sort_keys=True))
        else:
            state = "REJECTED" if args.action == "reject" else "DEFERRED"
            record_id = workflow.record(
                args.expected_draft, expected_release=args.expected_release,
                expected_packet=args.expected_packet, decision=state, reason=args.reason,
            )
            print(f"Karar kaydı: {record_id}. Uygulama yetkisi verilmedi.")
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        parser.exit(2, "İşlem tamamlanamadı. Kimlikleri, özel klasörleri ve mevcut kayıtları denetleyin.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
