import os
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).parent
KEY = b"ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMNiYNQXkHlx/MO6fvLvb286R5Y/EhTMJHnvDfgIWkhk"

class ObserverTest(unittest.TestCase):
    def render(self, value):
        return subprocess.run([sys.executable, HERE / "render-aura-observer-key.py"],
                              input=value, capture_output=True, timeout=5)

    def test_exact_key_options_and_no_comment_injection(self):
        output = self.render(KEY + b' command="not executed"\n')
        self.assertEqual(output.returncode, 0)
        self.assertEqual(output.stdout, b'restrict,command="/usr/local/libexec/aura-ssh-check" ' +
                         KEY + b' aura-observer\n')

    def test_rejects_multiple_invalid_or_truncated_keys(self):
        for raw in (KEY + b"\n" + KEY, b'command="id" ' + KEY, KEY[:-1], b"private-key"):
            with self.subTest(raw=raw):
                result = self.render(raw)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")

    def test_exact_dispatch_no_shell_or_user_arguments(self):
        for value in ("", "health; id", "health --help", "health\n", "journal", " health"):
            with self.subTest(value=value):
                result = subprocess.run([HERE / "aura-ssh-check"],
                    env={**os.environ, "SSH_ORIGINAL_COMMAND": value}, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")

if __name__ == "__main__":
    unittest.main()
