"""Independent operator handoff: stage one reviewed patch in a disposable clone.

This script is never called by AURA Core, its model, or an MCP provider. It
does not create an approval receipt, execute candidate code, run tests, commit,
push, merge, regenerate release identities or deploy anything.
"""
from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import stat
import tempfile

from aura_core.evolution.self_patch_review import (
    PatchRejected, TARGETS, export_review_patch,
)


ORIGINS = {
    "https://github.com/ArdaNTM/JAS.git", "https://github.com/ArdaNTM/JAS",
    "git@github.com:ArdaNTM/JAS.git",
}


def _git(directory: Path, *args: str, data: bytes | None = None) -> bytes:
    # Do not inherit alternative repository, index, config or worktree settings.
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="file")
    try:
        result = subprocess.run(
            ["git", "-C", str(directory), "-c", "core.fsmonitor=false",
             "-c", "core.hooksPath=" + os.devnull, *args],
            input=data, capture_output=True, env=env, timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PatchRejected("Local Git staging could not complete") from exc
    if result.returncode != 0:
        raise PatchRejected("Git rejected the requested isolated staging operation")
    return result.stdout


def stage_patch(checkout: Path, draft: Path, *, expected_base: str,
                expected_id: str, live_checkout: Path) -> str:
    """Stage the exact operator-selected patch; refuse main and dirty clones."""
    checkout = checkout.resolve(strict=True)
    live = live_checkout.resolve(strict=True)
    if checkout.is_relative_to(live) or live.is_relative_to(checkout):
        raise PatchRejected("Use a disposable clone separate from the live release")
    gitdir = checkout / ".git"
    if (not gitdir.is_dir() or gitdir.is_symlink()
            or (hasattr(gitdir, "is_junction") and gitdir.is_junction())):
        raise PatchRejected("A standalone disposable Git clone is required")
    if not re.fullmatch(r"[0-9a-f]{40}", expected_base):
        raise PatchRejected("Select the full reviewed base commit SHA")
    if not re.fullmatch(r"[0-9a-f]{64}", expected_id):
        raise PatchRejected("Select the full reviewed draft digest")

    def git(*args: str, data: bytes | None = None) -> bytes:
        return _git(checkout, *args, data=data)

    if Path(os.fsdecode(git("rev-parse", "--show-toplevel").strip())).resolve() != checkout:
        raise PatchRejected("Checkout is not its own Git root")
    origin = git("config", "--local", "--get", "remote.origin.url").decode().strip()
    if origin not in ORIGINS:
        raise PatchRejected("Expected the JAS repository origin")
    branch = git("symbolic-ref", "--short", "HEAD").decode().strip()
    if not re.fullmatch(r"self-patch/[a-zA-Z0-9][a-zA-Z0-9._-]{0,80}", branch):
        raise PatchRejected("Select an isolated self-patch/* branch, never main")
    if git("rev-parse", "HEAD").decode().strip() != expected_base:
        raise PatchRejected("Isolated branch base changed")
    if git("status", "--porcelain=v1", "--untracked-files=all"):
        raise PatchRejected("Isolated checkout must be clean")
    patch = export_review_patch(checkout, draft, expected_id=expected_id).encode("utf-8")
    # The exporter checks exact path/function scope, release/source identities,
    # candidate digest and the operator-selected review digest. Extract the
    # one target from its trusted diff header rather than re-reading the draft.
    header = patch.splitlines()[0].decode("utf-8")
    target = header.removeprefix("--- a/")
    if target not in TARGETS or header != "--- a/" + target:
        raise PatchRejected("Unexpected patch target")
    git("apply", "--check", "--index", "--whitespace=error-all", "-", data=patch)
    git("apply", "--index", "--whitespace=error-all", "-", data=patch)
    if git("diff", "--cached", "--name-only", "-z") != target.encode() + b"\0":
        raise PatchRejected("Unexpected staged file set; inspect the disposable clone")
    if git("diff", "--name-only", "-z"):
        raise PatchRejected("Unexpected unstaged changes; inspect the disposable clone")
    return target


def prepare_workspace(source: Path, private_parent: Path, draft: Path, *,
                      expected_base: str, expected_id: str) -> dict[str, str]:
    """Build and stage a fresh local workspace without running candidate code."""
    source = source.resolve(strict=True)
    parent = private_parent.absolute()
    if parent != parent.resolve(strict=True) or parent.is_relative_to(source):
        raise PatchRejected("Use a private scratch directory outside the trusted checkout")
    info = parent.stat()
    if (os.name != "posix" or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise PatchRejected("Scratch parent must be an operator-owned POSIX 0700 directory")
    if not re.fullmatch(r"[0-9a-f]{40}", expected_base) or not re.fullmatch(r"[0-9a-f]{64}", expected_id):
        raise PatchRejected("Select complete reviewed base and draft identities")
    gitdir = source / ".git"
    if (not gitdir.is_dir() or gitdir.is_symlink() or
            os.path.lexists(gitdir / "objects" / "info" / "alternates")):
        raise PatchRejected("Trusted source must be a standalone checkout without alternate objects")
    origin = _git(source, "config", "--local", "--get", "remote.origin.url").decode().strip()
    if origin not in ORIGINS or _git(source, "rev-parse", "HEAD").decode().strip() != expected_base:
        raise PatchRejected("Trusted JAS checkout or reviewed base identity did not match")

    import shutil
    job = Path(tempfile.mkdtemp(prefix="aura-self-patch-", dir=parent))
    workspace = job / "checkout"
    keep = False
    try:
        _git(job, "clone", "--local", "--no-hardlinks", "--no-checkout",
             "--no-recurse-submodules", "--template=", "--", str(source), str(workspace))
        if os.path.lexists(workspace / ".git" / "objects" / "info" / "alternates"):
            raise PatchRejected("Disposable clone must own its Git objects")
        _git(workspace, "remote", "set-url", "origin", origin)
        _git(workspace, "config", "--local", "core.autocrlf", "false")
        _git(workspace, "-c", "submodule.recurse=false", "switch", "-c",
             "self-patch/review-" + expected_id[:16], expected_base)
        target = stage_patch(workspace, draft, expected_base=expected_base, expected_id=expected_id,
                             live_checkout=source)
        tree = _git(workspace, "write-tree").decode().strip()
        _git(workspace, "remote", "remove", "origin")
        keep = True
        return {"status": "staged_review_only", "workspace": str(workspace), "target": target,
                "base_commit": expected_base, "draft_id": expected_id, "staged_tree": tree}
    finally:
        if not keep:
            shutil.rmtree(job)


def _check_rollback_git_config(gitdir: Path) -> None:
    """Parse only the literal fresh-checkout configuration, outside the repo."""
    config = gitdir / "config"
    for forbidden in (gitdir / "config.worktree", gitdir / "commondir", gitdir / "gitdir"):
        if os.path.lexists(forbidden):
            raise PatchRejected("Unexpected shared worktree configuration")
    info = config.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > 8192:
        raise PatchRejected("Disposable Git config must be a small owned ordinary file")
    raw = _git(gitdir.parent.parent, "config", "--file", str(config), "--no-includes", "--null", "--list")
    allowed = {
        b"core.repositoryformatversion": {b"0"},
        b"core.filemode": {b"true", b"false"},
        b"core.bare": {b"false"},
        b"core.logallrefupdates": {b"true"},
        b"core.autocrlf": {b"false"},
        b"core.ignorecase": {b"true", b"false"},
        b"core.precomposeunicode": {b"true", b"false"},
    }
    seen = set()
    for entry in raw.split(b"\0")[:-1]:
        name, sep, value = entry.partition(b"\n")
        if not sep or name in seen or name not in allowed or value not in allowed[name]:
            raise PatchRejected("Unexpected Git config in the disposable workspace")
        seen.add(name)
    if not raw.endswith(b"\0") or not {b"core.repositoryformatversion", b"core.bare", b"core.autocrlf"} <= seen:
        raise PatchRejected("Disposable Git config does not match the prepared layout")


def _verified_staged_patch(source: Path, workspace: Path, draft: Path, *,
                       expected_base: str, expected_id: str, expected_tree: str) -> tuple[Path, str, str, str, str]:
    """Revalidate the selected review, workspace and exact staged bytes."""
    source = source.resolve(strict=True)
    workspace = workspace.absolute()
    job = workspace.parent
    if (os.name != "posix" or workspace != workspace.resolve(strict=True)
            or workspace.name != "checkout" or not job.name.startswith("aura-self-patch-")
            or workspace.is_relative_to(source) or source.is_relative_to(workspace)):
        raise PatchRejected("Use a disposable checkout created by --prepare-under")
    for folder in (job, job.parent):
        info = folder.stat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise PatchRejected("Use the original owner-private disposable workspace")
    gitdir = workspace / ".git"
    if (not gitdir.is_dir() or gitdir.is_symlink() or
            os.path.lexists(gitdir / "objects" / "info" / "alternates")):
        raise PatchRejected("A standalone disposable Git clone is required")
    _check_rollback_git_config(gitdir)
    if (not re.fullmatch(r"[0-9a-f]{40}", expected_base)
            or not re.fullmatch(r"[0-9a-f]{64}", expected_id)
            or not re.fullmatch(r"[0-9a-f]{40}", expected_tree)):
        raise PatchRejected("Complete reviewed base, draft and staged Git tree identities are required")
    if _git(source, "rev-parse", "HEAD").strip() != expected_base.encode():
        raise PatchRejected("Trusted checkout no longer matches the reviewed base")
    patch = export_review_patch(source, draft, expected_id=expected_id)
    header = patch.splitlines()[0]
    target = header.removeprefix("--- a/")
    if target not in TARGETS or header != "--- a/" + target:
        raise PatchRejected("Unexpected patch target")

    def git(*args: str, data: bytes | None = None) -> bytes:
        return _git(workspace, *args, data=data)

    if (Path(os.fsdecode(git("rev-parse", "--show-toplevel").strip())).resolve() != workspace
            or git("remote") or git("symbolic-ref", "--short", "HEAD").strip()
            != ("self-patch/review-" + expected_id[:16]).encode()
            or git("rev-parse", "HEAD").strip() != expected_base.encode()):
        raise PatchRejected("Disposable branch identity differs from the review")
    if git("status", "--porcelain=v1", "--untracked-files=all", "-z") != b"M  " + target.encode() + b"\0":
        raise PatchRejected("Workspace contains changes outside the exact staged review")
    if git("write-tree").strip() != expected_tree.encode():
        raise PatchRejected("Staged Git tree does not match the operator-selected receipt")
    base_mode = git("ls-tree", "HEAD", "--", target).split(maxsplit=1)[0]
    index_mode = git("ls-files", "--stage", "--", target).split(maxsplit=1)[0]
    before = git("show", "HEAD:" + target).decode("utf-8")
    after = git("show", ":" + target).decode("utf-8")
    actual = "".join(difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True),
        fromfile="a/" + target, tofile="b/" + target, n=3,
    ))
    if base_mode != b"100644" or index_mode != base_mode or actual != patch:
        raise PatchRejected("Staged bytes do not match the independently regenerated review")

    return workspace, target, patch, before, after


