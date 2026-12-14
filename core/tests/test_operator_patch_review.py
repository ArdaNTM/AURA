"""Private proposal review records never grant source, execution or Owner authority."""
from __future__ import annotations

import hashlib
import json

import pytest

from aura_core.evolution.operator_patch_review import OperatorPatchReview, main
from aura_core.evolution.self_patch_review import PatchRejected, _canonical
from test_self_patch_review import REL, RESPONSE, SOURCE, review  # noqa: F401


@pytest.fixture
def operation(review, tmp_path):
    queue, checkout, drafts = review
    records = tmp_path / "records"
    records.mkdir(mode=0o700)
    base = queue.read_target(REL)
    draft = queue.stage(base, RESPONSE)["draft_id"]
    return OperatorPatchReview(checkout, drafts, records), base, draft


@pytest.mark.parametrize("decision", ["REJECTED", "DEFERRED"])
def test_operator_package_and_non_authorizing_disposition(operation, decision):
    op, base, draft = operation
    original = {p.name: p.read_bytes() for p in op._queue.directory.iterdir()}
    packet_id = op.prepare(draft, expected_release=base.release_digest)
    packet = json.loads((op.records / f"{packet_id}.operator-review.json").read_bytes())
    assert packet.pop("packet_id") == hashlib.sha256(_canonical(packet)).hexdigest() == packet_id
    assert packet["untrusted_proposal"] == {
        "summary": RESPONSE["summary"], "before": RESPONSE["old"],
        "after": RESPONSE["new"], "suggested_test_plan": RESPONSE["test_plan"],
    }
    assert packet["base_source_sha256"] == base.source_sha256
    assert packet["state"] == "NEEDS_OWNER_REVIEW"
    args = {"expected_release": base.release_digest, "expected_packet": packet_id,
            "decision": decision, "reason": "Bağımsız inceleme kaydı"}
    record_id = op.record(draft, **args)
    result = op.records / f"{packet_id}.disposition.json"
    payload = result.read_bytes()
    receipt = json.loads(payload)
    assert receipt.pop("record_id") == hashlib.sha256(_canonical(receipt)).hexdigest() == record_id
    assert receipt["state"] == decision
    for key in ("authorization_granted", "execution_performed", "tests_passed"):
        assert not packet[key] and not receipt[key]
    with pytest.raises(FileExistsError):
        op.record(draft, **args)
    assert result.read_bytes() == payload
    assert (op._queue.checkout / REL).read_text() == SOURCE
    assert {p.name: p.read_bytes() for p in op._queue.directory.iterdir()} == original


def test_wrong_release_wrong_packet_and_record_tampering_leave_no_disposition(operation):
    op, base, draft = operation
    with pytest.raises(PatchRejected, match="release differs"):
        op.prepare(draft, expected_release="sha256:" + "0" * 64)
    assert not list(op.records.iterdir())
    packet_id = op.prepare(draft, expected_release=base.release_digest)
    args = {"expected_release": base.release_digest, "decision": "DEFERRED", "reason": "pending"}
    with pytest.raises(PatchRejected, match="packet differs"):
        op.record(draft, expected_packet="0" * 64, **args)
    (op.records / f"{packet_id}.operator-review.json").write_text("{}\n")
    with pytest.raises(PatchRejected, match="does not match"):
        op.record(draft, expected_packet=packet_id, **args)
    assert not list(op.records.glob("*.disposition.json"))


def test_no_approval_and_never_write_into_drafts_or_checkout(operation):
    op, base, draft = operation
    for records in (op._queue.checkout, op._queue.directory, op._queue.checkout.parent):
        with pytest.raises(PatchRejected, match="must be separate"):
            OperatorPatchReview(op._queue.checkout, op._queue.directory, records)
    packet_id = op.prepare(draft, expected_release=base.release_digest)
    with pytest.raises(PatchRejected, match="no approval"):
        op.record(draft, expected_release=base.release_digest, expected_packet=packet_id,
                  decision="APPROVED", reason="not permitted")
    assert not list(op.records.glob("*.disposition.json"))


