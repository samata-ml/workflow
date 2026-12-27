#!/usr/bin/env bash
# Staging step, run before any secret or workload exists: read a Git bundle on stdin, verify it
# and the exact commit, check that commit out into /workspace/repo and install its locked npm
# dependencies.
set -euo pipefail

commit=${1:?usage: workflow-stage <full commit ID> < bundle}
bundle=$(mktemp)
trap 'rm -f "$bundle"' EXIT
cat >"$bundle"

git init --quiet /workspace/repo
cd /workspace/repo
# An empty repository has no prerequisite objects, so only a complete bundle passes.
git bundle verify --quiet "$bundle"
git fetch --quiet "$bundle" '+refs/*:refs/bundle/*'
git cat-file -e "$commit^{commit}" || {
	echo "workflow-stage: the bundle does not hold commit $commit" >&2
	exit 1
}
git checkout --quiet --detach "$commit"
[[ $(git rev-parse HEAD) == "$commit" ]]

if [[ -f package-lock.json ]]; then
	timeout 600 npm ci --ignore-scripts --no-audit --no-fund
fi