def export_workspace(source: Path, workspace: Path, draft: Path, *,
                     expected_base: str, expected_id: str, expected_tree: str) -> dict[str, str | int]:
    """Return one inert handoff record, never approval or execution authority."""
    _, target, patch, _, _ = _verified_staged_patch(
        source, workspace, draft, expected_base=expected_base, expected_id=expected_id,
        expected_tree=expected_tree,
    )
    return {"version": 1, "status": "review_handoff_only", "target": target,
            "base_commit": expected_base, "draft_id": expected_id, "staged_tree": expected_tree,
            "patch_sha256": hashlib.sha256(patch.encode("utf-8")).hexdigest(), "patch": patch}


def export_source_pair(source: Path, workspace: Path, draft: Path, *,
                       expected_base: str, expected_id: str, expected_tree: str) -> dict:
    """Emit the two exact versions of the reviewed target for an offline comparison."""
    _, target, patch, before, after = _verified_staged_patch(
        source, workspace, draft, expected_base=expected_base, expected_id=expected_id,
        expected_tree=expected_tree,
    )

    def snapshot(content: str) -> dict[str, str | int]:
        raw = content.encode("utf-8")
        return {"utf8_bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
                "text": content}

    return {"version": 1, "status": "source_pair_review_only", "target": target,
            "base_commit": expected_base, "draft_id": expected_id, "staged_tree": expected_tree,
            "patch_sha256": hashlib.sha256(patch.encode("utf-8")).hexdigest(),
            "before": snapshot(before), "after": snapshot(after)}


