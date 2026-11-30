"""Read text from images with the AssetFeed OCR API."""

import base64
import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Iterable, List, Optional

__all__ = ["AssetFeedOCRError", "Client", "image_to_string", "read"]
__version__ = "0.1.0"

BASE_URL = "https://api.assetfeed.com/api/v1/models"
MODEL = "assetfeed/assetfeed-ocr-v1"
MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_BODY_BYTES = 4 * 1024 * 1024  # the API answers 413 to a larger request body
MAX_RETRY_AFTER = 60  # seconds; a longer wait (hourly limit) is raised to the caller


class AssetFeedOCRError(Exception):
    """Any failed call: `status` is the HTTP status (None before sending), `code` the API error code."""

    def __init__(self, message: str, status: Optional[int] = None, code: Optional[str] = None):
        super().__init__(message if status is None else f"{status}: {message}")
        self.status = status
        self.code = code


def _mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    raise AssetFeedOCRError("unsupported image format: use PNG, JPEG, WebP or GIF")


def _image_url(image: Any) -> str:
    """An http(s) URL as is, anything else as a base64 data URL."""
    if isinstance(image, str) and image.lower().startswith(("http://", "https://")):
        return image
    if isinstance(image, (str, os.PathLike)):
        with open(image, "rb") as f:
            data = f.read()
    elif isinstance(image, (bytes, bytearray, memoryview)):
        data = bytes(image)
    elif hasattr(image, "read"):
        data = image.read()
    elif type(image).__module__.startswith("PIL.") and hasattr(image, "save"):
        import io

        buf = io.BytesIO()
        image.save(buf, format="PNG")
        data = buf.getvalue()
    else:
        raise TypeError(f"unsupported image type: {type(image).__name__}")
    if len(data) > MAX_IMAGE_BYTES:
        raise AssetFeedOCRError(f"image is {len(data)} bytes, the limit is {MAX_IMAGE_BYTES}")
    return f"data:{_mime(data)};base64,{base64.b64encode(data).decode()}"


class Client:
    def __init__(self, api_key: Optional[str] = None, base_url: str = BASE_URL, timeout: float = 60):
        self.api_key = api_key or os.environ.get("ASSETFEED_API_KEY")
        if not self.api_key:
            raise AssetFeedOCRError("no API key: pass api_key or set ASSETFEED_API_KEY")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def image_to_string(self, image: Any) -> str:
        """The text found in one image."""
        part = {"type": "image_url", "image_url": {"url": _image_url(image)}}
        body = json.dumps({"model": MODEL, "messages": [{"role": "user", "content": [part]}]}).encode()
        if len(body) > MAX_BODY_BYTES:
            raise AssetFeedOCRError(
                f"request is {len(body)} bytes, the limit is {MAX_BODY_BYTES}: send a smaller image or an http(s) URL"
            )
        return self._post(body)["choices"][0]["message"]["content"] or ""

    def read(self, images: Iterable[Any]) -> List[str]:
        """The text of each image, in order."""
        # One request per image: a request with several images returns their texts joined into one string.
        return [self.image_to_string(image) for image in images]

    def _post(self, body: bytes) -> dict:
        request = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": f"assetfeed-ocr-python/{__version__}",
            },
        )
        for attempt in (0, 1):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.load(response)
            except urllib.error.HTTPError as e:
                raw = e.read()
                e.close()
                try:
                    error = json.loads(raw).get("error")
                except (ValueError, AttributeError):
                    error = None
                code, message = (error, error) if isinstance(error, str) else (None, None)
                if isinstance(error, dict):
                    code, message = error.get("code"), error.get("message")
                message = message or raw[:200].decode("utf-8", "replace").strip() or e.reason
                delay = _retry_after(e.headers.get("Retry-After"), code)
                if e.code == 429 and attempt == 0 and delay is not None:
                    time.sleep(delay)
                    continue
                raise AssetFeedOCRError(message, e.code, code) from None
            except urllib.error.URLError as e:
                raise AssetFeedOCRError(f"connection failed: {e.reason}") from None
        raise AssertionError("unreachable")


def _retry_after(header: Optional[str], code: Optional[str]) -> Optional[float]:
    """Seconds to wait before the one retry of a 429, or None to raise it now (credits spent, long limit)."""
    if header is None:
        return 1 if code == "busy" else None  # "busy" is a momentary refusal that carries no Retry-After
    try:
        delay = float(header)
    except ValueError:
        return None
    return delay if 0 <= delay <= MAX_RETRY_AFTER else None


def image_to_string(image: Any, lang: Any = None, config: Any = "", *, api_key: Optional[str] = None,
                    timeout: float = 60, **_ignored: Any) -> str:
    """The text found in one image. pytesseract's `lang`, `config` and other options are accepted and ignored."""
    return Client(api_key, timeout=timeout or 60).image_to_string(image)


def read(images: Iterable[Any], *, api_key: Optional[str] = None, timeout: float = 60) -> List[str]:
    """The text of each image, in order."""
    return Client(api_key, timeout=timeout).read(images)