def test_cli_runs_preparation_and_disposition_without_printing_proposed_source(
    operation, monkeypatch, capsys,
):
    op, base, draft = operation
    args = [
        "operator-review", "--checkout", str(op._queue.checkout),
        "--drafts", str(op._queue.directory), "--records", str(op.records),
        "--expected-draft", draft, "--expected-release", base.release_digest,
    ]
    monkeypatch.setattr("sys.argv", args + ["prepare"])
    assert main() == 0
    printed = capsys.readouterr().out
    packet_id = next(op.records.glob("*.operator-review.json")).name.split(".")[0]
    assert packet_id in printed and RESPONSE["new"] not in printed
    monkeypatch.setattr("sys.argv", args + ["reject", "--expected-packet", packet_id,
                                          "--reason", "Atanan değişiklik istenmedi"])
    assert main() == 0
    assert "Uygulama yetkisi verilmedi" in capsys.readouterr().out


def test_private_visual_review_is_inert_deterministic_and_not_an_approval(operation):
    op, base, _ = operation
    unsafe = "<img src=https://invalid.example/hidden onerror=alert(1)>"
    extra = {**RESPONSE, "summary": unsafe, "test_plan": "Do not run: " + unsafe,
             "new": RESPONSE["new"] + "  # " + unsafe + "\u202e"}
    draft = op._queue.stage(base, extra)["draft_id"]
    packet_id = op.prepare(draft, expected_release=base.release_digest)
    cmd = {"expected_release": base.release_digest, "expected_packet": packet_id}
    docs = op.records / (packet_id + ".operator-review.html")
    digest = op.render(draft, **cmd)
    payload = docs.read_bytes()
    assert hashlib.sha256(payload).hexdigest() == digest
    page = payload.decode()
    assert "Content-Security-Policy" in page and "script-src 'none'; connect-src 'none'" in page
    assert "<img" not in page and "&lt;img" in page
    assert "\u202e" not in page and "⟦U+202E⟧" in page
    assert packet_id in page and "çalıştırılmamış testler" in page
    assert docs.stat().st_mode & 0o077 == 0
    assert not list(op.records.glob("*.disposition.json"))
    assert (op._queue.checkout / REL).read_text() == SOURCE
    with pytest.raises(FileExistsError):
        op.render(draft, **cmd)
    assert docs.read_bytes() == payload


def test_render_requires_identical_verified_packet_and_current_source(operation):
    op, base, draft = operation
    packet_id = op.prepare(draft, expected_release=base.release_digest)
    cmd = {"expected_release": base.release_digest, "expected_packet": packet_id}
    with pytest.raises(PatchRejected, match="packet differs"):
        op.render(draft, **{**cmd, "expected_packet": "f" * 64})
    with pytest.raises(PatchRejected):
        op.render(draft, **{**cmd, "expected_release": "sha256:" + "f" * 64})
    (op.records / f"{packet_id}.operator-review.json").write_text("{}\n")
    with pytest.raises(PatchRejected, match="does not match"):
        op.render(draft, **cmd)
    assert not list(op.records.glob("*.html"))


def test_handoff_reconstructs_without_draft_queue_and_preserves_exact_html(operation, tmp_path):
    import shutil
    from aura_core.evolution.operator_patch_review import inspect_handoff

    op, base, draft = operation
    verified = tmp_path / "verified-release"
    shutil.copytree(op._queue.checkout, verified)
    inbox = tmp_path / "inbox"
    out = tmp_path / "out"
    inbox.mkdir(mode=0o700)
    out.mkdir(mode=0o700)
    packet = op.prepare(draft, expected_release=base.release_digest)
    original = op.render(draft, expected_release=base.release_digest, expected_packet=packet)
    checksum = op.handoff(draft, expected_release=base.release_digest, expected_packet=packet)
    source = op.records / f"{checksum}.operator-handoff.json"
    imported = inbox / source.name
    imported.write_bytes(source.read_bytes())
    imported.chmod(0o600)
    shutil.rmtree(op._queue.directory)
    params = dict(expected_digest=checksum, expected_draft=draft, expected_release=base.release_digest,
                  expected_packet=packet)
    assert inspect_handoff(verified, out, imported, **params) == original
    assert (out / f"{checksum}.operator-handoff.html").read_bytes() == (
        op.records / f"{packet}.operator-review.html").read_bytes()
    assert [p.suffix for p in out.iterdir()] == [".html"]
    assert (verified / REL).read_text() == SOURCE
    with pytest.raises(FileExistsError):
        inspect_handoff(verified, out, imported, **params)


