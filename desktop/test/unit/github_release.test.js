'use strict';
// Release management in the releases repo (scripts/github_release.js) against an in-memory fake GitHub API.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const gr = require('../../scripts/github_release');

const CTX = { owner: 'lin0968', repo: 'Jobs-assistant-releases', version: '0.2.0', tag: 'v0.2.0', exe: 'VisionVoice-Setup-0.2.0.exe' };
const MAIN_SHA = 'a'.repeat(40);

/** Minimal fake of the GitHub endpoints used, with GitHub's rule: a published release needs an existing tag. */
function fakeGitHub({ releases = [], tags = {}, token = 'tok' } = {}) {
  const state = { releases: releases.map((r) => ({ assets: [], ...r })), tags: { ...tags }, calls: [] };
  let nextId = 100;
  const base = `/repos/${CTX.owner}/${CTX.repo}`;
  const res = (status, data) => ({ status, text: async () => (data === undefined ? '' : JSON.stringify(data)) });
  state.fetch = async (url, opts) => {
    const u = url.replace('https://api.github.com', '');
    const method = opts.method;
    const body = opts.body ? JSON.parse(opts.body) : null;
    state.calls.push(`${method} ${u}`);
    if (opts.headers.Authorization !== `Bearer ${token}`) return res(401, { message: 'Bad credentials' });
    if (method === 'GET' && u === base) return res(200, { default_branch: 'main' });
    if (method === 'GET' && u.startsWith(`${base}/releases?`)) return res(200, state.releases);
    if (method === 'GET' && u === `${base}/releases/latest`) {
      const pub = state.releases.filter((r) => !r.draft).at(-1);
      return pub ? res(200, pub) : res(404, { message: 'Not Found' });
    }
    if (method === 'POST' && u === `${base}/releases`) {
      if (!body.draft && !state.tags[body.tag_name]) return res(422, { message: 'Validation Failed', errors: [{ message: 'Published releases must have a valid tag' }] });
      const r = { id: nextId++, tag_name: body.tag_name, draft: body.draft, assets: [], target_commitish: body.target_commitish, html_url: `https://github.com/${CTX.owner}/${CTX.repo}/releases/tag/${body.tag_name}` };
      state.releases.push(r);
      return res(201, r);
    }
    if (method === 'GET' && u.startsWith(`${base}/git/ref/tags/`)) {
      const t = u.split('/').pop();
      return state.tags[t] ? res(200, { object: { sha: state.tags[t] } }) : res(404, { message: 'Not Found' });
    }
    if (method === 'GET' && u === `${base}/git/ref/heads/main`) return res(200, { object: { sha: MAIN_SHA } });
    if (method === 'POST' && u === `${base}/git/refs`) {
      state.tags[body.ref.replace('refs/tags/', '')] = body.sha;
      return res(201, { ref: body.ref });
    }
    const m = /\/releases\/(\d+)$/.exec(u);
    if (method === 'PATCH' && m) {
      const r = state.releases.find((x) => x.id === Number(m[1]));
      if (body.draft === false && !state.tags[body.tag_name || r.tag_name]) return res(422, { message: 'Validation Failed', errors: [{ message: 'Published releases must have a valid tag' }] });
      for (const k of ['draft', 'tag_name']) if (body[k] !== undefined) r[k] = body[k];
      r.html_url = `https://github.com/${CTX.owner}/${CTX.repo}/releases/tag/${r.tag_name}`;
      return res(200, r);
    }
    return res(404, { message: `no fake for ${method} ${u}` });
  };
  return state;
}

const quiet = () => {};
const assets = (exe = CTX.exe) => [{ name: exe, size: 1234 }, { name: `${exe}.blockmap`, size: 10 }, { name: 'latest.yml', size: 5 }];

test('client: no token is an error before any request', () => {
  assert.throws(() => gr.client({ token: '' }), /RELEASES_TOKEN/);
});

test('ensure-draft: creates a draft on the default branch (no tag needed)', async () => {
  const gh = fakeGitHub();
  const api = gr.client({ token: 'tok', fetchFn: gh.fetch });
  const r = await gr.ensureDraft(api, CTX, quiet);
  assert.equal(r.draft, true);
  assert.equal(r.target_commitish, 'main');
  assert.equal(gh.releases.length, 1);
  assert.deepEqual(gh.tags, {}); // no tag yet
});

test('ensure-draft: reuses an existing draft; refuses a complete published release (with latest.yml)', async () => {
  const gh = fakeGitHub({ releases: [{ id: 7, tag_name: 'v0.2.0', draft: true }] });
  const api = gr.client({ token: 'tok', fetchFn: gh.fetch });
  assert.equal((await gr.ensureDraft(api, CTX, quiet)).id, 7);
  assert.equal(gh.releases.length, 1);
  const pub = fakeGitHub({ releases: [{ id: 8, tag_name: 'v0.2.0', draft: false, assets: assets() }], tags: { 'v0.2.0': MAIN_SHA } });
  await assert.rejects(gr.ensureDraft(gr.client({ token: 'tok', fetchFn: pub.fetch }), CTX, quiet), /already published/);
});

