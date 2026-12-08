'use strict';
// End-to-end test of the music player (UI v3) in the desktop app: the real app (Linux Electron, under Xvfb)
// against the real FastAPI app with fake models and the offline FakeProvider (tests/desktop_fake_server.py)
// on 127.0.0.1:7873 with a temp users file. Never the live service.
//
// The YouTube embed is intercepted (tests/fake_yt_player.html answers the player's postMessage protocol) and the
// thumbnails get a tiny image, so the test needs no network. With VV_E2E_REAL_YT=1 one extra test loads the real
// youtube-nocookie embed.
//
// Run (from the build folder, see docs/DESKTOP_APP.md):
//   VV_REPO=<repo> xvfb-run -a -s "-screen 0 1280x1024x24" node --test --test-concurrency=1 test/e2e/music.e2e.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { _electron } = require('playwright-core');
const electronPath = require('electron');

const REPO = process.env.VV_REPO || path.resolve(__dirname, '../../..');
const APP_DIR = path.resolve(__dirname, '../..');
const PY = path.join(REPO, '.venv/bin/python');
const PASSWORD = 'e2e-test-password-1';
const PORT = 7873;
const BASE = `http://127.0.0.1:${PORT}`;
const REAL_YT = process.env.VV_E2E_REAL_YT === '1';
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'vv-desktop-music-e2e-'));

// ------------------------------------------------------------------ selectors (one place; see static/music.js)
const EMBED_PREFIX = 'https://www.youtube-nocookie.com/embed/';
const WATCH_PREFIX = 'https://www.youtube.com/watch?v=';
const SEL = {
  textInput: '#textInput',
  orb: '#orb',
  orbMusic: '#orb[data-state="music"]',
  nowPlaying: '#nowPlaying',
  // The music card in the chat log (a bot message), with results.
  card: '#log .music-card[data-status="ok"]',
  // ▶ play button on the card.
  play: '#log .music-card .mc-play',
  // The embedded player (inside the card's media box).
  iframe: `#log .music-card iframe.mc-frame[src^="${EMBED_PREFIX}"]`,
  // Pause/resume toggle and stop on the card; the toggle shows "resume" once paused.
  pause: '#log .music-card.is-playing .mc-toggle',
  resume: '#log .music-card.is-paused .mc-toggle [data-mkey="music.resume"]',
  stop: '#log .music-card.is-playing .mc-stop',
  // "Open on YouTube" link on the card.
  openLink: `#log .music-card a.mc-open[target="_blank"][href^="${WATCH_PREFIX}"]`,
  // Playlists (UI v3.1): list card with a numbered queue; ⏭ in the now-playing pill.
  listCard: '#log .music-card.is-list[data-status="ok"]',
  listPlay: '#log .music-card.is-list .mc-play',
  // Only the unfolded rows exist (folded after 5); "Show all {n}" carries n in data-mvars.
  queueRow: '#log .music-card.is-list .mc-qlist .mc-qrow',
  queueMore: '#log .music-card.is-list .mc-qmore',
  pillNext: '#nowPlaying .np-next',
  pillStop: '#nowPlaying .np-stop',
};

const FAKE_PLAYER = path.join(REPO, 'tests/fake_yt_player.html');
// 1x1 transparent PNG for i.ytimg.com thumbnails.
const PNG_1PX = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64');

const children = [];
let fake;

function startFake(port) {
  const out = [];
  const child = spawn(PY, ['-I', path.join(REPO, 'tests/desktop_fake_server.py'), String(port), path.join(TMP, `users-${port}.json`)],
    { env: { ...process.env, VV_TEST_PASSWORD: PASSWORD, PYTHONUNBUFFERED: '1' }, stdio: ['ignore', 'pipe', 'pipe'] });
  children.push(child);
  child.stderr.on('data', (d) => out.push(String(d)));
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error(`fake server ${port} did not start: ${out.join('')}`)), 60000);   // 60 s: a cold start on a busy pod can take ~30 s
    child.on('exit', (code) => { clearTimeout(t); reject(new Error(`fake server ${port} exited (${code}): ${out.join('')}`)); });
    child.stdout.on('data', (d) => {
      out.push(String(d));
      if (String(d).includes('ready')) { clearTimeout(t); resolve({ child, out }); }
    });
  });
}

