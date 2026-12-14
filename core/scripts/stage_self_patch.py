"""Independent operator handoff: stage one reviewed patch in a disposable clone.

This script is never called by AURA Core, its model, or an MCP provider. It
does not create an approval receipt, execute candidate code, run tests, commit,
push, merge, regenerate release identities or deploy anything.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--checkout", type=Path)
    mode.add_argument("--prepare-under", type=Path, help="Create a disposable staged clone under private 0700 scratch")
    parser.add_argument("--draft", type=Path, required=True)
    parser.add_argument("--expected-base", required=True)
    parser.add_argument("--approve-draft-id", required=True,
                        help="Full digest explicitly selected after human review; not a signed receipt")
    args = parser.parse_args()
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
