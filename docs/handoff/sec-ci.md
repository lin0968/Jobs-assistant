# Handoff: sec-ci (S4, security hardening and CI)

## Done on this branch
- `vv/auth.py`: `client_address()` (CF-Connecting-IP only with `VV_TRUST_PROXY=1`, then the right-most public
  X-Forwarded-For entry, then the direct peer). `RateLimiter`: `ip:` keys keep the hard window limit;
  `user:` keys get an exponential delay (first failure free, then 1, 2, 4 ... capped at 60 s) instead of a
  15-minute lock (review M1).
- `vv/server.py`: `client_ip()` delegates to `auth.client_address`; cookie renamed to `__Host-vv_session`
  (review L1); `/api/wake` limits (review L2): an old spotter is closed on a new `start`, at most 10 `start`
  messages per minute (then closed with 1008), audio paced to 1.5x real time with a 2 s head start (frames over
  the pace are dropped unheard), and text messages cost 3200 bytes + their length against the budget and the
  pacing (a text flood is dropped unparsed).
- CI: `.github/workflows/ci.yml` (ruff, byte-compile, pytest with `requirements-ci.txt`, JS unit tests for
  the page and the desktop app; no secrets, read-only token), `ruff.toml`, `.github/dependabot.yml`
  (actions, pip, desktop npm), actions in `desktop-release.yml` pinned to commit SHAs.

## Effects to know before deploying
- **Everyone is logged out once** after the cookie rename (the old `vv_session` cookie is ignored on purpose:
  accepting it would keep the cookie-tossing hole). The desktop app shows the login page once.
- `__Host-` needs Secure, Path=/ and no Domain; the app already set exactly that. Plain-http local dev on
  `http://localhost` / `http://127.0.0.1` still works in Chromium and Firefox (secure contexts). Other
  plain-http hosts never worked (Secure flag) and still do not.
- Rapid wrong passwords now get 429 after the second failure (wait 1 s, 2 s, ...). The login and password
  messages still say "1 min" for short waits (rounding in `server.login` / `account.password`).

## Patches for other owners (not applied here)
1. `vv/config.py` (raise the per-client limit, review M1: shared NATs and edges):
   `login_fail_limit: int = int(_env("VV_LOGIN_FAIL_LIMIT", "30"))` (was "5"). `tests/conftest.py` builds its
   own `RateLimiter(5, ...)`, so the tests are unaffected.
2. `vv/account.py` password endpoint, optional: show seconds when `wait < 60`
   (`f"{int(wait) + 1} s"`) instead of "1 min". Same in `server.login`.
3. `scripts/selftest.sh:83` greps `vv_session=`; it still matches `__Host-vv_session=`. No change needed.

## Verify CF-Connecting-IP on the pod (not done: needs the public proxy URL)
Run against a scratch instance exposed through the proxy (or the live one, read-only, with a wrong password
for a non-existent user):
`curl -s https://<POD_ID>-7870.proxy.runpod.net/api/login -H 'CF-Connecting-IP: 203.0.113.7' -H 'Content-Type: application/json' -H 'Origin: https://<POD_ID>-7870.proxy.runpod.net' -d '{"username":"nobodyx","password":"x"}'`
then check the log line `login failed (ip=...)`: it must show your real address, not 203.0.113.7.
Cloudflare overwrites the header at its edge; the risk is a path that reaches port 7870 without Cloudflare
(a public TCP port mapping of 7870). The serving pod exposes 7870 as HTTP (proxied) only, so this should hold;
if the check fails, set `VV_TRUST_PROXY=1` anyway (XFF fallback is unaffected) and revert the CF branch.
Even a forged header only defeats the per-IP limit; the per-user delay still applies.

## Deferred (not started)
- Hashed lock file (`pip-compile --generate-hashes` / `uv pip compile --generate-hashes`) and installing with
  `--require-hashes` in setup scripts.
- `release` environment with a required reviewer for `RELEASES_TOKEN`: the user creates the environment in
  GitHub settings first (otherwise GitHub creates it unprotected), then add `environment: release` to the job
  in `desktop-release.yml` for tag builds.
- Type check (mypy/pyright) in CI: not added; the code has no annotations policy yet and mypy without the GPU
  packages installed would need a stub/ignore list.
- `scripts/app_env.sh` (strip RUNPOD_API_KEY, JUPYTER_PASSWORD, PUBLIC_KEY from the app environment), the
  non-root app user, secrets from RunPod Secrets with file fallback, and docs/SIGNED_UPDATES.md (Ed25519-signed
  latest.yml / server.json).
- Wake WebSocket: the 16-connection total can still be filled by ~6 users (review L2 last point); moving the
  wake word into the browser (S9) removes it.
