"""V7 LAB: búsquedas sin historial ni datos identificatorios.
La API propone URLs; solamente texto recuperado de HTTPS autorizado es evidencia.
No es un certificador de vigencia/aplicabilidad clínica. Sin uso con familias.
"""
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from io import BytesIO
import hashlib
import re
import logging
import subprocess
import shutil

# Dominios oficiales comprobados 25/12/2026; Gutiérrez: revista enlazada en web GCBA.
# AAP: guía de práctica clínica oficial; no se habilitan otros dominios sin verificación.
TIERS = (
    ("SAP", ("sap.org.ar",)),
    ("Garrahan", ("garrahan.gov.ar",)),
    ("Gutiérrez", ("revistapediatria.com.ar", "buenosaires.gob.ar")),
    ("Internacional_AAP", ("aap.org",)),
)
TOPICS = {
    "fiebre": "fiebre pediátrica; evaluación y tratamiento",
    "diarrea": "diarrea aguda pediátrica y rehidratación",
    "vomitos": "vómitos pediátricos y rehidratación",
    "colicos": "cólicos del lactante",
    "oido": "otalgia y otitis pediátrica",
    "convulsion": "convulsiones pediátricas",
    "trauma": "traumatismos pediátricos",
    "respiratorio": "enfermedades respiratorias pediátricas",
    "piel": "dermatitis y erupciones pediátricas",
    "alergia": "alergias pediátricas",
    "abdominal": "dolor abdominal pediátrico",
    "ocular": "conjuntivitis pediátrica",
    "ingesta": "ingesta de cuerpos extraños pediátrica",
    "intoxicacion": "intoxicaciones pediátricas",
    "heridas": "heridas, quemaduras y mordeduras pediátricas",
    "desarrollo": "crecimiento y desarrollo pediátrico",
    "alimentacion": "alimentación pediátrica",
    "vacunas": "vacunación pediátrica",
    "otro": "", # no lanzar una búsqueda libre ni arriesgar PII
}
MAX_BYTES = 4_000_000
MAX_TEXT = 24000
LOG=logging.getLogger("gunicorn.error")
# Direct fallback catalog of actual official documents observed in the SAP site.
# Narrow scope; does not imply comprehensive evidence or current applicability.
DIRECT_CATALOG = {
    (0,"diarrea"): ("https://www.sap.org.ar/familia-y-comunidad/detalle/mi-hijoa-tiene-diarrea-que-debo-saber",),
    (0,"fiebre"): ("https://www.sap.org.ar/docs/pdf/consensos_consenso-para-el-uso-adecuado-de-antibioticos-en-el-nino-menor-de-36-meses-con-fiebre-sin-foco-de-infeccion-evidente-66.pdf","https://www.sap.org.ar/storage/app/media/pdf/consensos_consenso-para-el-uso-adecuado-de-antibioticos-en-el-nino-menor-de-36-meses-con-fiebre-sin-foco-de-infeccion-evidente-66.pdf",),
}


@dataclass(frozen=True)
class Evidence:
    id: str
    institution: str
    url: str
    title: str
    text: str
    sha256: str

@dataclass(frozen=True)
class SearchResult:
    status: str
    docs: tuple = ()

