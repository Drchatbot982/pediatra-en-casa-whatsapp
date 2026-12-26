"""HTTP boundary tests in Render (Flask and Twilio SDK installed); no real network."""
import queue, time, unittest, threading
from types import SimpleNamespace
from dataclasses import replace
from unittest.mock import patch
try:
    from flask import Flask
    from twilio.request_validator import RequestValidator
    import pilot_web as w
    from pilot_core import Settings, ReplayLimit
    REAL_DISPATCH=w.dispatch
    HAS_HTTP=True
except ImportError:
    HAS_HTTP=False
ACC="AC"+"a"*32
SID="SM"+"b"*32
SENDER="whatsapp:+15550000001"
SANDBOX="whatsapp:+14155238886"
BASE="https://lab-test.onrender.com"
TOKEN="synthetic-testing-token"
@unittest.skipUnless(HAS_HTTP,"HTTP dependencies installed by Render, not local")
class HttpTests(unittest.TestCase):
    def setUp(self):
        self.s=Settings(True,time.time()+500,BASE,ACC,TOKEN,frozenset({SENDER}),SANDBOX)
        self.p={"AccountSid":ACC,"From":SENDER,"To":SANDBOX,"MessageSid":SID,"NumMedia":"0","Body":"39 grados"}
        self.q=queue.Queue(maxsize=2)
        self.mock=[patch.object(w,"settings",self.s),patch.object(w,"limit",ReplayLimit()),patch.object(w,"dispatch",lambda mode,payload: self.q.put_nowait((mode,payload)))]
        for a in self.mock:a.start();self.addCleanup(a.stop)
        self.c=w.app.test_client()
    def send(self,p=None,signature=None):
        p=self.p if p is None else p
        sig=RequestValidator(TOKEN).compute_signature(BASE+"/pilot/whatsapp",p) if signature is None else signature
        return self.c.post("/pilot/whatsapp",data=p,headers={"X-Twilio-Signature":sig})
    def test_health(self):
        self.assertEqual(self.c.get("/healthz").json,{"status":"ok","laboratory":"mateo_replay","armed":True})
    def test_signed_text_ack_and_queue(self):
        self.assertEqual(self.send().status_code,200);self.assertEqual(self.q.get_nowait()[0],"text")
    def test_bad_signature_no_job(self):
        self.assertEqual(self.send(signature="incorrect").status_code,403);self.assertTrue(self.q.empty())
    def test_unauthorized_number_no_job(self):
        self.assertEqual(self.send(dict(self.p,From="whatsapp:+15550000002")).status_code,200);self.assertTrue(self.q.empty())
    def test_duplicate_after_claim(self):
        self.send();self.send();self.assertEqual(self.q.qsize(),1)
    def test_disabled(self):
        with patch.object(w,"settings",replace(self.s,enabled=False)):
            self.assertEqual(self.send().status_code,200)
        self.assertTrue(self.q.empty())
    def test_wrong_text_no_job(self):
        self.assertEqual(self.send(dict(self.p,Body="consulta distinta")).status_code,200)
        self.assertTrue(self.q.empty())
    def test_valid_audio(self):
        p=dict(self.p,Body="",NumMedia="1",MediaContentType0="audio/ogg",MediaUrl0=f"https://api.twilio.com/2010-04-01/Accounts/{ACC}/Messages/{SID}/Media/ME"+"d"*32)
        self.assertEqual(self.send(p).status_code,200);self.assertEqual(self.q.get_nowait()[0],"audio")
    def test_forged_host(self):
        p=dict(self.p,Body="",NumMedia="1",MediaContentType0="audio/ogg",MediaUrl0="https://example.com/audio.ogg")
        self.assertEqual(self.send(p).status_code,200);self.assertTrue(self.q.empty())
    def test_no_public_dashboard(self):
        for path in ("/","/messages","/audio/a.mp3"):
            self.assertEqual(self.c.get(path).status_code,404)
    def test_audio_capability_and_expiry(self):
        token="a"*64
        with patch.object(w,"audio_cache",{token:(time.time()+10,b"test")}):
            self.assertEqual(self.c.get("/pilot/audio/"+token+".mp3").data,b"test")
            self.assertEqual(self.c.get("/pilot/audio/"+"b"*64+".mp3").status_code,404)
        with patch.object(w,"audio_cache",{token:(time.time()-1,b"test")}):
            self.assertEqual(self.c.get("/pilot/audio/"+token+".mp3").status_code,404)
    def test_dispatch_text_reaches_outgoing(self):
        # The actual thread is created by a signed HTTP request. All network is mocked.
        received=[]
        done=threading.Event()
        real=REAL_DISPATCH
        def send(text,media=None):
            received.append((text,media));done.set()
        with patch.object(w,"dispatch",real),patch.object(w,"OpenAI",return_value=object()),patch.object(w,"replay",return_value=("Pregunta sintética verificada","approved",2)),patch.object(w,"outgoing",side_effect=send):
            self.assertEqual(self.send().status_code,200)
            self.assertTrue(done.wait(3),"signed text never reached outgoing")
            self.assertEqual(received,[("Prueba simulada · asistente de IA. Pregunta sintética verificada",None)])
            self.send()
            self.assertEqual(len(received),1)
    def test_dispatch_audio_reaches_outgoing(self):
        received=[]
        done=threading.Event()
        def send(text,media=None):
            received.append((text,media));done.set()
        client=SimpleNamespace(audio=SimpleNamespace(transcriptions=SimpleNamespace(create=lambda **kw:SimpleNamespace(text="Treinta y nueve grados."))))
        payload=dict(self.p,Body="",NumMedia="1",MediaContentType0="audio/ogg",MediaUrl0=f"https://api.twilio.com/2010-04-01/Accounts/{ACC}/Messages/{SID}/Media/ME"+"d"*32)
        with patch.object(w,"dispatch",REAL_DISPATCH),patch.object(w,"OpenAI",return_value=client),patch.object(w,"get_media",return_value=b"synthetic"),patch.object(w,"replay",return_value=("Pregunta sintética verificada","approved",2)),patch.object(w,"voice_url",return_value=BASE+"/pilot/audio/"+"c"*64+".mp3"),patch.object(w,"outgoing",side_effect=send):
            self.assertEqual(self.send(payload).status_code,200)
            self.assertTrue(done.wait(3),"signed audio never reached outgoing")
            self.assertEqual(received,[("Prueba simulada · asistente de IA. Pregunta sintética verificada",BASE+"/pilot/audio/"+"c"*64+".mp3")])
    def test_dispatch_failure_is_not_acknowledged(self):
        with patch.object(w,"dispatch",side_effect=RuntimeError("synthetic")):
            self.assertEqual(self.send().status_code,503)
if __name__=="__main__":unittest.main()
