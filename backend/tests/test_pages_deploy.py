"""The site is deployed only once GitHub lists the uploaded files.

GitHub can list an artifact a moment after its upload. The deploy step does not
wait for that, and it fails when a second try uploads the same name again.
"""

import os
import subprocess
from pathlib import Path

import pytest

GITHUB = Path(__file__).resolve().parents[2] / ".github"
WAIT = GITHUB / "scripts" / "wait-for-artifact.sh"


def test_each_try_deploys_its_own_files_after_waiting_for_them():
    workflow = (GITHUB / "workflows" / "deploy-pages.yml").read_text()
    name = "github-pages-${{ github.run_attempt }}"
    assert f"ARTIFACT: {name}" in workflow
    upload = workflow.index("name: ${{ env.ARTIFACT }}")
    wait = workflow.index('run: .github/scripts/wait-for-artifact.sh "$ARTIFACT"')
    deploy = workflow.index("artifact_name: ${{ env.ARTIFACT }}")
    assert upload < wait < deploy


@pytest.mark.parametrize("answers,code,calls", [
    (["1"], 0, 1),
    (["0", "0", "1"], 0, 3),
    (["error", "1"], 0, 2),
    (["0"], 1, 4),
])
def test_the_wait_ends_when_the_files_are_listed(tmp_path, answers, code, calls):
    """gh is replaced by a script that gives these answers, the last one again."""

    log = tmp_path / "calls"
    log.write_text("")
    (tmp_path / "answers").write_text("\n".join(answers) + "\n")
    gh = tmp_path / "gh"
    gh.write_text(f"""#!/usr/bin/env bash
echo "$*" >> "{log}"
line=$(wc -l < "{log}"); total=$(wc -l < "{tmp_path}/answers")
answer=$(sed -n "$((line < total ? line : total))p" "{tmp_path}/answers")
[ "$answer" = error ] && exit 1
echo "$answer"
""")
    gh.chmod(0o755)
    done = subprocess.run(
        [WAIT, "github-pages-2"], capture_output=True, text=True, timeout=20,
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}", "GITHUB_RUN_ID": "77",
            "GITHUB_REPOSITORY": "o/r", "WAIT_TRIES": "4", "WAIT_SECONDS": "0",
        },
    )
    asked = log.read_text().splitlines()
    assert (done.returncode, len(asked)) == (code, calls), done.stderr
    assert "repos/o/r/actions/runs/77/artifacts?name=github-pages-2" in asked[0]
    if code:
        assert "github-pages-2" in done.stdout
