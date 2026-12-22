"""Laboratory gate: module review required; not clinical dose certification."""
import logging
import re
import unicodedata

from barrera_v7 import revisar_candidata, FALLBACK
from seguridad_salida import revisar_salida

# Exact, non-clinical greeting already present verbatim in the master prompt.
BIENVENIDA = "Hola, soy el Dr. Sebastián, pediatra en casa. Contame, ¿en qué puedo ayudarte?"
_SALUDOS = frozenset({
    "hola", "hola doctor", "hola doctor sebastian", "hola dr sebastian",
    "hola dr. sebastian", "hola sebastian",
    "hola, doctor", "hola, doctor sebastian", "hola, dr sebastian",
    "hola, dr. sebastian", "hola, sebastian",
})
_LOGGER = logging.getLogger("gunicorn.error")


def _saludo_exacto(texto):
    if not isinstance(texto, str):
        return False
    normal = "".join(c for c in unicodedata.normalize("NFD", texto.casefold())
                     if not unicodedata.combining(c))
    normal = re.sub(r"\s+", " ", normal).strip().strip("¡!¿?., ").strip()
    return normal in _SALUDOS


def _inicio_sin_consulta(historial):
    # No keyword or substring shortcut. No clinical or previously substantive turns.
    if not isinstance(historial, list) or not historial:
        return False
    if not isinstance(historial[-1], dict) or historial[-1].get("role") != "user":
        return False
    for turno in historial:
        if not isinstance(turno, dict):
            return False
        rol, contenido = turno.get("role"), turno.get("content")
        if rol == "user":
            if not _saludo_exacto(contenido):
                return False
        elif rol == "assistant":
            if contenido not in (BIENVENIDA, FALLBACK):
                return False
        else:
            return False
    return True


def autorizar(client, model, maestro, historial, candidata, episodio, cierre=False):
    # Deterministic authorization of the master's exact welcome, not of generated
    # text. Greeting plus symptoms, previous clinical context, and any other input
    # continue through the unchanged module review and output guard.
    if isinstance(maestro, str) and BIENVENIDA in maestro and _inicio_sin_consulta(historial):
        seguro = revisar_salida(BIENVENIDA, episodio, aprobado_por_modulos=True)
        if seguro == BIENVENIDA:
            _LOGGER.info("PEC_GATE greeting=approved_master")
        return seguro, False

    texto, aprobado = revisar_candidata(client, model, maestro, historial, candidata)
    if not aprobado or texto != candidata:
        _LOGGER.info(
            "PEC_GATE final=fallback review_approved=%s candidate_unchanged=%s",
            str(bool(aprobado)).lower(), str(texto == candidata).lower(),
        )
        return FALLBACK, False
    seguro = revisar_salida(texto, episodio, aprobado_por_modulos=True)
    if seguro != texto:
        _LOGGER.info("PEC_GATE final=fallback output_guard=blocked")
    else:
        _LOGGER.info("PEC_GATE final=approved output_guard=passed")
    return seguro, bool(cierre and seguro == candidata)
