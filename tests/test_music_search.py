"""YouTube search provider, MusicService (cache, rate limit, backoff), spoken lines and key loading.
No network: the provider runs against httpx.MockTransport."""
from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import vv.music as music  # noqa: E402
from vv.config import CONFIG  # noqa: E402
from vv.music import (  # noqa: E402
    FakeProvider, MusicResult, MusicService, ProviderError, QuotaError, SearchOutcome, YouTubeProvider,
    load_api_key, make_music_service, parse_iso_duration, spoken_control, spoken_line, youtube_search_url,
)

KEY = "AIzaTEST-not-a-real-key-0123456789"
ID1, ID2, ID3, ID4 = "yKNxeF4KMsY", "dQw4w9WgXcQ", "abcdefghijk", "ABC_def-123"


def search_item(vid, title="Song", channel="Chan"):
    return {"id": {"kind": "youtube#video", "videoId": vid}, "snippet": {"title": title, "channelTitle": channel}}


def video_item(vid, duration="PT4M29S", embeddable=True, region=None):
    v = {"id": vid, "contentDetails": {"duration": duration}, "status": {"embeddable": embeddable}}
    if region:
        v["contentDetails"]["regionRestriction"] = region
    return v


class Api:
    """A scripted fake of the two YouTube endpoints; records every request."""

    def __init__(self, searches, videos=None, status=200, body=None):
        self.searches = list(searches)  # list of item lists, one per search call
        self.videos = videos
        self.status = status
        self.body = body
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json=self.body if self.body is not None else {"error": {}})
        if request.url.path.endswith("/search"):
            items = self.searches.pop(0) if self.searches else []
            return httpx.Response(200, json={"items": items})
        ids = request.url.params["id"].split(",")
        vids = self.videos if self.videos is not None else [video_item(i) for i in ids]
        return httpx.Response(200, json={"items": vids})

    def provider(self, **kw):
        client = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        return YouTubeProvider(KEY, client, **kw)


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------------------------------------------
# YouTubeProvider
# ---------------------------------------------------------------------------------------------------------------

def test_request_params_and_key_only_in_header():
    api = Api([[search_item(ID1, "Yellow", "Coldplay")]])
    res = run(api.provider().search("yellow coldplay", "en"))
    assert [r.id for r in res] == [ID1]
    s, v = api.requests
    p = s.url.params
    assert s.url.host == "www.googleapis.com" and s.url.path == "/youtube/v3/search"
    assert p["part"] == "snippet" and p["type"] == "video"
    assert p["videoEmbeddable"] == "true" and p["videoSyndicated"] == "true"
    assert p["safeSearch"] == "strict" and p["regionCode"] == "TW" and p["relevanceLanguage"] == "en"
    assert p["videoCategoryId"] == "10" and p["maxResults"] == "5" and p["q"] == "yellow coldplay"
    assert v.url.path == "/youtube/v3/videos" and v.url.params["part"] == "contentDetails,status"
    assert v.url.params["id"] == ID1
    for r in api.requests:
        assert r.headers["X-Goog-Api-Key"] == KEY
        assert KEY not in str(r.url) and "key" not in r.url.params


def test_zh_relevance_language():
    api = Api([[search_item(ID1)]])
    run(api.provider().search("晴天", "zh"))
    assert api.requests[0].url.params["relevanceLanguage"] == "zh-Hant"


def test_category_retry_once():
    api = Api([[], [search_item(ID1)]])
    res = run(api.provider().search("some podcast", "en"))
    assert len(res) == 1
    first, second, videos = api.requests
    assert first.url.params["videoCategoryId"] == "10"
    assert "videoCategoryId" not in second.url.params and second.url.path.endswith("/search")
    assert videos.url.path.endswith("/videos")


def test_category_retry_then_empty():
    api = Api([[], []])
    assert run(api.provider().search("nothing", "en")) == []
    assert len(api.requests) == 2  # two searches, no videos call


@pytest.mark.parametrize("iso,secs", [("PT4M29S", 269), ("PT1H2M", 3720), ("P0D", None), ("PT0S", None),
                                      ("PT45S", 45), ("P1DT1S", 86401), ("bogus", None), (None, None), ("PT", None)])
def test_parse_duration(iso, secs):
    assert parse_iso_duration(iso) == secs


def test_durations_embeddable_and_invalid_ids():
    api = Api([[search_item(ID1), search_item("bad id!"), search_item(ID2), search_item(ID3), search_item(ID4),
                search_item("short")]],
              videos=[video_item(ID1, "PT1H2M"), video_item(ID2, embeddable=False), video_item(ID3, "P0D"),
                      video_item(ID4, region={"blocked": ["TW"]})])
    res = run(api.provider().search("x", "en"))
    assert [(r.id, r.duration_s) for r in res] == [(ID1, 3720), (ID3, None)]
    assert api.requests[1].url.params["id"] == ",".join([ID1, ID2, ID3, ID4])


def test_max_three_results_and_urls_from_id():
    ids = ["aaaaaaaaaa" + c for c in "12345"]
    api = Api([[search_item(i) for i in ids]])
    res = run(api.provider().search("x", "en"))
    assert [r.id for r in res] == ids[:3]
    assert res[0].thumb == f"https://i.ytimg.com/vi/{ids[0]}/mqdefault.jpg"
    assert res[0].url == f"https://www.youtube.com/watch?v={ids[0]}"


def test_list_mode_max_results_param():
    ids = [f"listvideo{n:02d}" for n in range(12)]
    api = Api([[search_item(i) for i in ids]])
    res = run(api.provider().search("coldplay songs", "en", max_results=10))
    assert api.requests[0].url.params["maxResults"] == "10"
    assert [r.id for r in res] == ids[:10]
    assert api.requests[1].url.params["id"] == ",".join(ids)  # all found ids checked in one videos.list call


@pytest.mark.parametrize("asked,param,got", [(1, "5", 1), (3, "5", 3), (5, "5", 5), (7, "7", 7), (10, "10", 10),
                                             (25, "10", 10)])
def test_max_results_param_bounds(asked, param, got):
    ids = [f"boundsvid{n:02d}" for n in range(12)]
    api = Api([[search_item(i) for i in ids]])
    res = run(api.provider().search("x", "en", max_results=asked))
    assert api.requests[0].url.params["maxResults"] == param and len(res) == got


def test_list_mode_fewer_playable_than_asked():
    ids = [f"fewvideos{n:02d}" for n in range(4)]
    api = Api([[search_item(i) for i in ids]], videos=[video_item(ids[0]), video_item(ids[2])])
    res = run(api.provider().search("x", "en", max_results=10))
    assert [r.id for r in res] == [ids[0], ids[2]]


def test_html_unescape_and_caps():
    api = Api([[search_item(ID1, "Rock &amp; Roll &#39;n&#39; \x07Blues" + "x" * 300, "AC&amp;DC" + "y" * 200)]])
    r = run(api.provider().search("x", "en"))[0]
    assert r.title.startswith("Rock & Roll 'n' Blues") and len(r.title) <= 200 and "\x07" not in r.title
    assert r.channel.startswith("AC&DC") and len(r.channel) <= 100


def test_music_result_make_rejects_bad_id():
    assert MusicResult.make("javascript:", "t", "c") is None
    assert MusicResult.make(ID1 + "x", "t", "c") is None
    assert MusicResult.make(ID1, "t", "c", 0).duration_s is None


@pytest.mark.parametrize("reason", ["quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"])
def test_quota_error(reason):
    body = {"error": {"code": 403, "message": f"secret body {KEY}", "errors": [{"reason": reason}]}}
    api = Api([], status=403, body=body)
    with pytest.raises(QuotaError) as ei:
        run(api.provider().search("x", "en"))
    msg = str(ei.value)
    assert KEY not in msg and "secret body" not in msg and "googleapis" not in msg


@pytest.mark.parametrize("status,body", [(403, {"error": {"errors": [{"reason": "forbidden"}]}}),
                                         (400, {"error": {"message": "bad"}}), (500, {})])
def test_other_http_errors(status, body):
    api = Api([], status=status, body=body)
    with pytest.raises(ProviderError) as ei:
        run(api.provider().search("x", "en"))
    assert not isinstance(ei.value, QuotaError)
    assert KEY not in str(ei.value) and "googleapis" not in str(ei.value)


def test_timeout_and_bad_json():
    def timeout(request):
        raise httpx.ReadTimeout("timed out", request=request)

    p = YouTubeProvider(KEY, httpx.AsyncClient(transport=httpx.MockTransport(timeout)))
    with pytest.raises(ProviderError) as ei:
        run(p.search("x", "en"))
    assert KEY not in str(ei.value) and "googleapis" not in str(ei.value)
    assert ei.value.__cause__ is None and ei.value.__suppress_context__

    p = YouTubeProvider(KEY, httpx.AsyncClient(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, content=b"<html>nope"))))
    with pytest.raises(ProviderError):
        run(p.search("x", "en"))