def test_handoff_tamper_unsafe_destination_and_stale_release_never_render(operation, tmp_path):
    from aura_core.evolution.operator_patch_review import inspect_handoff

    op, base, draft = operation
    inbox = tmp_path / "inbox"
    out = tmp_path / "out"
    inbox.mkdir(mode=0o700)
    out.mkdir(mode=0o700)
    packet = op.prepare(draft, expected_release=base.release_digest)
    checksum = op.handoff(draft, expected_release=base.release_digest, expected_packet=packet)
    existing = (op.records / f"{checksum}.operator-handoff.json").read_bytes()
    incoming = inbox / f"{checksum}.operator-handoff.json"
    incoming.write_bytes(existing + b" ")
    incoming.chmod(0o600)
    params = dict(expected_digest=checksum, expected_draft=draft, expected_release=base.release_digest,
                  expected_packet=packet)
    with pytest.raises(PatchRejected, match="checksum differs"):
        inspect_handoff(op._queue.checkout, out, incoming, **params)

    tampered = json.loads(existing)
    tampered["packet"]["authorization_granted"] = True
    payload = _canonical(tampered) + b"\n"
    wrong = hashlib.sha256(payload).hexdigest()
    forged = inbox / f"{wrong}.operator-handoff.json"
    forged.write_bytes(payload)
    forged.chmod(0o600)
    with pytest.raises(PatchRejected, match="reconstructed review"):
        inspect_handoff(op._queue.checkout, out, forged, **{**params, "expected_digest": wrong})

    incoming.write_bytes(existing)
    with pytest.raises(PatchRejected, match="must be separate"):
        inspect_handoff(op._queue.checkout, inbox, incoming, **params)
    with pytest.raises(PatchRejected, match="identities differ"):
        inspect_handoff(op._queue.checkout, out, incoming, **{**params, "expected_packet": "f" * 64})
    (op._queue.checkout / REL).write_text(SOURCE + "\n")
    with pytest.raises(PatchRejected, match="differs from release inventory"):
        inspect_handoff(op._queue.checkout, out, incoming, **params)
    assert not list(out.iterdir())


def _carry_fixture(operation, tmp_path, *, change_target=False):
    import shutil

    op, base, draft = operation
    target = tmp_path / "next-release"
    shutil.copytree(op._queue.checkout, target)
    other = target / "docs.txt"
    other.write_bytes(b"Unrelated release note.\n")
    if change_target:
        (target / REL).write_bytes((SOURCE + "# Different target.\n").encode())
    sources = [REL, other.name]
    entries = {path: hashlib.sha256((target / path).read_bytes()).hexdigest() for path in sources}
    inventory = "".join(path + "\t" + sha + "\n" for path, sha in sorted(entries.items(), key=lambda row: row[0].lower()))
    next_release = "sha256:" + hashlib.sha256(inventory.encode()).hexdigest()
    (target / "release-manifest.final.json").write_text(json.dumps({
        "algorithm": "SHA-256", "release_digest": next_release, "file_count": 2,
        "files": [{"path": path, "sha256": sha} for path, sha in entries.items()],
    }))
    packet = op.prepare(draft, expected_release=base.release_digest)
    original = op.handoff(draft, expected_release=base.release_digest, expected_packet=packet)
    incoming = op.records / (original + ".operator-handoff.json")
    out = tmp_path / "carry-out"
    out.mkdir(mode=0o700)
    params = dict(expected_digest=original, expected_draft=draft, expected_release=base.release_digest,
                  expected_packet=packet, next_checkout=target, expected_next_release=next_release)
    return op, base, incoming, out, params


