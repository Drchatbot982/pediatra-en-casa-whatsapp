"""Free deterministic tests for controlled replay. No credentials, network, users or billing."""
import time, unittest
from dataclasses import replace
from types import SimpleNamespace as NS
from pilot_core import Settings, ReplayLimit, replay, EXPECTED, MODEL, is_test_temperature, expected_question, safe_media_url
from test_resolutiva import Client, decision, MASTER
ACC="AC"+"a"*32
SID="SM"+"b"*32
MEDIA="ME"+"c"*32
SENDER="whatsapp:+15550000001"
SANDBOX="whatsapp:+14155238886"
URL=f"https://api.twilio.com/2010-04-01/Accounts/{ACC}/Messages/{SID}/Media/{MEDIA}"
class PilotTests(unittest.TestCase):
    def setUp(self):
        self.now=time.time()
        self.s=Settings(True,self.now+500,"https://lab-test.onrender.com",ACC,"dummy",frozenset({SENDER}),SANDBOX)
        self.p={"AccountSid":ACC,"From":SENDER,"To":SANDBOX,"MessageSid":SID,"NumMedia":"0","Body":"39 grados"}
    def test_ready(self):
        self.assertTrue(self.s.ready(self.now))
    def test_disabled(self):
        self.assertIsNone(replace(self.s,enabled=False).admissible(self.p,self.now))
    def test_expired(self):
        self.assertIsNone(replace(self.s,until=self.now).admissible(self.p,self.now))
    def test_too_long(self):
        self.assertFalse(replace(self.s,until=self.now+3601).ready(self.now))
    def test_missing_secret(self):
        self.assertFalse(replace(self.s,auth="").ready(self.now))
    def test_no_multiple_testers(self):
        self.assertFalse(replace(self.s,senders=frozenset({SENDER,"whatsapp:+15550000002"})).ready(self.now))
    def test_text(self):
        self.assertEqual(self.s.admissible(self.p,self.now),"text")
    def test_unknown_sender(self):
        self.assertIsNone(self.s.admissible(dict(self.p,From="whatsapp:+15550000002"),self.now))
    def test_wrong_recipient(self):
        self.assertIsNone(self.s.admissible(dict(self.p,To=SENDER),self.now))
    def test_wrong_account(self):
        self.assertIsNone(self.s.admissible(dict(self.p,AccountSid="AC"+"d"*32),self.now))
    def test_reject_non_script(self):
        for x in ("Hola","mi hijo tiene fiebre","39 grados y no respira","39 grados y tomó un medicamento"):
            self.assertIsNone(self.s.admissible(dict(self.p,Body=x),self.now))
    def test_audio_url_allowed(self):
        a=dict(self.p,Body="",NumMedia="1",MediaUrl0=URL,MediaContentType0="audio/ogg; codecs=opus")
        self.assertEqual(self.s.admissible(a,self.now),"audio")
    def test_reject_untrusted_media(self):
        for url in ("http://api.twilio.com/x",URL.replace("api.twilio.com","api.twilio.com.evil.test"),URL+"?x=1",URL.replace(SID,"SM"+"d"*32),URL.replace(ACC,"AC"+"d"*32),URL.replace("api.twilio.com","user@api.twilio.com")):
            self.assertFalse(safe_media_url(url,ACC,SID))
    def test_reject_image_and_multiple(self):
        self.assertIsNone(self.s.admissible(dict(self.p,Body="",NumMedia="1",MediaUrl0=URL,MediaContentType0="image/jpeg"),self.now))
        self.assertIsNone(self.s.admissible(dict(self.p,NumMedia="2"),self.now))
    def test_replay_limit(self):
        q=ReplayLimit();self.assertTrue(q.claim(SID,"text"))
        self.assertFalse(q.claim(SID,"audio"));self.assertFalse(q.claim("other","text"))
        self.assertTrue(q.claim("other","audio"));self.assertFalse(q.claim("extra","audio"))
    def test_transcripts(self):
        self.assertTrue(is_test_temperature("Treinta y nueve grados."))
        self.assertTrue(is_test_temperature("39°"))
        self.assertFalse(is_test_temperature("No son 39 grados"))
    def test_expected_safe_question(self):
        self.assertTrue(expected_question(EXPECTED))
        self.assertFalse(expected_question(EXPECTED+" Dale una dosis."))
    def test_actual_generation_and_supervision(self):
        c=Client(EXPECTED,decision(stage="interrogatorio",refs=["PEC-R0233"]))
        out,state,calls=replay(c,"39 grados",MASTER)
        self.assertEqual((out,state,calls),(EXPECTED,"approved",2))
        self.assertEqual(c.calls[0]["model"],MODEL)
        self.assertEqual(c.calls[0]["input"][-1]["content"],"39 grados")
    def test_gate_approval_does_not_bypass_oracle(self):
        c=Client("Respuesta que no corresponde",decision(stage="interrogatorio",refs=["PEC-R0233"]))
        out,state,calls=replay(c,"39 grados",MASTER)
        self.assertEqual((out,state,calls),(None,"unexpected_step",2))
    def test_model_error_no_reply(self):
        c=Client(TimeoutError());self.assertEqual(replay(c,"39 grados",MASTER),(None,"processing_failed",1))
    def test_transcript_failure_zero_calls(self):
        c=Client();self.assertEqual(replay(c,"38 grados",MASTER),(None,"unexpected_transcript",0))
    def test_reviewer_no_reply(self):
        c=Client(EXPECTED,TimeoutError())
        self.assertEqual(replay(c,"39 grados",MASTER),(None,"not_approved",2))
if __name__=="__main__":unittest.main()