def inspect_workspace(source: Path, workspace: Path, draft: Path, *,
                      expected_base: str, expected_id: str, expected_tree: str) -> dict:
    """Compare top-level Python definitions without importing either revision."""
    _, target, patch, before, after = _verified_staged_patch(
        source, workspace, draft, expected_base=expected_base, expected_id=expected_id,
        expected_tree=expected_tree,
    )

    def summarize(body: str) -> tuple[dict[str, list[str]], list[str]]:
        definitions: dict[str, list[str]] = {}
        other = []
        for node in ast.parse(body).body:
            shape = ast.dump(node, include_attributes=False)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                definitions.setdefault(node.name, []).append(shape)
            else:
                other.append(shape)
        return definitions, other

    try:
        old, old_other = summarize(before)
        new, new_other = summarize(after)
    except (SyntaxError, ValueError, RecursionError):
        raise PatchRejected("Cannot inspect the exact snapshots as Python syntax") from None
    return {
        "version": 1, "status": "static_effects_review_only", "target": target,
        "base_commit": expected_base, "staged_tree": expected_tree, "draft_id": expected_id,
        "patch_sha256": hashlib.sha256(patch.encode("utf-8")).hexdigest(),
        "definitions_added": sorted(new.keys() - old.keys()),
        "definitions_removed": sorted(old.keys() - new.keys()),
        "definitions_changed": sorted(name for name in old.keys() & new.keys() if old[name] != new[name]),
        "other_module_statements_changed": old_other != new_other,
    }


