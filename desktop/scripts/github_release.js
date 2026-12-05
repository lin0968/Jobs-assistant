'use strict';
// Release management in the PUBLIC releases repo (app.config.json "releases"), used by
// .github/workflows/desktop-release.yml with GH_TOKEN = the RELEASES_TOKEN secret (Contents: read and write):
//
//   node scripts/github_release.js ensure-draft   before the build: a DRAFT release for v<version> on the repo's
//                                                 default branch (drafts need no tag); reuses an existing draft;
//                                                 refuses if v<version> is already published
//   (electron-builder then uploads installer, blockmap and latest.yml into that draft: releaseType "draft")
//   node scripts/github_release.js publish        after the checks: creates the tag v<version> on the default
//                                                 branch of the releases repo, then publishes the draft as latest
//   node scripts/github_release.js verify         reads the published release back and downloads latest.yml
//                                                 from the public URL the installed apps use
//
// Why not let electron-builder create the release: it creates a *published* release whose tag does not exist
// in the releases repo (the tag lives in the code repo), which GitHub refuses with 422 "Published releases must
// have a valid tag". Creating the tag explicitly first avoids that.
const fs = require('fs');
const path = require('path');

const API = 'https://api.github.com';
const REQUIRED_ASSETS = (exe) => [exe, `${exe}.blockmap`, 'latest.yml'];

function context(root = path.join(__dirname, '..')) {
  const cfg = JSON.parse(fs.readFileSync(path.join(root, 'app.config.json'), 'utf8'));
  const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
  return {
    owner: cfg.releases.owner,
    repo: cfg.releases.repo,
    version: pkg.version,
    tag: `v${pkg.version}`,
    exe: `${cfg.executableName}-Setup-${pkg.version}.exe`,
    distDir: path.join(root, 'dist'),
  };
}

