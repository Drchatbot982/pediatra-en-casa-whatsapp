"""Laboratory output guard. Clinical review uses the existing master modules.
Not a deterministic certification of clinical doses. Never enable for families.
"""
import re

INTERNAL = re.compile(r"\bmg\s*/\s*kg\b|\bmiligramos?\s+por\s+kilo", re.I)
FALLBACK = "No puedo confirmar con seguridad esta indicación. Consultá con un profesional de salud. Si hay una emergencia, acudí a una guardia."

def revisar_salida(texto: str, episodio: str, *, aprobado_por_modulos: bool = False) -> str:
    if not aprobado_por_modulos or not texto.strip() or INTERNAL.search(texto):
        return FALLBACK
    return texto
