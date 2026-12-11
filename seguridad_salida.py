"""Conservative send-time guard. Never invent or alter approved clinical doses."""
import re
DRUG = re.compile(r"\b(?:ibuprofeno|paracetamol|dipirona|metamizol|cetirizina|loratadina|desloratadina|levocetirizina|salbutamol|budesonida)\b", re.I)
DOSE = re.compile(r"\b\d+(?:[,.]\d+)?\s*(?:ml|mililitros?|gotas?|puffs?|mg)\b", re.I)

def revisar_salida(texto: str, episodio: str) -> str:
    if DRUG.search(texto) and DOSE.search(texto):
        return "No puedo confirmar con seguridad la dosis de ese medicamento en este momento. Consultá con un profesional de salud antes de administrarlo. Si hay una emergencia, acudí a una guardia."
    return texto
