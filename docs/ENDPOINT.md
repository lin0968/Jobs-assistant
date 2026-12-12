# Automatic server address and permanent link

Plan 01 sections 4 and 5, plan 03 section 6. When the serving pod is re-created it gets a new ID and a new URL
(`https://<POD_ID>-7870.proxy.runpod.net`). This setup publishes the new URL with no work on the pod or the PCs:

- **`endpoint.yml`** (GitHub Actions in the public releases repo `Jobs-assistant-releases`) runs every 15 minutes
  and on "Run workflow". With a **read-only** RunPod API key it finds the single `RUNNING` pod named `vv-serving`,
  builds its URL, checks it against `^https://[a-z0-9]{8,20}-7870\.proxy\.runpod\.net$`, calls `GET /healthz`
  (must be HTTP 200; 3 tries, 20 s each), and only then rewrites `server.json` (read by the desktop app) and
  `docs/server.json` (read by the Pages link) and commits them with the short-lived `GITHUB_TOKEN`.
  A failed run emails you: no running pod, more than one, or the health check failed. `server.json` is never
  changed by a failed run.
- **Permanent link** `https://lin0968.github.io/Jobs-assistant-releases/` (`docs/index.html`): reads
  `./server.json`, applies the same check, and forwards the browser. If that fails it shows the last address this
  browser used and a "Try again" button. Users bookmark this link, never the pod URL. After a move they sign in
  again (session cookies belong to the old pod address).
- **`token-expiry.yml`** (in this code repo) checks monthly that `RELEASES_TOKEN` is valid and has more than 30 days left.
- The pod holds no GitHub credential. A leaked RunPod key can only list your pods.

The logs are public: the scripts print only HTTP status codes, the pod count and the URL (already public).

## Files

| In this repo | Copy to the releases repo as |
|---|---|
| `releases-repo/.github/workflows/endpoint.yml` | `.github/workflows/endpoint.yml` |
| `releases-repo/scripts/endpoint.py` | `scripts/endpoint.py` |
| `releases-repo/docs/index.html`, `redirect.js`, `redirect.css` | `docs/` |
| `.github/workflows/token-expiry.yml` | stays here (code repo `Jobs-assistant`) |

The workflow uses no third-party actions (plain `git`, `python3`, `gh` and `curl` from the runner image), so there
are no action SHAs to pin. If you later add an action, pin it to a full 40-character commit SHA
(`tests/test_endpoint_workflow.py` enforces that).

## Your one-time steps

1. **RunPod read-only key:** RunPod console → Settings → API Keys → Create API Key → permission **Read Only**
   (name it `github-endpoint-ro`). Copy it once.
2. **Secret:** releases repo → Settings → Secrets and variables → Actions → New repository secret
   `RUNPOD_RO_KEY` = the key. Optional repository variables: `VV_POD_NAME` (default `vv-serving`),
   `RUNPOD_API_URL` (default `https://rest.runpod.io/v1/pods`).
3. **Pod name:** make sure the serving pod is named exactly `vv-serving` (or set `VV_POD_NAME`), and that no other
   running pod has that name (two matches fail on purpose).
4. **Copy the files** in the table above into the releases repo (`main`) and commit.
5. **Workflow permissions:** releases repo → Settings → Actions → General → Workflow permissions: "Read repository
   contents" is enough (the workflow asks for `contents: write` itself). Leave "Allow GitHub Actions to create and
   approve pull requests" off.
6. **Pages:** releases repo → Settings → Pages → Source "Deploy from a branch" → `main`, folder `/docs`.
7. **Branch protection on `main`** (Settings → Rules → Rulesets, or Branches): require a linear history, block
   force pushes and deletion. Do not require pull requests or signed commits unless you add `github-actions[bot]`
   to the bypass list, otherwise the workflow's push is rejected.
8. **Email on failure:** GitHub → Settings → Notifications → Actions → "Send notifications for failed workflows
   only" (on by default).
9. **Token-expiry check (code repo):** it uses the existing `RELEASES_TOKEN` secret. If you move that secret into
   the `release` environment, add `environment: release` to the job (see the comment in the workflow).
10. **Later, backup freshness:** once the backup repo exists, set the releases-repo variable `BACKUP_REPO`
    (`owner/name`) and the secret `BACKUP_READ_TOKEN` (fine-grained, that repo only, Contents: read). The daily
    job is skipped until then.

## Manual test run

1. Check the pod is up: `curl -s -o /dev/null -w '%{http_code}\n' https://<POD_ID>-7870.proxy.runpod.net/healthz`
   prints `200` (needs the `/healthz` endpoint from the ops-deploy-fix branch on the pod).
2. Releases repo → Actions → endpoint → **Run workflow** (`main`). The log should show `RunPod API: HTTP 200`,
   `pods listed: N`, `url: https://…`, `healthz try 1/3: HTTP 200`, then `server.json changed` and
   `published …` (or `server.json unchanged`).
3. Open `https://raw.githubusercontent.com/lin0968/Jobs-assistant-releases/main/server.json` and the Pages link;
   the link should land on the login page (Pages can take up to ~10 minutes to refresh).
4. Failure test (optional): set the variable `VV_POD_NAME` to `no-such-pod`, run the workflow, expect a red run
   and an email, and `server.json` unchanged. Delete the variable afterwards.
5. Code repo → Actions → token-expiry → Run workflow: expect `RELEASES_TOKEN expires in N day(s)`.

Locally (no network): `.venv/bin/python -m pytest -q tests/test_endpoint_script.py tests/test_endpoint_workflow.py
tests/test_redirect_page.py tests/test_token_expiry_workflow.py`; the browser part of the redirect-page test needs
`VV_BROWSER_TESTS=1` and `PLAYWRIGHT_BROWSERS_PATH` (see the test's docstring).

## To verify

- **RunPod REST endpoint:** `GET https://rest.runpod.io/v1/pods` with `Authorization: Bearer <key>`, returning a
  JSON array of pods with `id`, `name`, `desiredStatus` (plan 01 §4.2). This could not be checked against the
  RunPod docs when it was written (no access from the dev pod). The script also accepts `{"pods": [...]}`; if the
  endpoint differs, set the `RUNPOD_API_URL` variable. The first manual run confirms it (`RunPod API: HTTP 200`
  and a plausible `pods listed`).
- **Read-only key scope:** confirm the RunPod "Read Only" key can list pods.

## Notes

- Scheduled runs can be 5–30 minutes late. After a planned re-creation, press "Run workflow".
- GitHub disables scheduled workflows after 60 days without repository activity. The `keepalive` job runs
  `gh workflow enable endpoint.yml` on the 1st of each month (plan 01 §4.2); endpoint changes also commit. To
  verify: whether re-enabling an enabled workflow resets the 60-day timer. If not, change the job to an empty commit.
- During a migration, expect failure emails every 15 minutes until the new pod is healthy.
- The redirect page's rule is stricter than the desktop app's (which accepts any `https://<name>.proxy.runpod.net`):
  everything the workflow publishes passes both.
- Later (plan 01 §4.1 D): sign `server.json` with Ed25519 together with desktop code signing.
