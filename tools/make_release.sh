#!/usr/bin/env bash
# Publish templates.tar.gz as a release asset: l10n-<upstream tag>
set -euo pipefail

TAG="$(python3 -c 'import json;print(json.load(open(".upstream/state.json"))["tag"])')"
REL="l10n-${TAG}"
REPO="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY not set}"

if gh release view "$REL" -R "$REPO" >/dev/null 2>&1; then
  echo "release ${REL} already exists — skip"
  exit 0
fi

tar czf templates.tar.gz templates UPSTREAM_VERSION

gh release create "$REL" -R "$REPO" \
  --title "Vaultwarden 中文模板 ${TAG}" \
  --notes "上游 v${TAG} 的中文模板快照。资产 templates.tar.gz 内含 templates/ 与 UPSTREAM_VERSION（= ${TAG}）。" \
  templates.tar.gz