def test_provider_repr_hides_key():
    assert KEY not in repr(YouTubeProvider(KEY))


# ---------------------------------------------------------------------------------------------------------------
# MusicService
# ---------------------------------------------------------------------------------------------------------------

def cfg(**kw):
    base = dict(music_cache_s=100, music_cache_max=10, music_rate_per_hour=5, music_quota_backoff_s=60)
    base.update(kw)
    return dataclasses.replace(CONFIG, **base)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_no_key_status():
    svc = MusicService(None, cfg())
    assert not svc.enabled
    out = run(svc.search("Yellow", "en", "alice"))
    assert out.status == "no_key" and out.results == []
    assert out.to_event()["search_url"] == youtube_search_url("Yellow")


def test_ok_and_to_event_shape():
    fake = FakeProvider()
    svc = MusicService(fake, cfg())
    assert svc.enabled
    out = run(svc.search("  Yellow   Coldplay ", "en", "alice"))
    ev = out.to_event()
    assert set(ev) == {"type", "status", "query", "lang", "mode", "search_url", "results"}
    assert ev["type"] == "music" and ev["status"] == "ok" and ev["lang"] == "en" and ev["mode"] == "single"
    assert ev["query"] == "Yellow Coldplay"  # cleaned, case kept
    assert ev["search_url"] == "https://www.youtube.com/results?search_query=Yellow+Coldplay"
    assert len(ev["results"]) == 3
    r0 = ev["results"][0]
    assert r0 == {"id": "yKNxeF4KMsY", "title": "Yellow Coldplay", "channel": "Fake Channel", "duration_s": 269,
                  "thumb": "https://i.ytimg.com/vi/yKNxeF4KMsY/mqdefault.jpg",
                  "url": "https://www.youtube.com/watch?v=yKNxeF4KMsY"}
    json.dumps(ev)
    assert fake.calls == [("Yellow Coldplay", "en")]


def test_list_mode_service():
    fake = FakeProvider()
    svc = MusicService(fake, cfg())
    out = run(svc.search("Coldplay songs", "en", "alice", mode="list"))
    assert out.status == "ok" and out.mode == "list" and len(out.results) == 10
    ev = out.to_event()
    assert ev["mode"] == "list" and len(ev["results"]) == 10 and len({r["id"] for r in ev["results"]}) == 10
    assert fake.limits == [10]
    single = run(svc.search("Yellow", "en", "alice"))
    assert single.mode == "single" and len(single.results) == 3 and fake.limits == [10, 3]
    assert run(svc.search("Yellow", "en", "alice", mode="bogus")).mode == "single"


def test_service_caps_provider_results():
    many = [MusicResult.make(f"capresult{n:02d}", f"t{n}", "c") for n in range(15)]

    class Greedy:  # ignores max_results
        async def search(self, q, lang, max_results=3):
            return many

    svc = MusicService(Greedy(), cfg())
    assert len(run(svc.search("a", "en", "u")).results) == 3
    assert len(run(svc.search("a", "en", "u", mode="list")).results) == 10


def test_cache_separated_by_mode():
    fake, clock = FakeProvider(), Clock()
    svc = MusicService(fake, cfg(), clock)
    a = run(svc.search("Coldplay", "en", "u", mode="list"))
    b = run(svc.search("Coldplay", "en", "u"))
    assert (a.cached, b.cached) == (False, False) and len(a.results) == 10 and len(b.results) == 3
    c = run(svc.search("coldplay", "en", "u", mode="list"))
    d = run(svc.search("coldplay", "en", "u", mode="single"))
    assert (c.cached, d.cached) == (True, True) and len(c.results) == 10 and len(d.results) == 3
    assert c.mode == "list" and d.mode == "single" and len(fake.calls) == 2
    assert MusicService.cache_key("A  b", "en", "list") != MusicService.cache_key("a b", "en")


@pytest.mark.parametrize("status", ["no_key", "empty", "rate_limited", "error"])
def test_mode_kept_on_failures(status):
    if status == "no_key":
        svc, q = MusicService(None, cfg()), "x"
    elif status == "empty":
        svc, q = MusicService(FakeProvider(), cfg()), "   "
    elif status == "rate_limited":
        svc, q = MusicService(FakeProvider(), cfg(music_rate_per_hour=0)), "x"
    else:
        svc, q = MusicService(FakeProvider(fail="error"), cfg()), "x"
    out = run(svc.search(q, "en", "u", mode="list"))
    assert out.status == status and out.mode == "list" and out.to_event()["mode"] == "list"


