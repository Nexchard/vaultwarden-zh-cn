#!/usr/bin/env bash
# Commit the sync result on a branch and open (or update) the PR in THIS repo.
set -euo pipefail

BRANCH="${BRANCH:-sync/latest}"
TAG="${TAG:-$(python3 -c 'import json;print(json.load(open(".upstream/state.json"))["tag"])')}"
BASE="${BASE_BRANCH:-main}"
REPO="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY not set}"
# who gets pinged: review request + assignee -> GitHub emails the human
REVIEWER="${REVIEWER:-Nexchard}"

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

git switch -C "$BRANCH"
git add -A
if git diff --cached --quiet; then
  echo "nothing staged — exit"
  exit 0
fi
git commit -m "sync: upstream ${TAG}"
git push -f origin "HEAD:refs/heads/${BRANCH}"

# gh pr list/create always pinned to this repo: never the upstream fork parent
if gh pr list -R "$REPO" --head "$BRANCH" --state open --json number --jq '.[0].number' | grep -q .; then
  echo "PR already open for ${BRANCH} — updated"
else
  gh pr create -R "$REPO" --base "$BASE" --head "$BRANCH" \
    --title "sync: upstream ${TAG}" --body-file REPORT.md \
    --reviewer "$REVIEWER" --assignee "$REVIEWER"
fi
