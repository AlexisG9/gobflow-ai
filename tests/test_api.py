"""Pruebas de la API FastAPI (REST + SSE) en modo simulación, sin Ollama."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from gobflow_core.config import CONFIG  # noqa: E402


@pytest.fixture()
def cliente(tmp_path, monkeypatch):
    monkeypatch.setattr(CONFIG, "modo", "simulacion")
    monkeypatch.setattr(CONFIG, "ruta_bitacora", tmp_path / "bitacora.jsonl")
    from api.main import app
    return TestClient(app)


def leer_sse(cliente, id_):
    eventos = []
    with cliente.stream("GET", f"/atenciones/{id_}/eventos") as r:
        evento = None
        for linea in r.iter_lines():
            if linea.startswith("event:"):
                evento = linea[6:].strip()
            elif linea.startswith("data:"):
                eventos.append((evento, json.loads(linea[5:])))
                if evento == "fin":
                    break
    return eventos


def test_flujo_completo_con_veto_y_decision(cliente):
    r = cliente.post("/atenciones", json={
        "texto": "Soy Frida, CURP ARMF020315MMDFRR02. ¿Debo agua? ¿Y el folio GOB-2026-003?"})
    assert r.status_code == 202
    id_ = r.json()["id"]

    eventos = leer_sse(cliente, id_)
    tipos = [e for e, _ in eventos]
    assert tipos.count("log") >= 5 and "resultado" in tipos and tipos[-1] == "fin"
    resultado = next(d for e, d in eventos if e == "resultado")
    assert resultado["requiere_veto_humano"]
    assert "ARMF020315MMDFRR02" not in json.dumps(resultado)  # la CURP viaja enmascarada

    # El guardrail de salida rechaza un texto editado con un monto inventado
    v = cliente.post(f"/atenciones/{id_}/validar", json={"texto": "Hola Frida, debes $999.00 de agua."}).json()
    assert not v["valido"]

    # Veto sin justificación → 422; con justificación → registrada
    sin_just = cliente.post(f"/atenciones/{id_}/decision",
                            json={"decision": "aprobada", "texto": resultado["borrador"]})
    assert sin_just.status_code == 422
    ok = cliente.post(f"/atenciones/{id_}/decision", json={
        "decision": "aprobada", "texto": resultado["borrador"], "justificacion": "Folio ajeno, no se comparte"})
    assert ok.status_code == 200 and ok.json()["decision"] == "aprobada"
    assert cliente.get(f"/atenciones/{id_}").json()["estado"] == "decidida"
    assert [e["tipo"] for e in cliente.get("/bitacora").json()] == ["atencion", "decision"]


def test_catalogo_enmascara_curp(cliente):
    datos = cliente.get("/tramites").json()
    assert len(datos) == 8 and all("*" in d["curp"] for d in datos)
    assert cliente.get("/tramites/GOB-2026-999").status_code == 404