def test_lang_normalised():
    svc = MusicService(FakeProvider(), cfg())
    assert run(svc.search("晴天", "zh-Hant", "a")).lang == "zh"
    assert run(svc.search("晴天", "fr", "a")).lang == "en"


def test_empty_status():
    svc = MusicService(FakeProvider(results=[]), cfg())
    out = run(svc.search("nothing", "en", "alice"))
    assert out.status == "empty" and out.to_event()["results"] == []
    assert run(svc.search("   ", "en", "alice")).status == "empty"


def test_cache_hit_avoids_second_call_and_expires():
    fake, clock = FakeProvider(), Clock()
    svc = MusicService(fake, cfg(music_cache_s=100), clock)
    run(svc.search("Yellow", "en", "alice"))
    out = run(svc.search("yellow  ", "en", "bob"))
    assert out.status == "ok" and out.cached and len(fake.calls) == 1
    run(svc.search("yellow", "zh", "alice"))  # lang is part of the key
    assert len(fake.calls) == 2
    clock.t += 101
    run(svc.search("Yellow", "en", "alice"))
    assert len(fake.calls) == 3


def test_lru_eviction():
    fake = FakeProvider()
    svc = MusicService(fake, cfg(music_cache_max=2, music_rate_per_hour=100), Clock())
    for q in ("a1", "b2", "a1", "c3"):  # a1 refreshed, so b2 is evicted
        run(svc.search(q, "en", "u"))
    assert len(fake.calls) == 3
    run(svc.search("a1", "en", "u"))
    assert len(fake.calls) == 3
    run(svc.search("b2", "en", "u"))
    assert len(fake.calls) == 4


def test_rate_limit_per_user_rolling_hour():
    fake, clock = FakeProvider(), Clock()
    svc = MusicService(fake, cfg(music_rate_per_hour=2), clock)
    assert run(svc.search("q1", "en", "alice")).status == "ok"
    clock.t += 10
    assert run(svc.search("q2", "en", "alice")).status == "ok"
    assert run(svc.search("q1", "en", "alice")).status == "ok"  # cache hit: not counted
    out = run(svc.search("q3", "en", "alice"))
    assert out.status == "rate_limited" and out.to_event()["results"] == []
    assert run(svc.search("q3", "en", "bob")).status == "ok"  # other user unaffected
    clock.t += 3591  # the first search leaves the window
    assert run(svc.search("q4", "en", "alice")).status == "ok"
    assert run(svc.search("q5", "en", "alice")).status == "rate_limited"


@pytest.mark.parametrize("fail,status", [("quota", "quota"), ("error", "error")])
def test_backoff_after_failure(fail, status):
    fake, clock = FakeProvider(fail=fail), Clock()
    svc = MusicService(fake, cfg(music_quota_backoff_s=60), clock)
    assert run(svc.search("q1", "en", "alice")).status == status
    assert run(svc.search("q2", "en", "bob")).status == status
    assert len(fake.calls) == 1  # no call during backoff
    fake.fail = None
    clock.t += 61
    assert run(svc.search("q2", "en", "bob")).status == "ok"
    assert len(fake.calls) == 2


def test_quota_through_real_provider_class():
    body = {"error": {"errors": [{"reason": "quotaExceeded"}]}}
    api = Api([], status=403, body=body)
    clock = Clock()
    svc = MusicService(api.provider(), cfg(), clock)
    assert run(svc.search("q", "en", "a")).status == "quota"
    assert run(svc.search("q", "en", "a")).status == "quota"
    assert len(api.requests) == 1


def test_unexpected_exception_is_error():
    class Boom:
        async def search(self, q, lang, max_results=3):
            raise RuntimeError("boom")

    assert run(MusicService(Boom(), cfg(), Clock()).search("q", "en", "a")).status == "error"


def test_logs_never_contain_query_or_key(caplog):
    caplog.set_level(logging.DEBUG, logger="vision-voice")
    api = Api([[search_item(ID1)]])
    svc = MusicService(api.provider(), cfg(), Clock())
    run(svc.search("SecretSongName", "en", "alice"))
    run(svc.search("SecretSongName", "en", "alice"))
    text = caplog.text
    assert "SecretSongName" not in text and KEY not in text
    assert "cache=miss" in text and "cache=hit" in text


