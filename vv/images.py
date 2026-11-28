"""Image sources behind one interface.

Only the current frame is ever held, in memory, for the duration of one turn. Nothing is written to disk.

Sources
-------
- ``browser`` (default, implemented): the page sends the image with each turn. It is either a still frame
  grabbed from the browser camera (getUserMedia) at the moment the user presses the talk button, or a photo
  the user uploaded. Both arrive as JPEG bytes in the ``image`` form field.
- ``ipcam`` (LATER, stub only): the server fetches the current frame itself from an IP camera. Selected with
  ``VV_IMAGE_SOURCE=ipcam``; ``VV_IPCAM_MODE`` picks the transport and ``VV_IPCAM_URL`` the address
  (put credentials in the environment of the service, never in git). Not implemented or tested in V1.

Adding the IP camera later
--------------------------
Implement ``IPCameraSource.frame()`` for one or more modes; nothing else in the app has to change:

- ``http_snapshot``: GET a JPEG snapshot URL (most cameras expose one, e.g. ``/snapshot.jpg`` or ONVIF
  ``GetSnapshotUri``) with a short timeout; decode with ``decode_image``. Simplest; ~0.2-1 s per frame.
- ``rtsp``: keep one background reader on the RTSP stream (PyAV ``av.open(url, options={"rtsp_transport":
  "tcp"})``), always decoding and keeping ONLY the latest frame in memory; ``frame()`` returns a copy of it.
  Lowest latency; costs some CPU continuously.
- ``relay_push``: a small relay on the camera's network POSTs JPEG frames to a new authenticated endpoint
  (e.g. ``POST /api/ipcam/frame``) that overwrites a single in-memory slot; ``frame()`` returns that slot if
  it is fresh (e.g. < 5 s old). Use when the VM cannot reach the camera directly (NAT).

In every mode: no recording, a single frame slot, drop frames older than a few seconds, and tell people in
view that a camera is in use.
"""
from __future__ import annotations

import io
from abc import ABC, abstractmethod

from PIL import Image, ImageOps

from .config import CONFIG, Config

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 40_000_000  # refuse decompression bombs


class ImageError(ValueError):
    pass


def decode_image(data: bytes) -> Image.Image:
    if len(data) > MAX_IMAGE_BYTES:
        raise ImageError("image too large (max 8 MB)")
    try:
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > MAX_PIXELS:
            raise ImageError("image has too many pixels")
        img = ImageOps.exif_transpose(img)  # phone photos: apply orientation
        img.load()
    except ImageError:
        raise
    except Exception as e:  # noqa: BLE001 - any decoder error means "not a usable image"
        raise ImageError("could not read the image") from e
    return img.convert("RGB")


class ImageSource(ABC):
    name: str
    #: True when the page should show its own camera / upload controls and send the image.
    uses_browser_image: bool

    @abstractmethod
    def frame(self, uploaded: bytes | None) -> Image.Image | None:
        """Return the current frame for this turn, or None for a text-only turn."""


class BrowserImageSource(ImageSource):
    name = "browser"
    uses_browser_image = True

    def frame(self, uploaded: bytes | None) -> Image.Image | None:
        return decode_image(uploaded) if uploaded else None


class IPCameraSource(ImageSource):
    """Adapter stub for a later IP camera. See the module docstring for the plan per mode."""

    name = "ipcam"
    uses_browser_image = False
    MODES = ("rtsp", "http_snapshot", "relay_push")

    def __init__(self, mode: str, url: str):
        if mode not in self.MODES:
            raise ValueError(f"VV_IPCAM_MODE must be one of {self.MODES}, got {mode!r}")
        self.mode = mode
        self.url = url

    def frame(self, uploaded: bytes | None) -> Image.Image | None:
        raise NotImplementedError(
            f"IP camera source ({self.mode}) is not implemented in V1; set VV_IMAGE_SOURCE=browser")


def make_image_source(cfg: Config = CONFIG) -> ImageSource:
    if cfg.image_source == "browser":
        return BrowserImageSource()
    if cfg.image_source == "ipcam":
        return IPCameraSource(cfg.ipcam_mode, cfg.ipcam_url)
    raise ValueError(f"VV_IMAGE_SOURCE must be 'browser' or 'ipcam', got {cfg.image_source!r}")
