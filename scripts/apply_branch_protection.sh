#!/usr/bin/env bash
set -euo pipefail

# Apply branch protection for main with required checks.
# Note: GitHub plan must support branch protection for private repos.

repo="${1:-}"
if [[ -z "$repo" ]]; then
  repo="$(gh repo view --json nameWithOwner -q .nameWithOwner)"
fi

cat > /tmp/branch-protection.json <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "contexts": [
      "Lint",
      "Tests",
      "Desktop Check",
      "Docker Build",
      "Security Gates"
    ]
  },
  "enforce_admins": true,
  "required_pull_request_reviews": null,
  "restrictions": null,
  "required_conversation_resolution": false,
  "required_linear_history": false,
  "allow_force_pushes": false,
  "allow_deletions": false,
  "block_creations": false,
  "required_signatures": false,
  "lock_branch": false,
  "allow_fork_syncing": true
}
JSON

echo "Applying branch protection to ${repo}:main"
gh api \
  --method PUT \
  -H "Accept: application/vnd.github+json" \
  "/repos/${repo}/branches/main/protection" \
  --input /tmp/branch-protection.json

echo "Verifying protection settings..."
gh api "/repos/${repo}/branches/main/protection" \
  --jq '{strict: .required_status_checks.strict, contexts: .required_status_checks.contexts, enforce_admins: .enforce_admins.enabled}'