function profile(name) {
  const dir = path.join(TMP, name);
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, 'settings.json'), JSON.stringify({ server: BASE }));
  return dir;
}

async function launch(userData) {
  const app = await _electron.launch({
    executablePath: electronPath,
    // --no-sandbox: Chromium refuses to run as root (the pod) with its OS sandbox; the app's own
    // web-content sandboxing (sandbox: true, contextIsolation) is unaffected.
    args: ['--no-sandbox', '--autoplay-policy=no-user-gesture-required', APP_DIR],
    env: { ...process.env, VV_DESKTOP_USER_DATA: userData },
  });
  const win = await app.firstWindow();
  return { app, win };
}

/** Serve the fake player for the embed and a tiny image for thumbnails. Returns the request log.
 *  hits.plan[i] is the fake player's FAKE_CONFIG (see tests/fake_yt_player.html) for the i-th distinct video id
 *  embedded (hits.seen), e.g. { endAfterMs: 1500 } or { errorCode: 150 }; default {} = play until told otherwise. */
async function interceptYouTube(app) {
  const hits = { embed: [], thumb: [], plan: [], seen: [] };
  const ctx = app.context();
  await ctx.route(`${EMBED_PREFIX}**`, (route) => {
    const url = route.request().url();
    hits.embed.push(url);
    const vid = url.slice(EMBED_PREFIX.length).split(/[?#/]/)[0];
    if (!hits.seen.includes(vid)) hits.seen.push(vid);
    const cfg = hits.plan[hits.seen.indexOf(vid)] || {};
    const body = fs.readFileSync(FAKE_PLAYER, 'utf8').replace('/*FAKE_CONFIG*/ {}', JSON.stringify(cfg));
    route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
  });
  await ctx.route('https://i.ytimg.com/**', (route) => {
    hits.thumb.push(route.request().url());
    route.fulfill({ status: 200, contentType: 'image/png', body: PNG_1PX });
  });
  return hits;
}

/** Replace shell.openExternal in the main process with a recorder. */
async function stubOpenExternal(app) {
  await app.evaluate(({ shell }) => {
    global.__opened = [];
    shell.openExternal = (u) => { global.__opened.push(u); return Promise.resolve(); };
  });
}

async function login(win) {
  await win.waitForURL(`${BASE}/login`, { timeout: 20000 });
  await win.fill('#username', 'tester');
  await win.fill('#password', PASSWORD);
  await win.click('#loginBtn');
  await win.waitForURL(`${BASE}/`, { timeout: 20000 });
  await win.waitForSelector('#logout');
}

/** Record every main-frame navigation of the window from now on. */
function watchNavigations(win) {
  const navs = [];
  win.on('framenavigated', (f) => { if (f === win.mainFrame()) navs.push(f.url()); });
  return navs;
}

async function askForMusic(win) {
  await win.fill(SEL.textInput, 'play Yellow by Coldplay');
  await win.press(SEL.textInput, 'Enter');
  await win.waitForSelector(SEL.card, { timeout: 20000 });
}

function embedFrame(win) {
  return win.frames().find((f) => f.url().startsWith(EMBED_PREFIX));
}

/** Wait until the page has a frame on youtube-nocookie (the iframe element can exist before it navigates). */
async function waitEmbedFrame(win, timeout) {
  const deadline = Date.now() + timeout;
  let frame;
  while (!(frame = embedFrame(win)) && Date.now() < deadline) await win.waitForTimeout(250);
  assert.ok(frame, `no youtube-nocookie frame; frames: ${win.frames().map((f) => f.url()).join(', ')}`);
  return frame;
}

test.before(async () => { fake = await startFake(PORT); });
test.after(() => {
  for (const c of children) c.kill('SIGTERM');
  fs.rmSync(TMP, { recursive: true, force: true });
});

test('music: card, embedded player (play / pause / stop), orb and now-playing pill, Open on YouTube', async () => {
  assert.ok(fs.existsSync(FAKE_PLAYER), `missing ${FAKE_PLAYER}`);
  const { app, win } = await launch(profile('music'));
  try {
    const hits = await interceptYouTube(app);
    await login(win);
    const appUrl = win.url();
    const navs = watchNavigations(win);
    const windowsBefore = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length);

    // Typed request -> music card in the chat.
    await askForMusic(win);

    // ▶ -> embedded player from youtube-nocookie, orb in "music", now-playing pill visible.
    await win.click(SEL.play);
    const iframe = await win.waitForSelector(SEL.iframe, { state: 'attached', timeout: 15000 });
    const src = await iframe.getAttribute('src');
    assert.ok(src.startsWith(EMBED_PREFIX), src);
    assert.match(src.slice(EMBED_PREFIX.length), /^[A-Za-z0-9_-]{11}(\?|$)/, src);
    await win.waitForSelector(SEL.orbMusic, { timeout: 15000 });
    await win.waitForSelector(`${SEL.nowPlaying}:visible`, { timeout: 15000 });
    // The fake player (not the real YouTube) was served inside the app's frame.
    const frame = await waitEmbedFrame(win, 15000);
    assert.ok(hits.embed.length >= 1, 'the embed request was not intercepted');
    // The postMessage handshake works across the app's frames: the fake player got "listening" and autoplays.
    await frame.waitForFunction(() => document.getElementById('state').textContent === 'playing', null, { polling: 250, timeout: 10000 });

    // Pause -> the fake player receives pauseVideo and reports "paused" -> the UI offers resume.
    await win.click(SEL.pause);
    await frame.waitForFunction(() => document.getElementById('state').textContent === 'paused', null, { polling: 250, timeout: 10000 });
    assert.ok(await frame.evaluate(() => window.fakeLog.some((m) => m.event === 'command' && m.func === 'pauseVideo')));
    await win.waitForSelector(SEL.resume, { timeout: 10000 });
    await win.waitForSelector(`${SEL.nowPlaying}.is-paused`, { state: 'attached', timeout: 10000 });

    // Stop -> player removed, orb leaves "music".
    await win.click(SEL.stop);
    await win.waitForSelector('#log .music-card iframe', { state: 'detached', timeout: 10000 });
    await win.waitForSelector(SEL.nowPlaying, { state: 'hidden', timeout: 10000 });
    await win.waitForFunction((sel) => document.querySelector(sel).dataset.state !== 'music', SEL.orb, { timeout: 10000 });

    // "Open on YouTube" -> exactly one watch URL handed to the normal browser; no app window, no navigation.
    await stubOpenExternal(app);
    await win.click(SEL.openLink);
    await win.waitForTimeout(800);
    const opened = await app.evaluate(() => global.__opened);
    assert.equal(opened.length, 1, JSON.stringify(opened));
    assert.ok(opened[0].startsWith(WATCH_PREFIX), opened[0]);
    assert.match(opened[0].slice(WATCH_PREFIX.length), /^[A-Za-z0-9_-]{11}$/);
    assert.equal(app.windows().length, 1);
    assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length), windowsBefore);
    await win.waitForSelector('#logout'); // still the assistant page

    // The main window never navigated during all this.
    assert.equal(win.url(), appUrl);
    assert.deepEqual(navs, []);
  } finally {
    await app.close().catch(() => {});
  }
});

