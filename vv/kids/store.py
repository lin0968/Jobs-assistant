"""Child profiles, the parent PIN, device locks and voiceprints of Kids mode (docs/KIDS_MODE.md).

One file per login user, <data_dir>/kids/<user>.json (0600, atomic writes under a lock, re-read when it changes):
    {"version": 1, "pin": "<bcrypt>", "profiles": [{"id", "name", "avatar", "lang", "music", "save"}],
     "devices": [{"hash": "<sha256 of the cookie>", "profile": "<id>", "created": <epoch>}], "voices": {"<id>": [floats]}}
A device lock outlives its profile: a locked tablet stays locked (without music and saving) when the profile is
deleted, and also when this file cannot be read. Nothing here logs names, PINs, tokens or voiceprints.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import secrets
import threading
import unicodedata
from pathlib import Path
from typing import Any, Callable, TypedDict

import bcrypt
import numpy as np

from .. import auth
from ..account import display_name_problem
from ..userfile import atomic_write_json, locked

log = logging.getLogger("vision-voice.kids")

PIN_COST = 12
MAX_PROFILES = 6
MAX_DEVICES = 20
MAX_NAME = 20
LANGS = ("auto", "zh", "en")
AVATARS = ("🐻", "🐱", "🐶", "🐰", "🦊", "🐼", "🐸", "🦁", "🐵", "🐧", "🦄", "🐳")
UNKNOWN = "00000000"   # profile id of a lock whose profile cannot be read; never given to a real profile
_PIN = re.compile(r"[0-9]{4,8}", re.ASCII)


class Profile(TypedDict):
    id: str
    name: str
    avatar: str
    lang: str       # auto | zh | en
    music: bool
    save: bool
    voice: bool     # a voiceprint is stored


class KidsError(ValueError):
    """A refusal with a bilingual message for the parent."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def locked_profile(pid: str) -> Profile:
    """What a locked session gets when its profile is gone: nothing but drawing and simple answers."""
    return {"id": pid, "name": "", "avatar": AVATARS[0], "lang": "auto", "music": False, "save": False, "voice": False}


def clean_pin(pin: Any) -> str:
    """Full-width digits (a Chinese keyboard) count as digits."""
    return unicodedata.normalize("NFKC", pin).strip() if isinstance(pin, str) else ""


def pin_problem(pin: str) -> str | None:
    if not _PIN.fullmatch(pin):
        return "The PIN needs 4 to 8 digits. 家長密碼需要 4 到 8 個數字。"
    steps = {(int(b) - int(a)) % 10 for a, b in zip(pin, pin[1:])}
    if steps in ({0}, {1}, {9}):   # 0000, 1234, 4321 (also 7890, 0987)
        return ("That PIN is too easy to guess (like 0000 or 1234). Please choose another one. "
                "這個密碼太好猜了（像 0000 或 1234），請換一個。")
    return None


def _name(raw: Any) -> str:
    name = " ".join(unicodedata.normalize("NFC", raw).split()) if isinstance(raw, str) else ""
    if not 1 <= len(name) <= MAX_NAME or not any(unicodedata.category(c)[0] in "LNS" for c in name):
        raise KidsError(f"Please enter a name with 1 to {MAX_NAME} characters. 請輸入 1 到 {MAX_NAME} 個字的名字。")
    if display_name_problem(name):
        raise KidsError("The name contains characters that are not allowed. 名字含有不允許的字元。")
    return name


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()


