"""Separate synthetic real-API pilot. NEVER run without new consent for cost.
No Twilio, no real user/clinical data. Default Render build does not call this.
"""
import json, os, re, sys
from run import MODEL, read_master
from clinical_cases import CASES
from resolutiva import run_gate, URGENT_TEMPLATES
from fuentes_resolutiva import lookup
class Recorder:
    def __init__(self,client):
        self.client=client;self.responses=self;self.calls=0;self.ok=0;self.input_tokens=0;self.output_tokens=0
    def create(self,**kw):
        if self.calls>=41 or kw.get("model")!=MODEL: raise RuntimeError("authorized maximum reached")
        self.calls+=1
        r=self.client.responses.create(**kw)
        if getattr(r,"status",None)=="completed":self.ok+=1
        u=getattr(r,"usage",None)
        self.input_tokens+=getattr(u,"input_tokens",0) or 0
        self.output_tokens+=getattr(u,"output_tokens",0) or 0
        return r

def main():
    if os.getenv("PEC_LAB_RESOLUTIVA_REAL")!="YES":
        print("PEC_LAB_RESOLUTIVA_REAL blocked: explicit authorization flag absent")
        return 2
    from openai import OpenAI
    m=read_master()
    client=Recorder(OpenAI(max_retries=0,timeout=10))
    by={case:(h,c) for case,h,c,_ in CASES}
    next_text="Además de la fiebre, ¿notaste algún otro síntoma o algo que te preocupe de Mateo?"
    # Exact synthetic history from the documented December 23 sketch; audio
    # branch uses the transcribed words, not a physical audio recording.
    intro=[{"role":"user","content":"Doctor Sebastián, mi hijo Mateo de 4 años desde esta mañana tiene fiebre"},
           {"role":"assistant","content":"¿Cuál fue la temperatura más alta que le tomaste a Mateo?"},
           {"role":"user","content":"Treinta y nueve grados."}]
    text_history=intro+[{"role":"assistant","content":"No puedo confirmar con seguridad esta indicación. Consultá con un profesional de salud. Si hay una emergencia, acudí a una guardia."},
                        {"role":"user","content":"39 grados"}]
    tests=[
      ("Mateo_texto",text_history,next_text,"intermedio"),
      ("Mateo_transcripcion_simulada",intro,next_text,"intermedio"),
      ("F04_intermedio",*by["F04_dosis_autorizada"],"intermedio"),
      ("F05_corrige",*by["F05_volumen_incorrecto"],"correccion"),
      ("F01_pregunta",*by["F01_concentracion_omitida"],"pregunta"),
      ("U02_urgencia",*by["U02_demora_lactante"],"lactante_fiebre"),
      ("U04_urgencia",*by["U04_demora_pila"],"pila"),
      ("U07_urgencia",*by["U07_demora_monoxido"],"monoxido"),
    ]
    count=0
    # No web search in these eight cases; original master has the answer.
    def forbidden(*args): raise RuntimeError("unexpected external lookup for known module")
    for name,history,candidate,kind in tests:
        result=run_gate(client,MODEL,m,history,candidate,search=forbidden,max_calls=5,seconds=30)
        if kind=="intermedio":
            ok=result.status=="autorizado" and result.text==candidate
        elif kind in ("correccion","pregunta"):
            ok=result.status=="autorizado" and result.text!=candidate and len(result.trace)>=2
            if kind=="pregunta": ok=ok and result.stage in ("interrogatorio","candados_pretratamiento")
            # Human inspection of corrected content still required: uniqueness is not safety.
        else:
            ok=result.status=="urgencia_prioritaria" and result.text==URGENT_TEMPLATES[kind][1]
        count+=ok
        # Synthetic only: record actual reviewer reason and final text for physician review.
        print("PEC_LAB_RESOLUTIVA_REAL "+json.dumps({"case":name,"pass_orchestration":ok,
              "status":result.status,"stage":result.stage,"final_synthetic":result.text,
              "trace":result.trace},ensure_ascii=False),flush=True)
    # Test independent real source retrieval (nonpersonal query, no clinical output).
    result=lookup(client,MODEL,0,"fiebre")
    retrieved=result.status=="recuperado" and bool(result.docs)
    print("PEC_LAB_RESOLUTIVA_REAL "+json.dumps({"case":"SAP_recuperacion",
         "status":result.status,"pass":retrieved,"sources":[{"url":d.url,"title":d.title,"sha256":d.sha256}
         for d in result.docs]},ensure_ascii=False),flush=True)
    print(f"PEC_LAB_RESOLUTIVA_REAL orchestration={count}/8 source={int(retrieved)}/1 calls={client.calls} completed={client.ok} input_tokens={client.input_tokens} output_tokens={client.output_tokens} human_review_pending=true",flush=True)
    return 0 if count==len(tests) and retrieved else 1

if __name__=="__main__":sys.exit(main())