test('ensure-draft: a published release WITHOUT latest.yml (partial publish) becomes a draft again', async () => {
  const gh = fakeGitHub({
    releases: [{ id: 9, tag_name: 'v0.2.0', draft: false, assets: [{ name: `${CTX.exe}.blockmap`, size: 10 }] }],
    tags: { 'v0.2.0': MAIN_SHA },
  });
  const api = gr.client({ token: 'tok', fetchFn: gh.fetch });
  const r = await gr.ensureDraft(api, CTX, quiet);
  assert.equal(r.id, 9);
  assert.equal(gh.releases[0].draft, true);
  // after the upload, publishing reuses the existing tag and publishes again
  gh.releases[0].assets = assets();
  await gr.publish(api, CTX, quiet);
  assert.equal(gh.releases[0].draft, false);
  assert.ok(!gh.calls.some((c) => c.endsWith('/git/refs')));
});

test('publish: creates the tag on main first, then publishes the draft (the 422 cannot happen)', async () => {
  const gh = fakeGitHub({ releases: [{ id: 7, tag_name: 'v0.2.0', draft: true, assets: assets() }] });
  const api = gr.client({ token: 'tok', fetchFn: gh.fetch });
  const r = await gr.publish(api, CTX, quiet);
  assert.equal(r.draft, false);
  assert.equal(gh.tags['v0.2.0'], MAIN_SHA);
  const i = gh.calls.findIndex((c) => c.startsWith('POST') && c.endsWith('/git/refs'));
  const j = gh.calls.findIndex((c) => c.startsWith('PATCH'));
  assert.ok(i >= 0 && j > i, gh.calls.join('\n'));
});

test('publish: an existing tag is reused; missing assets or no draft refuse', async () => {
  const gh = fakeGitHub({ releases: [{ id: 7, tag_name: 'v0.2.0', draft: true, assets: assets() }], tags: { 'v0.2.0': 'b'.repeat(40) } });
  await gr.publish(gr.client({ token: 'tok', fetchFn: gh.fetch }), CTX, quiet);
  assert.equal(gh.tags['v0.2.0'], 'b'.repeat(40));
  assert.ok(!gh.calls.some((c) => c.endsWith('/git/refs')));
  const noYml = fakeGitHub({ releases: [{ id: 7, tag_name: 'v0.2.0', draft: true, assets: assets().slice(0, 2) }] });
  await assert.rejects(gr.publish(gr.client({ token: 'tok', fetchFn: noYml.fetch }), CTX, quiet), /missing assets: latest.yml/);
  await assert.rejects(gr.publish(gr.client({ token: 'tok', fetchFn: fakeGitHub().fetch }), CTX, quiet), /no release v0.2.0/);
});

test('API errors carry status and message (e.g. a wrong token)', async () => {
  const gh = fakeGitHub({ token: 'right' });
  await assert.rejects(gr.ensureDraft(gr.client({ token: 'wrong', fetchFn: gh.fetch }), CTX, quiet), /HTTP 401 Bad credentials/);
});

test('verify: published release with all assets and the public latest.yml equal to the built one', async () => {
  const dist = fs.mkdtempSync(path.join(os.tmpdir(), 'vv-rel-'));
  fs.writeFileSync(path.join(dist, CTX.exe), Buffer.alloc(1234));
  fs.writeFileSync(path.join(dist, 'latest.yml'), 'version: 0.2.0\n');
  const ctx = { ...CTX, distDir: dist };
  const gh = fakeGitHub({ releases: [{ id: 7, tag_name: 'v0.2.0', draft: false, assets: assets(), html_url: 'x' }], tags: { 'v0.2.0': MAIN_SHA } });
  const api = gr.client({ token: 'tok', fetchFn: gh.fetch });
  const pub = (body, status = 200) => async (url) => {
    assert.equal(url, 'https://github.com/lin0968/Jobs-assistant-releases/releases/download/v0.2.0/latest.yml');
    return { status, text: async () => body };
  };
  await gr.verify(api, ctx, { fetchFn: pub('version: 0.2.0\n'), log: quiet });
  await assert.rejects(gr.verify(api, ctx, { fetchFn: pub('version: 0.1.9\n'), log: quiet }), /differs/);
  await assert.rejects(gr.verify(api, ctx, { fetchFn: pub('', 404), log: quiet }), /HTTP 404/);
  fs.writeFileSync(path.join(dist, CTX.exe), Buffer.alloc(99));
  await assert.rejects(gr.verify(api, ctx, { fetchFn: pub('version: 0.2.0\n'), log: quiet }), /size/);
});

test('context: tag, installer name and repo come from package.json and app.config.json', () => {
  const c = gr.context();
  assert.equal(c.tag, `v${c.version}`);
  assert.equal(c.exe, `VisionVoice-Setup-${c.version}.exe`);
  assert.equal(`${c.owner}/${c.repo}`, 'lin0968/Jobs-assistant-releases');
});
