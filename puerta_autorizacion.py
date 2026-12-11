"""Laboratory gate: module review required; not clinical dose certification."""
from barrera_v7 import revisar_candidata, FALLBACK
from seguridad_salida import revisar_salida

def autorizar(client, model, maestro, historial, candidata, episodio, cierre=False):
    texto, aprobado = revisar_candidata(client, model, maestro, historial, candidata)
    if not aprobado or texto != candidata:
        return FALLBACK, False
    seguro = revisar_salida(texto, episodio, aprobado_por_modulos=True)
    return seguro, bool(cierre and seguro == candidata)
