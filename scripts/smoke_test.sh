#!/usr/bin/env bash
# Post-deploy smoke test — verifies the OpenTakeoff endpoint is up, the login gate
# is on, a manager seat can sign in, and the observability + cap surfaces respond.
# Pass a manager seat's email as $SMOKE_EMAIL and its password as $SMOKE_PASSWORD,
# otherwise the manager-only checks are skipped.
#
# Usage:
#   SMOKE_BASE=https://your-host SMOKE_EMAIL=manager@example.com SMOKE_PASSWORD='...' bash scripts/smoke_test.sh
#   bash scripts/smoke_test.sh   # public checks only (against http://localhost:8000)
#
# Run after every backend deploy to fail fast on broken endpoints.
set -uo pipefail

BASE="${SMOKE_BASE:-http://localhost:8000}"
PW="${SMOKE_PASSWORD:-}"
MANAGER="${SMOKE_EMAIL:-}"
COOKIE="$(mktemp)"
trap 'rm -f "$COOKIE"' EXIT

pass=0
fail=0
check() {
  local label="$1" got="$2" want="$3"
  if [[ "$got" == "$want" ]]; then
    printf "  \033[32m✓\033[0m  %-46s %s\n" "$label" "$got"
    pass=$((pass+1))
  else
    printf "  \033[31m✗\033[0m  %-46s got=%s want=%s\n" "$label" "$got" "$want"
    fail=$((fail+1))
  fi
}

echo "OpenTakeoff smoke test · $BASE · $(date -u +%FT%TZ)"

code() { curl -s -o /dev/null --max-time 10 -w "%{http_code}" "$@"; }
json() { curl -s --max-time 10 "$@"; }

# Public
check "GET /api/health"               "$(code "$BASE/api/health")"  "200"
check "GET /api/roster gated"         "$(json "$BASE/api/roster" | python3 -c 'import sys,json;print(json.load(sys.stdin)["gated"])' 2>/dev/null)"  "True"
check "GET /api/me (no cookie) → 401" "$(code "$BASE/api/me")"      "401"

if [[ -z "$PW" || -z "$MANAGER" ]]; then
  echo
  echo "  (skipping manager checks — set SMOKE_EMAIL and SMOKE_PASSWORD to run them)"
else
  # Manager
  login_code="$(curl -s -c "$COOKIE" -o /dev/null --max-time 10 -w "%{http_code}" -X POST "$BASE/api/login" -H 'Content-Type: application/json' --data-binary "{\"name\":\"$MANAGER\",\"password\":\"$PW\"}")"
  check "POST /api/login (manager)"     "$login_code"  "200"

  if [[ "$login_code" == "200" ]]; then
    check "GET /api/admin/keys"         "$(code -b "$COOKIE" "$BASE/api/admin/keys")"   "200"
    check "GET /api/ai-spend?days=7"    "$(code -b "$COOKIE" "$BASE/api/ai-spend?days=7")"  "200"
    check "GET /api/dashboard"          "$(code -b "$COOKIE" "$BASE/api/dashboard")"   "200"
    check "GET /api/projects"           "$(code -b "$COOKIE" "$BASE/api/projects")"    "200"

    # Confirm the Set-Cookie response on login carried `Secure;` — the actual
    # HTTPS-only attribute, not the Netscape jar's 4th column.
    set_cookie="$(curl -s -D - -o /dev/null --max-time 10 -X POST "$BASE/api/login" -H 'Content-Type: application/json' --data-binary "{\"name\":\"$MANAGER\",\"password\":\"$PW\"}" | grep -i '^set-cookie:')"
    if echo "$set_cookie" | grep -qiE '\bSecure\b'; then
      printf "  \033[32m✓\033[0m  %-46s\n" "Set-Cookie on /api/login has Secure flag"
      pass=$((pass+1))
    else
      printf "  \033[33m!\033[0m  %-46s (check SPLINE_SECURE_COOKIES in the backend .env)\n" "Set-Cookie Secure flag MISSING"
      fail=$((fail+1))
    fi
  fi
fi

echo
if (( fail == 0 )); then
  printf "\033[32mPASS\033[0m · %d/%d checks\n" "$pass" "$((pass+fail))"
  exit 0
else
  printf "\033[31mFAIL\033[0m · %d/%d checks failed\n" "$fail" "$((pass+fail))"
  exit 1
fi
