# Deploying vision-voice (systemd + Caddy)

The user runs every `sudo` command below; nothing here is run by Claude. Run them from `~/vision-voice`.
The existing site blocks in `/etc/caddy/Caddyfile` (grade9 page, localchat) are not changed; the vision
block is appended to the end of the file.

Files:
- `deploy/vision-voice.service`: systemd unit (no secrets, not enabled at boot).
- `deploy/Caddyfile.vision.snippet`: Caddy site block for `vision.104-155-230-247.sslip.io`, with the
  placeholder `REPLACE_WITH_CADDY_HASH` for the basic-auth password hash.

## 1. Install the service (not enabled at boot)

```bash
cd ~/vision-voice
sudo install -m 644 -o root -g root deploy/vision-voice.service /etc/systemd/system/vision-voice.service
sudo systemctl daemon-reload
systemctl cat vision-voice --no-pager | head -5        # check it is the new file
```

Do **not** run `systemctl enable`: the service starts only when you start it.

## 2. Start the service and check it

```bash
sudo systemctl start vision-voice       # returns at once; model loading takes ~75 s
journalctl -u vision-voice -f           # wait for "models loaded in ...s"; Ctrl+C to leave
curl -s http://127.0.0.1:7870/api/health; echo     # expect {"ready":true,...}
nvidia-smi --query-gpu=memory.used --format=csv     # about +8.4 GB while running
```

## 3. Add the Caddy block (HTTPS + login)

Pick the password for the login user `vision`. The hash goes straight into `/etc/caddy/Caddyfile`; it is
never written to the repo or to a temporary file.

```bash
cd ~/vision-voice
# 3a. Backup (refuses to overwrite an earlier backup with the same name)
sudo cp -n -a /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak-before-vision
ls -l /etc/caddy/Caddyfile.bak-before-vision

# 3b. Hash the password (asks for it twice; nothing is echoed)
HASH="$(caddy hash-password)"
echo "${HASH:0:7}..."                  # should start with $2a$14$

# 3c. Append the block with the hash filled in
sed "s|REPLACE_WITH_CADDY_HASH|${HASH}|" deploy/Caddyfile.vision.snippet | sudo tee -a /etc/caddy/Caddyfile >/dev/null
unset HASH
sudo tail -n 30 /etc/caddy/Caddyfile   # check the new block (the hash is not secret-critical, but keep it private)

# 3d. Validate BEFORE reloading (Caddy keeps serving the old config until the reload)
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
#    -> must print "Valid configuration". If not: restore the backup (see Rollback, step R1) and stop here.

# 3e. Reload Caddy (no downtime for the existing sites)
sudo systemctl reload caddy
systemctl status caddy --no-pager | head -5
```

Caddy gets the HTTPS certificate for `vision.104-155-230-247.sslip.io` automatically on the first request
(ports 80 and 443 already reach the VM). Check:

```bash
curl -sI https://vision.104-155-230-247.sslip.io/ | head -3                 # expect 401 (login required)
curl -s -u vision https://vision.104-155-230-247.sslip.io/api/health; echo  # asks the password; expect {"ready":true,...}
```

Then open `https://vision.104-155-230-247.sslip.io/` on the phone, log in as `vision`, allow the camera and
microphone when asked.

## Everyday use

```bash
sudo systemctl start vision-voice       # start (~75 s until ready)
sudo systemctl stop vision-voice        # stop (~5 s; frees all GPU memory, e.g. for a grade9-tutor evaluation)
sudo systemctl restart vision-voice     # restart after a code or config change
systemctl status vision-voice --no-pager
journalctl -u vision-voice -n 100 --no-pager      # recent logs (timings and sizes only, no content)
```

While the service is stopped the page shows a Caddy 502 error; that is expected.

## Change the password

```bash
sudo cp -a /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak-$(date +%Y%m%d-%H%M%S)
sudoedit /etc/caddy/Caddyfile          # replace the hash after "vision " with new output of `caddy hash-password`
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile && sudo systemctl reload caddy
```

## Rollback

```bash
# R1. Remove the Caddy block: restore the backup, validate, reload
sudo cp -a /etc/caddy/Caddyfile.bak-before-vision /etc/caddy/Caddyfile
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile && sudo systemctl reload caddy

# R2. Remove the service
sudo systemctl stop vision-voice
sudo rm /etc/systemd/system/vision-voice.service
sudo systemctl daemon-reload
sudo systemctl reset-failed vision-voice 2>/dev/null || true
```

Note: if `/etc/caddy/Caddyfile` is ever re-copied from the grade9-tutor repo, the vision block is lost;
append it again with step 3.
