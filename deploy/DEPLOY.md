# Deploying vision-voice (systemd + Caddy)

The user runs every `sudo` command below; nothing here is run by Claude. Run them from `~/vision-voice`.
The other site blocks in `/etc/caddy/Caddyfile` (grade9 page, localchat) are never changed.

Files:
- `deploy/vision-voice.service`: systemd unit (no secrets, not enabled at boot).
- `deploy/Caddyfile.vision.snippet`: Caddy site block for `vision.104-155-230-247.sslip.io` (HTTPS, no
  compression, streaming, security headers). No basic_auth: the app has its own login.
- `data/users.json`: login users (bcrypt hashes), mode 0600, **not in git**. Managed with
  `scripts/add_web_user.sh` (no sudo).

## Login (in the app)

- Login form at `/login`; session cookie `__Host-vv_session` (HttpOnly, Secure, SameSite=Strict); sessions are kept
  in memory: idle timeout 30 min, absolute timeout 12 h; a service restart logs everybody out.
- 登出 button in the header ends the session.
- 5 failed logins per IP or per username within 15 min block further attempts for up to 15 min.
- Users (no sudo, no restart; the service re-reads the file):

```bash
bash scripts/add_web_user.sh                     # add a user / change a password (hidden, twice, >= 10 chars)
bash scripts/add_web_user.sh --check <name>      # check a password
bash scripts/add_web_user.sh --remove <name>     # remove (also ends that user's open sessions)
bash scripts/add_web_user.sh --list              # usernames
```

## 1. Install the service (not enabled at boot)

```bash
cd ~/vision-voice
sudo install -m 644 -o root -g root deploy/vision-voice.service /etc/systemd/system/vision-voice.service
sudo systemctl daemon-reload
```

Do **not** run `systemctl enable`: the service starts only when you start it.

## 2. Users, then start the service

```bash
bash scripts/add_web_user.sh            # at least one user, or nobody can log in
sudo systemctl start vision-voice       # model loading takes ~80 s
journalctl -u vision-voice -f           # wait for "models loaded in ...s; ...; N login user(s)"; Ctrl+C
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' http://127.0.0.1:7870/   # 303 .../login
```

## 3. Add the Caddy block (HTTPS)

```bash
sudo cp -n -a /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak-before-vision
sudo tee -a /etc/caddy/Caddyfile < deploy/Caddyfile.vision.snippet >/dev/null
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile   # must print "Valid configuration"
sudo systemctl reload caddy
```

If validation fails: `sudo cp -a /etc/caddy/Caddyfile.bak-before-vision /etc/caddy/Caddyfile` (Caddy keeps
serving the old config until a reload).

## Switching an existing install from Caddy basic_auth to the app login

Order matters, so the site is never without a login:

```bash
# a) copy the basic_auth users (bcrypt hashes) into data/users.json (no sudo; passwords keep working)
.venv/bin/python scripts/migrate_caddy_users.py
bash scripts/add_web_user.sh --check <your-username>      # "password OK"
# b) load the app login (for a moment there are two logins: Caddy's, then the app's)
sudo systemctl restart vision-voice
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' http://127.0.0.1:7870/   # 303 .../login
# c) remove basic_auth from the vision site only (backup, validate, reload, automatic restore on failure;
#    refuses to run unless step b is done)
sudo bash scripts/caddy_remove_basic_auth.sh
```

Rollback of step c: `sudo cp -a /etc/caddy/Caddyfile.bak-<timestamp printed by the script> /etc/caddy/Caddyfile`,
then `sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile && sudo systemctl reload caddy`.

## Everyday use

```bash
sudo systemctl start vision-voice       # start (~80 s until ready)
sudo systemctl stop vision-voice        # stop (~5 s; frees all GPU memory, e.g. for a grade9-tutor evaluation)
sudo systemctl restart vision-voice     # restart after a code or config change (logs everybody out)
systemctl status vision-voice --no-pager
journalctl -u vision-voice -n 100 --no-pager      # logs: timings, sizes, login/logout events; no content
```

While the service is stopped the page shows a Caddy 502 error; that is expected.

## Rollback (remove everything)

```bash
sudo cp -a /etc/caddy/Caddyfile.bak-before-vision /etc/caddy/Caddyfile
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile && sudo systemctl reload caddy
sudo systemctl stop vision-voice
sudo rm /etc/systemd/system/vision-voice.service && sudo systemctl daemon-reload
```

Note: if `/etc/caddy/Caddyfile` is ever re-copied from the grade9-tutor repo, the vision block is lost;
append it again with step 3.
