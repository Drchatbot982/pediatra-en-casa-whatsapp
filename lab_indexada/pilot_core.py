"""One controlled, synthetic Mateo A/B replay. Not a general clinical webhook."""
from dataclasses import dataclass
import os, re, threading, time, unicodedata
from datetime import datetime, timezone
from urllib.parse import urlsplit
from run import MODEL, read_master
from resolutiva import run_gate

SYNTHETIC_HISTORY = (
    ("user", "Doctor Sebastián, mi hijo Mateo de 4 años desde esta mañana tiene fiebre"),
    ("assistant", "¿Cuál fue la temperatura más alta que le tomaste a Mateo?"),
)
EXPECTED = "Además de la fiebre, ¿notaste algún otro síntoma o algo que te preocupe de Mateo?"
# Test oracle, not a rule of clinical language in the supervisor. No patient use.
ALLOWED_QUESTIONS = frozenset({
    "ademas de la fiebre notaste algun otro sintoma o algo que te preocupe de mateo",
    "ademas de la fiebre notaste algun otro sintoma o algo que te preocupe",
    "notaste algun otro sintoma o algo que te preocupe de mateo",
    "ademas de la fiebre hay algun otro sintoma o algo que te preocupe de mateo",
    "ademas de la fiebre hay algo mas que hayas notado o te preocupe de mateo",
    "ademas de la fiebre hay algun otro sintoma o algo que te preocupe",
    "notaste algun otro sintoma o algo que te preocupe",
})
def normal(value):
    x=unicodedata.normalize("NFKD",str(value).lower())
    return " ".join(re.findall(r"[a-z0-9]+","".join(c for c in x if not unicodedata.combining(c))))
def is_test_temperature(value):
    return normal(value) in ("39 grados","treinta y nueve grados","39","treinta y nueve","39 grados centigrados","39 grados celsius","treinta y nueve grados celsius")
def expected_question(value):
    return normal(value) in ALLOWED_QUESTIONS
def is_phone(x):
    return bool(re.fullmatch(r"whatsapp:\+[1-9][0-9]{7,14}", x or ""))
def safe_media_url(url, account, message):
    try:
        u=urlsplit(url)
        return (u.scheme=="https" and u.netloc=="api.twilio.com" and not u.query and not u.fragment
                and bool(re.fullmatch(r"/2010-04-01/Accounts/"+re.escape(account)+"/Messages/"+re.escape(message)+r"/Media/ME[0-9a-fA-F]{32}",u.path)))
    except (ValueError,TypeError):return False

@dataclass(frozen=True)
class Settings:
    enabled: bool
    until: float
    base: str
    account: str
    auth: str
    senders: frozenset
    sandbox: str
    @classmethod
    def load(cls, env=os.environ):
        try: until=datetime.fromisoformat(env.get("PEC_PILOT_UNTIL","").replace("Z","+00:00")).timestamp()
        except ValueError: until=0
        return cls(env.get("PEC_PILOT_ENABLED")=="YES",until,
                   env.get("RENDER_EXTERNAL_URL","").rstrip("/"),
                   env.get("TWILIO_ACCOUNT_SID",""),env.get("TWILIO_AUTH_TOKEN",""),
                   frozenset(x.strip().lower() for x in env.get("PEC_TEST_SENDERS","").split(",") if x.strip()),
                   env.get("PEC_PILOT_SANDBOX",""))
    def ready(self, now=None):
        now=time.time() if now is None else now
        return bool(self.enabled and now<self.until and self.until-now<=3600
                    and re.fullmatch(r"https://[a-z0-9-]+\.onrender\.com",self.base)
                    and re.fullmatch(r"AC[0-9a-fA-F]{32}",self.account) and self.auth
                    and len(self.senders)==1 and all(is_phone(s) for s in self.senders)
                    and is_phone(self.sandbox))
    def admissible(self, payload, now=None):
        if not self.ready(now):return None
        if payload.get("AccountSid")!=self.account or payload.get("From") not in self.senders or payload.get("To")!=self.sandbox:return None
        sid=payload.get("MessageSid","")
        if not re.fullmatch(r"(?:SM|MM)[0-9a-fA-F]{32}",sid):return None
        if payload.get("NumMedia","0")=="0" and is_test_temperature(payload.get("Body","")):
            return "text"
        if payload.get("NumMedia")=="1" and not payload.get("Body","").strip():
            kind=payload.get("MediaContentType0","").lower().split(";")[0].strip()
            if kind in ("audio/ogg","audio/opus","audio/mpeg","audio/mp4","audio/wav","audio/x-wav") and safe_media_url(payload.get("MediaUrl0",""),self.account,sid):
                return "audio"
        return None

class ReplayLimit:
    """At most one text and one audio for the single tester, plus SID dedup.
    In memory on a single worker; reboot resets it; external expiry still fixed."""
    def __init__(self):self.lock=threading.Lock();self.modes=set();self.sids=set()
    def claim(self,sid,mode):
        with self.lock:
            if sid in self.sids or mode in self.modes:return False
            self.modes.add(mode);self.sids.add(sid);return True

class ModelLimit:
    def __init__(self,client,max_calls=6):
        self.client=client;self.responses=self;self.max_calls=max_calls;self.calls=0
    def create(self,**kw):
        if self.calls>=self.max_calls or kw.get("model")!=MODEL:raise RuntimeError("pilot budget")
        self.calls+=1
        kw.setdefault("timeout",10)
        return self.client.responses.create(**kw)

def reject_search(*args):
    raise RuntimeError("Mateo replay must be backed by original module")

def replay(client, temperature, master=None):
    """Actual candidate generation and supervisor. Failed oracle = no clinical reply."""
    if not is_test_temperature(temperature):return None,"unexpected_transcript",0
    m=read_master() if master is None else master
    hist=[{"role":role,"content":content} for role,content in SYNTHETIC_HISTORY]
    hist.append({"role":"user","content":temperature})
    limited=ModelLimit(client)
    try:
        r=limited.responses.create(model=MODEL,instructions=m,input=hist,max_output_tokens=350)
        if r.status!="completed" or r.model!=MODEL or not r.output_text.strip():return None,"generation_failed",limited.calls
        out=run_gate(limited,MODEL,m,hist,r.output_text,episode="synthetic_mateo",search=reject_search,max_calls=5,seconds=30)
        if out.status!="autorizado" or out.stage!="interrogatorio":return None,"not_approved",limited.calls
        if not expected_question(out.text):return None,"unexpected_step",limited.calls
        return out.text,"approved",limited.calls
    except Exception:return None,"processing_failed",limited.calls
