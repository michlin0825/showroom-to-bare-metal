#!/usr/bin/env bash
# Lightweight pre-commit secret guard for showroom-to-bare-metal.
# Install once: cp scripts/pre-commit-secret-guard.sh .git/hooks/pre-commit
#               chmod +x .git/hooks/pre-commit
set -euo pipefail

STAGED=$(git diff --cached --name-only --diff-filter=ACM)
[ -z "$STAGED" ] && exit 0

# 1. Block sensitive filenames outright
if echo "$STAGED" | grep -iE '(^|/)(secrets\.env|.*kubeconfig.*|.*pull-secret.*|.*\.tfvars|.*\.pem|.*\.key)$'; then
  echo "BLOCKED: Sensitive filename staged for commit!"
  exit 1
fi

# 2. Block common secret/token signatures in staged content
PAT='(AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|BEGIN (RSA|EC|OPENSSH|PRIVATE) KEY|"auths":\s*\{)'
if git diff --cached -U0 | grep -E "^\+" | grep -vE "^\+\+\+" | grep -E "$PAT"; then
  echo "BLOCKED: Potential credential or private key detected in staged diff!"
  exit 1
fi

exit 0
