"""Rust setup retries only transient network errors and never hides failure."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/quality/rust-toolchain.sh"


class RustToolchainRetryTests(unittest.TestCase):
    def run_case(self, failures, error):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rustup = root / "rustup"
            rustup.write_text(
                "#!/usr/bin/env bash\n"
                'test "$*" = "show active-toolchain" || exit 9\n'
                'count=0; [ ! -f "$COUNT" ] || read -r count < "$COUNT"\n'
                'count=$((count + 1)); echo "$count" > "$COUNT"\n'
                'if [ "$count" -le "$FAILURES" ]; then echo "$ERROR" >&2; exit 1; fi\n'
                "echo pinned-toolchain\n"
            )
            rustup.chmod(0o755)
            sleep = root / "sleep"
            sleep.write_text("#!/usr/bin/env bash\nexit 0\n")
            sleep.chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{root}:{os.environ['PATH']}",
                "COUNT": str(root / "count"),
                "FAILURES": str(failures),
                "ERROR": error,
            }
            result = subprocess.run(
                ["bash", str(SCRIPT)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            return result, int((root / "count").read_text())

    def test_retries_dns_failures_and_preserves_diagnostics(self):
        result, attempts = self.run_case(
            2, "dns error: failed to lookup address information"
        )
        self.assertEqual((result.returncode, attempts), (0, 3))
        self.assertEqual(result.stderr.count("dns error:"), 2)
        self.assertIn("pinned-toolchain", result.stdout)

    def test_fails_after_three_network_errors(self):
        result, attempts = self.run_case(3, "error (Connect): connection timed out")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(attempts, 3)
        self.assertEqual(result.stderr.count("error (Connect)"), 3)

    def test_does_not_retry_configuration_errors(self):
        result, attempts = self.run_case(3, "invalid toolchain specification")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(attempts, 1)


if __name__ == "__main__":
    unittest.main()