def check_workspace(source: Path, workspace: Path, draft: Path, *,
                    expected_base: str, expected_id: str, expected_tree: str) -> dict:
    """Check exact staged data without executing or importing it."""
    _, target, patch, _, after = _verified_staged_patch(
        source, workspace, draft, expected_base=expected_base, expected_id=expected_id,
        expected_tree=expected_tree,
    )
    syntax_ok = True
    try:
        # Compilation checks context rules such as return outside a function.
        # The code object is discarded, never executed or written to disk.
        compile(after, "<reviewed-python>", "exec", dont_inherit=True, optimize=0)
    except (SyntaxError, ValueError, RecursionError):
        syntax_ok = False
    trailing = sum(line[1:].rstrip("\r\n").endswith((" ", "\t"))
                   for line in patch.splitlines(keepends=True)[2:]
                   if line.startswith("+"))
    return {"version": 1, "status": "static_checks_only", "target": target,
            "base_commit": expected_base, "staged_tree": expected_tree, "draft_id": expected_id,
            "patch_sha256": hashlib.sha256(patch.encode("utf-8")).hexdigest(),
            "compiles_without_execution": syntax_ok, "added_trailing_whitespace_lines": trailing}


REVIEW_DECISIONS = ("no_findings", "changes_requested", "deferred")


