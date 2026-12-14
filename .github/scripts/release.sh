#!/usr/bin/env bash
set -euo pipefail

if [[ ! $VERSION =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ || ! $RUN_ID =~ ^[1-9][0-9]{0,19}$ ]]; then
    echo 'Укажи версию MAJOR.MINOR.PATCH и числовой ID сборки.' >&2
    exit 2
fi

repository=$GITHUB_REPOSITORY
tag="v$VERSION"
revision=$(gh api "repos/$repository/actions/runs/$RUN_ID" | jq -er --arg repository "$repository" '
    select(.conclusion == "success" and .head_branch == "main"
           and .path == ".github/workflows/build.yml" and .head_repository.full_name == $repository)
    | .head_sha | select(test("^[0-9a-f]{40}$"))
')
package_version=$(git show "$revision:pyproject.toml" | python3 -c '
import sys, tomllib
print(tomllib.loads(sys.stdin.read())["project"]["version"])
')
if [[ $package_version != "$VERSION" ]]; then
    echo "Версия выбранной сборки — $package_version, запрошен релиз $VERSION." >&2
    exit 1
fi

git fetch --tags origin
tag_revision=$(git rev-parse --verify --quiet "$tag^{commit}" || true)
if [[ -n $tag_revision && $tag_revision != "$revision" ]]; then
    echo "Git-тег $tag уже указывает на другой коммит." >&2
    exit 1
fi

workspace=$(mktemp -d)
trap 'rm -rf -- "$workspace"' EXIT
jq -n --arg version "$VERSION" --arg run_id "$RUN_ID" --arg revision "$revision" \
    '{version: $version, run_id: $run_id, revision: $revision}' > "$workspace/release.json"

release_exists=false
asset_exists=false
if gh release view "$tag" --repo "$repository" >/dev/null 2>&1; then
    release_exists=true
    if gh release view "$tag" --repo "$repository" --json assets --jq '.assets[].name' | grep -Fxq release.json; then
        asset_exists=true
        gh release download "$tag" --repo "$repository" --pattern release.json --output "$workspace/existing.json"
        if ! cmp -s "$workspace/release.json" "$workspace/existing.json"; then
            echo "Релиз $tag уже закреплён за другой сборкой." >&2
            exit 1
        fi
    fi
fi

if [[ -z $tag_revision ]]; then
    gh api --method POST "repos/$repository/git/refs" -f ref="refs/tags/$tag" -f sha="$revision" --jq .ref
fi
if [[ $release_exists == false ]]; then
    gh release create "$tag" "$workspace/release.json" --repo "$repository" --verify-tag --generate-notes
elif [[ $asset_exists == false ]]; then
    gh release upload "$tag" "$workspace/release.json" --repo "$repository"
fi
printf 'Release %s: checks %s, commit %s\n' "$tag" "$RUN_ID" "$revision"
