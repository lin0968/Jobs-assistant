#!/usr/bin/env bash
# Test scripts/gcloud_remove_vision_block.sh on a COPY of the live Caddyfile (no sudo; real file untouched).
# Run: bash tests/test_gcloud_remove_vision_block.sh   (skipped where caddy or /etc/caddy/Caddyfile is missing)
set -uo pipefail
cd "$(dirname "$0")/.."
if ! command -v caddy >/dev/null || [[ ! -r /etc/caddy/Caddyfile ]]; then echo "skipped (no caddy here)"; exit 0; fi
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export CADDYFILE="$T/Caddyfile" CADDY_RELOAD_CMD=true XDG_DATA_HOME="$T/xdg" XDG_CONFIG_HOME="$T/xdg"
R=scripts/gcloud_remove_vision_block.sh
pass=0; fail=0
ok()  { echo "  ok   $1"; pass=$((pass+1)); }
bad() { echo "  FAIL $1"; fail=$((fail+1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
before="$(sha256sum /etc/caddy/Caddyfile)"

cp /etc/caddy/Caddyfile "$CADDYFILE"
if ! grep -q '^vision\.104-155-230-247\.sslip\.io' "$CADDYFILE"; then   # live file already without it
  cat deploy/Caddyfile.vision.snippet >> "$CADDYFILE"
fi
cp "$CADDYFILE" "$T/orig"
sites() { grep -E '^[^#[:space:]].*\{[[:space:]]*$' "$1" | sed 's/[[:space:]]*{.*//'; }

cat > "$T/caddy-stub" <<'EOF'
#!/usr/bin/env bash
[[ "$1" == "validate" ]] && exit 1
exec caddy "$@"
EOF
chmod +x "$T/caddy-stub"
out="$(CADDY_BIN="$T/caddy-stub" bash $R 2>&1)"
check "invalid result -> error, backup restored" '[[ "$out" == *"did not validate"* ]] && cmp -s "$T/orig" "$CADDYFILE"'
out="$(CADDY_RELOAD_CMD=false bash $R 2>&1)"
check "reload failure -> error, backup restored" '[[ "$out" == *"reload failed"* ]] && cmp -s "$T/orig" "$CADDYFILE"'
rm -f "$CADDYFILE".bak-*

out="$(bash $R 2>&1)"
check "removal -> 'vision site removed'" '[[ "$out" == "vision site removed from Caddy (backup: "* ]]'
check "vision site gone, no vision-voice comments left" '! grep -qE "vision\.104-155|vision-voice" "$CADDYFILE"'
check "the other sites are still there" '[[ "$(sites "$CADDYFILE")" == "$(sites "$T/orig" | grep -v "^vision\.")" ]]'
check "only one block of lines deleted: blank/comment lines, then the vision site block" '.venv/bin/python - "$T/orig" "$CADDYFILE" <<"PY"
import difflib, sys
a, b = open(sys.argv[1]).read().splitlines(), open(sys.argv[2]).read().splitlines()
ops = [o for o in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if o[0] != "equal"]
assert len(ops) == 1 and ops[0][0] == "delete", ops
gone = a[ops[0][1]:ops[0][2]]
i = next(k for k, l in enumerate(gone) if l.startswith("vision.104-155-230-247.sslip.io"))
assert all(not l.strip() or l.lstrip().startswith("#") for l in gone[:i]), gone[:i]
assert gone[-1].strip() == "}" and ops[0][2] in (len(a), len(a))
PY'
check "result validates" 'caddy validate --config "$CADDYFILE" --adapter caddyfile >/dev/null 2>&1'
check "backup equals the original" 'cmp -s "$T/orig" "$(ls "$CADDYFILE".bak-* | head -1)"'
out="$(bash $R 2>&1)"
check "second run -> already removed" '[[ "$out" == *"already removed"* ]]'
out="$(env -u CADDYFILE bash $R 2>&1)"
check "real file requires sudo" '[[ "$out" == *"run with sudo"* ]]'
check "real /etc/caddy/Caddyfile untouched" '[[ "$(sha256sum /etc/caddy/Caddyfile)" == "$before" ]]'

echo; echo "passed $pass, failed $fail"
[[ $fail -eq 0 ]]
