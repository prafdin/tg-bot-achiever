import os
import subprocess
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/select-release-run.sh"


@pytest.mark.parametrize("tag_exists, expected", [(False, "101"), (True, "101")])
def test_release_run_selects_first_success_without_registry(tmp_path, tag_exists, expected):
    binaries = tmp_path / "bin"
    binaries.mkdir()
    docker = binaries / "docker"
    docker.write_text("#!/bin/sh\necho 'Public release must not call Docker' >&2\nexit 99\n")
    gh = binaries / "gh"
    gh.write_text("""#!/usr/bin/env python3
import json, sys
if sys.argv[1] != 'api':
    sys.exit('unexpected gh call')
print(json.dumps({'workflow_runs': [
    {'id': 102, 'conclusion': 'success', 'head_branch': 'main',
     'head_repository': {'full_name': 'prafdin/tg-bot-achiever'}},
    {'id': 101, 'conclusion': 'success', 'head_branch': 'main',
     'head_repository': {'full_name': 'prafdin/tg-bot-achiever'}},
    {'id': 100, 'conclusion': 'failure', 'head_branch': 'main',
     'head_repository': {'full_name': 'prafdin/tg-bot-achiever'}}]}))
""")
    for binary in (docker, gh):
        binary.chmod(0o755)
    env = os.environ | {
        "PATH": f"{binaries}:{os.environ['PATH']}", "TAG_EXISTS": str(int(tag_exists)),
        "GITHUB_REPOSITORY": "prafdin/tg-bot-achiever", "GITHUB_ACTOR": "tester",
        "GH_TOKEN": "test-token",
    }
    result = subprocess.run(["bash", str(SCRIPT), "0.5.3", "a" * 40],
                            env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected
