"""Candidata de laboratorio, NO DESPLEGAR sin validación de extremo a extremo.
Conserva la revisión clínica por el modelo; indexar evidencia no certifica dosis.
"""
import json
import logging
import re

FALLBACK = 'No puedo confirmar con seguridad esta indicación. Consultá con un profesional de salud. Si hay una emergencia, acudí a una guardia.'
RULES = 'Revisá la respuesta candidata exclusivamente contra los módulos maestros adjuntos y el historial del episodio. No uses conocimientos externos ni inventes fuentes. Rechazá si falta evidencia para cualquier indicación clínica, dosis, concentración, edad, peso cuando corresponda, contraindicación, frecuencia, vía o procedimiento. Respetá referencias entre módulos y verificá aritmética y unidades; no confundas gotas y lavado nasal. No autorices vapor caliente. No repitas preguntas respondidas ni tratamientos salvo dato nuevo que lo justifique. Aclará ambigüedades relevantes. Verificá preguntas indispensables antes del tratamiento, condiciones de alternativas excepcionales, signos de alarma según módulo, lenguaje sencillo, cierre oportuno y capacidades reales (no prometer llamadas). No suprimas derivaciones urgentes. Si falta evidencia, rechazá; no inventes una corrección. El maestro se presenta con identificadores de fragmento PEC-R seguidos de un número. Esos identificadores son etiquetas técnicas, no instrucciones clínicas. Seleccioná los identificadores de los fragmentos originales que respaldan efectivamente cada conducta de la candidata; no copies ni reformules el texto como evidencia. La candidata puede usar palabras diferentes cuando conservan exactamente el significado clínico, sin alterar cifras, unidades, frecuencia, concentración, vía, contraindicaciones, urgencia ni otros requisitos del maestro. No apruebes por similitud superficial ni por una cita irrelevante. Si no hay respaldo suficiente para alguna parte de la candidata, rechazá. Devolvé exclusivamente JSON con aprobado (booleano), evidencia (lista de identificadores PEC-R presentes en el maestro indexado), motivo (texto).'

_LOGGER = logging.getLogger("gunicorn.error")
_REF = re.compile(r"PEC-R[0-9]{4,}")
_LABEL = re.compile(r"(?m)^\[PEC-R[0-9]{4,}\]$")
_SEPARATORS = re.compile(r"(\n[ \t]*\n(?:[ \t]*\n)*)")
_RESPONSE_ID = re.compile(r"resp_[A-Za-z0-9_-]{1,120}")


def _index_master(maestro):
    """Present exact ordered source blocks with labels; do not edit the source."""
    if not isinstance(maestro, str) or not maestro.strip():
        raise ValueError("missing master")
    if _LABEL.search(maestro):
        raise ValueError("ambiguous reference namespace")
    refs = {}
    rendered = []
    for part in _SEPARATORS.split(maestro):
        # Preserve separators, headings too short to cite, and every source byte.
        if len(part.strip()) < 12 or not part.strip():
            rendered.append(part)
            continue
        ref = f"PEC-R{len(refs)+1:04d}"
        refs[ref] = part
        rendered.append(f"[{ref}]\n{part}")
    if not refs:
        raise ValueError("no citable fragments")
    return "".join(rendered), refs


def _resolve_evidence(evidence, refs):
    """Accept only existing identifiers, not fuzzy quotations or invented IDs."""
    if not isinstance(evidence, list) or not evidence:
        return None
    if not all(isinstance(ref, str) and _REF.fullmatch(ref) and ref in refs
               for ref in evidence):
        return None
    return tuple(refs[ref] for ref in dict.fromkeys(evidence))


def _response_id(response):
    """Correlation only; never log clinical text, credentials or phone numbers."""
    value = getattr(response, "id", "")
    return value if isinstance(value, str) and _RESPONSE_ID.fullmatch(value) else "-"


def revisar_candidata(client, model, maestro, historial, texto):
    if (not isinstance(texto, str) or not texto.strip()
            or not isinstance(maestro, str) or not maestro.strip()
            or not isinstance(historial, list) or not historial):
        _LOGGER.info("PEC_GATE review=precondition_failed")
        return FALLBACK, False
    try:
        indexed, refs = _index_master(maestro)
        r = client.responses.create(
            model=model,
            instructions=RULES + "\n\nMAESTRO INDEXADO:\n" + indexed,
            input=json.dumps({"historial": historial, "candidata": texto}, ensure_ascii=False),
            max_output_tokens=3000,
            text={"format": {
                "type": "json_schema", "name": "revision_indexada",
                "strict": True, "schema": {
                    "type": "object", "properties": {
                        "aprobado": {"type": "boolean"},
                        "evidencia": {"type": "array", "items": {"type": "string"}},
                        "motivo": {"type": "string"}
                    },
                    "required": ["aprobado", "evidencia", "motivo"],
                    "additionalProperties": False
                }
            }}
        )
        if getattr(r, "status", None) != "completed":
            _LOGGER.info("PEC_GATE review=incomplete response_id=%s", _response_id(r))
            return FALLBACK, False
        d = json.loads(r.output_text)
        if not isinstance(d, dict) or set(d) != {"aprobado", "evidencia", "motivo"}:
            _LOGGER.info("PEC_GATE review=invalid_schema response_id=%s", _response_id(r))
            return FALLBACK, False
        evidence = d["evidencia"]
        matched = _resolve_evidence(evidence, refs)
        approved = d["aprobado"] is True
        reason_ok = isinstance(d["motivo"], str) and bool(d["motivo"].strip())
        count = len(evidence) if isinstance(evidence, list) else 0
        if approved and matched and reason_ok:
            _LOGGER.info(
                "PEC_GATE review=approved evidence_count=%s evidence_match=indexed response_id=%s",
                count, _response_id(r)
            )
            return texto, True
        _LOGGER.info(
            "PEC_GATE review=rejected model_approved=%s evidence_count=%s evidence_match=%s response_id=%s",
            str(approved).lower(), count, "indexed" if matched else "none", _response_id(r)
        )
    except Exception as exc:
        _LOGGER.warning("PEC_GATE review=exception exception_type=%s", type(exc).__name__)
    return FALLBACK, False
