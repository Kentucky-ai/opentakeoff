#!/usr/bin/env bash
# Leak gate: fail when the tracked tree carries names, endpoints or data from the
# private install this product was carved out of. Runs over `git ls-files`, so
# untracked scratch and ignored runtime data never trip it.
#
#   scripts/leak_scan.sh                 # scan everything tracked
#   scripts/leak_scan.sh -x 'path/a|b/'  # also skip paths matching an ERE (repeatable)
#
# Exit 0 = clean, 1 = hits (printed as path:line:text).
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

extra_excludes=()
while getopts "x:" opt; do
  case "$opt" in
    x) extra_excludes+=("$OPTARG") ;;
    *) echo "usage: $0 [-x path-regex]..." >&2; exit 2 ;;
  esac
done

# Case-insensitive patterns (ERE). The names of the private install this app was carved out of are not
# published here: put them one per line in an untracked file named by LEAK_SCAN_PATTERNS (default
# scripts/leak_patterns.local, which .gitignore keeps out of the tree). The built-in patterns stay.
patterns=(
  # Price-looking vendor data: a dollar figure per unit of measure ("$3.25/SF",
  # "$41.50 per SY"). Real price books never belong in the tree.
  '\$[0-9]+(\.[0-9]{2})? ?(/|per )(sf|sy|lf|ea|ctn|carton|box|roll|gal|pail)\b'
)
local_patterns="${LEAK_SCAN_PATTERNS:-scripts/leak_patterns.local}"
if [ -f "$local_patterns" ]; then
  while IFS= read -r line; do
    case "$line" in ''|'#'*) ;; *) patterns+=("$line") ;; esac
  done < "$local_patterns"
fi

regex="$(IFS='|'; echo "${patterns[*]}")"

# The scanner names every pattern, so it always excludes itself.
# The unmodified public PSL contains registry submitter names and brand TLDs.
# It is licensed reference data, not a private-install leak (see THIRD-PARTY-NOTICES.md).
skip='^scripts/leak_scan\.sh$'
# Published upstream keys/templates contain public project and manufacturer
# labels that overlap the deployment-keyword list. Exempt only their reviewed,
# immutable bytes; any edit restores the ordinary scan for that file.
if [ -f scripts/public_data_leak_allowlist.json ]; then
  public_paths="$(python3 - <<'PY'
import hashlib, json, re
from pathlib import Path
allowed = json.loads(Path('scripts/public_data_leak_allowlist.json').read_text())
for name, record in allowed.items():
    if name != 'backend/reading/ink_glyphs.json':
        raise SystemExit('public-data leak allowance has an invalid path')
    path = Path(name)
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == record['sha256']:
        print('^' + re.escape(name) + '$')
PY
)"
  while IFS= read -r public_path; do
    [ -z "$public_path" ] || skip="$skip|$public_path"
  done <<< "$public_paths"
fi
for x in "${extra_excludes[@]+"${extra_excludes[@]}"}"; do
  skip="$skip|$x"
done

hits="$(git ls-files -z \
  | tr '\0' '\n' \
  | grep -Ev "$skip" \
  | while IFS= read -r f; do [ -f "$f" ] && printf '%s\0' "$f"; done \
  | xargs -0 grep -InEi -- "$regex" 2>/dev/null || true)"

# Reviewed fictional example lines (scripts/leak_line_allowlist.json): each entry names a path and the sha256 of that
# line's exact text, with the reason it was allowed. Only the built-in price pattern is waived: a listed line that also
# matches a private name (LEAK_SCAN_PATTERNS) still fails, and any edit to the line restores the scan for it.
if [ -n "$hits" ] && [ -f scripts/leak_line_allowlist.json ]; then
  hits="$(printf '%s\n' "$hits" | LEAK_LOCAL_PATTERNS="$local_patterns" python3 -c '
import hashlib, json, os, re, sys
from pathlib import Path
allowed = {(e["path"], e["sha256"]) for e in json.loads(Path("scripts/leak_line_allowlist.json").read_text())["lines"]
           if e.get("reason")}
local = []
lp = Path(os.environ.get("LEAK_LOCAL_PATTERNS") or "")
if lp.is_file():
    local = [re.compile(ln, re.I) for ln in lp.read_text().splitlines() if ln.strip() and not ln.startswith("#")]
for hit in sys.stdin.read().splitlines():
    path, _, rest = hit.partition(":")
    _, _, text = rest.partition(":")
    if (path, hashlib.sha256(text.encode()).hexdigest()) in allowed and not any(r.search(text) for r in local):
        continue
    print(hit)
')"
fi

# Client and project names: the list lives only in the private repository (scripts/client_names.tsv, never exported).
# LEAK_SCAN_CLIENT_NAMES names it when the public tree is scanned (public_build.sh does), so a name that comes back
# fails the scan without the list ever being published.
if [ -n "${LEAK_SCAN_CLIENT_NAMES:-}" ]; then
  if [ ! -f "$LEAK_SCAN_CLIENT_NAMES" ]; then
    echo "leak_scan: LEAK_SCAN_CLIENT_NAMES=$LEAK_SCAN_CLIENT_NAMES is not a file" >&2
    exit 2
  fi
  if ! python3 scripts/public_build.py check-clients . "$LEAK_SCAN_CLIENT_NAMES" >&2; then
    echo "leak_scan: client or project names found" >&2
    exit 1
  fi
fi

if [ -n "$hits" ]; then
  printf '%s\n' "$hits"
  n="$(printf '%s\n' "$hits" | wc -l | tr -d ' ')"
  echo "leak_scan: $n hit(s)" >&2
  exit 1
fi
echo "leak_scan: clean" >&2
