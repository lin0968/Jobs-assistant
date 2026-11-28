#!/usr/bin/env bash
# Test scripts/add_web_user.sh on a COPY of the Caddyfile in a temp folder (no sudo, real file untouched).
# Run: bash tests/test_add_web_user.sh
set -uo pipefail
cd "$(dirname "$0")/.."
S=scripts/add_web_user.sh
T="$(mktemp -d)"; trap 'kill $CPID 2>/dev/null; rm -rf "$T"' EXIT; CPID=""
export CADDYFILE="$T/Caddyfile" CADDY_RELOAD_CMD=true XDG_DATA_HOME="$T/xdg" XDG_CONFIG_HOME="$T/xdg"
pass=0; fail=0
ok()   { echo "  ok   $1"; pass=$((pass+1)); }
bad()  { echo "  FAIL $1"; fail=$((fail+1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
run()  { printf '%b' "$1" | bash "$S" "${@:2}" 2>&1; }   # stdin answers: username, password, password

# Fixture: a copy of the live Caddyfile. If it has no vision block yet, append one with a test user.
cp /etc/caddy/Caddyfile "$CADDYFILE"
H0="$(printf '%s' 'initial-pass-123' | caddy hash-password)"
if ! grep -q '^vision\.104-155-230-247\.sslip\.io' "$CADDYFILE"; then
  sed "s|REPLACE_WITH_CADDY_HASH|$H0|" deploy/Caddyfile.vision.snippet >> "$CADDYFILE"
fi
cp "$CADDYFILE" "$T/start"
# One-user fixture (other sites + vision block with a single user) for the "last user" case.
{ grep -v '^vision' /dev/null; sed "s|REPLACE_WITH_CADDY_HASH|$H0|" deploy/Caddyfile.vision.snippet; } > "$T/one_user"
outside_vision() { awk '/^vision\.104-155-230-247\.sslip\.io/{v=1} !v{print} v&&/^}/{v=0}' "$1"; }
U0="$(bash $S --list | tr "\n" " ")"

echo "== list / add / update"
check "list shows existing users (${U0% })" '[[ -n "$U0" && "$U0" != *alice* ]]'
out="$(run 'alice\nalice-password-1\nalice-password-1\n')"
check "add prints only 'user alice added'" '[[ "$out" == *"user alice added" && "$out" != *"\$2a\$"* ]]'
check "list shows the new user after the existing ones" '[[ "$(bash $S --list | tr "\n" " ")" == "${U0}alice " ]]'
check "other sites unchanged (byte for byte)" 'diff -q <(outside_vision "$T/start") <(outside_vision "$CADDYFILE") >/dev/null'
added="$(diff "$T/start" "$CADDYFILE" | grep '^[<>]')"
check "diff is exactly one added line: <tab><tab>alice <bcrypt hash>" '[[ "$(wc -l <<<"$added")" == 1 ]] && grep -qP "^> \t\talice \\\$2a\\\$14\\\$[./A-Za-z0-9]{53}\$" <<<"$added"'
check "a timestamped backup exists" 'ls "$CADDYFILE".bak-* >/dev/null 2>&1'
check "result still validates" 'caddy validate --config "$CADDYFILE" --adapter caddyfile >/dev/null 2>&1'
h1="$(grep -P "^\t\talice " "$CADDYFILE" | awk "{print \$2}")"
out="$(run 'alice\nnew-password-22\nnew-password-22\n')"
h2="$(grep -P "^\t\talice " "$CADDYFILE" | awk "{print \$2}")"
check "update prints 'user alice updated'" '[[ "$out" == *"user alice updated" ]]'
check "update replaced the hash, still one alice line" '[[ -n "$h1" && "$h1" != "$h2" && "$(grep -cP "^\s*alice\s" "$CADDYFILE")" == 1 ]]'

echo "== input errors (file must not change)"
cp "$CADDYFILE" "$T/before"
out="$(run 'bob\npassword-one-1\npassword-two-2\n')"; check "mismatched passwords rejected" '[[ "$out" == *"do not match"* ]]'
out="$(run 'bob\nshort\nshort\n')";                    check "short password rejected" '[[ "$out" == *"at least 10"* ]]'
out="$(run 'bob smith\nxxxxxxxxxxxx\nxxxxxxxxxxxx\n')"; check "bad username rejected" '[[ "$out" == *"letters or digits"* ]]'
out="$(run 'b\$(id)\nxxxxxxxxxxxx\nxxxxxxxxxxxx\n')";  check "shell characters in username rejected" '[[ "$out" == *"letters or digits"* ]]'
check "file unchanged after input errors" 'cmp -s "$T/before" "$CADDYFILE"'

echo "== validation / reload failures restore the backup"
cat > "$T/caddy-stub" <<'EOF'
#!/usr/bin/env bash
[[ "$1" == "validate" ]] && exit 1
exec caddy "$@"
EOF
chmod +x "$T/caddy-stub"
out="$(printf 'carol\ncarol-password-1\ncarol-password-1\n' | CADDY_BIN="$T/caddy-stub" bash "$S" 2>&1)"
check "invalid config -> error, backup restored" '[[ "$out" == *"did not validate"* ]] && cmp -s "$T/before" "$CADDYFILE"'
out="$(printf 'carol\ncarol-password-1\ncarol-password-1\n' | CADDY_RELOAD_CMD=false bash "$S" 2>&1)"
check "reload failure -> error, backup restored" '[[ "$out" == *"reload failed"* ]] && cmp -s "$T/before" "$CADDYFILE"'

echo "== remove"
out="$(bash $S --remove nobody 2>&1)";  check "removing unknown user -> error" '[[ "$out" == *"does not exist"* ]]'
out="$(bash $S --remove alice 2>&1)";   check "remove prints 'user alice removed'" '[[ "$out" == "user alice removed" ]]'
check "after remove the original users are left" '[[ "$(bash $S --list | tr "\n" " ")" == "$U0" ]]'
check "after remove the file equals the starting file" 'cmp -s "$T/start" "$CADDYFILE"'
out="$(CADDYFILE="$T/one_user" bash $S --remove vision 2>&1)"
check "removing the last user -> error, file unchanged" '[[ "$out" == *"last user"* ]] && [[ "$(CADDYFILE="$T/one_user" bash $S --list)" == vision ]]'

echo "== without sudo on the real file"
out="$(env -u CADDYFILE bash $S --remove x 2>&1)"; check "real file requires sudo" '[[ "$out" == *"run with sudo"* ]]'

echo "== the stored hash really accepts the password (throwaway Caddy on 127.0.0.1:18089)"
run 'dave\ndave-password-9\ndave-password-9\n' >/dev/null
hd="$(grep -P "^\t\tdave " "$CADDYFILE" | awk "{print \$2}")"
printf '{\n\tadmin off\n\tauto_https off\n}\nhttp://127.0.0.1:18089 {\n\tbasic_auth {\n\t\tdave %s\n\t}\n\trespond "ok"\n}\n' "$hd" > "$T/login.caddy"
caddy run --config "$T/login.caddy" --adapter caddyfile >/dev/null 2>&1 & CPID=$!
for _ in $(seq 1 50); do curl -s -o /dev/null 127.0.0.1:18089 && break; sleep 0.1; done
check "right password -> 200" '[[ "$(curl -s -o /dev/null -w "%{http_code}" -u "dave:dave-password-9" http://127.0.0.1:18089/)" == 200 ]]'
check "wrong password -> 401" '[[ "$(curl -s -o /dev/null -w "%{http_code}" -u "dave:wrong-password" http://127.0.0.1:18089/)" == 401 ]]'

echo; echo "passed $pass, failed $fail"
[[ $fail -eq 0 ]]