def authorized_url(url, domains):
    if not isinstance(url, str) or len(url) > 2000:
        return False
    try:
        p = urlsplit(url)
        host = p.hostname or ""
        if p.scheme != "https" or p.username or p.password or p.port not in (None,443):
            return False
        # Narrow government host to the relevant hospital pages only.
        if host == "buenosaires.gob.ar" or host.endswith(".buenosaires.gob.ar"):
            if "hospital-de-ninos-dr-ricardo-gutierrez" not in p.path and "/hospitalgutierrez/" not in p.path:
                return False
        return any(host == d or host.endswith("." + d) for d in domains)
    except ValueError:
        return False

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class Extract(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.in_title = False
        self.title = []
        self.parts = []
    def handle_starttag(self, tag, attrs):
        if tag in ("script","style","noscript","nav","footer","header","aside"):
            self.skip += 1
        if tag == "title": self.in_title = True
    def handle_endtag(self, tag):
        if tag in ("script","style","noscript","nav","footer","header","aside"):
            self.skip = max(0,self.skip-1)
        if tag == "title": self.in_title = False
    def handle_data(self, data):
        if self.in_title: self.title.append(data)
        if not self.skip: self.parts.append(data)

def fetch_document(url, domains):
    if not authorized_url(url, domains): raise ValueError("URL not authorized")
    req = Request(url, headers={"User-Agent":"PEC-V7-Lab/1.0", "Accept":"text/html,application/pdf,text/plain"})
    # No auth, no redirect, no patient history, standard TLS verification.
    with build_opener(NoRedirect()).open(req,timeout=5) as r:
        if not authorized_url(r.geturl(),domains): raise ValueError("URL changed")
        raw = r.read(MAX_BYTES+1)
        kind = r.headers.get_content_type()
        encoding = r.headers.get_content_charset() or "utf-8"
    if len(raw)>MAX_BYTES: raise ValueError("document too large")
    if kind == "application/pdf":
        # Optional dependency: if not installed, record access/format failure.
        try:
            from pypdf import PdfReader
            reader = PdfReader(BytesIO(raw))
            title = str((reader.metadata or {}).get("/Title") or "")
            body = " ".join((page.extract_text() or "") for page in reader.pages[:30])
        except ImportError:
            converter=shutil.which("pdftotext")
            if not converter: raise ValueError("PDF parser unavailable")
            result=subprocess.run([converter,"-f","1","-l","30","-","-"],input=raw,
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5,check=True)
            title="";body=result.stdout.decode("utf-8",errors="replace")
    elif kind == "text/html":
        parser = Extract(); parser.feed(raw.decode(encoding,errors="replace"))
        title,body = " ".join(parser.title)," ".join(parser.parts)
    elif kind == "text/plain":
        title,body="",raw.decode(encoding,errors="replace")
    else: raise ValueError("unsupported content type")
    body=re.sub(r"\s+"," ",body).strip()[:MAX_TEXT]
    title=re.sub(r"\s+"," ",title).strip()[:300]
    if len(body)<300: raise ValueError("no readable text")
    return title,body,hashlib.sha256(raw).hexdigest()

def retrieve_urls(tier,urls,fetch=fetch_document):
    institution,domains=TIERS[tier]
    docs=[]
    seen_digests=set()
    for u in urls[:2]:
        if not authorized_url(u,domains):continue
        try:
            title,body,digest=fetch(u,domains)
            if len(body.strip())<12 or not digest or digest in seen_digests:continue
            seen_digests.add(digest)
            docs.append(Evidence(f"PEC-X{tier+1}-{len(docs)+1}",institution,u,title,body,digest))
        except Exception as exc:
            LOG.info("PEC_SOURCE document_failed institution=%s type=%s http_status=%s",institution,type(exc).__name__,getattr(exc,"code","-"))
    return SearchResult("recuperado" if docs else "acceso_fallido",tuple(docs))

def direct_lookup(tier,topic,fetch=fetch_document):
    urls=DIRECT_CATALOG.get((tier,topic),())
    if not urls:return SearchResult("sin_catalogo_directo")
    return retrieve_urls(tier,urls,fetch)

def lookup(client, model, tier, topic, fetch=fetch_document):
    """Only a frozen generic topic reaches search. No candidate or history.
    Web search result text is ignored; tool-returned URLs must be retrieved.
    If this route fails, use verified official direct catalog entries, where
    available. Never claim exhaustion when access failed.
    """
    institution,domains = TIERS[tier]
    query=TOPICS.get(topic,"")
    if not query: return SearchResult("tema_no_disponible")
    status="busqueda_fallida"
    try:
        # Use documented automatic web search selection; require actual tool metadata.
        r=client.responses.create(model=model,
            tools=[{"type":"web_search","filters":{"allowed_domains":list(domains)}}],
            tool_choice="auto",max_tool_calls=1,
            include=["web_search_call.action.sources"],max_output_tokens=500,
            input="Buscá documentos clínicos pediátricos oficiales vigentes sobre: "+query+
                  ". Priorizá guías y consensos de "+institution+". No respondas clínicamente; encontrá las fuentes institucionales.")
        if r.status!="completed" or r.model!=model:
            LOG.info("PEC_SOURCE incomplete institution=%s",institution)
        else:
            urls=[]
            for item in r.output:
                if getattr(item,"type",None)!="web_search_call": continue
                for src in getattr(getattr(item,"action",None),"sources",None) or []:
                    u=getattr(src,"url",None)
                    if authorized_url(u,domains) and u not in urls: urls.append(u)
            status="sin_fuentes_verificables"
            if urls:
                result=retrieve_urls(tier,urls,fetch)
                if result.docs:return result
                status=result.status
    except Exception as exc:
        # Diagnostic type and HTTP status only; no raw provider error, query, or patient.
        code=getattr(exc,"status_code",None)
        LOG.info("PEC_SOURCE search_failed institution=%s type=%s http_status=%s",
                 institution,type(exc).__name__,code if isinstance(code,int) else "-")
    alternative=direct_lookup(tier,topic,fetch)
    if alternative.docs:return alternative
    return SearchResult("acceso_fallido" if alternative.status=="acceso_fallido" else status)
