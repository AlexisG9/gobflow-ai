"""API de GobFlow-AI (FastAPI).

Capa intermedia entre la interfaz y el backend multiagente:

    Streamlit ──REST──► POST /atenciones                 (crea la atención y lanza el Crew)
              ◄──SSE─── GET  /atenciones/{id}/eventos    (logs de agentes en vivo + resultado)
              ──REST──► POST /atenciones/{id}/validar    (guardrail de salida sobre el texto editado)
              ──REST──► POST /atenciones/{id}/decision   (Human-in-the-Loop: aprobar / escalar)

Iniciar:  uvicorn api.main:app --port 8000
Documentación interactiva (OpenAPI): http://localhost:8000/docs
"""

from __future__ import annotations

import asyncio
import json
import threading
import uuid
from dataclasses import dataclass, field
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from gobflow_core import bitacora, datos
from gobflow_core.agentes import AGENTES
from gobflow_core.config import CONFIG
from gobflow_core.guardrails import enmascarar_curp, validar_respuesta
from gobflow_core.orquestador import MonitorEjecucion, ResultadoAtencion, ejecutar_atencion, verificar_ollama
from gobflow_core.servicio import (
    DecisionInvalida,
    aplicar_decision,
    log_a_dict,
    registrar_atencion,
    resultado_a_dict,
)

app = FastAPI(
    title="GobFlow-AI API",
    version="1.0.0",
    description="Orquestación multiagente (CrewAI + Ollama) para trámites municipales, con Human-in-the-Loop.",
)


# --------------------------------------------------------------------------- #
# Almacén de atenciones en memoria (una instancia de la API)
# --------------------------------------------------------------------------- #
@dataclass
class Trabajo:
    id: str
    texto: str
    conversacion: str | None
    monitor: MonitorEjecucion = field(default_factory=MonitorEjecucion)
    resultado: ResultadoAtencion | None = None
    error: str | None = None
    terminado: threading.Event = field(default_factory=threading.Event)
    decision: dict | None = None


TRABAJOS: dict[str, Trabajo] = {}
_lock_crew = threading.Lock()  # un Crew a la vez: Ollama local atiende mejor en serie


def _ejecutar(t: Trabajo) -> None:
    try:
        with _lock_crew:
            r = ejecutar_atencion(t.texto, CONFIG, t.monitor)
        t.resultado = r
        if not r.error:
            registrar_atencion(r, t.conversacion, canal="api")
    except Exception as e:  # noqa: BLE001
        t.error = f"{type(e).__name__}: {e}"
        t.monitor.log("sistema", "error", t.error)
    finally:
        t.terminado.set()


def _trabajo(id_: str) -> Trabajo:
    t = TRABAJOS.get(id_)
    if t is None:
        raise HTTPException(404, f"No existe la atención {id_}.")
    return t


def _resultado(id_: str) -> ResultadoAtencion:
    t = _trabajo(id_)
    if not t.terminado.is_set():
        raise HTTPException(409, "La atención sigue en proceso.")
    if t.resultado is None:
        raise HTTPException(500, t.error or "La atención falló.")
    return t.resultado


# --------------------------------------------------------------------------- #
# Esquemas
# --------------------------------------------------------------------------- #
class SolicitudIn(BaseModel):
    texto: str = Field(..., min_length=1, max_length=5000, examples=[
        "Hola, soy Carlos García, CURP GARC900101HMDFRR06. ¿Cuánto debo de predial?"])
    conversacion: str | None = Field(None, description="Identificador de la conversación en la GUI.")


class AtencionCreada(BaseModel):
    id: str
    eventos_url: str
    resultado_url: str


class TextoIn(BaseModel):
    texto: str


class DecisionIn(BaseModel):
    decision: Literal["aprobada", "rechazada_escalada"]
    texto: str
    justificacion: str = ""


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@app.get("/salud", tags=["sistema"])
def salud() -> dict:
    ok, detalle = verificar_ollama(CONFIG)
    return {"api": "ok", "modo": CONFIG.modo, "modelo": CONFIG.modelo, "ollama": ok, "detalle": detalle,
            "agentes": [v["nombre"] for v in AGENTES.values()]}


@app.get("/tramites", tags=["catálogo"])
def tramites(estado: str | None = None, dependencia: str | None = None) -> list[dict]:
    df = datos.cargar_tramites()
    if estado:
        df = df[df["estado_tramite"] == estado]
    if dependencia:
        df = df[df["dep_encargada"].str.lower() == dependencia.lower()]
    return df.assign(curp=df["curp"].map(enmascarar_curp)).to_dict(orient="records")


@app.get("/tramites/{folio}", tags=["catálogo"])
def tramite(folio: str) -> dict:
    r = datos.buscar_tramite_por_folio(folio)
    if not r:
        raise HTTPException(404, f"No existe el folio {folio}.")
    return {**r, "curp": enmascarar_curp(r["curp"])}


@app.get("/dependencias/{dependencia}/metricas", tags=["catálogo"])
def metricas(dependencia: str) -> dict:
    r = datos.resumen_dependencia(dependencia)
    if not r:
        raise HTTPException(404, f"Sin trámites para {dependencia}.")
    return r


@app.post("/atenciones", status_code=202, response_model=AtencionCreada, tags=["atención"])
def crear_atencion(s: SolicitudIn) -> AtencionCreada:
    """Recibe la solicitud y lanza el Crew en segundo plano (respuesta inmediata, 202)."""
    t = Trabajo(id=uuid.uuid4().hex[:10].upper(), texto=s.texto, conversacion=s.conversacion,
                monitor=MonitorEjecucion(eco_consola=True))
    TRABAJOS[t.id] = t
    threading.Thread(target=_ejecutar, args=(t,), daemon=True).start()
    return AtencionCreada(id=t.id, eventos_url=f"/atenciones/{t.id}/eventos", resultado_url=f"/atenciones/{t.id}")


@app.get("/atenciones/{id_}/eventos", tags=["atención"])
async def eventos(id_: str) -> StreamingResponse:
    """Server-Sent Events: un evento `log` por paso de los agentes y un `resultado` al terminar."""
    t = _trabajo(id_)

    async def flujo():
        enviados = 0
        while True:
            terminado = t.terminado.is_set()
            nuevos = t.monitor.eventos[enviados:]
            for e in nuevos:
                yield f"event: log\ndata: {json.dumps(log_a_dict(e), ensure_ascii=False)}\n\n"
            enviados += len(nuevos)
            if terminado:
                if t.resultado is not None:
                    datos_fin = resultado_a_dict(t.resultado)
                    yield f"event: resultado\ndata: {json.dumps(datos_fin, ensure_ascii=False)}\n\n"
                else:
                    yield f"event: error\ndata: {json.dumps({'error': t.error}, ensure_ascii=False)}\n\n"
                yield "event: fin\ndata: {}\n\n"
                return
            yield ": latido\n\n"  # mantiene viva la conexión
            await asyncio.sleep(0.3)

    return StreamingResponse(flujo(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/atenciones/{id_}", tags=["atención"])
def obtener_atencion(id_: str) -> dict:
    t = _trabajo(id_)
    if not t.terminado.is_set():
        return {"id": id_, "estado": "procesando", "logs": [log_a_dict(e) for e in t.monitor.eventos]}
    if t.resultado is None:
        return {"id": id_, "estado": "error", "error": t.error}
    return {"estado": "decidida" if t.decision else "pendiente_revision", "decision": t.decision,
            **resultado_a_dict(t.resultado)}


@app.post("/atenciones/{id_}/validar", tags=["human-in-the-loop"])
def validar(id_: str, body: TextoIn) -> dict:
    """Aplica el guardrail de salida a un texto editado por el operador."""
    r = _resultado(id_)
    problemas = validar_respuesta(body.texto, r.analisis)
    return {"valido": not problemas, "problemas": problemas}


@app.post("/atenciones/{id_}/decision", tags=["human-in-the-loop"])
def decidir(id_: str, body: DecisionIn) -> dict:
    """Aprueba (con o sin edición) o escala la respuesta. Queda en la bitácora."""
    t = _trabajo(id_)
    r = _resultado(id_)
    if t.decision:
        raise HTTPException(409, "Esta atención ya tiene una decisión registrada.")
    try:
        t.decision = aplicar_decision(r, body.decision, body.texto, body.justificacion, t.conversacion, canal="api")
    except DecisionInvalida as e:
        raise HTTPException(422, str(e)) from e
    return t.decision


@app.get("/bitacora", tags=["auditoría"])
def leer_bitacora(limite: int = 50) -> list[dict]:
    return bitacora.leer()[-limite:]
