#!/usr/bin/env bash
# Post-deploy smoke test (mandate section 13; staging-and-budget.md). Read-only: it signs in nowhere and
# creates nothing (AGENTS.md 2.2). Usage:
#   BASE_URL=https://<service>.run.app EXPECT_COMMIT=<sha> bash deploy/smoke.sh
# Exit 0 only when: /health answers, reports EXPECT_COMMIT (when given), a protected route answers 401,
# and the public provider list answers.
set -euo pipefail
BASE_URL="${BASE_URL:?set BASE_URL}"
BASE_URL="${BASE_URL%/}"
EXPECT_COMMIT="${EXPECT_COMMIT:-}"
fail() { printf 'SMOKE FAIL: %s\n' "$*" >&2; exit 1; }
code() { curl -s -o /dev/null -w '%{http_code}' --max-time 30 "$1"; }

health=$(curl -fsS --max-time 30 "$BASE_URL/health") || fail "/health did not answer"
if [[ -n "$EXPECT_COMMIT" ]]; then
  grep -q "${EXPECT_COMMIT:0:7}" <<<"$health" || fail "/health does not report commit ${EXPECT_COMMIT:0:7}: $health"
fi
[[ "$(code "$BASE_URL/api/v1/auth/providers")" == "200" ]] || fail "/api/v1/auth/providers is not 200"
[[ "$(code "$BASE_URL/api/v1/curriculum/macro/settings")" == "401" ]] || fail "a protected route did not answer 401"
echo "smoke ok: $BASE_URL"
