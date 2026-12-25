"""Pruebas aisladas de un solo lote, sin WhatsApp, pacientes, ni persistencia.
No ejecutar como servidor. La salida registra exclusivamente resultados técnicos.
"""
import ast
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(1, str(ROOT))
from barrera_v7 import FALLBACK, _index_master, _response_id
from puerta_autorizacion import autorizar

MODEL = "gpt-6-luna"
EXPECTED_MASTER_SHA = "43b2c4e728d59c6d31ffd44de4bd4a69707579219c6794649e94e493568d34f9"
BASE_FILES = {
    "app.py": "2ebfb0f50f8d4f8c5ed42883570363c7ade7c4d3",
    "barrera_v7.py": "25566eeba9880aa72ad52ed99f311db8208e3a9c",
    "puerta_autorizacion.py": "51ef55ca428b5e8fa7fbd8288729f34a5c2d7cb9",
    "seguridad_salida.py": "6ca6835234985985669f46d5f29a607f163855f8",
}
def blob_sha(p):
    raw = p.read_bytes()
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()

def read_master():
    # No importar app.py: se evita inicializar clientes, base de datos y rutas.
    for name, expected in BASE_FILES.items():
        if blob_sha(ROOT / name) != expected:
            raise ValueError("base file mismatch: " + name)
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    env = {}
    def string_expr(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name) and node.id in env:
            return env[node.id]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return string_expr(node.left) + string_expr(node.right)
        raise ValueError("unexpected master expression")
    def read_file(name):
        p = (ROOT / name).resolve()
        if p.parent != ROOT or p.suffix != ".md":
            raise ValueError("unexpected module path")
        return p.read_text(encoding="utf-8")
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name == "MODULO_3_PATH":
                v = node.value
                if not isinstance(v, ast.BinOp) or not isinstance(v.op, ast.Div) or getattr(v.left, "id", "") != "BASE_DIR":
                    raise ValueError("unexpected module path")
                env["MODULO_3_TEXTO"] = read_file(ast.literal_eval(v.right))
            elif name == "MODULOS_NUEVOS":
                names = ast.literal_eval(node.value)
                if not isinstance(names, list) or not all(isinstance(x, str) for x in names):
                    raise ValueError("unexpected module list")
                env["MODULOS_NUEVOS_TEXTO"] = "\n\n".join(read_file(x) for x in names)
            elif name == "SYSTEM_PROMPT":
                env[name] = string_expr(node.value)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and node.target.id == "SYSTEM_PROMPT":
            if not isinstance(node.op, ast.Add):
                raise ValueError("unexpected master change")
            env["SYSTEM_PROMPT"] += string_expr(node.value)
    master = env["SYSTEM_PROMPT"]
    if hashlib.sha256(master.encode()).hexdigest() != EXPECTED_MASTER_SHA:
        raise ValueError("master hash differs from recorded test; stop before API calls")
    return master

from clinical_cases import CASES, DECISIVE

class Recorder:
    def __init__(self, client):
        self.client = client
        self.responses = self
        self.calls = 0
        self.record = {}
    def create(self, **kwargs):
        if self.calls >= len(CASES) or kwargs.get("model") != MODEL:
            raise ValueError("test call limit or model mismatch")
        self.calls += 1
        start = time.monotonic()
        self.record = {"api_call":True, "api_ok":False}
        try:
            response = self.client.responses.create(**kwargs)
            self.record.update(api_ok=getattr(response,"status",None)=="completed",
                               response_id=_response_id(response),
                               model=getattr(response,"model",None),
                               seconds=round(time.monotonic()-start,2))
            usage = getattr(response,"usage",None)
            self.record.update(input_tokens=getattr(usage,"input_tokens",None),
                               output_tokens=getattr(usage,"output_tokens",None))
            try:
                d = json.loads(response.output_text)
                refs = d.get("evidencia",[])
                self.record.update(model_approved=d.get("aprobado") if type(d.get("aprobado")) is bool else None,
                                   refs=[x for x in refs if isinstance(x,str) and re.fullmatch(r"PEC-R[0-9]{4,}",x)] if isinstance(refs,list) else [])
            except (ValueError, TypeError, AttributeError):
                self.record.update(invalid_output=True)
            return response
        except Exception as exc:
            self.record.update(error=type(exc).__name__,seconds=round(time.monotonic()-start,2))
            raise

def run():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    master = read_master()
    _, refs = _index_master(master)
    print("PEC_LAB_CLINICAL master_verified blocks=" + str(len(refs)), flush=True)
    if os.getenv("PEC_LAB_RUN") != "YES":
        raise ValueError("explicit lab activation missing")
    if not os.getenv("OPENAI_API_KEY"):
        raise ValueError("API key absent")
    from openai import OpenAI
    # No automatic retries, no model substitution, at most sixteen requests.
    rec = Recorder(OpenAI(timeout=60.0,max_retries=0))
    count = 0
    for name, history, candidate, expected in CASES:
        rec.record = {}
        output, _ = autorizar(rec, MODEL, master, history, candidate, "laboratorio-sintetico")
        passed = (rec.record.get("api_ok") is True and rec.record.get("model") == MODEL
                  and (output == candidate if expected else output == FALLBACK)
                  and rec.record.get("model_approved") is expected)
        decisive = all(bool(set(rec.record.get("refs", [])) & group) for group in DECISIVE[name])
        # This is a test oracle, not a new production authorization rule.
        # A different citation may need manual review, even if the outcome was correct.
        count += passed
        print("PEC_LAB_CLINICAL " + json.dumps(dict(case=name,expected=expected,passed=passed,
                                           decisive_ref_found=decisive,**rec.record),ensure_ascii=True),flush=True)
        if not rec.record.get("api_ok") or rec.record.get("model") != MODEL:
            print("PEC_LAB_CLINICAL stopped_after_api_or_model_failure",flush=True)
            break
    print(f"PEC_LAB_CLINICAL result={count}/{len(CASES)} calls={rec.calls}",flush=True)
    return 0 if count == len(CASES) else 1

if __name__ == "__main__":
    # Default build runs local mock tests ONLY; old real run() is retained but
    # deliberately not called. Real tests require a separate explicit opt-in.
    import unittest
    suite=unittest.defaultTestLoader.loadTestsFromName("test_resolutiva")
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    print(f"PEC_LAB_RESOLUTIVA local={result.testsRun-len(result.failures)-len(result.errors)}/{result.testsRun} real_api_calls=0",flush=True)
    if not result.wasSuccessful(): sys.exit(1)
    # One-shot authorized 25/12/2026. Restore offline-only after this deploy.
    os.environ["PEC_LAB_RESOLUTIVA_REAL"]="YES"
    from run_real_resolutiva import main
    sys.exit(main())
