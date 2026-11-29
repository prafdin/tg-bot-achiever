import json
import os
import subprocess
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/release.sh"
REVISION = "a" * 40
DIGEST = "sha256:" + "b" * 64


def test_existing_github_release_receives_verified_image_manifest(tmp_path):
    binaries = tmp_path / "bin"
    binaries.mkdir()
    gh = binaries / "gh"
    gh.write_text("""#!/usr/bin/env python3
import json, os, shutil, sys
args = sys.argv[1:]
if args[:2] == ['api', 'repos/prafdin/tg-bot-achiever/actions/runs/42']:
    print(json.dumps({'conclusion': 'success', 'head_branch': 'main',
                      'path': '.github/workflows/build.yml',
                      'head_repository': {'full_name': 'prafdin/tg-bot-achiever'},
                      'head_sha': 'a' * 40}))
elif args[:3] == ['release', 'view', 'v0.5.3']:
    pass
elif args[:3] == ['release', 'upload', 'v0.5.3']:
    shutil.copyfile(args[3], os.environ['RELEASE_ASSET'])
else:
    sys.exit('unexpected gh call: ' + repr(args))
""")
    git = binaries / "git"
    git.write_text("""#!/usr/bin/env python3
import sys
args = sys.argv[1:]
if args[:1] == ['show']:
    print('[project]\\nversion = "0.5.3"')
elif args[:3] == ['rev-parse', '--verify', '--quiet']:
    print('a' * 40)
elif args[:1] == ['fetch']:
    pass
else:
    sys.exit('unexpected git call: ' + repr(args))
""")
    docker = binaries / "docker"
    docker.write_text("""#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
if args[:3] == ['buildx', 'imagetools', 'inspect']:
    print('Digest: sha256:' + 'b' * 64)
elif args[:2] == ['image', 'inspect']:
    print(json.dumps({'org.opencontainers.image.source': 'https://github.com/prafdin/tg-bot-achiever',
                      'org.opencontainers.image.revision': 'a' * 40,
                      'org.opencontainers.image.version': 'build-42'}))
elif args[:1] in (['login'], ['pull']):
    pass
else:
    sys.exit('unexpected docker call: ' + repr(args))
""")
    for binary in (gh, git, docker):
        binary.chmod(0o755)

    asset = tmp_path / "release.json"
    env = os.environ | {
        "PATH": f"{binaries}:{os.environ['PATH']}",
        "RELEASE_ASSET": str(asset), "VERSION": "0.5.3", "RUN_ID": "42",
        "GITHUB_REPOSITORY": "prafdin/tg-bot-achiever", "GITHUB_ACTOR": "tester",
        "GH_TOKEN": "test-token",
    }
    result = subprocess.run(["bash", str(SCRIPT)], env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(asset.read_text()) == {
        "version": "0.5.3", "run_id": "42", "revision": REVISION,
        "image": f"ghcr.io/prafdin/tg-bot-achiever@{DIGEST}",
    }
