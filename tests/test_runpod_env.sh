#!/usr/bin/env bash
# Test the runpod.env loader in scripts/runpod_env.sh: allow-list of VV_* keys, no eval, quotes stripped,
# environment wins. Run: bash tests/test_runpod_env.sh
set -uo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
pass=0; fail=0
check() { if eval "$2"; then echo "  ok   $1"; pass=$((pass+1)); else echo "  FAIL $1"; fail=$((fail+1)); fi; }
mkdir -p "$T/app"
cat > "$T/app/runpod.env" <<'EOF'
# comment
VV_PROFILE=small
VV_QUOTED="a b"
VV_SINGLE='x y'
VV_LITERAL=$(touch PWNED)`touch PWNED2`$HOME
PATH=/evil
LD_PRELOAD=/evil.so
vv_lower=1
touch PWNED3
  VV_INDENTED=ok
VV_FROM_ENV=file
VV_CRLF=yes
EOF
printf 'VV_LAST=nolf' >> "$T/app/runpod.env"
sed -i 's/^VV_CRLF=yes$/VV_CRLF=yes\r/' "$T/app/runpod.env"
out="$(cd "$T/app" && env -i HOME="$HOME" PATH="$PATH" VV_FROM_ENV=env APP="$T/app" bash -c '
  source "'"$SRC"'/scripts/runpod_env.sh" 2>"'"$T"'/err"
  printf "%s\n" "$VV_PROFILE|$VV_QUOTED|$VV_SINGLE|$VV_LITERAL|$VV_INDENTED|$VV_FROM_ENV|$VV_CRLF|$VV_LAST|${LD_PRELOAD:-unset}|${vv_lower:-unset}"
  [[ "$PATH" == */evil* ]] && echo PATH_TAINTED')"
check "allowed keys loaded, quotes stripped" '[[ "$out" == "small|a b|x y|"* ]]'
check "values are literal (no command substitution)" '[[ "$out" == *"|\$(touch PWNED)\`touch PWNED2\`\$HOME|"* ]]'
check "nothing was executed" '[[ ! -e "$T/app/PWNED" && ! -e "$T/app/PWNED2" && ! -e "$T/app/PWNED3" ]]'
check "PATH / LD_PRELOAD / lower-case keys ignored" '[[ "$out" != *PATH_TAINTED* && "$out" == *"|unset|unset" ]]'
check "indented key, CRLF and last line without newline" '[[ "$out" == *"|ok|env|yes|nolf|"* ]]'
check "environment wins over the file" '[[ "$out" == *"|env|"* ]]'
check "ignored keys are reported" 'grep -q "ignored PATH" "$T/err" && grep -q "ignored LD_PRELOAD" "$T/err"'
echo; echo "passed $pass, failed $fail"
(( fail == 0 ))