class KidsStore:
    def __init__(self, data_dir: Callable[[], Path] | Path):
        self._data_dir = data_dir
        self._lock = threading.Lock()
        self._cache: dict[Path, tuple[tuple, dict]] = {}
        self._dummy: tuple[int, bytes] | None = None

    # ------------------------------------------------------------ file

    def _path(self, user: str) -> Path:
        if not auth.USERNAME_RE.fullmatch(user or ""):
            raise ValueError("bad user name")
        return Path(self._data_dir() if callable(self._data_dir) else self._data_dir) / "kids" / f"{user}.json"

    def _load(self, user: str) -> dict:
        """The parsed file (shared: do not change it). "broken" is set when it exists but cannot be read."""
        path = self._path(user)
        with self._lock:
            try:
                st = path.stat()
            except FileNotFoundError:
                self._cache.pop(path, None)
                return _empty()
            sig = (st.st_mtime_ns, st.st_size, st.st_ino)
            hit = self._cache.get(path)
            if hit is not None and hit[0] == sig:
                return hit[1]
            try:
                data = _checked(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                log.error("kids: a profile file could not be read; devices stay locked")
                return {**(hit[1] if hit is not None else _empty()), "broken": True}
            self._cache[path] = (sig, data)
            return data

    def _update(self, user: str, change: Callable[[dict], Any]) -> Any:
        path = self._path(user)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with locked(path):
            data = copy.deepcopy(self._load(user))
            broken = data.pop("broken", False)
            result = change(data)
            atomic_write_json(path, data, backup=broken, prefix=".kids.")
        return result

    # ------------------------------------------------------------ profiles

    def profiles(self, user: str) -> list[Profile]:
        data = self._load(user)
        return [{**p, "voice": p["id"] in data["voices"]} for p in data["profiles"]]

    def profile(self, user: str, pid: str | None) -> Profile | None:
        return next((p for p in self.profiles(user) if p["id"] == pid), None)

    def save_profile(self, user: str, fields: dict) -> Profile:
        """Creates a profile, or changes the given fields of the one with fields["id"]."""
        pid = fields.get("id") or None
        new: dict[str, Any] = {}
        if pid is None or "name" in fields:
            new["name"] = _name(fields.get("name"))
        if "avatar" in fields:
            if fields["avatar"] not in AVATARS:
                raise KidsError("Please choose one of the pictures. 請選一個圖案。")
            new["avatar"] = fields["avatar"]
        if "lang" in fields:
            if fields["lang"] not in LANGS:
                raise KidsError("Unknown language. 未知的語言。")
            new["lang"] = fields["lang"]
        for k in ("music", "save"):
            if k in fields:
                if not isinstance(fields[k], bool):
                    raise KidsError("Bad request. 請求格式錯誤。")
                new[k] = fields[k]

        def change(data: dict) -> str:
            rec = next((p for p in data["profiles"] if p["id"] == pid), None)
            if pid is not None and rec is None:
                raise KidsError("This profile no longer exists. 這個孩子的設定已經不存在。", 404)
            others = [p for p in data["profiles"] if p is not rec]
            if "name" in new and new["name"].casefold() in {p["name"].casefold() for p in others}:
                raise KidsError("There is already a child with this name. 已經有同名的孩子了。", 409)
            if rec is None:
                if len(others) >= MAX_PROFILES:
                    raise KidsError(f"At most {MAX_PROFILES} children. 最多 {MAX_PROFILES} 個孩子。", 409)
                taken = {p["id"] for p in others} | {d["profile"] for d in data["devices"]} | {UNKNOWN}
                new_id = secrets.token_hex(4)
                while new_id in taken:
                    new_id = secrets.token_hex(4)
                rec = {"id": new_id, "avatar": AVATARS[len(others)], "lang": "auto", "music": False, "save": False}
                data["profiles"].append(rec)
            rec.update(new)
            return rec["id"]

        return self.profile(user, self._update(user, change))

    def delete_profile(self, user: str, pid: str) -> bool:
        """Also deletes the voiceprint. Device locks stay: the tablet is still locked."""
        if self.profile(user, pid) is None:
            return False

        def change(data: dict) -> None:
            data["profiles"] = [p for p in data["profiles"] if p["id"] != pid]
            data["voices"].pop(pid, None)
        self._update(user, change)
        return True

    # ------------------------------------------------------------ parent PIN

    def pin_set(self, user: str) -> bool:
        return bool(self._load(user)["pin"])

    def set_pin(self, user: str, pin: str) -> None:
        pin = clean_pin(pin)
        if problem := pin_problem(pin):
            raise KidsError(problem)
        h = bcrypt.hashpw(pin.encode(), bcrypt.gensalt(PIN_COST)).decode()
        self._update(user, lambda data: data.update(pin=h))

    def check_pin(self, user: str, pin: str) -> bool:
        """The same work whether or not a PIN is set."""
        h = self._load(user)["pin"]
        with self._lock:
            if self._dummy is None or self._dummy[0] != PIN_COST:
                self._dummy = (PIN_COST, bcrypt.hashpw(b"no pin set", bcrypt.gensalt(PIN_COST)))
            dummy = self._dummy[1]
        pin = clean_pin(pin)
        valid = _PIN.fullmatch(pin) is not None
        try:
            ok = bcrypt.checkpw(pin.encode() if valid else b"-", h.encode() if h else dummy)
        except ValueError:
            return False
        return ok and valid and bool(h)

    # ------------------------------------------------------------ device locks

    def lock_device(self, user: str, pid: str) -> str:
        """The secret for this device's cookie; only its sha256 is stored."""
        token = secrets.token_urlsafe(32)

        def change(data: dict) -> None:
            data["devices"].append({"hash": _sha(token), "profile": pid, "created": int(auth.now())})
            del data["devices"][:-MAX_DEVICES]
        self._update(user, change)
        return token

    def device_profile(self, user: str, token: str | None) -> str | None:
        """Profile id this device is locked to (the profile itself may be gone), or None."""
        if not token:
            return None
        data, h = self._load(user), _sha(token)
        found = next((d["profile"] for d in data["devices"] if secrets.compare_digest(d["hash"], h)), None)
        return found or (UNKNOWN if data.get("broken") else None)

    def unlock_device(self, user: str, token: str | None) -> None:
        if not token or self.device_profile(user, token) is None:
            return
        h = _sha(token)
        self._update(user, lambda data: data.update(devices=[d for d in data["devices"] if d["hash"] != h]))

    # ------------------------------------------------------------ voiceprints

    def voices(self, user: str) -> dict[str, np.ndarray]:
        """{profile id: vector}, for VoicePrints.match."""
        return {pid: np.asarray(v, np.float32) for pid, v in self._load(user)["voices"].items()}

    def set_voice(self, user: str, pid: str, vector) -> None:
        v = [round(float(x), 6) for x in np.asarray(vector, np.float32).reshape(-1)]

        def change(data: dict) -> None:
            if pid not in {p["id"] for p in data["profiles"]}:
                raise KidsError("This profile no longer exists. 這個孩子的設定已經不存在。", 404)
            data["voices"][pid] = v
        self._update(user, change)

    def delete_voice(self, user: str, pid: str) -> None:
        if pid in self._load(user)["voices"]:
            self._update(user, lambda data: data["voices"].pop(pid, None))


def _empty() -> dict:
    return {"version": 1, "pin": "", "profiles": [], "devices": [], "voices": {}}


def _checked(raw: dict) -> dict:
    """Raises on a file with another shape; permissions are on only when they are exactly true."""
    data = _empty()
    data["pin"] = str(raw.get("pin") or "")
    for p in raw.get("profiles") or []:
        data["profiles"].append({"id": str(p["id"]), "name": str(p["name"]), "avatar": str(p.get("avatar") or AVATARS[0]),
                                 "lang": p.get("lang") if p.get("lang") in LANGS else "auto",
                                 "music": p.get("music") is True, "save": p.get("save") is True})
    for d in raw.get("devices") or []:
        data["devices"].append({"hash": str(d["hash"]), "profile": str(d["profile"]), "created": int(d.get("created") or 0)})
    for pid, v in (raw.get("voices") or {}).items():
        data["voices"][str(pid)] = [float(x) for x in v]
    return data
