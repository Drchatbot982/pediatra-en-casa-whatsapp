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

def incoming_text(payload, client):
    parts = [payload.get("Body", "").strip()]
    for i in range(min(int(payload.get("NumMedia") or 0), 3)):
        url = payload.get(f"MediaUrl{i}", "")
        kind = payload.get(f"MediaContentType{i}", "").lower()
        p = urlparse(url)
        if p.scheme != "https" or p.hostname != "api.twilio.com" or not kind.startswith("audio/"):
            raise ValueError("Unsupported media")
        with requests.get(url, auth=(os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"]), timeout=(5,20), stream=True, allow_redirects=False) as r:
            if r.status_code != 200:
                raise ValueError("Media download failed")
            data = bytearray()
            for chunk in r.iter_content(65536):
                data.extend(chunk)
                if len(data) > 8*1024*1024:
                    raise ValueError("Media too large")
        f = io.BytesIO(data)
        f.name = "mensaje.ogg" if "ogg" in kind else "mensaje.mp3"
        parts.append(client.audio.transcriptions.create(model="gpt-4o-mini-transcribe",file=f).text)
    return "\n".join(p for p in parts if p)

def audio_url(reply, client):
    base = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
    if not base.startswith("https://"):
        return None
    audio = client.audio.speech.create(model="tts-1",voice="onyx",input=reply[:3500],response_format="mp3")
    token = uuid.uuid4().hex + uuid.uuid4().hex
    (MEDIA_DIR / (token+".mp3")).write_bytes(audio.content)
    return f"{base}/audio/{token}.mp3"

def serve_audio(token):
    if not re.fullmatch(r"[0-9a-f]{64}",token):
        abort(404)
    path = MEDIA_DIR / (token+".mp3")
    if not path.is_file() or time.time()-path.stat().st_mtime > 86400:
        abort(404)
    return send_file(path,mimetype="audio/mpeg")
