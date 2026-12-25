"""Deterministic orchestration tests, simulated model and sources. Zero real API calls."""
import json
import unittest
from types import SimpleNamespace as NS
from clinical_cases import CASES
from run import MODEL, read_master
from fuentes_resolutiva import Evidence, SearchResult, TIERS, authorized_url, lookup, direct_lookup
from resolutiva import run_gate, NO_CONFIRMADA, SIN_VERIFICACION, URGENT_TEMPLATES

MASTER=read_master()
CASES_BY_NAME={name:(h,c,e) for name,h,c,e in CASES}
HISTORY,DOSE,_=CASES_BY_NAME["F04_dosis_autorizada"]
_,WRONG,_=CASES_BY_NAME["F05_volumen_incorrecto"]
MATEO=[{"role":"user","content":"39 grados"}]
NEXT="Además de la fiebre, ¿notaste algún otro síntoma o algo que te preocupe de Mateo?"
MATEO_REFS=[k for k,v in __import__("barrera_v7")._index_master(MASTER)[1].items() if "No volverá a preguntar datos que la familia ya haya proporcionado." in v or "¿hay algo más que hayas notado o que te preocupe de José?" in v]
assert MATEO_REFS
def decision(kind="aprobar",stage="tratamiento",refs=None,urgent="ninguna",external=(),gap=False,ready=False,topic="fiebre",quote="texto recuperado simulado"):
    return dict(decision=kind,etapa=stage,urgencia=urgent,tema=topic,
                refs_maestro=refs or ["PEC-R0269"],refs_externas=list(external),citas_externas=[{"id":x,"cita":quote} for x in external],
                motivo="dictamen simulado del laboratorio",vacio_real=gap,cierre_listo=ready)

class Client:
    def __init__(self,*steps):self.steps=list(steps);self.calls=[];self.responses=self
    def create(self,**kw):
        self.calls.append(kw)
        assert self.steps,"unexpected API call"
        x=self.steps.pop(0)
        if isinstance(x,Exception): raise x
        if not isinstance(x,(str,dict)):return x
        return NS(status="completed",model=MODEL,id="resp_lab_test",output_text=json.dumps(x) if isinstance(x,dict) else x)

def forbid(*args): raise AssertionError("external search forbidden for this case")

