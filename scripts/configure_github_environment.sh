#!/usr/bin/env bash
# One-time setup: create the "production-apply" GitHub Actions environment
# with a required-reviewer protection rule, via the GitHub API (using the
# already-authenticated `gh` CLI). This is what actually makes
# .github/workflows/terraform-apply.yml refuse to run without a human
# clicking "approve" -- the `environment:` key in the workflow YAML alone
# does nothing until the environment itself has protection rules.
#
# Usage:
#   ./scripts/configure_github_environment.sh <owner>/<repo> [reviewer-username ...]
#
# If no reviewer usernames are given, defaults to the authenticated gh user
# (i.e. you approve your own applies -- fine for a personal/demo repo; for a
# team repo, pass one or more real reviewer usernames instead).

set -euo pipefail

REPO="${1:?Usage: $0 <owner>/<repo> [reviewer-username ...]}"
shift || true

if [ "$#" -eq 0 ]; then
  REVIEWER="$(gh api user --jq .login)"
  REVIEWERS_JSON="[{\"type\":\"User\",\"id\":$(gh api user --jq .id)}]"
  echo "No reviewers given -- defaulting to the authenticated user: ${REVIEWER}"
else
  REVIEWERS_JSON="["
  first=true
  for username in "$@"; do
    user_id="$(gh api "users/${username}" --jq .id)"
    if [ "$first" = true ]; then first=false; else REVIEWERS_JSON+=","; fi
    REVIEWERS_JSON+="{\"type\":\"User\",\"id\":${user_id}}"
  done
  REVIEWERS_JSON+="]"
fi

echo "Creating/updating environment 'production-apply' on ${REPO} with required reviewers: ${REVIEWERS_JSON}"

gh api \
  --method PUT \
  -H "Accept: application/vnd.github+json" \
  "repos/${REPO}/environments/production-apply" \
  --input - <<EOF
{
  "wait_timer": 0,
  "prevent_self_review": false,
  "deployment_branch_policy": null,
  "reviewers": ${REVIEWERS_JSON}
}
EOF

echo "Done. Verify at: https://github.com/${REPO}/settings/environments"
