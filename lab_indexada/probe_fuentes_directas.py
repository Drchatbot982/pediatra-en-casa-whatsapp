"""Free real HTTPS connectivity/extraction test; no OpenAI, no patient data."""
import json,logging
from fuentes_resolutiva import direct_lookup
logging.basicConfig(level=logging.INFO,format="%(message)s")
for topic in ("diarrea","fiebre"):
    r=direct_lookup(0,topic)
    print("PEC_SOURCE_DIRECT "+json.dumps({"topic":topic,"status":r.status,
         "sources":[{"url":d.url,"title":d.title,"sha256":d.sha256,"chars":len(d.text)} for d in r.docs]}),flush=True)
