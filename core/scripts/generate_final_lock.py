from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


EXCLUDED_PARTS = {
    ".git",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    "dist",
    ".aura-backup",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
}


def git_commit() -> str:
    try:
        return subprocess.check_output(
            [
                "git",
                "rev-parse",
                "HEAD",
            ],
            cwd=ROOT,
            text=True,
        ).strip()
    except Exception:
        return "uncommitted"


def included(path: Path) -> bool:
    if any(part in EXCLUDED_PARTS for part in path.parts):
        return False

    if path.name.endswith(".aura-backup") or any(part.endswith(".egg-info") for part in path.parts):
        return False

    if path.name.endswith(".pyc"):
        return False

    return path.is_file()


def files_to_hash() -> list[Path]:
    roots = (
        ROOT / ".gitattributes",
        ROOT / "core" / "src",
        # Protect attestor signer and release-lock scripts as executable assets.
        ROOT / "core" / "scripts" / "evolution_attestor_sign.py",
        ROOT / "core" / "scripts" / "start_owner_control_plane.py",
        ROOT / "core" / "scripts" / "enroll_local_owner.py",
        ROOT / "core" / "tests" / "test_owner_enrollment.py",
        ROOT / "core" / "scripts" / "provision_windows_owner.ps1",
        # Scope-controlled Windows Owner autonomy bootstrap and lifecycle.
        ROOT / "scripts" / "setup-autonomous-aura.ps1",
        ROOT / "scripts" / "Register-AuraIndependentAttestor.ps1",
        ROOT / "core" / "tests" / "test_evolution_multi_provider_stability.py",
        ROOT / "core" / "tests" / "test_self_patch_review.py",
        ROOT / "core" / "tests" / "test_astral_hud_contract.py",
        ROOT / "core" / "tests" / "test_startup_responsiveness.py",
        ROOT / "core" / "tests" / "test_jarvis_voice_attestor_reliability.py",
        ROOT / "core" / "tests" / "test_voice_transcription_api.py",
        ROOT / "core" / "tests" / "test_jarvis_new_subsystems.py",
        ROOT / "core" / "scripts" / "prepare_stt.py",
        ROOT / "core" / "scripts" / "piper_tts_mcp.py",
        ROOT / "docs" / "22_IMPLEMENTATION" / "AURA_JARVIS_LOCAL_SUBSYSTEMS.md",
        ROOT / "core" / "tests" / "test_mcp_timeout_real_sdk.py",
        ROOT / "core" / "tests" / "test_full_duplex_session.py",
        ROOT / "scripts" / "test-aura-processes.ps1",
        ROOT / "core" / "scripts" / "stage_self_patch.py",
        ROOT / "docs" / "22_IMPLEMENTATION" / "AURA_GOVERNED_SELF_CODE_IMPROVEMENT.md",
        ROOT / "scripts" / "launch-aura-desktop.ps1",
        ROOT / "scripts" / "aura-processes.ps1",
        ROOT / "core" / "tests" / "test_evolution_windows_job_optin.py",
        ROOT / "core" / "tests" / "test_evolution_windows_live_recovery.py",
        ROOT / "core" / "tests" / "test_evolution_python_mcp_multimodule.py",
        ROOT / ".github" / "workflows" / "aura-windows-launcher.yml",
        ROOT / ".github" / "workflows" / "aura-windows-owner-security.yml",
        ROOT / "core" / "scripts" / "generate_final_lock.py",
        ROOT / "core" / "scripts" / "verify_final_lock.py",
        # Stage C acceptance scripts and the governance test workflow are release-critical.
        ROOT / "core" / "scripts" / "osworld_v2_lab.py",
        ROOT / "core" / "scripts" / "hardware_stage_c_acceptance.py",
        ROOT / ".github" / "workflows" / "aura-stage-c-assurance.yml",
        ROOT / ".github" / "workflows" / "aura-secure-evolution.yml",
        ROOT / ".github" / "workflows" / "aura-physical-trust-acceptance.yml",
        ROOT / ".github" / "workflows" / "aura-real-hardware-osworld.yml",
        ROOT / ".github" / "workflows" / "aura-osworld-secure-live.yml",
        ROOT / "core" / "scripts" / "osworld_secure_worker.py",
        ROOT / "core" / "scripts" / "osworld_gateway_support.py",
        ROOT / "core" / "scripts" / "attest_osworld_network.py",
        ROOT / "core" / "tests" / "test_osworld_secure_live.py",
        ROOT / "core" / "tests" / "test_audit_broker_protocol.py",
        ROOT / "core" / "tests" / "test_audit_broker_security.py",
        ROOT / "core" / "tests" / "test_audit_broker_service.py",
        ROOT / "core" / "tests" / "test_audit_broker_client.py",
        ROOT / "core" / "tests" / "test_audit_broker_f23.py",
        ROOT / "core" / "tests" / "test_audit_broker_attestor.py",
        ROOT / "core" / "tests" / "test_audit_broker_boundary.py",
        ROOT / "core" / "tests" / "test_audit_broker_vm_executor.py",
        ROOT / "core" / "tests" / "test_audit_broker_host_runtime.py",
        ROOT / "core" / "tests" / "test_audit_broker_readiness.py",
        ROOT / "core" / "scripts" / "preflight_osworld_f26.py",
        ROOT / "core" / "scripts" / "aura_ubuntu_broker_forced_command.py",
        ROOT / "core" / "scripts" / "aura_ubuntu_broker_policy.py",
        ROOT / "core" / "scripts" / "aura_ubuntu_broker_helper.py",
        ROOT / "core" / "tests" / "test_audit_broker_ubuntu_transport.py",
        # F2.7: independent operator activation, replay and offline promotion.
        ROOT / "core" / "tests" / "test_audit_broker_f27_activation.py",
        ROOT / "core" / "tests" / "test_audit_broker_f27_bridge.py",
        ROOT / "scripts" / "Invoke-AuraF27OfflinePromotion.ps1",
        ROOT / "scripts" / "Test-AuraF27SealedRuntimeToken.ps1",
        ROOT / "scripts" / "Test-AuraF27NativeRuntimeToken.ps1",
        ROOT / "scripts" / "Invoke-AuraF27BuildRuntime.ps1",
        ROOT / "scripts" / "verify_f27_runtime_imports.py",
        ROOT / "docs" / "aura-f27-operator-acceptance.md",
        ROOT / ".github" / "workflows" / "aura-f27-offline.yml",
        ROOT / "release-manifest.f26.json",
        ROOT / "core" / "scripts" / "inspect_osworld_docker_boundary.py",
        ROOT / "core" / "scripts" / "aura_docker_broker_service.py",
        ROOT / "core" / "scripts" / "physical_webauthn_probe.py",
        ROOT / "core" / "scripts" / "physical_microphone_probe.py",
        ROOT / "core" / "scripts" / "verify_physical_hardware.py",
        ROOT / "core" / "scripts" / "run_osworld_v2_live.py",
        ROOT / "core" / "tests" / "test_real_hardware_osworld.py",
        ROOT / "core" / "scripts" / "start_pinned_egress_proxy.py",
        # Integrate opt-in voice artifacts and the privileged Electron shell.
        ROOT / "core" / "scripts" / "install_nirvana_voice_models.py",
        ROOT / "core" / "scripts" / "kokoro_tts_mcp.py",
        ROOT / "core" / "scripts" / "local_research_mcp.py",
        ROOT / "core" / "scripts" / "aura_local_filesystem_mcp.py",
        ROOT / "aura-ui" / "index.html",
        ROOT / "aura-ui" / "public" / "aura.webmanifest",
        ROOT / "aura-ui" / "public" / "app-icons",
        ROOT / "aura-ui" / "tests" / "installable-web.test.mjs",
        ROOT / "aura-ui" / "tests" / "browser-connection-smoke.mjs",
        ROOT / "aura-ui" / "tests" / "product-frame.test.mjs",
        ROOT / "aura-ui" / "tests" / "local-product-camera-browser.mjs",
        ROOT / "aura-ui" / "tests" / "scene-camera-session.test.mjs",
        ROOT / "core" / "tests" / "test_product_frame.py",
        ROOT / "aura-ui" / "tests" / "voice-home.test.mjs",
        ROOT / "aura-ui" / "tests" / "voice-output-measurement.test.mjs",
        ROOT / "aura-ui" / "tests" / "voice-stage-timing.test.mjs",
        ROOT / "aura-ui" / "tests" / "voice-model-text-timing.test.mjs",
        ROOT / "aura-ui" / "tests" / "voice-model-text-browser-smoke.mjs",
        ROOT / "aura-ui" / "tests" / "voice-prefetch-speech.test.mjs",
        ROOT / "aura-ui" / "tests" / "voice-prefetch-browser-smoke.mjs",
        ROOT / "aura-ui" / "tests" / "incremental-voice-browser.mjs",
        ROOT / "aura-ui" / "tests" / "incremental-speech.test.mjs",
        ROOT / "aura-ui" / "tests" / "voice-review.test.mjs",
        ROOT / "aura-ui" / "tests" / "voice-review-send-browser-smoke.mjs",
        ROOT / "docs" / "22_IMPLEMENTATION" / "AURA_SES_METNI_INCELEME.md",
        ROOT / "aura-ui" / "tests" / "voice-output-browser-smoke.mjs",
        ROOT / ".github" / "workflows" / "aura-voice-output-measurement.yml",
        ROOT / "docs" / "22_IMPLEMENTATION" / "AURA_SES_CIKIS_OLCUMU.md",
        ROOT / "core" / "tests" / "test_first_party_chat_memory.py",
        ROOT / "aura-ui" / "tests" / "memory-reflection-browser.mjs",
        ROOT / "core" / "tests" / "test_oci_a1_core_launch.py",
        ROOT / "core" / "tests" / "test_oci_a1_state.py",
        ROOT / "core" / "tests" / "test_oci_a1_verify_install.py",
        ROOT / "core" / "tests" / "test_oci_a1_verify_runtime.py",
        ROOT / "core" / "tests" / "test_oci_a1_source_bundle.py",
        ROOT / "core" / "tests" / "test_oci_a1_web_bundle.py",
        ROOT / "core" / "tests" / "test_oci_a1_candidate.py",
        ROOT / "core" / "tests" / "test_oci_a1_candidate_rehearse.py",
        ROOT / "core" / "tests" / "test_oci_a1_candidate_rollout_rehearse.py",
        ROOT / "core" / "tests" / "test_oci_a1_host.py",
        ROOT / "core" / "tests" / "test_device_conversation.py",
        ROOT / "core" / "tests" / "test_device_sessions.py",
        ROOT / "scripts" / "aura_device_chat.py",
        ROOT / "scripts" / "local_gpu_exchange.py",
        ROOT / "scripts" / "local_gpu_handoff.py",
        ROOT / "scripts" / "local_gpu_worker.py",
        ROOT / "scripts" / "https_chat" / "gateway.py",
        ROOT / "scripts" / "https_chat" / "index.html",
        ROOT / "scripts" / "https_chat" / "chat.js",
        ROOT / "scripts" / "https_chat" / "README.tr.md",
        ROOT / "scripts" / "local_chat_demo" / "preview.py",
        ROOT / "scripts" / "local_chat_demo" / "local_http.py",
        ROOT / "scripts" / "local_chat_demo" / "preview.html",
        ROOT / "scripts" / "local_chat_demo" / "demo.css",
        ROOT / "scripts" / "local_chat_demo" / "demo.js",
        ROOT / "tests" / "device" / "test_aura_device_chat.py",
        ROOT / ".github" / "workflows" / "aura-device-chat.yml",
        ROOT / "core" / "deployment" / "oci",
        ROOT / ".github" / "workflows" / "aura-oci-a1-smoke.yml",
        ROOT / ".github" / "workflows" / "aura-oci-a1-paired-candidate.yml",
        ROOT / "aura-ui" / "public" / "aura-pcm-worklet.js",
        ROOT / "aura-ui" / "public" / "recovery.html",
        ROOT / "aura-ui" / "public" / "aura-recovery.css",
        ROOT / "aura-ui" / "tests" / "recovery-shell.test.mjs",
        ROOT / "aura-ui" / "electron-main.cjs",
        ROOT / "aura-ui" / "electron-preload.cjs",
        ROOT / "core" / "pyproject.toml",
        ROOT / "core" / "uv.lock",
        ROOT / "aura-ui" / "src",
        ROOT / "aura-ui" / "tests" / "aura-hud-shell.test.mjs",
        ROOT / "aura-ui" / "package.json",
        ROOT / "aura-ui" / "package-lock.json",
        ROOT / "aura-ui" / "vite.config.ts",
        ROOT / "aura-ui" / "hand-runtime",
        ROOT / "scripts" / "check_offline_hand_wasm.mjs",
        ROOT / "scripts" / "offline-hand-asset-pins.json",
        ROOT / "scripts" / "check_local_hand_assets.py",
        ROOT / "core" / "frontend" / "package.json",
        ROOT / "core" / "frontend" / "package-lock.json",
    )

    result: list[Path] = []

    for root in roots:
        if root.is_file():
            if included(root):
                result.append(root)
            continue

        if root.exists():
            result.extend(
                path
                for path in root.rglob("*")
                if included(path)
            )

    # Local editable installs can create untracked *.egg-info metadata under
    # core/src. The release inventory is the checked-in source set, not build
    # output. Never silently accept extra executable files in source roots.
    try:
        tracked = {
            (ROOT / raw.decode("utf-8")).resolve()
            for raw in subprocess.check_output(
                ["git", "ls-files", "--cached", "-z"], cwd=ROOT,
            ).split(bytes([0])) if raw
        }
    except (OSError, UnicodeError, subprocess.CalledProcessError) as exc:
        raise RuntimeError("Cannot establish tracked release source inventory") from exc

    # Block unexpected executable content that could be importable/served even
    # if it was not committed. Benign generated non-code metadata is ignored.
    executable_suffixes = {".py", ".pyi", ".pyd", ".so", ".dll",
                           ".exe", ".js", ".jsx", ".ts", ".tsx", ".cjs", ".mjs"}
    unexpected = sorted(
        path.relative_to(ROOT).as_posix() for path in result
        if path.resolve() not in tracked
        and path.suffix.lower() in executable_suffixes
    )
    if unexpected:
        raise ValueError("Untracked executable release source refused: "
                         + ", ".join(unexpected[:12]))
    return sorted(
        {path for path in result if path.resolve() in tracked},
        key=lambda path: str(path.relative_to(ROOT)).lower(),
    )


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)

    return digest.hexdigest()


def compute_release_digest(
    entries: list[tuple[str, str]],
) -> str:
    digest = hashlib.sha256()

    for relative, file_digest in entries:
        line = f"{relative}\t{file_digest}\n".encode(
            "utf-8"
        )
        digest.update(line)

    return digest.hexdigest()


def main() -> int:
    entries: list[tuple[str, str]] = []

    for path in files_to_hash():
        relative = str(
            path.relative_to(ROOT)
        ).replace("\\", "/")

        entries.append(
            (
                relative,
                hash_file(path),
            )
        )

    release_digest = compute_release_digest(entries)

    manifest = {
        "schema": "aura.release-lock.v2",
        "version": "1.0.0-final",
        "status": "production-locked",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "algorithm": "SHA-256",
        "release_digest": f"sha256:{release_digest}",
        "file_count": len(entries),
        "files": [
            {
                "path": relative,
                "sha256": digest,
            }
            for relative, digest in entries
        ],
        "governance": "JAS-Framework",
    }

    output = ROOT / "release-manifest.final.json"

    output.write_text(
        json.dumps(
            manifest,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print(
        "AURA release lock generated:"
    )
    print(output)
    print(
        f"release_digest=sha256:{release_digest}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())