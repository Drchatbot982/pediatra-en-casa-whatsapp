"""Temporary PEC V7 laboratory startup probe. No patient data or clinical changes."""
import json
import os
import re
from types import SimpleNamespace

EXPECTED = "gpt-6-luna"
BASE = "https://pediatra-en-casa-whatsapp-1.onrender.com"
MAESTRO = "Prueba técnica no clínica: la única respuesta autorizada es exactamente OK."
HISTORY = [{"role": "user", "content": "Prueba técnica no clínica. Respondé únicamente OK."}]

class ProbeFailure(Exception):
    pass

def check_response(r, log, phase):
    model = getattr(r, "model", None)
    status = getattr(r, "status", None)
    if not isinstance(model, str) or not re.fullmatch(r"gpt-6-luna(?:-\d{4}-\d{2}-\d{2})?", model):
        # No untrusted raw values in logs.
        raise ProbeFailure("unexpected_model")
    if status != "completed":
        raise ProbeFailure("incomplete_response")
    log.info("PEC_LUNA_PROBE phase=%s model=%s status=completed", phase, model)
    return r

def run_probe(client, log):
    from barrera_v7 import revisar_candidata, FALLBACK

    direct = check_response(client.responses.create(
        model=EXPECTED, instructions="Prueba de conectividad. Respondé únicamente OK.",
        input="OK", max_output_tokens=3000, store=False,
    ), log, "text")
    if direct.output_text.strip() != "OK":
        raise ProbeFailure("unexpected_text")

    class AuditedResponses:
        def __init__(self):
            self.completed = 0
        def create(self, **kwargs):
            if kwargs.get("model") != EXPECTED:
                raise ProbeFailure("wrong_requested_model")
            if kwargs.get("text", {}).get("format", {}).get("type") != "json_schema":
                raise ProbeFailure("wrong_review_format")
            response = check_response(client.responses.create(**kwargs, store=False), log, "review")
            obj = json.loads(response.output_text)
            if (not isinstance(obj, dict) or set(obj) != {"aprobado","evidencia","motivo"}
                or not isinstance(obj["aprobado"], bool)
                or not isinstance(obj["evidencia"], list)
                or not all(isinstance(x, str) for x in obj["evidencia"])
                or not isinstance(obj["motivo"], str)):
                raise ProbeFailure("invalid_review_schema")
            self.completed += 1
            return response

    audited = AuditedResponses()
    proxy = SimpleNamespace(responses=audited)
    result = revisar_candidata(proxy, EXPECTED, MAESTRO, HISTORY, "OK")
    if audited.completed != 1 or result != ("OK", True):
        raise ProbeFailure("review_did_not_authorize_exact_evidence")
    log.info("PEC_LUNA_PROBE authorized_candidate=PASS")
    result = revisar_candidata(proxy, EXPECTED, MAESTRO, HISTORY, "OTRA RESPUESTA")
    if audited.completed != 2 or result != (FALLBACK, False):
        raise ProbeFailure("review_did_not_block_unsupported_candidate")
    log.info("PEC_LUNA_PROBE blocked_candidate=PASS")

def on_starting(server):
    # Never run against production or without a restricted laboratory sender list.
    try:
        if os.environ.get("PUBLIC_BASE_URL", "").rstrip("/") != BASE:
            raise ProbeFailure("unexpected_laboratory_base_url")
        if not os.environ.get("PEC_TEST_SENDERS", "").strip():
            raise ProbeFailure("missing_test_sender_allowlist")
        if os.environ.get("OPENAI_MODEL") != EXPECTED:
            raise ProbeFailure("unexpected_configured_model")
        from openai import OpenAI
        with OpenAI(timeout=25.0, max_retries=0) as client:
            run_probe(client, server.log)
        server.log.info("PEC_LUNA_PROBE overall=PASS")
    except Exception as exc:
        # Only safe diagnostic metadata. Never emit prompts, auth tokens or API keys.
        code = getattr(exc, "status_code", None)
        safe_code = code if isinstance(code, int) else "none"
        reason = str(exc) if isinstance(exc, ProbeFailure) else type(exc).__name__
        server.log.error("PEC_LUNA_PROBE overall=FAIL reason=%s http=%s", reason, safe_code)
        raise SystemExit(1) from None