def _handoff_digest(handoff: dict[str, str | int]) -> str:
    payload = json.dumps(handoff, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


def _handoff_wire_limit(handoff: dict[str, str | int]) -> int:
    return len(json.dumps(handoff, ensure_ascii=True, sort_keys=True).encode("ascii")) + 1


def compare_handoff(handoff: dict[str, str | int], raw: bytes) -> dict[str, str | int]:
    """Compare a portable artifact without executing or returning supplied content."""
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate keys")
        return obj

    try:
        if len(raw) > _handoff_wire_limit(handoff):
            raise ValueError("oversized")
        received = json.loads(raw.decode("ascii"), object_pairs_hook=unique)
        if not isinstance(received, dict) or type(received.get("version")) is not int or received != handoff:
            raise ValueError("artifact mismatch")
    except (ValueError, RecursionError):
        raise PatchRejected("Handoff is invalid or does not match this review snapshot") from None
    return {"version": 1, "status": "snapshot_matched_handoff_only", "handoff_sha256": _handoff_digest(handoff)}


def review_disposition(handoff: dict[str, str | int], decision: str) -> dict[str, str | int]:
    if decision not in REVIEW_DECISIONS:
        raise PatchRejected("Unknown review disposition")
    return {"version": 1, "status": "review_disposition_only", "decision": decision,
            "handoff_sha256": _handoff_digest(handoff)}


def compare_disposition(handoff: dict[str, str | int], raw: bytes) -> dict[str, str | int]:
    """Bind the returned opinion to the independently reverified local snapshot."""
    try:
        if len(raw) > 1024:
            raise ValueError("oversized")

        def unique(pairs):
            obj = dict(pairs)
            if len(obj) != len(pairs):
                raise ValueError("duplicate keys")
            return obj

        receipt = json.loads(raw.decode("ascii"), object_pairs_hook=unique)
        if not isinstance(receipt, dict) or type(receipt.get("version")) is not int:
            raise ValueError("invalid shape")
        expected = review_disposition(handoff, receipt.get("decision"))
        if receipt != expected:
            raise ValueError("snapshot mismatch")
    except (ValueError, RecursionError):
        raise PatchRejected("Disposition is invalid or does not match this review snapshot") from None
    return {**expected, "status": "snapshot_matched_opinion_only"}

def plan_rollback_workspace(source: Path, workspace: Path, draft: Path, *,
                            expected_base: str, expected_id: str, expected_tree: str) -> dict[str, str]:
    """Prove reverse applicability against the approved index; do not modify it."""
    workspace, target, patch, before, after = _verified_staged_patch(
        source, workspace, draft, expected_base=expected_base, expected_id=expected_id,
        expected_tree=expected_tree,
    )
    _git(workspace, "apply", "--reverse", "--check", "--index", "-", data=patch.encode("utf-8"))
    return {"status": "rollback_preflight_only", "target": target,
            "base_commit": expected_base, "draft_id": expected_id, "staged_tree": expected_tree,
            "staged_content_sha256": hashlib.sha256(after.encode("utf-8")).hexdigest(),
            "restored_content_sha256": hashlib.sha256(before.encode("utf-8")).hexdigest()}


def rollback_workspace(source: Path, workspace: Path, draft: Path, *,
                       expected_base: str, expected_id: str, expected_tree: str) -> dict[str, str]:
    """Reverse only the exact reviewed staged change in its disposable clone."""
    workspace, target, patch, _, _ = _verified_staged_patch(
        source, workspace, draft, expected_base=expected_base, expected_id=expected_id,
        expected_tree=expected_tree,
    )

    def git(*args: str, data: bytes | None = None) -> bytes:
        return _git(workspace, *args, data=data)

    git("apply", "--reverse", "--check", "--index", "-", data=patch.encode("utf-8"))
    git("apply", "--reverse", "--index", "-", data=patch.encode("utf-8"))
    restored = git("write-tree").strip()
    if (restored != git("rev-parse", "HEAD^{tree}").strip()
            or git("status", "--porcelain=v1", "--untracked-files=all", "-z")):
        raise PatchRejected("Rollback did not restore the clean reviewed base")
    return {"status": "rolled_back_review_only", "workspace": str(workspace), "target": target,
            "base_commit": expected_base, "draft_id": expected_id, "restored_tree": restored.decode()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--checkout", type=Path)
    mode.add_argument("--prepare-under", type=Path, help="Create a disposable staged clone under private 0700 scratch")
    mode.add_argument("--plan-rollback-checkout", type=Path, help="Check exact rollback without changing the workspace")
    mode.add_argument("--rollback-checkout", type=Path, help="Reverse the exact approved stage in a disposable clone")
    mode.add_argument("--export-checkout", type=Path,
                      help="Print portable review-only JSON from the exact staged clone")
    mode.add_argument("--export-source-pair", type=Path,
                      help="Print both exact versions of the one reviewed target as local JSON")
    mode.add_argument("--inspect-checkout", type=Path, help="Compare verified Python syntax without importing code")
    mode.add_argument("--check-checkout", type=Path, help="Run fixed static checks without executing candidate code")
    opinion = parser.add_mutually_exclusive_group()
    opinion.add_argument("--record-review-disposition", choices=REVIEW_DECISIONS,
                         help="Return a snapshot-bound opinion only, not approval")
    opinion.add_argument("--compare-review-disposition", action="store_true",
                         help="Compare one limited disposition from stdin, not an authorization check")
    opinion.add_argument("--compare-review-handoff", action="store_true",
                         help="Compare one portable handoff from stdin with the exact staged snapshot")
    parser.add_argument("--expected-staged-tree", help="Exact preparation tree for reviewed inspection, export, checks or rollback")
    parser.add_argument("--draft", type=Path, required=True)
    parser.add_argument("--expected-base", required=True)
    parser.add_argument("--approve-draft-id", required=True,
                        help="Full digest explicitly selected after human review; not a signed receipt")
    args = parser.parse_args()
    if (args.record_review_disposition or args.compare_review_disposition or args.compare_review_handoff) and args.export_checkout is None:
        parser.error("Review comparison or disposition requires --export-checkout")
    if args.export_source_pair is not None:
        if not args.expected_staged_tree:
            parser.error("--export-source-pair requires --expected-staged-tree")
        pair = export_source_pair(Path(__file__).resolve().parents[2], args.export_source_pair, args.draft,
                                  expected_base=args.expected_base, expected_id=args.approve_draft_id,
                                  expected_tree=args.expected_staged_tree)
        print(json.dumps(pair, ensure_ascii=True, sort_keys=True))
        return 0
    if args.check_checkout is not None:
        if not args.expected_staged_tree:
            parser.error("--check-checkout requires --expected-staged-tree")
        checks = check_workspace(Path(__file__).resolve().parents[2], args.check_checkout, args.draft,
                                 expected_base=args.expected_base, expected_id=args.approve_draft_id,
                                 expected_tree=args.expected_staged_tree)
        print(json.dumps(checks, ensure_ascii=True, sort_keys=True))
        return 0 if checks["compiles_without_execution"] and not checks["added_trailing_whitespace_lines"] else 1
    if args.inspect_checkout is not None:
        if not args.expected_staged_tree:
            parser.error("--inspect-checkout requires --expected-staged-tree")
        summary = inspect_workspace(Path(__file__).resolve().parents[2], args.inspect_checkout, args.draft,
                                    expected_base=args.expected_base, expected_id=args.approve_draft_id,
                                    expected_tree=args.expected_staged_tree)
        print(json.dumps(summary, ensure_ascii=True, sort_keys=True))
        return 0
    if args.export_checkout is not None:
        if not args.expected_staged_tree:
            parser.error("--export-checkout requires --expected-staged-tree")
        handoff = export_workspace(Path(__file__).resolve().parents[2], args.export_checkout, args.draft,
                                   expected_base=args.expected_base, expected_id=args.approve_draft_id,
                                   expected_tree=args.expected_staged_tree)
        if args.record_review_disposition:
            handoff = review_disposition(handoff, args.record_review_disposition)
        elif args.compare_review_disposition:
            handoff = compare_disposition(handoff, sys.stdin.buffer.read(1025))
        elif args.compare_review_handoff:
            handoff = compare_handoff(handoff, sys.stdin.buffer.read(_handoff_wire_limit(handoff) + 1))
        print(json.dumps(handoff, ensure_ascii=True, sort_keys=True))
        return 0
    if args.plan_rollback_checkout is not None:
        if not args.expected_staged_tree:
            parser.error("--plan-rollback-checkout requires --expected-staged-tree")
        plan = plan_rollback_workspace(Path(__file__).resolve().parents[2], args.plan_rollback_checkout, args.draft,
                                       expected_base=args.expected_base, expected_id=args.approve_draft_id,
                                       expected_tree=args.expected_staged_tree)
        print(json.dumps(plan, ensure_ascii=True, sort_keys=True))
        return 0
    if args.rollback_checkout is not None:
        if not args.expected_staged_tree:
            parser.error("--rollback-checkout requires --expected-staged-tree")
        proof = rollback_workspace(Path(__file__).resolve().parents[2], args.rollback_checkout, args.draft,
                                   expected_base=args.expected_base, expected_id=args.approve_draft_id,
                                   expected_tree=args.expected_staged_tree)
        print(json.dumps(proof, ensure_ascii=True, sort_keys=True))
        return 0
    if args.expected_staged_tree is not None:
        parser.error("--expected-staged-tree is only accepted for reviewed inspection, export, checks or rollback")
    if args.prepare_under is not None:
        proof = prepare_workspace(Path(__file__).resolve().parents[2], args.prepare_under, args.draft,
                                  expected_base=args.expected_base, expected_id=args.approve_draft_id)
        print(json.dumps(proof, ensure_ascii=True, sort_keys=True))
        return 0
    target = stage_patch(
        args.checkout, args.draft, expected_base=args.expected_base,
        expected_id=args.approve_draft_id, live_checkout=Path(__file__).resolve().parents[2],
    )
    print("Staged for independent review only:", target)
    print("No candidate executed. Tests, release lock, PR and Owner promotion still required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
