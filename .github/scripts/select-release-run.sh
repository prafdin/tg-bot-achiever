#!/usr/bin/env bash
set -euo pipefail

version=${1:?version required}
revision=${2:?revision required}
[[ $version =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]
[[ $revision =~ ^[0-9a-f]{40}$ ]]

repository=${GITHUB_REPOSITORY:?repository required}
image="ghcr.io/${repository,,}:$version"
error=$(mktemp)
trap 'rm -f -- "$error"' EXIT
printf '%s\n' "$GH_TOKEN" | docker login ghcr.io --username "$GITHUB_ACTOR" --password-stdin >/dev/null

if docker buildx imagetools inspect "$image" >/dev/null 2>"$error"; then
    docker pull "$image" >&2
    label=$(docker image inspect "$image" --format '{{ index .Config.Labels "org.opencontainers.image.version" }}')
    if [[ ! $label =~ ^build-([1-9][0-9]{0,19})$ ]]; then
        echo "У образа $image нет корректного номера исходной сборки." >&2
        exit 1
    fi
    printf '%s\n' "${BASH_REMATCH[1]}"
elif grep -Eqi 'not found|manifest unknown' "$error"; then
    gh api "repos/$repository/actions/workflows/build.yml/runs?head_sha=$revision&branch=main&status=success&per_page=100" |
        jq -er --arg repository "$repository" '[.workflow_runs[] | select(.conclusion == "success" and .head_branch == "main" and .head_repository.full_name == $repository) | .id] | min // error("No successful main build for release tag")'
else
    cat "$error" >&2
    exit 1
fi
