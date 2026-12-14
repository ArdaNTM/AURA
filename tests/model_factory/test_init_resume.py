"""Entrypoint fixture: no WSL state, CUDA, wheels, or private inputs touched."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[2] / "scripts" / "model_factory" / "model-factory.sh"


@unittest.skipUnless(sys.platform == "linux" and shutil.which("flock"), "Linux Bash entrypoint")
class ModelFactoryInit(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        home = Path(temporary.name)
        self.root = home / "factory"
        self.root.mkdir(mode=0o700)
        proc = home / "kernel"
        proc.write_text("6.6.1-microsoft-standard-WSL2\n", encoding="ascii")
        src = SOURCE.read_text(encoding="utf-8")
        # Replace fixture paths only; all init and refusal logic runs unchanged.
        assert src.count("root=/opt/aura-model-factory") == 1
        self.script = home / SOURCE.name
        self.script.write_text(src.replace("root=/opt/aura-model-factory", f'root="{self.root}"')
                               .replace("/proc/sys/kernel/osrelease", f'"{proc}"'), encoding="utf-8")
        self.lockfile = home / "train-cu128.lock"
        self.lockfile.write_bytes(b"fixture exact lock bytes\n")
        shims = home / "bin"
        shims.mkdir()
        self.log = home / "uv.log"
        self.incomplete = home / "interrupt-once"
        self.env = {**os.environ, "PATH": f"{shims}:/usr/bin:/bin", "WSL_DISTRO_NAME": "AURA-Model-Factory",
                    "TEST_LOG": str(self.log), "TEST_INTERRUPT": str(self.incomplete),
                    "UV_TARGET": str(home / "must-not-use"), "UV_EXTRA_INDEX_URL": "http://127.0.0.1:99"}
        self.bin(shims, "uname", "printf 'x86_64\\n'\n")
        self.bin(shims, "findmnt", "printf 'ext4\\n'\n")
        self.bin(shims, "id", "printf '1000\\n'\n")
        self.bin(shims, "python3.12", 'echo python >>"$TEST_LOG"\n')
        self.bin(shims, "uv", r'''
case "$1" in
  --version) echo 'uv 0.13.13 (fixture)';;
  venv)
    [[ "$2" == --allow-existing && "$3" == --no-python-downloads ]] || exit 81
    echo venv >>"$TEST_LOG"
    target=${!#}
    mkdir -p "$target/bin"
    ln -s "$(command -v python3.12)" "$target/bin/python"
    printf 'fixture=1\n' > "$target/pyvenv.cfg"
    ;;
  pip)
    [[ ! -v UV_TARGET && ! -v UV_EXTRA_INDEX_URL ]] || exit 85
    [[ "$2" == sync && "$3" == --require-hashes && "$4" == --no-build &&
       "$5" == --torch-backend && "$6" == cu128 ]] || exit 82
    [[ $(cat "${!#}") == 'fixture exact lock bytes' ]] || exit 83
    echo sync >>"$TEST_LOG"
    if [[ ! -e "$TEST_INTERRUPT" ]]; then
      touch "$TEST_INTERRUPT"; exit 91
    fi
    ;;
  *) exit 84;;
esac
''')

    @staticmethod
    def bin(directory, name, script):
        dest = directory / name
        dest.write_text("#!/usr/bin/env bash\nset -eu\n" + script, encoding="utf-8")
        dest.chmod(0o700)

    def cli(self, operation="init"):
        return subprocess.run(["bash", str(self.script), operation], capture_output=True,
                              env=self.env, text=True, timeout=10)

    def test_limit_download_failure_then_retry_ready_is_idempotent(self):
        first = self.cli()
        self.assertEqual(first.returncode, 2, first.stderr)
        self.assertIn("aynı init komutuyla", first.stderr)
        self.assertTrue((self.root / ".venv/.aura-lock-sha256").is_file())
        self.assertFalse((self.root / ".venv/.aura-ready").exists())
        self.assertNotEqual(self.cli("train").returncode, 0)
        second = self.cli()
        self.assertEqual(second.returncode, 0, second.stderr)
        new = self.cli()
        self.assertEqual(new.returncode, 0, new.stderr)
        self.assertIn("zaten hazır", new.stdout)
        self.assertEqual(self.log.read_text().splitlines(), ["venv", "sync", "sync", "python"])

    def test_existing_unmarked_private_files_ignored(self):
        env = self.root / ".venv"
        env.mkdir(mode=0o700)
        inside = env / "keep"
        inside.write_bytes(b"unchanged")
        result = self.cli()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("değiştirilmedi", result.stderr)
        self.assertEqual(inside.read_bytes(), b"unchanged")
        self.assertFalse(self.log.exists())

    def test_modified_lock_rejects_reuse(self):
        self.assertEqual(self.cli().returncode, 2)
        self.lockfile.write_bytes(b"unexpected dependency version\n")
        result = self.cli()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("kilidi değişti", result.stderr)
        self.assertEqual(self.log.read_text().splitlines(), ["venv", "sync"])

    def test_redirected_partial_target_cannot_write_into_other_environment(self):
        self.assertEqual(self.cli().returncode, 2)
        (self.root / ".venv/lib").symlink_to(self.root / "models", target_is_directory=True)
        result = self.cli()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("yönlendirilmiş", result.stderr)
        self.assertEqual(self.log.read_text().splitlines(), ["venv", "sync"])

    def test_second_init_cannot_run_while_root_lock_held(self):
        import fcntl
        fd = os.open(self.root, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.cli()
        finally:
            os.close(fd)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("Başka bir", result.stderr)
        self.assertFalse((self.root / ".venv").exists())
