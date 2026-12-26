"""Authenticated synthetic WhatsApp replay. No patient history, database or public dashboard."""
import io, logging, os, re, secrets, threading, time
from urllib.parse import urlsplit
from flask import Flask, Response, jsonify, request
from twilio.request_validator import RequestValidator
from twilio.rest import Client as Twilio
from twilio.http.http_client import TwilioHttpClient
from openai import OpenAI
import requests
from pilot_core import Settings, ReplayLimit, replay, is_test_temperature

# Deliberate short window, exact sender and exact scenario. Default disabled.
settings=Settings.load()
limit=ReplayLimit()
audio_cache={}
audio_lock=threading.Lock()
LOG=logging.getLogger("gunicorn.error")
app=Flask(__name__)
app.config["MAX_CONTENT_LENGTH"]=64*1024

def log(event,**fields):
    # Only predefined event/status/count; never phone, transcript, credentials, raw errors, token.
    LOG.info("PEC_PILOT %s %s",event," ".join(f"{k}={v}" for k,v in fields.items()))

def xml():
    return Response("<Response></Response>",mimetype="application/xml")

def read_limited(response,max_bytes=2*1024*1024):
    if response.status_code!=200:raise ValueError("media status")
    out=bytearray()
    for chunk in response.iter_content(65536):
        out.extend(chunk)
        if len(out)>max_bytes:raise ValueError("media limit")
    return bytes(out)

def get_media(url):
    with requests.get(url,auth=(settings.account,settings.auth),timeout=(4,8),allow_redirects=False,stream=True) as r:
        if r.status_code not in (301,302,303,307,308):return read_limited(r)
        location=r.headers.get("Location","")
    p=urlsplit(location)
    if p.scheme!="https" or p.netloc!="mms.twiliocdn.com" or p.fragment:raise ValueError("redirect")
    with requests.get(location,timeout=(4,8),allow_redirects=False,stream=True) as r:return read_limited(r)

def voice_url(client,text):
    # Existing controlled test voice; actual switch to newer audio API is a separate migration.
    a=client.audio.speech.create(model="tts-1",voice="onyx",input=text,response_format="mp3",timeout=10)
    raw=a.content
    if not raw or len(raw)>1024*1024:raise ValueError("audio size")
    token=secrets.token_hex(32)
    with audio_lock:
        for t,(expiry,_) in list(audio_cache.items()):
            if expiry<=time.time():audio_cache.pop(t,None)
        audio_cache[token]=(time.time()+600,raw)
    return settings.base+"/pilot/audio/"+token+".mp3"

def outgoing(text,media=None):
    # Original inbound sender/recipient fixed in config (no attacker-controlled destinations).
    kw={"from_":settings.sandbox,"to":next(iter(settings.senders)),"body":text}
    if media:kw["media_url"]=[media]
    log("send_started",mode="audio" if media else "text")
    sent=Twilio(settings.account,settings.auth,http_client=TwilioHttpClient(timeout=10)).messages.create(**kw)
    log("outgoing",mode="audio" if media else "text",status=str(sent.status) if str(sent.status) in ("queued","accepted","sending","sent","delivered") else "other")

def process_job(mode,payload):
    # Start inside the actual web worker, not at module import (which may pre-fork).
    log("processing_started",mode=mode)
    try:
        if not settings.ready():
            log("expired_before_processing",mode=mode)
            return
        cli=OpenAI(max_retries=0,timeout=10)
        log("api_client_ready",mode=mode)
        if mode=="audio":
            log("media_started",mode=mode)
            data=get_media(payload["MediaUrl0"])
            ext={"audio/ogg":"ogg","audio/opus":"ogg","audio/mpeg":"mp3","audio/mp4":"m4a","audio/wav":"wav","audio/x-wav":"wav"}[payload["MediaContentType0"].lower().split(";")[0].strip()]
            f=io.BytesIO(data);f.name="synthetic."+ext
            temperature=cli.audio.transcriptions.create(model="gpt-4o-mini-transcribe",file=f,language="es",timeout=12).text
            log("transcription",match=int(is_test_temperature(temperature)))
        else:temperature=payload["Body"]
        log("model_started",mode=mode)
        reply,status,calls=replay(cli,temperature)
        log("review",mode=mode,status=status,calls=calls)
        if not settings.ready():
            log("expired_before_send",mode=mode)
            return
        if not reply:
            outgoing("Prueba de laboratorio: no se verificó el paso de Mateo. No es una consulta clínica.")
            return
        label="Prueba simulada · asistente de IA. "
        if mode=="audio":
            try:url=voice_url(cli,label+reply)
            except Exception:
                log("voice_failed")
                if settings.ready():outgoing(label+reply+" (No se pudo generar el audio de prueba.)")
            else:
                if settings.ready():outgoing(label+reply,url)
        else:outgoing(label+reply)
    except Exception as exc:
        log("processing_error",mode=mode,error=type(exc).__name__)
    finally:
        log("processing_finished",mode=mode)

def dispatch(mode,payload):
    # At most two threads in one process: ReplayLimit claims one text and one audio.
    # No long-running module-import worker/queue, no automatic retry or new calls.
    threading.Thread(target=process_job,args=(mode,payload),daemon=True,
                     name="pec-pilot-"+mode).start()

@app.get("/healthz")
def health():
    return jsonify({"status":"ok","laboratory":"mateo_replay","armed":settings.ready()})

@app.post("/pilot/whatsapp")
def webhook():
    if not settings.ready():return xml()
    if request.mimetype!="application/x-www-form-urlencoded":return Response(status=415)
    signature=request.headers.get("X-Twilio-Signature","")
    if not signature or not RequestValidator(settings.auth).validate(settings.base+"/pilot/whatsapp",request.form,signature):
        return Response(status=403)
    if any(len(request.form.getlist(k))!=1 for k in request.form):return Response(status=400)
    payload=request.form.to_dict()
    mode=settings.admissible(payload)
    if not mode:return xml()
    if not limit.claim(payload["MessageSid"],mode):return xml()
    try:dispatch(mode,payload)
    except Exception as exc:
        log("dispatch_failed",mode=mode,error=type(exc).__name__)
        return Response(status=503)
    log("accepted",mode=mode)
    return xml()

@app.get("/pilot/audio/<token>.mp3")
def audio(token):
    if not re.fullmatch(r"[0-9a-f]{64}",token):return Response(status=404)
    with audio_lock:item=audio_cache.get(token)
    if not item or time.time()>item[0]:return Response(status=404)
    return Response(item[1],mimetype="audio/mpeg",headers={"Cache-Control":"private, no-store"})

# One module instance under one Gunicorn worker. On restart, the maximum replay count
# can reset; the absolute short UTC expiry remains. Do not run this as a general bot.

