#!/usr/bin/env bash
set -euo pipefail

version=${1:?version required}
revision=${2:?revision required}
[[ $version =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]
[[ $revision =~ ^[0-9a-f]{40}$ ]]

repository=${GITHUB_REPOSITORY:?repository required}
gh api "repos/$repository/actions/workflows/build.yml/runs?head_sha=$revision&branch=main&status=success&per_page=100" |
    jq -er --arg repository "$repository" '[.workflow_runs[] | select(.conclusion == "success" and .head_branch == "main" and .head_repository.full_name == $repository) | .id] | min // error("No successful main checks for release tag")'