/** GitHub REST client around an injected fetch (real fetch in CI, a mock in the unit tests). */
function client({ token, fetchFn = globalThis.fetch }) {
  if (!token) throw new Error('GH_TOKEN is not set (Actions secret RELEASES_TOKEN)');
  return async function api(method, urlPath, body) {
    const r = await fetchFn(urlPath.startsWith('http') ? urlPath : API + urlPath, {
      method,
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'vision-voice-release',
        ...(body ? { 'Content-Type': 'application/json' } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    const text = await r.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch { data = text; }
    if (r.status === 404 && method === 'GET') return null;
    if (r.status < 200 || r.status >= 300) {
      const msg = data && typeof data === 'object' ? `${data.message || ''} ${JSON.stringify(data.errors || '')}` : String(data);
      throw new Error(`${method} ${urlPath}: HTTP ${r.status} ${msg.trim()}`);
    }
    return data;
  };
}

async function findRelease(api, ctx) {
  const releases = (await api('GET', `/repos/${ctx.owner}/${ctx.repo}/releases?per_page=100`)) || [];
  return releases.find((r) => r.tag_name === ctx.tag) || null;
}

async function defaultBranch(api, ctx) {
  const repo = await api('GET', `/repos/${ctx.owner}/${ctx.repo}`);
  if (!repo) throw new Error(`repository ${ctx.owner}/${ctx.repo} not found (token without access?)`);
  return repo.default_branch;
}

async function ensureDraft(api, ctx, log = console.log) {
  const existing = await findRelease(api, ctx);
  if (existing && !existing.draft) {
    const hasLatestYml = (existing.assets || []).some((a) => a.name === 'latest.yml');
    if (hasLatestYml) {
      throw new Error(`${ctx.tag} is already published in ${ctx.owner}/${ctx.repo}; raise the version in desktop/package.json`);
    }
    // A published release without latest.yml is a broken, partial publish (no app can update from it): turn it
    // back into a draft, so this run uploads everything again and publishes it properly.
    const draft = await api('PATCH', `/repos/${ctx.owner}/${ctx.repo}/releases/${existing.id}`, { draft: true });
    log(`release ${ctx.tag} was published without latest.yml (incomplete): turned back into a draft (id ${existing.id})`);
    return draft;
  }
  if (existing) {
    log(`reusing draft release ${ctx.tag} (id ${existing.id})`);
    return existing;
  }
  const branch = await defaultBranch(api, ctx);
  const created = await api('POST', `/repos/${ctx.owner}/${ctx.repo}/releases`, {
    tag_name: ctx.tag, target_commitish: branch, name: ctx.version, draft: true, prerelease: false,
  });
  log(`created draft release ${ctx.tag} (id ${created.id}) on ${branch}`);
  return created;
}

async function publish(api, ctx, log = console.log) {
  const rel = await findRelease(api, ctx);
  if (!rel) throw new Error(`no release ${ctx.tag} in ${ctx.owner}/${ctx.repo}`);
  if (!rel.draft) throw new Error(`${ctx.tag} is already published`);
  const names = (rel.assets || []).map((a) => a.name);
  const missing = REQUIRED_ASSETS(ctx.exe).filter((n) => !names.includes(n));
  if (missing.length) throw new Error(`draft ${ctx.tag} is missing assets: ${missing.join(', ')}`);
  const branch = await defaultBranch(api, ctx);
  // The tag must exist in the releases repo before the release can be published.
  const ref = await api('GET', `/repos/${ctx.owner}/${ctx.repo}/git/ref/tags/${ctx.tag}`);
  if (ref) {
    log(`tag ${ctx.tag} already exists in ${ctx.owner}/${ctx.repo} (${ref.object.sha.slice(0, 7)})`);
  } else {
    const head = await api('GET', `/repos/${ctx.owner}/${ctx.repo}/git/ref/heads/${branch}`);
    if (!head) throw new Error(`branch ${branch} not found in ${ctx.owner}/${ctx.repo}`);
    await api('POST', `/repos/${ctx.owner}/${ctx.repo}/git/refs`, { ref: `refs/tags/${ctx.tag}`, sha: head.object.sha });
    log(`created tag ${ctx.tag} on ${branch} (${head.object.sha.slice(0, 7)}) in ${ctx.owner}/${ctx.repo}`);
  }
  const done = await api('PATCH', `/repos/${ctx.owner}/${ctx.repo}/releases/${rel.id}`, {
    tag_name: ctx.tag, target_commitish: branch, draft: false, prerelease: false, make_latest: 'true',
  });
  log(`published ${done.html_url}`);
  return done;
}

async function verify(api, ctx, { fetchFn = globalThis.fetch, readFile = fs.readFileSync, log = console.log } = {}) {
  const latest = await api('GET', `/repos/${ctx.owner}/${ctx.repo}/releases/latest`);
  if (!latest || latest.tag_name !== ctx.tag || latest.draft) throw new Error(`latest published release is ${latest && latest.tag_name}, not ${ctx.tag}`);
  const assets = Object.fromEntries((latest.assets || []).map((a) => [a.name, a]));
  const missing = REQUIRED_ASSETS(ctx.exe).filter((n) => !assets[n]);
  if (missing.length) throw new Error(`published ${ctx.tag} is missing assets: ${missing.join(', ')}`);
  const exeSize = fs.statSync(path.join(ctx.distDir, ctx.exe)).size;
  if (assets[ctx.exe].size !== exeSize) throw new Error(`installer size ${assets[ctx.exe].size} != built ${exeSize}`);
  // The URL electron-updater's GitHub provider downloads (public, no token).
  const url = `https://github.com/${ctx.owner}/${ctx.repo}/releases/download/${ctx.tag}/latest.yml`;
  const r = await fetchFn(url, { redirect: 'follow', headers: { 'User-Agent': 'vision-voice-release' } });
  const remote = r.status === 200 ? await r.text() : null;
  const local = String(readFile(path.join(ctx.distDir, 'latest.yml'), 'utf8'));
  if (remote === null) throw new Error(`public latest.yml: HTTP ${r.status} (${url})`);
  if (remote.trim() !== local.trim()) throw new Error('public latest.yml differs from the built one');
  log(`verified: ${latest.html_url}`);
  log(`  ${ctx.exe}: ${exeSize} bytes; latest.yml public at ${url}`);
  return latest;
}

async function main(cmd) {
  const ctx = context();
  const api = client({ token: (process.env.GH_TOKEN || '').trim() });
  if (cmd === 'ensure-draft') return ensureDraft(api, ctx);
  if (cmd === 'publish') return publish(api, ctx);
  if (cmd === 'verify') return verify(api, ctx);
  throw new Error('usage: node scripts/github_release.js ensure-draft|publish|verify');
}

if (require.main === module) {
  main(process.argv[2]).catch((e) => { console.error(`::error::${e.message}`); process.exit(1); });
}

module.exports = { context, client, findRelease, ensureDraft, publish, verify, REQUIRED_ASSETS };
