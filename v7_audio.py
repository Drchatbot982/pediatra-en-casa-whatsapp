import os
import io
import uuid
import time
import re
from pathlib import Path
from urllib.parse import urlparse
import requests
from flask import send_file, abort

MEDIA_DIR = Path(__file__).resolve().parent / "data" / "outgoing_audio"
MEDIA_DIR.mkdir(parents=True, exist_ok=True)

_TWILIO_MEDIA_HOST = "api.twilio.com"
_TWILIO_MEDIA_REDIRECT_HOST = "mms.twiliocdn.com"
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_MAX_MEDIA_BYTES = 8 * 1024 * 1024


def _read_limited_media(response):
    if response.status_code != 200:
        raise ValueError(f"Media download failed ({response.status_code})")
    data = bytearray()
    for chunk in response.iter_content(65536):
        data.extend(chunk)
        if len(data) > _MAX_MEDIA_BYTES:
            raise ValueError("Media too large")
    return data


def _download_twilio_media(url):
    with requests.get(
        url,
        auth=(os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"]),
        timeout=(5, 20),
        stream=True,
        allow_redirects=False,
    ) as response:
        if response.status_code not in _REDIRECT_STATUSES:
            return _read_limited_media(response)
        redirect_url = response.headers.get("Location", "")

    redirect = urlparse(redirect_url)
    if redirect.scheme != "https" or redirect.hostname != _TWILIO_MEDIA_REDIRECT_HOST:
        raise ValueError("Unsafe media redirect")

    # The short-lived Twilio CDN URL is already signed. Do not forward the
    # Account SID or Auth Token to the redirected host.
    with requests.get(
        redirect_url,
        timeout=(5, 20),
        stream=True,
        allow_redirects=False,
    ) as response:
        return _read_limited_media(response)


def incoming_text(payload, client):
    parts = [payload.get("Body", "").strip()]
    for i in range(min(int(payload.get("NumMedia") or 0), 3)):
        url = payload.get(f"MediaUrl{i}", "")
        kind = payload.get(f"MediaContentType{i}", "").lower()
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != _TWILIO_MEDIA_HOST or not kind.startswith("audio/"):
            raise ValueError("Unsupported media")
        data = _download_twilio_media(url)
        f = io.BytesIO(data)
        f.name = "mensaje.ogg" if "ogg" in kind else "mensaje.mp3"
        parts.append(client.audio.transcriptions.create(model="gpt-4o-mini-transcribe", file=f).text)
    return "\n".join(part for part in parts if part)


def audio_url(reply, client):
    base = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
    if not base.startswith("https://"):
        return None
    audio = client.audio.speech.create(model="tts-1", voice="onyx", input=reply[:3500], response_format="mp3")
    token = uuid.uuid4().hex + uuid.uuid4().hex
    (MEDIA_DIR / (token + ".mp3")).write_bytes(audio.content)
    return f"{base}/audio/{token}.mp3"


def serve_audio(token):
    if not re.fullmatch(r"[0-9a-f]{64}", token):
        abort(404)
    path = MEDIA_DIR / (token + ".mp3")
    if not path.is_file() or time.time() - path.stat().st_mtime > 86400:
        abort(404)
    return send_file(path, mimetype="audio/mpeg")