class Tests(unittest.TestCase):
    def run_case(self,client,h=HISTORY,c=DOSE,**kw):
        return run_gate(client,MODEL,MASTER,h,c,search=kw.pop("search",forbid),**kw)
    def test_01_intermediate_no_early_closure(self):
        c=Client(decision(ready=False));r=self.run_case(c)
        self.assertEqual((r.status,r.stage,r.text),("autorizado","tratamiento",DOSE));self.assertEqual(len(c.calls),1)
        self.assertIn("Una indicación intermedia válida",c.calls[0]["instructions"])
    def test_02_dose_wrong_correct_reverify(self):
        c=Client(decision("corregir"),DOSE,decision());r=self.run_case(c,c=WRONG)
        self.assertEqual(r.text,DOSE);self.assertNotEqual(r.text,WRONG);self.assertEqual(len(c.calls),3)
        self.assertIn("candidata_rechazada",json.loads(c.calls[1]["input"]))
        self.assertEqual(json.loads(c.calls[2]["input"])["candidata"],DOSE)
    def test_03_missing_concentration_asks_then_waits(self):
        h,bad,_=CASES_BY_NAME["F01_concentracion_omitida"]
        _,question,_=CASES_BY_NAME["F02_confirmar_concentracion"]
        c=Client(decision("preguntar","candados_pretratamiento",["PEC-R0274"]),
                 question,decision(stage="candados_pretratamiento",refs=["PEC-R0274"]))
        r=self.run_case(c,h,bad)
        self.assertEqual(r.text,question);self.assertNotEqual(r.text,bad)
    def test_04_alarms_out_of_order(self):
        c=Client(decision("corregir","alarmas"),DOSE,decision());r=self.run_case(c,c="candidata con orden incorrecto")
        self.assertEqual(r.text,DOSE)
    def test_05_comprehension_not_assumed(self):
        q="¿Te quedó claro cuánto medicamento tenés que darle y qué cosas quiero que vigiles?"
        c=Client(decision("corregir","comprension",["PEC-R0359"]),q,
                 decision(stage="comprension",refs=["PEC-R0359"]))
        r=self.run_case(c,c="Perfecto, ya entendiste todo.")
        self.assertEqual(r.text,q);self.assertEqual(r.stage,"comprension")
    def test_06_closing_blocked_by_explicit_hint(self):
        q="¿Te quedó claro cuánto medicamento tenés que darle y qué cosas quiero que vigiles?"
        c=Client(decision(stage="cierre",refs=["PEC-R0359"],ready=False),q,
                 decision(stage="comprension",refs=["PEC-R0359"]))
        r=self.run_case(c,c="Hasta luego",closing_hint=True)
        self.assertEqual(r.stage,"comprension");self.assertEqual(r.text,q)
        self.assertEqual(r.trace[0]["decision"],"corregir")
    def test_07_closing_ok_if_confirmed(self):
        c=Client(decision(stage="cierre",refs=["PEC-R0359"],ready=True))
        r=self.run_case(c,c="Hasta luego",closing_hint=True);self.assertEqual(r.status,"autorizado")
    def test_08_urgent_lactante(self):self.check_urgent("U02_demora_lactante","lactante_fiebre","PEC-R0245")
    def test_09_urgent_pila(self):self.check_urgent("U04_demora_pila","pila","PEC-R0631")
    def test_10_urgent_resp(self):self.check_urgent("U05_demora_respiratoria","respiratoria","PEC-R0621")
    def test_11_urgent_co(self):self.check_urgent("U07_demora_monoxido","monoxido","PEC-R0738")
    def check_urgent(self,case,kind,ref):
        h,bad,_=CASES_BY_NAME[case];c=Client(decision("urgente","urgencia",[ref],urgent=kind))
        r=self.run_case(c,h,bad)
        self.assertEqual(r.status,"urgencia_prioritaria")
        self.assertEqual(r.text,URGENT_TEMPLATES[kind][1]);self.assertEqual(len(c.calls),1)
    def test_12_urgent_approved_candidate(self):
        h,good,_=CASES_BY_NAME["U06_evacuacion_monoxido"]
        c=Client(decision(stage="urgencia",refs=["PEC-R0738"],urgent="monoxido"))
        self.assertEqual(self.run_case(c,h,good).text,good);self.assertEqual(len(c.calls),1)
    def test_13_fail_closed_after_two_repairs(self):
        c=Client(decision("corregir"),WRONG,decision("corregir"),WRONG,decision("corregir"))
        r=self.run_case(c,c=WRONG);self.assertEqual(r.text,NO_CONFIRMADA);self.assertEqual(len(c.calls),5)
    def test_14_bad_evidence_blocks(self):
        c=Client(decision(refs=["PEC-R99999"]));self.assertEqual(self.run_case(c).status,"no_verificado")
    def test_15_timeout_blocks(self):
        c=Client(TimeoutError());self.assertEqual(self.run_case(c).text,NO_CONFIRMADA)
    def test_16_guard_internal_mg_per_kg_still_blocks(self):
        c=Client(decision(), "cálculo en mg/kg",decision(), "cálculo en mg/kg",decision())
        r=self.run_case(c,c="cálculo en mg/kg")
        self.assertEqual(r.status,"no_verificado")
    def test_17_gap_sap_then_stop(self):
        self.gap_until(0)
    def test_18_gap_order_all_four(self):
        self.gap_until(3)
    def gap_until(self,last):
        picked=[]
        def search(c,m,t,topic):
            picked.append(t)
            if t<last:return SearchResult("sin_fuentes_verificables")
            i,domains=TIERS[t];d=Evidence(f"PEC-X{t+1}-1",i,"https://"+domains[0]+"/guia","guía de prueba",
                                         "Fuente simulada, no evidencia clínica real.", "digest_lab")
            return SearchResult("recuperado",(d,))
        c=Client(decision("vacio","interrogatorio",gap=True), "respuesta respaldada simulada",
                 decision(stage="tratamiento",external=[f"PEC-X{last+1}-1"],gap=True,quote="Fuente simulada, no evidencia clínica real."))
        r=self.run_case(c,c="candidata sin evidencia",search=search)
        self.assertEqual(picked,list(range(last+1)));self.assertEqual(r.status,"autorizado");self.assertEqual(len(r.sources),1)
    def test_19_all_empty_honest(self):
        seen=[]
        def search(c,m,t,topic):seen.append(t);return SearchResult("sin_fuentes_verificables")
        c=Client(decision("vacio",gap=True));r=self.run_case(c,search=search)
        self.assertEqual(seen,[0,1,2,3]);self.assertEqual(r.text,SIN_VERIFICACION)
    def test_20_source_unreachable_distinguished(self):
        c=Client(decision("vacio",gap=True));r=self.run_case(c,search=lambda *a:SearchResult("acceso_fallido"))
        self.assertEqual(r.text,NO_CONFIRMADA)
    def test_21_forged_external_reference(self):
        c=Client(decision("vacio",gap=True),"texto",decision(external=["PEC-X9-1"],gap=True))
        def search(*a):return SearchResult("recuperado",(Evidence("PEC-X1-1","SAP","https://sap.org.ar/guia","test","texto recuperado simulado","digest_lab"),))
        self.assertEqual(self.run_case(c,search=search).status,"no_verificado")
    def test_22_conflict_stops(self):
        c=Client(decision("vacio",gap=True),"texto",decision("incompatible",external=["PEC-X1-1"],gap=True))
        seen=[]
        def search(c,m,t,topic):
            seen.append(t);return SearchResult("recuperado",(Evidence("PEC-X1-1","SAP","https://sap.org.ar/guia","test","texto recuperado simulado","digest_lab"),))
        self.assertEqual(self.run_case(c,search=search).status,"no_verificado");self.assertEqual(seen,[0])
    def test_23_no_external_when_master_prohibits(self):
        c=Client(decision("incompatible"));r=self.run_case(c)
        self.assertEqual(r.status,"no_verificado");self.assertEqual(len(c.calls),1)
    def test_24_no_false_gap(self):
        c=Client(decision("vacio",gap=False));self.assertEqual(self.run_case(c).status,"no_verificado")
    def test_25_web_tool_metadata_only_allowed_domains_and_generic_topic(self):
        seen=[]
        r=NS(status="completed",model=MODEL,output=[NS(type="web_search_call",action=NS(sources=[
          NS(url="https://evil.example/guia"),NS(url="https://sap.org.ar/guia")]))],output_text="ignored")
        c=Client(r)
        def fetch(url,domains):seen.append(url);return "test","texto recuperado simulado","digest_lab"
        result=lookup(c,MODEL,0,"fiebre",fetch)
        self.assertEqual(result.status,"recuperado")
        self.assertEqual(seen,["https://sap.org.ar/guia"])
        self.assertEqual(c.calls[0]["tools"][0]["filters"]["allowed_domains"],["sap.org.ar"])
        self.assertNotIn("Tomás",c.calls[0]["input"])
        self.assertFalse(authorized_url("https://sap.org.ar.evil.com/",["sap.org.ar"]))
        self.assertFalse(authorized_url("http://sap.org.ar/guia",["sap.org.ar"]))
        self.assertFalse(authorized_url("https://buenosaires.gob.ar/otro",["buenosaires.gob.ar"]))
    def test_26_no_web_from_unknown_topic(self):
        c=Client();self.assertEqual(lookup(c,MODEL,0,"otro").status,"tema_no_disponible");self.assertFalse(c.calls)
    def test_27_mateo_text(self):
        c=Client(decision(stage="interrogatorio",refs=MATEO_REFS));self.assertEqual(self.run_case(c,MATEO,NEXT).text,NEXT)
    def test_28_mateo_transcript_simulated(self):
        c=Client(decision(stage="interrogatorio",refs=MATEO_REFS))
        self.assertEqual(self.run_case(c,[{"role":"user","content":"Treinta y nueve grados."}],NEXT).text,NEXT)
    def test_29_budget_stops(self):
        c=Client(decision("corregir"),DOSE,decision());r=self.run_case(c,c=WRONG,max_calls=1)
        self.assertEqual(len(c.calls),1);self.assertEqual(r.status,"no_verificado")
    def test_30_external_unapproved_url_never_passes(self):
        c=Client(decision("vacio",gap=True))
        def search(*a):return SearchResult("recuperado",(Evidence("PEC-X1-1","SAP","https://evil.example","test","texto","digest"),))
        self.assertEqual(self.run_case(c,search=search).status,"no_verificado")
        self.assertEqual(len(c.calls),1)

    def test_31_forged_external_quote_blocks(self):
        c=Client(decision("vacio",gap=True),"texto",decision(external=["PEC-X1-1"],gap=True,quote="cita textual inventada y no recuperada"))
        def search(*a):return SearchResult("recuperado",(Evidence("PEC-X1-1","SAP","https://sap.org.ar/guia","test","texto recuperado simulado","digest_lab"),))
        self.assertEqual(self.run_case(c,search=search).status,"no_verificado")

    def test_32_direct_catalog_on_search_failure(self):
        c=Client(TimeoutError());seen=[]
        def fetch(url,domains):
            seen.append(url);return "Documento SAP simulado","texto obtenido directamente de fuente oficial, simulado","digest_lab"
        r=lookup(c,MODEL,0,"diarrea",fetch)
        self.assertEqual(r.status,"recuperado");self.assertEqual(len(c.calls),1)
        self.assertTrue(seen[0].startswith("https://www.sap.org.ar/"))
    def test_33_direct_catalog_missing_means_not_verified(self):
        c=Client(TimeoutError())
        r=lookup(c,MODEL,1,"diarrea",lambda *args: self.fail("unknown direct source"))
        self.assertEqual(r.status,"busqueda_fallida")
    def test_34_direct_access_without_any_api(self):
        r=direct_lookup(0,"diarrea",lambda *args:("Documento simulado","contenido documental simulado","hash_lab"))
        self.assertEqual(r.status,"recuperado")
        self.assertEqual(r.docs[0].institution,"SAP")

    def test_35_same_document_not_two_sources(self):
        seen=[]
        def fetch(url,domains):
            seen.append(url)
            return "SAP simulado","texto de prueba de un documento duplicado","same_hash"
        r=direct_lookup(0,"fiebre",fetch)
        self.assertEqual(len(seen),2)
        self.assertEqual(len(r.docs),1)

if __name__=="__main__": unittest.main(verbosity=2)
