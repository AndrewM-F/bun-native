"""The validation gate retries failed API reads without accepting partial data."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/quality/github-api-retry.sh"


class GithubApiRetryTests(unittest.TestCase):
    def run_case(self, failures):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gh = root / "gh"
            gh.write_text(
                "#!/usr/bin/env bash\n"
                'count=0; [ ! -f "$COUNT" ] || read -r count < "$COUNT"\n'
                'count=$((count + 1)); echo "$count" > "$COUNT"\n'
                'if [ "$count" -le "$FAILURES" ]; then echo partial; exit 1; fi\n'
                'echo "{\\"jobs\\":[]}"\n'
            )
            gh.chmod(0o755)
            sleep = root / "sleep"
            sleep.write_text("#!/usr/bin/env bash\nexit 0\n")
            sleep.chmod(0o755)
            output = root / "jobs.json"
            output.write_text("previous")
            env = {
                **os.environ,
                "PATH": f"{root}:{os.environ['PATH']}",
                "COUNT": str(root / "count"),
                "FAILURES": str(failures),
            }
            result = subprocess.run(
                ["bash", str(SCRIPT), "repos/example/jobs", str(output)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            return (
                result.returncode,
                (root / "count").read_text().strip(),
                output.read_text(),
                (root / "jobs.json.tmp").exists(),
            )

    def test_retries_then_publishes_complete_response(self):
        self.assertEqual(self.run_case(2), (0, "3", '{"jobs":[]}\n', False))

    def test_fails_closed_after_three_errors(self):
        self.assertEqual(self.run_case(3), (1, "3", "previous", False))


if __name__ == "__main__":
    unittest.main()
