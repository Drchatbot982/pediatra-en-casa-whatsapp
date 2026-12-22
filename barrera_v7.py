"""Laboratory second-pass gate. Model review is not deterministic dose certification."""
import json
import logging
import re

FALLBACK = 'No puedo confirmar con seguridad esta indicación. Consultá con un profesional de salud. Si hay una emergencia, acudí a una guardia.'
RULES = '''Revisá la respuesta candidata exclusivamente contra los módulos maestros adjuntos y el historial del episodio. No uses conocimientos externos ni inventes fuentes. Rechazá si falta evidencia para cualquier indicación clínica, dosis, concentración, edad, peso cuando corresponda, contraindicación, frecuencia, vía o procedimiento. Respetá referencias entre módulos y verificá aritmética y unidades; no confundas gotas y lavado nasal. No autorices vapor caliente. No repitas preguntas respondidas ni tratamientos salvo dato nuevo que lo justifique. Aclará ambigüedades relevantes. Verificá preguntas indispensables antes del tratamiento, condiciones de alternativas excepcionales, signos de alarma según módulo, lenguaje sencillo, cierre oportuno y capacidades reales (no prometer llamadas). No suprimas derivaciones urgentes. Si falta evidencia, rechazá; no inventes una corrección. Devolvé exclusivamente JSON con aprobado (booleano), evidencia (lista de citas textuales exactas del maestro), motivo (texto).'''

_LOGGER = logging.getLogger("gunicorn.error")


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
        evidence_exact = bool(
            evidence_is_list and evidence and
            all(isinstance(q, str) and len(q.strip()) >= 12 and q in maestro for q in evidence)
        )
        if model_approved and evidence_exact:
            _LOGGER.info(
                "PEC_GATE review=approved evidence_count=%s evidence_exact=true",
                evidence_count,
            )
            return texto, True
        _LOGGER.info(
            "PEC_GATE review=rejected model_approved=%s evidence_count=%s evidence_exact=%s",
            str(model_approved).lower(), evidence_count, str(evidence_exact).lower(),
        )
    except Exception as exc:
        _LOGGER.warning(
            "PEC_GATE review=exception exception_type=%s",
            type(exc).__name__,
        )
    return FALLBACK, False
