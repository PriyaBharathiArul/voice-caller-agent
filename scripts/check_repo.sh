#!/usr/bin/env bash
# Blocks forbidden brand words and obvious secrets from entering the repo.
#   scripts/check_repo.sh            -> scan staged changes (used by the pre-commit hook)
#   scripts/check_repo.sh --all      -> scan every tracked file (final check before pushing)
set -euo pipefail

# The brand-word regex is base64-encoded so this file doesn't contain the words itself.
BRAND_RE="$(printf '%s' 'cHJldHR5WyBfLi1dKmdvb2RbIF8uLV0qYVsgLl0qaXxwZ2Fp' | base64 --decode)"
# Common key shapes: OpenAI/Anthropic (sk-...), Groq (gsk_...), or a *_KEY / *_SECRET assigned a value.
SECRET_RE='sk-[A-Za-z0-9_-]{20,}|gsk_[A-Za-z0-9]{20,}|(_KEY|_SECRET)[[:space:]]*=[[:space:]]*[A-Za-z0-9/+_-]{8,}'

if [[ "${1:-}" == "--all" ]]; then
  files="$(git ls-files)"
  # -I skips binary files: call recordings are audio, and random bytes can look like letters
  content="$(git ls-files -z | xargs -0 grep -Ih '' 2>/dev/null || true)"
else
  files="$(git diff --cached --name-only --diff-filter=ACMR)"
  content="$(git diff --cached -U0 | grep '^+' || true)"
fi

fail=0
if grep -Eiq "$BRAND_RE" <<<"$files$content"; then
  echo "✗ Forbidden brand word found in file names or contents:" >&2
  grep -Ein "$BRAND_RE" <<<"$files$content" | head -5 >&2
  fail=1
fi
if grep -Eq "$SECRET_RE" <<<"$content"; then
  echo "✗ Something that looks like a secret is staged. Keep secrets in .env only." >&2
  fail=1
fi
if grep -qx '\.env' <<<"$files"; then
  echo "✗ .env is staged. It must never be committed." >&2
  fail=1
fi

[[ $fail -eq 0 ]] && echo "✓ repo check passed"
exit $fail
