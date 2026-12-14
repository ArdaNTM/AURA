"""Real source patch review: no model output is imported or executed."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from aura_core.evolution.self_patch_review import SelfPatchReview, PatchRejected, export_review_patch


REL = "core/src/aura_core/research/citations.py"
SOURCE = "def _escape_markdown(value: str) -> str:\n    return value\n"
RESPONSE = {
    "summary": "Escape markdown punctuation",
    "old": "    return value",
    "new": "    return value.replace('*', r'\\*')",
    "test_plan": "Verify literal asterisk escaping and unchanged ordinary text.",
}


@pytest.fixture
def review(tmp_path, monkeypatch):
    checkout = tmp_path / "JAS"
    source = checkout / REL
    source.parent.mkdir(parents=True)
    source.write_bytes(SOURCE.encode())
    identity = hashlib.sha256(source.read_bytes()).hexdigest()
    rows = [{"path": REL, "sha256": identity}]
    release = hashlib.sha256((REL + "\t" + identity + "\n").encode()).hexdigest()
    (checkout / "release-manifest.final.json").write_text(json.dumps({
        "algorithm": "SHA-256", "release_digest": "sha256:" + release,
        "file_count": 1, "files": rows,
    }))
    directory = tmp_path / "review"
    directory.mkdir(mode=0o700)
    import os
    if os.name == "nt":
        # Native ACL acceptance belongs to the independently provisioned
        # Windows release operator. These portable tests emulate only ACL IO.
        from aura_core.evolution import windows_owner_storage
        monkeypatch.setattr(windows_owner_storage, "require_private_acl", lambda _: None)
        monkeypatch.setattr(windows_owner_storage, "harden_private_acl", lambda _: None)
    return SelfPatchReview(checkout, directory), checkout, directory


def test_real_patch_is_digest_bound_and_checkout_remains_unchanged(review):
    queue, checkout, directory = review
    base = queue.read_target(REL)
    item = queue.stage(base, RESPONSE)
    assert item["authorization_granted"] is False
    assert item["execution_performed"] is False
    assert item["state"] == "NEEDS_OWNER_REVIEW"
    assert (checkout / REL).read_text() == SOURCE
    draft = directory / (item["draft_id"] + ".patch-review.json")
    patch = export_review_patch(checkout, draft, expected_id=item["draft_id"])
    assert "--- a/" + REL in patch and "+++ b/" + REL in patch
    assert "-    return value" in patch and "+    return value.replace" in patch
    assert queue.pending()[0]["draft_id"] == item["draft_id"]
    assert "new" not in queue.pending()[0]
    assert queue.stage(base, RESPONSE)["draft_id"] == item["draft_id"]
    assert len(list(directory.glob("*.patch-review.json"))) == 1


@pytest.mark.parametrize("update", [
    {"old": "def _escape_markdown(value: str) -> str:"},
    {"old": "    return missing"},
    {"new": "    import os\n    return value"},
    {"new": "    return value\n\ndef other():\n    return 1"},
    {"new": "    return ("},
    {"new": "    return value"},
    {"test_plan": ""},
    {"path": "core/src/aura_core/kernel/permissions.py"},
])
def test_reject_invalid_or_out_of_scope_patch(review, update):
    queue, _, directory = review
    with pytest.raises((PatchRejected, ValueError)):
        queue.stage(queue.read_target(REL), {**RESPONSE, **update})
    assert not list(directory.glob("*.patch-review.json"))


def test_reject_protected_paths_and_stale_or_tampered_review(review):
    queue, checkout, directory = review
    for path in ("core/src/aura_core/kernel/permissions.py", "../outside.py",
                 "core/src/aura_core/evolution/self_patch_review.py"):
        with pytest.raises(PatchRejected):
            queue.read_target(path)
    item = queue.stage(queue.read_target(REL), RESPONSE)
    draft = directory / (item["draft_id"] + ".patch-review.json")
    original = draft.read_bytes()
    doc = json.loads(original)
    doc["change"]["new"] = "    return 'tampered'"
    draft.write_text(json.dumps(doc))
    with pytest.raises(PatchRejected):
        export_review_patch(checkout, draft, expected_id=item["draft_id"])
    draft.write_bytes(original)
    (checkout / REL).write_text(SOURCE + "# changed\n")
    with pytest.raises(PatchRejected):
        export_review_patch(checkout, draft, expected_id=item["draft_id"])


def test_provider_neutral_model_stages_data_without_execution(review):
    import asyncio
    queue, checkout, directory = review
    model = SimpleNamespace(complete_json=AsyncMock(return_value=RESPONSE))
    result = asyncio.run(queue.propose_once(model, timeout=5))
    assert result["state"] == "NEEDS_OWNER_REVIEW"
    model.complete_json.assert_awaited_once()
    assert "untrusted_source" in model.complete_json.call_args.kwargs["user_prompt"]
    assert (checkout / REL).read_text() == SOURCE
    assert len(list(directory.glob("*.patch-review.json"))) == 1


def test_stage_operator_applies_only_to_separate_clean_branch(review, tmp_path):
    import importlib.util
    import shutil
    import subprocess
    import sys

    if not shutil.which("git"):
        pytest.skip("Git not installed")
    queue, checkout, directory = review
    item = queue.stage(queue.read_target(REL), RESPONSE)
    draft = directory / (item["draft_id"] + ".patch-review.json")
    isolated = tmp_path / "disposable"
    shutil.copytree(checkout, isolated)

    def git(*args):
        return subprocess.run(["git", "-C", str(isolated), *args],
                              capture_output=True, check=True, text=True).stdout.strip()

    git("init", "-b", "main")
    git("config", "user.name", "AURA Test")
    git("config", "user.email", "test@example.invalid")
    git("config", "core.autocrlf", "false")
    git("remote", "add", "origin", "https://github.com/ArdaNTM/JAS.git")
    git("add", ".")
    git("commit", "-m", "fixture")
    sha = git("rev-parse", "HEAD")

    script = Path(__file__).resolve().parents[1] / "scripts" / "stage_self_patch.py"
    spec = importlib.util.spec_from_file_location("test_stage_self_patch", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    kwargs = dict(expected_base=sha, expected_id=item["draft_id"], live_checkout=checkout)
    with pytest.raises(PatchRejected, match="never main"):
        module.stage_patch(isolated, draft, **kwargs)
    git("switch", "-c", "self-patch/test")
    with pytest.raises(PatchRejected, match="separate"):
        module.stage_patch(checkout, draft, **kwargs)
    with pytest.raises(PatchRejected, match="base changed"):
        module.stage_patch(isolated, draft, **{**kwargs, "expected_base": "0" * 40})
    dirty = isolated / "dirty.txt"
    dirty.write_text("dirty")
    with pytest.raises(PatchRejected, match="clean"):
        module.stage_patch(isolated, draft, **kwargs)
    dirty.unlink()
    if __import__("os").name == "posix":
        private = tmp_path / "private"
        private.mkdir(mode=0o700)
        with pytest.raises(PatchRejected):
            module.prepare_workspace(isolated, private, draft, expected_base=sha, expected_id="0" * 64)
        assert not list(private.iterdir()), "failed review must leave no workspace"
        proof = module.prepare_workspace(isolated, private, draft,
                                         expected_base=sha, expected_id=item["draft_id"])
        made = Path(proof["workspace"])
        assert proof["base_commit"] == sha and proof["target"] == REL
        assert (made / REL).read_text() == SOURCE.replace(RESPONSE["old"], RESPONSE["new"])
        assert (isolated / REL).read_text() == SOURCE
        assert git("status", "--porcelain") == ""
        assert subprocess.check_output(["git", "-C", str(made), "write-tree"], text=True).strip() == proof["staged_tree"]
        assert subprocess.check_output(["git", "-C", str(made), "rev-parse", "HEAD"], text=True).strip() == sha
        assert not subprocess.check_output(["git", "-C", str(made), "remote"], text=True)
        rollback = dict(expected_base=sha, expected_id=item["draft_id"], expected_tree=proof["staged_tree"])
        rollback_plan = module.plan_rollback_workspace(isolated, made, draft, **rollback)
        assert rollback_plan["status"] == "rollback_preflight_only"
        assert rollback_plan["restored_content_sha256"] == __import__("hashlib").sha256(SOURCE.encode()).hexdigest()
        assert rollback_plan["staged_content_sha256"] == __import__("hashlib").sha256((made / REL).read_bytes()).hexdigest()
        assert (made / REL).read_text() == SOURCE.replace(RESPONSE["old"], RESPONSE["new"])
        with pytest.raises(PatchRejected):
            module.plan_rollback_workspace(isolated, made, draft, **{**rollback, "expected_tree": "0" * 40})
        handoff = module.export_workspace(isolated, made, draft, **rollback)
        assert handoff["status"] == "review_handoff_only"
        assert set(handoff) == {"version", "status", "target", "base_commit", "draft_id",
                                "staged_tree", "patch_sha256", "patch"}
        assert handoff["patch"] == export_review_patch(isolated, draft, expected_id=item["draft_id"])
        assert handoff["patch_sha256"] == __import__("hashlib").sha256(handoff["patch"].encode()).hexdigest()
        assert handoff["base_commit"] == sha and handoff["staged_tree"] == proof["staged_tree"]
        assert str(made) not in str(handoff)
        portable = json.dumps(handoff, ensure_ascii=True).encode("ascii")
        matched = module.compare_handoff(handoff, portable + b"\n")
        assert matched["status"] == "snapshot_matched_handoff_only"
        assert set(matched) == {"version", "status", "handoff_sha256"}
        for rejected in (portable + b"  ", portable[:-1] + b', "version":1}',
                         json.dumps({**handoff, "version": True}).encode("ascii"),
                         json.dumps({**handoff, "patch": handoff["patch"].replace("+", "-", 1)}).encode("ascii")):
            with pytest.raises(PatchRejected, match="Handoff"):
                module.compare_handoff(handoff, rejected)
        pair = module.export_source_pair(isolated, made, draft, **rollback)
        assert pair["status"] == "source_pair_review_only"
        assert pair["staged_tree"] == proof["staged_tree"]
        assert pair["patch_sha256"] == handoff["patch_sha256"]
        assert pair["target"] == REL
        assert pair["before"]["text"] == SOURCE
        assert pair["after"]["text"] == SOURCE.replace(RESPONSE["old"], RESPONSE["new"])
        for side in ("before", "after"):
            data = pair[side]["text"].encode("utf-8")
            assert pair[side]["utf8_bytes"] == len(data)
            assert pair[side]["sha256"] == __import__("hashlib").sha256(data).hexdigest()
        assert str(made) not in str(pair)
        with pytest.raises(PatchRejected, match="receipt"):
            module.export_source_pair(isolated, made, draft, **{**rollback, "expected_tree": "0" * 40})
        checks = module.check_workspace(isolated, made, draft, **rollback)
        assert checks["status"] == "static_checks_only"
        assert checks["compiles_without_execution"] is True
        assert checks["added_trailing_whitespace_lines"] == 0
        assert checks["patch_sha256"] == handoff["patch_sha256"]
        assert checks["staged_tree"] == proof["staged_tree"]
        summary = module.inspect_workspace(isolated, made, draft, **rollback)
        assert summary["status"] == "static_effects_review_only"
        assert summary["definitions_changed"] == ["_escape_markdown"]
        assert summary["definitions_added"] == summary["definitions_removed"] == []
        assert summary["other_module_statements_changed"] is False
        assert summary["patch_sha256"] == handoff["patch_sha256"]
        assert summary["staged_tree"] == proof["staged_tree"]
        assert "patch" not in summary and str(made) not in str(summary)
        with pytest.raises(PatchRejected):
            module.inspect_workspace(isolated, made, draft, **{**rollback, "expected_tree": "0" * 40})
        disposition = module.review_disposition(handoff, "changes_requested")
        returned = json.dumps(disposition).encode("ascii")
        reverified = module.export_workspace(isolated, made, draft, **rollback)
        comparison = module.compare_disposition(reverified, returned)
        assert comparison["status"] == "snapshot_matched_opinion_only"
        assert comparison["decision"] == "changes_requested"
        assert set(comparison) == {"version", "status", "decision", "handoff_sha256"}
        with pytest.raises(PatchRejected, match="snapshot"):
            module.compare_disposition({**reverified, "staged_tree": "0" * 40}, returned)
        for malformed in (returned + b" " * 1024, b'{"version":true}',
                          returned[:-1] + b', "decision":"no_findings"}',
                          json.dumps({**disposition, "approve": True}).encode("ascii")):
            with pytest.raises(PatchRejected, match="invalid"):
                module.compare_disposition(reverified, malformed)
        assert (made / REL).read_text() == SOURCE.replace(RESPONSE["old"], RESPONSE["new"])
        with pytest.raises(PatchRejected, match="receipt"):
            module.export_workspace(isolated, made, draft, **{**rollback, "expected_tree": "0" * 40})
        with pytest.raises(PatchRejected, match="receipt"):
            module.rollback_workspace(isolated, made, draft, **{**rollback, "expected_tree": "0" * 40})
        unrelated = made / "untracked.txt"
        unrelated.write_text("Irreplaceable operator work")
        with pytest.raises(PatchRejected, match="outside"):
            module.rollback_workspace(isolated, made, draft, **rollback)
        with pytest.raises(PatchRejected, match="outside"):
            module.export_workspace(isolated, made, draft, **rollback)
        assert unrelated.read_text() == "Irreplaceable operator work"
        unrelated.unlink()
        ordinary_config = (made / ".git" / "config").read_bytes()
        git_calls = []
        original_git = module._git

        def observe_git(directory, *args, **kwargs):
            git_calls.append((directory, args))
            return original_git(directory, *args, **kwargs)

        with (made / ".git" / "config").open("a") as stream:
            stream.write('\n[filter "probe"]\nclean = inert-placeholder\n')
        module._git = observe_git
        try:
            with pytest.raises(PatchRejected, match="Unexpected Git config"):
                module.rollback_workspace(isolated, made, draft, **rollback)
        finally:
            module._git = original_git
        assert git_calls == [(made.parent, ("config", "--file", str(made / ".git" / "config"),
                                            "--no-includes", "--null", "--list"))]
        (made / ".git" / "config").write_bytes(ordinary_config)
        result = module.rollback_workspace(isolated, made, draft, **rollback)
        assert result["status"] == "rolled_back_review_only"
        assert (made / REL).read_text() == SOURCE
        assert (isolated / REL).read_text() == SOURCE
        assert result["restored_tree"] == git("rev-parse", "HEAD^{tree}")
        assert not subprocess.check_output(["git", "-C", str(made), "status", "--porcelain"], text=True)
    assert module.stage_patch(isolated, draft, **kwargs) == REL
    assert git("diff", "--cached", "--name-only") == REL
    assert (isolated / REL).read_text() == SOURCE.replace(RESPONSE["old"], RESPONSE["new"])
    assert (checkout / REL).read_text() == SOURCE
    assert git("rev-parse", "HEAD") == sha


def test_idle_coordinator_runs_review_only_when_opted_in(review):
    import asyncio
    import time
    from aura_core.evolution.autonomous_analyzer import AutonomousAnalyzer
    from aura_core.evolution.evolution_planner import EvolutionPlanner, ProactiveEvolutionCoordinator

    queue, checkout, _ = review
    activity = [time.monotonic()]
    delegate = EvolutionPlanner(AutonomousAnalyzer(checkout), idle_seconds=60,
                                interval_seconds=60, max_cycles=2,
                                last_activity=lambda: activity[0])
    model = SimpleNamespace(complete_json=AsyncMock(return_value=RESPONSE))
    worker = ProactiveEvolutionCoordinator(
        delegate, model=model, memory=SimpleNamespace(), checkout_root=checkout,
        self_patch_review=queue,
    )
    assert asyncio.run(worker.run_once()) == ()
    model.complete_json.assert_not_awaited()
    assert worker.self_patch_proposals() == []
    activity[0] -= 61
    assert asyncio.run(worker.run_once()) == ()
    assert len(worker.self_patch_proposals()) == 1
    assert worker.status()["self_patch_can_apply"] is False
    assert worker.status()["self_patch_review_enabled"] is True
    assert (checkout / REL).read_text() == SOURCE
    plain = ProactiveEvolutionCoordinator(
        delegate, model=model, memory=SimpleNamespace(), checkout_root=checkout,
    )
    assert plain.self_patch_proposals() == []
    assert plain.status()["self_patch_review_enabled"] is False


def test_invalid_model_response_never_creates_artifact(review):
    import asyncio
    queue, checkout, directory = review
    model = SimpleNamespace(complete_json=AsyncMock(return_value={"command": "git push"}))
    with pytest.raises(PatchRejected):
        asyncio.run(queue.propose_once(model, timeout=5))
    assert not list(directory.iterdir())
    assert (checkout / REL).read_text() == SOURCE
