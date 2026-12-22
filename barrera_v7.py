"""Laboratory second-pass gate. Model review is not deterministic dose certification."""
import json
import logging
import re
import unicodedata

FALLBACK = 'No puedo confirmar con seguridad esta indicación. Consultá con un profesional de salud. Si hay una emergencia, acudí a una guardia.'
RULES = '''Revisá la respuesta candidata exclusivamente contra los módulos maestros adjuntos y el historial del episodio. No uses conocimientos externos ni inventes fuentes. Rechazá si falta evidencia para cualquier indicación clínica, dosis, concentración, edad, peso cuando corresponda, contraindicación, frecuencia, vía o procedimiento. Respetá referencias entre módulos y verificá aritmética y unidades; no confundas gotas y lavado nasal. No autorices vapor caliente. No repitas preguntas respondidas ni tratamientos salvo dato nuevo que lo justifique. Aclará ambigüedades relevantes. Verificá preguntas indispensables antes del tratamiento, condiciones de alternativas excepcionales, signos de alarma según módulo, lenguaje sencillo, cierre oportuno y capacidades reales (no prometer llamadas). No suprimas derivaciones urgentes. Si falta evidencia, rechazá; no inventes una corrección. Devolvé exclusivamente JSON con aprobado (booleano), evidencia (lista de citas textuales exactas del maestro), motivo (texto).'''

_LOGGER = logging.getLogger("gunicorn.error")
_TYPOGRAPHIC_EQUIVALENTS = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u00a0": " ",
})


def _normalize_exact_quote(value):
    """Normalize typography only; do not allow paraphrases or reordered text."""
    if not isinstance(value, str):
        return ""
    normalized = unicodedata.normalize("NFKC", value).translate(_TYPOGRAPHIC_EQUIVALENTS)
    return re.sub(r"\s+", " ", normalized).strip().casefold()


def _evidence_match(evidence, maestro):
    if not isinstance(evidence, list) or not evidence:
        return "none"
    if all(isinstance(q, str) and len(q.strip()) >= 12 and q in maestro for q in evidence):
        return "exact"
    normalized_master = _normalize_exact_quote(maestro)
    if all(
        len(_normalize_exact_quote(q)) >= 12 and
        _normalize_exact_quote(q) in normalized_master
        for q in evidence
    ):
        return "normalized"
    return "none"


def revisar_candidata(client, model, maestro, historial, texto):
    if not texto.strip() or not maestro or not historial:
        _LOGGER.info(
            "PEC_GATE review=precondition_failed candidate_present=%s master_present=%s history_present=%s",
            bool(texto.strip()), bool(maestro), bool(historial),
        )
        return FALLBACK, False
    try:
        r = client.responses.create(model=model, instructions=RULES+'\n\nMAESTRO:\n'+maestro, input=json.dumps({'historial':historial,'candidata':texto},ensure_ascii=False), max_output_tokens=3000, text={'format':{'type':'json_schema','name':'revision','strict':True,'schema':{'type':'object','properties':{'aprobado':{'type':'boolean'},'evidencia':{'type':'array','items':{'type':'string'}},'motivo':{'type':'string'}},'required':['aprobado','evidencia','motivo'],'additionalProperties':False}}})
        d = json.loads(r.output_text)
        evidence = d.get('evidencia')
        model_approved = d.get('aprobado') is True
        evidence_is_list = isinstance(evidence, list)
        evidence_count = len(evidence) if evidence_is_list else 0
        evidence_match = _evidence_match(evidence, maestro)
        if model_approved and evidence_match != "none":
            _LOGGER.info(
                "PEC_GATE review=approved evidence_count=%s evidence_match=%s",
                evidence_count, evidence_match,
            )
            return texto, True
        _LOGGER.info(
            "PEC_GATE review=rejected model_approved=%s evidence_count=%s evidence_match=%s",
            str(model_approved).lower(), evidence_count, evidence_match,
        )
    except Exception as exc:
        _LOGGER.warning(
            "PEC_GATE review=exception exception_type=%s",
            type(exc).__name__,
        )
    return FALLBACK, False