def test_concurrent_searches():
    fake = FakeProvider()
    svc = MusicService(fake, cfg(music_rate_per_hour=100), Clock())

    async def many():
        return await asyncio.gather(*(svc.search(f"q{i % 3}", "en", "u") for i in range(9)))

    assert all(o.status == "ok" for o in run(many()))


# ---------------------------------------------------------------------------------------------------------------
# URLs and spoken lines
# ---------------------------------------------------------------------------------------------------------------

def test_search_url_encoding():
    assert youtube_search_url("周杰倫 晴天") == \
        "https://www.youtube.com/results?search_query=%E5%91%A8%E6%9D%B0%E5%80%AB+%E6%99%B4%E5%A4%A9"
    assert youtube_search_url("AC/DC & you?") == "https://www.youtube.com/results?search_query=AC%2FDC+%26+you%3F"


def _ok(title):
    return SearchOutcome("ok", "q", "en", [MusicResult.make(ID1, title, "c", 1)])


def test_spoken_line_ok():
    assert spoken_line(_ok("Yellow"), "en") == "Playing Yellow on YouTube."
    assert spoken_line(_ok("Coldplay - Yellow (Official Video)"), "en") == "Playing Coldplay - Yellow on YouTube."
    assert spoken_line(_ok("晴天 [MV] | 周杰倫"), "zh") == "為你播放〈晴天〉。"
    long = spoken_line(_ok("x" * 150), "en")
    assert len(long) < 100


def _ok_list(n, title="Yellow (Official Video)", lang="en"):
    res = [MusicResult.make(ID1, title, "c", 1)] + [MusicResult.make(f"spokenlst{i:02d}", f"t{i}", "c", 1)
                                                     for i in range(n - 1)]
    return SearchOutcome("ok", "q", lang, res, mode="list")


def test_spoken_line_list():
    assert spoken_line(_ok_list(10), "en") == "Playing 10 songs, starting with Yellow."
    assert spoken_line(_ok_list(10, "晴天 [MV] | 周杰倫", "zh"), "zh") == "為你播放 10 首歌，先播〈晴天〉。"
    assert spoken_line(_ok_list(4), "en") == "Playing 4 songs, starting with Yellow."
    assert spoken_line(_ok_list(4), "zh") == "為你播放 4 首歌，先播〈Yellow〉。"
    # a list search that found one song is announced like a single song
    assert spoken_line(_ok_list(1), "en") == "Playing Yellow on YouTube."
    # single mode unchanged even with several results
    o = SearchOutcome("ok", "q", "en", _ok_list(5).results)
    assert spoken_line(o, "en") == "Playing Yellow on YouTube."
    # failures in list mode use the same lines as single mode
    assert spoken_line(SearchOutcome("empty", "Yellow", "en", mode="list"), "en") == \
        "I couldn't find Yellow on YouTube."


@pytest.mark.parametrize("action,en,zh", [
    ("next", "Next song.", "下一首。"),
    ("previous", "Previous song.", "上一首。"),
    ("stop", "Stopping the music.", "停止播放音樂。"),
    ("pause", "Music paused.", "音樂已暫停。"),
    ("resume", "Resuming the music.", "繼續播放音樂。"),
    ("none", "Nothing is playing right now.", "目前沒有播放音樂。"),
    ("bogus", "Nothing is playing right now.", "目前沒有播放音樂。"),
])
def test_spoken_control(action, en, zh):
    assert spoken_control(action, "en", True) == en
    assert spoken_control(action, "zh", True) == zh
    assert spoken_control(action, "zh-Hant", True) == zh
    assert spoken_control(action, "en", False) == "Nothing is playing right now."
    assert spoken_control(action, "zh", False) == "目前沒有播放音樂。"


@pytest.mark.parametrize("status", ["no_key", "error", "quota"])
def test_spoken_line_unavailable(status):
    o = SearchOutcome(status, "Yellow", "en")
    assert spoken_line(o, "en") == "I can't search YouTube right now. Tap Search on YouTube to find Yellow."
    assert spoken_line(o, "zh") == "現在無法搜尋 YouTube，請點「在 YouTube 搜尋」找Yellow。"


def test_spoken_line_rate_limited_and_empty():
    rl = SearchOutcome("rate_limited", "晴天", "zh")
    assert "later" in spoken_line(rl, "en").lower() and "稍後" in spoken_line(rl, "zh")
    em = SearchOutcome("empty", "Yellow", "en")
    assert spoken_line(em, "en") == "I couldn't find Yellow on YouTube."
    assert "找不到" in spoken_line(em, "zh") and "Yellow" in spoken_line(em, "zh")


