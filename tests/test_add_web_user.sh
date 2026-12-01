#!/usr/bin/env bash
# Tests (no sudo, temp files only; the real users file and Caddyfile are never written):
#  - scripts/add_web_user.sh on a temp users file (add, update, list, check, remove, input errors,
#    mode 0600 on the temp dir, root guard)
#  - scripts/migrate_caddy_users.py on a copy of the live Caddyfile and on a fixture with a known password
#  - scripts/caddy_remove_basic_auth.sh on a copy of the live Caddyfile (removal, other sites unchanged,
#    validation/reload failure restore, refusal when the in-app login is not active)
# Run: bash tests/test_add_web_user.sh
set -uo pipefail
cd "$(dirname "$0")/.."
T="$(mktemp -d)"; STUBS=()
# Set FIRST, so nothing below can ever touch the real data/users.json.
export VV_USERS_FILE="$T/users.json" XDG_DATA_HOME="$T/xdg" XDG_CONFIG_HOME="$T/xdg"
REAL_USERS="$PWD/data/users.json"
real_before="$(sha256sum "$REAL_USERS" 2>/dev/null || echo absent)"
trap 'for p in "${STUBS[@]}"; do kill "$p" 2>/dev/null; done; rm -rf "$T"' EXIT
A=scripts/add_web_user.sh
pass=0; fail=0
ok()   { echo "  ok   $1"; pass=$((pass+1)); }
bad()  { echo "  FAIL $1"; fail=$((fail+1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
run()  { printf '%b' "$1" | bash "$A" "${@:2}" 2>&1; }
mode() { stat -c %a "$1"; }

echo "== add_web_user.sh (users file)"
out="$(run 'alice\nalice-password-1\nalice-password-1\n')"
check "add -> 'user alice added'" '[[ "$out" == *"user alice added" ]]'
check "users file created with mode 600" '[[ "$(mode "$VV_USERS_FILE")" == 600 ]]'
check "no hash or password printed" '[[ "$out" != *"\$2"* && "$out" != *alice-password-1* ]]'
run 'bob\nbob-password-22\nbob-password-22\n' >/dev/null
check "list -> alice bob" '[[ "$(bash $A --list | tr "\n" " ")" == "alice bob " ]]'
h1="$(grep -o '"hash": "[^"]*"' "$VV_USERS_FILE" | head -1)"
out="$(run 'alice\nnew-password-33\nnew-password-33\n')"
h2="$(grep -o '"hash": "[^"]*"' "$VV_USERS_FILE" | head -1)"
check "update -> 'user alice updated', hash changed" '[[ "$out" == *"user alice updated" && "$h1" != "$h2" ]]'
check "a timestamped backup exists (mode 600)" 'b=$(ls "$VV_USERS_FILE".bak-* | head -1); [[ -n "$b" && "$(mode "$b")" == 600 ]]'
out="$(run 'new-password-33\n' --check alice)";  check "--check right password -> password OK" '[[ "$out" == *"password OK" ]]'
out="$(run 'alice-password-1\n' --check alice)"; check "--check old password -> wrong password" '[[ "$out" == *"wrong password" ]]'
out="$(run 'x\n' --check nobody)";               check "--check unknown user -> error" '[[ "$out" == *"does not exist"* ]]'
cp "$VV_USERS_FILE" "$T/before"
out="$(run 'carol\npassword-one-1\npassword-two-2\n')"; check "mismatched passwords rejected" '[[ "$out" == *"do not match"* ]]'
out="$(run 'carol\nshort\nshort\n')";                  check "short password rejected" '[[ "$out" == *"at least 10"* ]]'
out="$(run 'carol x\nxxxxxxxxxxxx\nxxxxxxxxxxxx\n')";  check "bad username rejected" '[[ "$out" == *"letters or digits"* ]]'
out="$(run 'c\$(id)\nxxxxxxxxxxxx\nxxxxxxxxxxxx\n')";  check "shell characters rejected" '[[ "$out" == *"letters or digits"* ]]'
long="$(printf 'é%.0s' $(seq 1 40))"
out="$(run "carol\n$long\n$long\n")";                  check "password over 72 bytes rejected" '[[ "$out" == *"72 bytes"* ]]'
check "users file unchanged after input errors" 'cmp -s "$T/before" "$VV_USERS_FILE"'
out="$(bash $A --remove bob 2>&1)";    check "remove -> 'user bob removed'" '[[ "$out" == "user bob removed" ]]'
out="$(bash $A --remove bob 2>&1)";    check "remove unknown -> error" '[[ "$out" == *"does not exist"* ]]'
out="$(bash $A --remove alice 2>&1)";  check "remove last user -> error" '[[ "$out" == *"last user"* ]]'
echo "== add_web_user.sh (root guard: sudo refused on the VM, root allowed inside a RunPod pod)"
if [[ "$EUID" -eq 0 ]]; then
  out="$(env -u RUNPOD_POD_ID bash $A --list 2>&1)"
  check "root without RUNPOD_POD_ID -> refused" '[[ "$out" == *"do not run this with sudo"* ]]'
  out="$(RUNPOD_POD_ID=testpod bash $A --list 2>&1)"
  check "root with RUNPOD_POD_ID (pod) -> allowed" '[[ "$out" == "alice" ]]'
  out="$(RUNPOD_POD_ID= bash $A --list 2>&1)"
  check "root with an empty RUNPOD_POD_ID -> refused" '[[ "$out" == *"do not run this with sudo"* ]]'
else
  out="$(env -u RUNPOD_POD_ID bash $A --list 2>&1)"
  check "normal user without RUNPOD_POD_ID -> allowed" '[[ "$out" == "alice" ]]'
  echo "  (root cases skipped: not running as root)"
fi
check "app login code accepts the stored hash" '.venv/bin/python -c "
import sys; sys.path.insert(0, \".\"); from vv.auth import UserStore
s = UserStore(\"$VV_USERS_FILE\"); sys.exit(0 if s.verify(\"alice\", \"new-password-33\") and not s.verify(\"alice\", \"x\") else 1)"'

if ! command -v caddy >/dev/null || [[ ! -r /etc/caddy/Caddyfile ]]; then
  echo "== migrate_caddy_users.py / caddy_remove_basic_auth.sh: skipped (no caddy or /etc/caddy/Caddyfile here)"
  echo "== real files untouched"
  check "data/users.json not created or changed by the tests" '[[ "$(sha256sum "$REAL_USERS" 2>/dev/null || echo absent)" == "$real_before" ]]'
  echo; echo "passed $pass, failed $fail"
  [[ $fail -eq 0 ]]; exit
fi

echo "== migrate_caddy_users.py"
cp /etc/caddy/Caddyfile "$T/live.caddy"
# After the switch to the app login the live vision block has no basic_auth any more: put a test one back into
# the COPY (right after the site line), so migration and removal are still tested on the real file's layout.
if ! awk '/^vision\.104-155-230-247\.sslip\.io/{v=1} v&&/basic_auth/{f=1} v&&/^}/{v=0} END{exit !f}' "$T/live.caddy"; then
  ha="$(printf '%s' 'test-pass-a-123' | caddy hash-password)"; hb="$(printf '%s' 'test-pass-b-456' | caddy hash-password)"
  awk -v a="$ha" -v b="$hb" '{print} /^vision\.104-155-230-247\.sslip\.io[ \t]*\{/{print "\tbasic_auth {"; print "\t\ttesta " a; print "\t\ttestb " b; print "\t}"}' \
    "$T/live.caddy" > "$T/live.tmp" && mv "$T/live.tmp" "$T/live.caddy"
  echo "  (live vision block has no basic_auth: testing on a copy with test users testa, testb)"
fi
export VV_USERS_FILE="$T/migrated.json"
out="$(.venv/bin/python scripts/migrate_caddy_users.py --caddyfile "$T/live.caddy" 2>&1)"
check "prints usernames only (no hash)" '[[ "$out" == migrated:* && "$out" != *"\$2"* ]]'
live_users="$(awk '/^vision\.104-155-230-247\.sslip\.io/{v=1} v&&/basic_auth/{a=1;next} a&&/^[ \t]*}/{a=0;v=0} a{print $1}' "$T/live.caddy" | sort | tr "\n" " ")"
check "migrated users == users in the Caddyfile vision block (${live_users% })" '[[ -n "$live_users" && "$(bash $A --list | sort | tr "\n" " ")" == "$live_users" ]]'
check "migrated hashes identical to the Caddyfile hashes" '.venv/bin/python - "$T/live.caddy" "$VV_USERS_FILE" <<"PY"
import json, re, sys
text = open(sys.argv[1]).read()
block = text[text.index("vision.104-155-230-247.sslip.io"):]
caddy = dict(re.findall(r"^\s*([A-Za-z0-9]+)\s+(\$2[aby]\$\d\d\$[./A-Za-z0-9]{53})\s*$", block, re.M))
users = json.load(open(sys.argv[2]))["users"]
sys.exit(0 if users and set(users) == set(caddy) and all(caddy[n] == r["hash"] for n, r in users.items()) else 1)
PY'
check "migrated hashes are valid bcrypt the app can load" '.venv/bin/python -c "
import sys; sys.path.insert(0, \".\"); from vv.auth import UserStore
s = UserStore(\"$VV_USERS_FILE\"); n = s.names(); sys.exit(0 if n and all(not s.verify(u, \"definitely-wrong-pw\") for u in n) else 1)"'
check "migrated file mode 600" '[[ "$(mode "$VV_USERS_FILE")" == 600 ]]'
out="$(.venv/bin/python scripts/migrate_caddy_users.py --caddyfile "$T/live.caddy" 2>&1)"
check "second run changes nothing ('migrated: -')" '[[ "$out" == "migrated: -;"* ]]'
hk="$(printf '%s' 'known-pass-1234' | caddy hash-password)"
printf 'other.example {\n\trespond "x"\n}\nvision.104-155-230-247.sslip.io {\n\tbasic_auth {\n\t\tkim %s\n\t}\n\treverse_proxy 127.0.0.1:7870\n}\n' "$hk" > "$T/fixture.caddy"
export VV_USERS_FILE="$T/fixture.json"
.venv/bin/python scripts/migrate_caddy_users.py --caddyfile "$T/fixture.caddy" >/dev/null 2>&1
out="$(run 'known-pass-1234\n' --check kim)"; check "migrated Caddy hash: --check right password -> OK" '[[ "$out" == *"password OK" ]]'
out="$(run 'other-pass-9999\n' --check kim)"; check "migrated Caddy hash: --check wrong password -> wrong" '[[ "$out" == *"wrong password" ]]'

echo "== caddy_remove_basic_auth.sh"
R=scripts/caddy_remove_basic_auth.sh
stub() {  # $1 port, $2 status, $3 location
  .venv/bin/python -c "
import http.server
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response($2); self.send_header('Location', '$3'); self.end_headers()
    def log_message(self, *a): pass
http.server.HTTPServer(('127.0.0.1', $1), H).serve_forever()" & STUBS+=($!)
  for _ in $(seq 1 30); do curl -s -o /dev/null "http://127.0.0.1:$1/" && return; sleep 0.1; done
}
stub 18091 303 /login; stub 18092 200 /
export CADDYFILE="$T/c1" CADDY_RELOAD_CMD=true
cp "$T/live.caddy" "$CADDYFILE"; cp "$CADDYFILE" "$T/c1.orig"
out="$(APP_URL=http://127.0.0.1:18092 bash $R 2>&1)"
check "refuses when the in-app login is not active" '[[ "$out" == *"not active"* ]] && cmp -s "$T/c1.orig" "$CADDYFILE"'
out="$(APP_URL=http://127.0.0.1:18099 bash $R 2>&1)"
check "refuses when the app is not reachable" '[[ "$out" == *"not active"* ]] && cmp -s "$T/c1.orig" "$CADDYFILE"'
cat > "$T/caddy-stub" <<'EOF'
#!/usr/bin/env bash
[[ "$1" == "validate" ]] && exit 1
exec caddy "$@"
EOF
chmod +x "$T/caddy-stub"
out="$(APP_URL=http://127.0.0.1:18091 CADDY_BIN="$T/caddy-stub" bash $R 2>&1)"
check "invalid result -> backup restored" '[[ "$out" == *"did not validate"* ]] && cmp -s "$T/c1.orig" "$CADDYFILE"'
out="$(APP_URL=http://127.0.0.1:18091 CADDY_RELOAD_CMD=false bash $R 2>&1)"
check "reload failure -> backup restored" '[[ "$out" == *"reload failed"* ]] && cmp -s "$T/c1.orig" "$CADDYFILE"'
rm -f "$CADDYFILE".bak-*
out="$(APP_URL=http://127.0.0.1:18091 bash $R 2>&1)"
check "removal -> 'basic_auth removed'" '[[ "$out" == "basic_auth removed from vision."* ]]'
outside() { awk '/^vision\.104-155-230-247\.sslip\.io/{v=1} !v{print} v&&/^}/{v=0}' "$1"; }
vision()  { awk '/^vision\.104-155-230-247\.sslip\.io/{v=1} v{print} v&&/^}/{v=0}' "$1"; }
check "other sites unchanged byte for byte" 'diff -q <(outside "$T/c1.orig") <(outside "$CADDYFILE") >/dev/null'
check "vision block has no basic_auth and no hashes left" '! vision "$CADDYFILE" | grep -qE "basic_auth|\\\$2[aby]\\\$"'
check "vision block keeps proxy, flush, headers, request_body" 'v=$(vision "$CADDYFILE"); [[ "$v" == *"reverse_proxy 127.0.0.1:7870"* && "$v" == *"flush_interval -1"* && "$v" == *Strict-Transport-Security* && "$v" == *max_size* ]]'
removed="$(diff "$T/c1.orig" "$CADDYFILE" | grep '^<' | sed -E 's/\$2[aby]\$[^ ]+/<hash>/')"
check "only lines were removed, all from basic_auth (basic_auth {, user lines, })" '[[ -z "$(diff "$T/c1.orig" "$CADDYFILE" | grep "^>")" ]] && ! grep -vqE "^< \s*(basic_auth \{|[A-Za-z0-9]+ <hash>|\})\s*$" <<<"$removed"'
check "result validates" 'caddy validate --config "$CADDYFILE" --adapter caddyfile >/dev/null 2>&1'
check "timestamped backup equals the original" 'cmp -s "$T/c1.orig" "$(ls "$CADDYFILE".bak-* | head -1)"'
out="$(APP_URL=http://127.0.0.1:18091 bash $R 2>&1)"
check "second run -> already removed, nothing changed" '[[ "$out" == *"already removed"* ]]'
out="$(env -u CADDYFILE APP_URL=http://127.0.0.1:18091 bash $R 2>&1)"
check "real file requires sudo" '[[ "$out" == *"run with sudo"* ]]'
check "snippet in deploy/ has no basic_auth directive" '! grep -qE "^[[:space:]]*basic_auth" deploy/Caddyfile.vision.snippet'

echo "== real files untouched"
check "data/users.json not created or changed by the tests" '[[ "$(sha256sum "$REAL_USERS" 2>/dev/null || echo absent)" == "$real_before" ]]'

echo; echo "passed $pass, failed $fail"
[[ $fail -eq 0 ]]