/** The video id in the player iframe's src ('' when there is no player). */
async function playerId(win) {
  return win.evaluate((prefix) => {
    const f = document.querySelector(`#log iframe[src^="${prefix}"]`);
    return f ? f.getAttribute('src').slice(prefix.length, prefix.length + 11) : '';
  }, EMBED_PREFIX);
}

async function waitPlayerIdNot(win, notId, timeout) {
  await win.waitForFunction(([prefix, id]) => {
    const f = document.querySelector(`#log iframe[src^="${prefix}"]`);
    return f && f.getAttribute('src').slice(prefix.length, prefix.length + 11) !== id;
  }, [EMBED_PREFIX, notId], { timeout });
  return playerId(win);
}

test('music: song list: queue of 10, auto-advance after "ended", skip a refused video, ⏭ in the pill, stop', async () => {
  const { app, win } = await launch(profile('music-list'));
  try {
    const hits = await interceptYouTube(app);
    // song 1 ends after 1.5 s of playing, song 2 refuses the embed (error 150), the rest play on
    hits.plan = [{ endAfterMs: 1500 }, { errorCode: 150 }];
    await login(win);
    const appUrl = win.url();
    const navs = watchNavigations(win);

    await win.fill(SEL.textInput, 'play songs by Coldplay');
    await win.press(SEL.textInput, 'Enter');
    await win.waitForSelector(SEL.listCard, { timeout: 20000 });
    assert.equal(await win.locator(SEL.queueRow).count(), 5); // folded
    assert.equal(JSON.parse(await win.getAttribute(SEL.queueMore, 'data-mvars')).n, 10);

    // Autoplay after the spoken line ("Playing 10 songs, ..."), else the card's play button.
    try {
      await win.waitForSelector(SEL.orbMusic, { timeout: 10000 });
    } catch {
      await win.click(SEL.listPlay);
      await win.waitForSelector(SEL.orbMusic, { timeout: 15000 });
    }
    await win.waitForSelector(SEL.iframe, { state: 'attached', timeout: 15000 });
    const id1 = await playerId(win);
    assert.match(id1, /^[A-Za-z0-9_-]{11}$/);
    const frame1 = await waitEmbedFrame(win, 15000);
    // Polling on an interval (not requestAnimationFrame) in the player frames: Chromium pauses rAF in an
    // off-screen cross-origin iframe, e.g. when system messages (no microphone on the test machine) push the
    // card out of view.
    await frame1.waitForFunction(() => document.getElementById('state').textContent === 'playing', null, { polling: 250, timeout: 10000 });

    // Song 1 "ends" -> song 2 is tried, refuses the embed -> song 3 plays; the orb stays in "music".
    const id3 = await waitPlayerIdNot(win, id1, 15000);
    await win.waitForFunction(([prefix, a, b]) => {
      const f = document.querySelector(`#log iframe[src^="${prefix}"]`);
      const id = f ? f.getAttribute('src').slice(prefix.length, prefix.length + 11) : '';
      return id && id !== a && id !== b;
    }, [EMBED_PREFIX, id1, hits.seen[1] || id1], { timeout: 15000 });
    const now = await playerId(win);
    assert.ok(hits.seen.length >= 3, `distinct embeds: ${hits.seen.join(', ')} (first switch to ${id3})`);
    assert.equal(now, hits.seen[2], `expected song 3 after the refused song 2; embeds: ${hits.seen.join(', ')}`);
    await win.waitForSelector(SEL.orbMusic, { timeout: 10000 });
    await win.waitForSelector('#log .music-card.is-list .mc-qlist li:nth-child(3) .mc-qrow[aria-current="true"]', { state: 'attached', timeout: 10000 });

    // ⏭ in the pill -> song 4 (a different video id in the iframe).
    await win.click(SEL.pillNext);
    const id4 = await waitPlayerIdNot(win, now, 10000);
    assert.equal(id4, hits.seen[3]);
    await win.waitForSelector(SEL.orbMusic, { timeout: 10000 });

    // ⏹ -> player removed, orb leaves "music".
    await win.click(SEL.pillStop);
    await win.waitForSelector('#log .music-card iframe', { state: 'detached', timeout: 10000 });
    await win.waitForFunction((sel) => document.querySelector(sel).dataset.state !== 'music', SEL.orb, { timeout: 10000 });

    assert.equal(win.url(), appUrl);
    assert.deepEqual(navs, []);
  } finally {
    await app.close().catch(() => {});
  }
});

