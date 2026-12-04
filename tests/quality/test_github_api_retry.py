"""The validation gate retries failed API reads without accepting partial data."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/quality/github-api-retry.sh"


class GithubApiRetryTests(unittest.TestCase):
    def run_case(self, failures=0, incomplete=0, invalid=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gh = root / "gh"
            gh.write_text(
                "#!/usr/bin/env bash\n"
                'count=0; [ ! -f "$COUNT" ] || read -r count < "$COUNT"\n'
                'count=$((count + 1)); echo "$count" > "$COUNT"\n'
                'if [ "$count" -le "$FAILURES" ]; then echo partial; exit 1; fi\n'
                'if [ "$count" -le "$INCOMPLETE" ]; then echo "{\\"jobs\\":[]}"; exit 0; fi\n'
                'cat "$RESPONSE"\n'
            )
            gh.chmod(0o755)
            sleep = root / "sleep"
            sleep.write_text("#!/usr/bin/env bash\nexit 0\n")
            sleep.chmod(0o755)
            output = root / "jobs.json"
            output.write_text("previous")
            jobs = [
                {
                    "name": f"CodeQL / Analyze ({language})",
                    "status": "completed",
                    "conclusion": "success",
                    "steps": [{"name": step, "conclusion": "success"}],
                }
                for language, step in (
                    ("Actions", "Analyze"),
                    ("TypeScript", "Analyze"),
                    ("Python", "Analyze"),
                    ("Rust", "Analyze Rust"),
                )
            ]
            if invalid == "missing":
                jobs.pop()
            elif invalid == "failed":
                jobs[-1]["steps"][0]["conclusion"] = "failure"
            elif invalid == "duplicate":
                jobs.append(jobs[-1])
            response = json.dumps({"jobs": jobs}) + "\n"
            (root / "response").write_text(response)
            env = {
                **os.environ,
                "PATH": f"{root}:{os.environ['PATH']}",
                "COUNT": str(root / "count"),
                "FAILURES": str(failures),
                "INCOMPLETE": str(incomplete),
                "RESPONSE": str(root / "response"),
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
                output.read_text() == response,
                output.read_text() == "previous",
                (root / "jobs.json.tmp").exists(),
            )

    def test_retries_then_publishes_complete_response(self):
        self.assertEqual(self.run_case(failures=2), (0, "3", True, False, False))

    def test_retries_incomplete_success_responses(self):
        self.assertEqual(self.run_case(incomplete=2), (0, "3", True, False, False))

    def test_fails_closed_after_three_errors(self):
        self.assertEqual(self.run_case(failures=3), (1, "3", False, True, False))
        for invalid in ("missing", "failed", "duplicate"):
            with self.subTest(invalid=invalid):
                self.assertEqual(
                    self.run_case(invalid=invalid), (1, "3", False, True, False)
                )


if __name__ == "__main__":
    unittest.main()
