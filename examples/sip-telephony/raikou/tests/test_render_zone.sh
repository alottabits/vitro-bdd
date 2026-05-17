#!/usr/bin/env bash
# Self-contained test for render-zone.sh.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
RENDER="$HERE/../render-zone.sh"
INPUT="$HERE/fixtures/input.json"
EXPECTED="$HERE/fixtures/expected.conf"

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT

say()  { printf '\033[36m[test ]\033[0m %s\n' "$*"; }
pass() { printf '\033[32m[pass ]\033[0m %s\n' "$*"; }
fail() { printf '\033[31m[FAIL ]\033[0m %s\n' "$*" >&2; exit 1; }

[ -x "$RENDER" ] || fail "render-zone.sh not executable: $RENDER"

say "rendering $INPUT"
"$RENDER" "$INPUT" "$tmp" || fail "render-zone.sh returned non-zero"

diff -u "$EXPECTED" "$tmp" || fail "rendered output does not match expected.conf"

say "negative: malformed IPv4 must abort with non-zero exit"
bad_input="$(mktemp)"
bad_output="$(mktemp)"
trap 'rm -f "$tmp" "$bad_input" "$bad_output"' EXIT
cat > "$bad_input" <<'EOF'
{
    "container": {
        "bogus": [
            { "bridge": "sip-segment", "iface": "eth1", "ipaddress": "not-an-ip/24" }
        ]
    }
}
EOF
if "$RENDER" "$bad_input" "$bad_output" 2>/tmp/render-zone-err.$$ ; then
    rm -f /tmp/render-zone-err.$$
    fail "render-zone.sh did NOT reject malformed IPv4 (expected non-zero exit)"
fi
err="$(cat /tmp/render-zone-err.$$ 2>/dev/null || true)"
rm -f /tmp/render-zone-err.$$
echo "$err" | grep -q 'malformed IPv4' \
    || fail "render-zone.sh exited non-zero but did not emit the expected error message; saw: $err"
[ -s "$bad_output" ] && fail "render-zone.sh left a non-empty output file behind on failure"
pass "negative: malformed IPv4 rejected with clear error and no partial output"

pass "rendered output matches expected.conf exactly"
