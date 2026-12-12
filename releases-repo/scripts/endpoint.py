#!/usr/bin/env python3
"""Find the serving pod's address, health-check it and publish it to server.json (used by endpoint.yml).

Stdlib only. The workflow runs in a PUBLIC repo, so this script prints only status codes, the pod count and the
URL (already public), never response headers or bodies, and never the API key.

    endpoint.py select  [--api-json FILE]   # print the URL of the running pod named $VV_POD_NAME (default vv-serving)
    endpoint.py healthz URL                 # GET URL/healthz, 3 tries, 20 s each; exit 0 only on HTTP 200
    endpoint.py write URL [--root DIR]      # rewrite server.json and docs/server.json if the URL changed

Exit codes: 0 ok, 1 no healthy/valid pod (the run fails, which emails the owner), 2 usage/API error.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

# Same rule as plan 01 section 4.2 and docs/redirect.js (a stricter subset of what the desktop app accepts).
URL_RE = re.compile(r"^https://[a-z0-9]{8,20}-7870\.proxy\.runpod\.net$")
POD_ID_RE = re.compile(r"^[a-z0-9]{8,20}$")
# RunPod REST API, list pods. TO VERIFY against https://docs.runpod.io (not reachable when this was written).
DEFAULT_API_URL = "https://rest.runpod.io/v1/pods"
PORT = 7870


def pods_from_response(data):
    """The pods list from the API response (a JSON array; also accepts {"pods": [...]} or {"data": [...]})."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("pods", "data", "items"):
            if isinstance(data.get(key), list):
                return data[key]
    raise ValueError("unexpected API response shape")


def pod_status(pod):
    return str(pod.get("desiredStatus") or pod.get("status") or "").upper()


def select_pod_id(pods, name):
    """The id of the single RUNNING pod called `name`; None if there is none or more than one (ambiguous)."""
    matches = [p for p in pods if isinstance(p, dict) and p.get("name") == name and pod_status(p) == "RUNNING"]
    if len(matches) != 1:
        return None
    pod_id = str(matches[0].get("id") or "").strip()
    return pod_id if POD_ID_RE.fullmatch(pod_id) else None


def build_url(pod_id):
    return f"https://{pod_id}-{PORT}.proxy.runpod.net"


def valid_url(url):
    return isinstance(url, str) and bool(URL_RE.fullmatch(url))


def fetch_pods(api_url, key, timeout=30):
    req = urllib.request.Request(api_url, headers={"Authorization": f"Bearer {key}", "Accept": "application/json",
                                                   "User-Agent": "endpoint-workflow"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            print(f"RunPod API: HTTP {r.status}")
            return json.loads(r.read(1_000_000).decode("utf-8"))
    except urllib.error.HTTPError as e:
        print(f"RunPod API: HTTP {e.code}")
        raise SystemExit(2)
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        print(f"RunPod API: request failed ({type(e).__name__})")
        raise SystemExit(2)


def http_status(url, timeout):
    """HTTP status of a GET (0 on network error). Only the status is used; the body is never printed."""
    req = urllib.request.Request(url, headers={"User-Agent": "endpoint-workflow", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read(4096)
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0


def healthz(url, tries=3, timeout=20, pause=10, status_fn=http_status, sleep=time.sleep):
    """True when URL/healthz returns 200 on any of `tries` attempts."""
    if not valid_url(url):
        print("healthz: refusing an invalid URL")
        return False
    for i in range(1, tries + 1):
        code = status_fn(url + "/healthz", timeout)
        print(f"healthz try {i}/{tries}: HTTP {code}")
        if code == 200:
            return True
        if i < tries:
            sleep(pause)
    return False


def write_server_json(root, url):
    """Write {"server": url} to server.json and docs/server.json under root. Returns True if anything changed."""
    if not valid_url(url):
        raise ValueError("invalid URL")
    content = json.dumps({"server": url}, indent=2) + "\n"
    changed = False
    for rel in ("server.json", os.path.join("docs", "server.json")):
        path = os.path.join(root, rel)
        try:
            with open(path, encoding="utf-8") as f:
                old = f.read()
        except FileNotFoundError:
            old = None
        if old != content:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            changed = True
    return changed


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("select")
    s.add_argument("--api-json", help="read the API response from this file (tests) instead of calling RunPod")
    h = sub.add_parser("healthz")
    h.add_argument("url")
    w = sub.add_parser("write")
    w.add_argument("url")
    w.add_argument("--root", default=".")
    a = ap.parse_args(argv)

    if a.cmd == "select":
        name = os.environ.get("VV_POD_NAME", "vv-serving")
        if a.api_json:
            with open(a.api_json, encoding="utf-8") as f:
                data = json.load(f)
        else:
            key = os.environ.get("RUNPOD_RO_KEY", "")
            if not key:
                print("RUNPOD_RO_KEY is not set")
                return 2
            data = fetch_pods(os.environ.get("RUNPOD_API_URL", DEFAULT_API_URL), key)
        try:
            pods = pods_from_response(data)
        except ValueError:
            print("RunPod API: unexpected response shape")
            return 2
        print(f"pods listed: {len(pods)}")
        pod_id = select_pod_id(pods, name)
        if not pod_id:
            print(f"no single RUNNING pod named {name!r}")
            return 1
        url = build_url(pod_id)
        if not valid_url(url):
            print("built URL failed validation")
            return 1
        print(f"url: {url}")
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a", encoding="utf-8") as f:
                f.write(f"url={url}\n")
        return 0
    if a.cmd == "healthz":
        return 0 if healthz(a.url) else 1
    if a.cmd == "write":
        if not valid_url(a.url):
            print("write: refusing an invalid URL")
            return 1
        changed = write_server_json(a.root, a.url)
        print("server.json changed" if changed else "server.json unchanged")
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a", encoding="utf-8") as f:
                f.write(f"changed={'true' if changed else 'false'}\n")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