def test_carry_handoff_to_new_release_requires_new_independent_review(operation, tmp_path, monkeypatch, capsys):
    from aura_core.evolution.operator_patch_review import carry_handoff, inspect_handoff

    op, base, incoming, out, args = _carry_fixture(operation, tmp_path)
    old = incoming.read_bytes()
    target = args["next_checkout"]
    docs = tmp_path / "carry-render"
    docs.mkdir(mode=0o700)
    # A previous disposition is never transferred to the new packet.
    op.record(args["expected_draft"], expected_release=base.release_digest,
              expected_packet=args["expected_packet"], decision="DEFERRED", reason="Önceki paket.")
    monkeypatch.setattr("sys.argv", [
        "operator-review", "--checkout", str(op._queue.checkout), "--records", str(out),
        "--expected-draft", args["expected_draft"], "--expected-release", base.release_digest,
        "carry-handoff", "--incoming", str(incoming), "--expected-digest", args["expected_digest"],
        "--expected-packet", args["expected_packet"], "--next-checkout", str(target),
        "--expected-next-release", args["expected_next_release"],
    ])
    assert main() == 0
    receipt = json.loads(capsys.readouterr().out)
    sha = receipt["handoff_sha256"]
    item = out / (sha + ".operator-handoff.json")
    assert hashlib.sha256(item.read_bytes()).hexdigest() == sha
    assert receipt["previous_packet_id"] == args["expected_packet"]
    assert receipt["previous_handoff_sha256"] == args["expected_digest"]
    assert receipt["packet_id"] != args["expected_packet"]
    assert receipt["draft_id"] != args["expected_draft"]
    assert receipt["state"] == "NEEDS_OWNER_REVIEW" and not any(
        receipt[key] for key in ("authorization_granted", "execution_performed", "tests_passed")
    )
    packet = json.loads(item.read_bytes())["packet"]
    assert packet["candidate_sha256"] == json.loads(old)["packet"]["candidate_sha256"]
    assert packet["base_source_sha256"] == base.source_sha256 and packet["base_release_digest"] != base.release_digest
    with pytest.raises(PatchRejected, match="identities differ"):
        inspect_handoff(target, docs, item, expected_digest=sha, expected_draft=args["expected_draft"],
                        expected_release=args["expected_next_release"], expected_packet=receipt["packet_id"])
    inspect_handoff(target, docs, item, expected_digest=sha, expected_draft=receipt["draft_id"],
                    expected_release=args["expected_next_release"], expected_packet=receipt["packet_id"])
    with pytest.raises(FileExistsError):
        carry_handoff(op._queue.checkout, out, incoming, **args)
    assert incoming.read_bytes() == old
    assert (target / REL).read_text() == (op._queue.checkout / REL).read_text() == SOURCE


def test_carry_handoff_rejects_moved_target_wrong_pin_and_destination_alias(operation, tmp_path):
    from aura_core.evolution.operator_patch_review import carry_handoff

    op, base, incoming, out, args = _carry_fixture(operation, tmp_path, change_target=True)
    for result, params, match in (
        (out, args, "Target source changed"),
        (out, {**args, "expected_next_release": "sha256:" + "f" * 64}, "target release differs"),
        (out, {**args, "expected_next_release": base.release_digest}, "different target release"),
        (out, {**args, "next_checkout": op._queue.checkout}, "must be separate"),
        (args["next_checkout"], args, "must be separate"),
    ):
        with pytest.raises(PatchRejected, match=match):
            carry_handoff(op._queue.checkout, result, incoming, **params)
    assert not list(out.iterdir())