test('music: real youtube-nocookie embed loads inside the app (VV_E2E_REAL_YT=1)', { skip: !REAL_YT && 'set VV_E2E_REAL_YT=1' }, async () => {
  const { app, win } = await launch(profile('music-real'));
  try {
    await login(win);
    const appUrl = win.url();
    const navs = watchNavigations(win);
    await stubOpenExternal(app);
    await askForMusic(win);
    await win.click(SEL.play);
    await win.waitForSelector(SEL.iframe, { state: 'attached', timeout: 15000 });
    // The frame really is on youtube-nocookie (the navigation guard let the subframe load) ...
    const frame = await waitEmbedFrame(win, 20000);
    await frame.waitForLoadState('domcontentloaded', { timeout: 20000 });
    // The real player rendered inside the frame (not an error or blocked page).
    await frame.waitForSelector('.html5-video-player', { state: 'attached', timeout: 20000 });
    assert.equal(await win.locator('#log .music-card .mc-msg:visible').count(), 0); // no "player error" message
    // ... and was not handed to the browser, and the main window stayed on the app.
    assert.deepEqual(await app.evaluate(() => global.__opened), []);
    assert.equal(win.url(), appUrl);
    assert.deepEqual(navs, []);
    await win.click(SEL.stop);
  } finally {
    await app.close().catch(() => {});
  }
});