# ---------------------------------------------------------------------------------------------------------------
# API key loading and factory (temp files and monkeypatched env only)
# ---------------------------------------------------------------------------------------------------------------

@pytest.fixture
def keyenv(monkeypatch, tmp_path):
    monkeypatch.delenv("VV_YOUTUBE_API_KEY", raising=False)
    path = tmp_path / "youtube_api_key"
    return path, dataclasses.replace(CONFIG, youtube_api_key_file=path, music_enabled=True)


def test_key_from_env(keyenv, monkeypatch, caplog):
    path, c = keyenv
    path.write_text("FILEKEY")
    monkeypatch.setenv("VV_YOUTUBE_API_KEY", f"  {KEY}\n")
    caplog.set_level(logging.INFO, logger="vision-voice")
    assert load_api_key(c) == KEY
    assert "key from env" in caplog.text and KEY not in caplog.text


@pytest.mark.parametrize("content", [f"{KEY}\n", f"# comment\n\n  {KEY}  \nother\n", f"YOUTUBE_API_KEY={KEY}\n",
                                     f"# c\nVV_YOUTUBE_API_KEY = \"{KEY}\"\n"])
def test_key_from_file(keyenv, caplog, content):
    path, c = keyenv
    path.write_text(content)
    path.chmod(0o600)
    caplog.set_level(logging.DEBUG, logger="vision-voice")
    assert load_api_key(c) == KEY
    assert "key from file" in caplog.text and KEY not in caplog.text and "readable" not in caplog.text


@pytest.mark.parametrize("content", [None, "", "# only a comment\n\n", "KEY=\n"])
def test_key_missing(keyenv, caplog, content):
    path, c = keyenv
    if content is not None:
        path.write_text(content)
        path.chmod(0o600)
    caplog.set_level(logging.INFO, logger="vision-voice")
    assert load_api_key(c) is None
    assert "no API key" in caplog.text


def test_key_file_permissions_warning(keyenv, caplog):
    path, c = keyenv
    path.write_text(KEY)
    path.chmod(0o644)
    caplog.set_level(logging.INFO, logger="vision-voice")
    assert load_api_key(c) == KEY
    assert "readable by group/others" in caplog.text and KEY not in caplog.text


def test_make_music_service(keyenv, monkeypatch):
    path, c = keyenv
    assert make_music_service(c).enabled is False
    path.write_text(KEY)
    path.chmod(0o600)
    svc = make_music_service(c)
    assert svc.enabled and isinstance(svc.provider, YouTubeProvider) and svc.provider.region == c.music_region
    assert make_music_service(dataclasses.replace(c, music_enabled=False)).enabled is False


def test_fake_provider_defaults():
    fake = FakeProvider()
    res = run(fake.search("Yellow", "en"))
    assert res[0].id == "yKNxeF4KMsY" and res[0].title == "Yellow" and res[0].channel == "Fake Channel"
    assert res[0].duration_s == 269 and all(music.VIDEO_ID_RE.match(r.id) for r in res)
    assert [r.id for r in res] == ["yKNxeF4KMsY", "Fake0000002", "Fake0000003"]
    assert fake.calls == [("Yellow", "en")] and fake.limits == [3]


def test_fake_provider_ten_results():
    fake = FakeProvider()
    res = run(fake.search("Coldplay songs", "en", max_results=10))
    assert [r.id for r in res] == ["yKNxeF4KMsY"] + [f"Fake{n:07d}" for n in range(2, 11)]
    assert all(music.VIDEO_ID_RE.match(r.id) for r in res)
    assert res[0].title == "Coldplay songs" and res[1].title == "Coldplay songs #2" and res[9].title == "Coldplay songs #10"
    assert len(run(fake.search("x", "en", max_results=50))) == 10
    assert len(run(fake.search("x", "en", max_results=1))) == 1
    given = [MusicResult.make(f"givenvid{n:03d}", "t", "c") for n in range(6)]
    assert len(run(FakeProvider(results=given).search("x", "en"))) == 3
    assert len(run(FakeProvider(results=given).search("x", "en", max_results=10))) == 6
    with pytest.raises(QuotaError):
        run(FakeProvider(fail="quota").search("x", "en"))
    with pytest.raises(ProviderError):
        run(FakeProvider(fail="error").search("x", "en"))
