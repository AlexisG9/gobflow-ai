"""Servicios compartidos por la API (FastAPI) y la GUI (Streamlit).

- Serialización de resultados para enviarlos como JSON (REST/SSE).
- Registro de cada atención en la bitácora.
- Reglas de la decisión humana (Human-in-the-Loop): una respuesta solo se aprueba
  si pasa el guardrail de salida y, si hubo veto normativo, con justificación.
"""

from __future__ import annotations

from dataclasses import asdict

import pandas as pd

from . import bitacora
from .guardrails import Alerta, AnalisisEntrada, enmascarar_curp, enmascarar_texto, validar_respuesta
from .orquestador import EntradaLog, ResultadoAtencion

DECISIONES = ("aprobada", "rechazada_escalada")


class DecisionInvalida(ValueError):
    """La decisión del operador no cumple las reglas (guardrail o justificación)."""


# --------------------------------------------------------------------------- #
# Serialización
# --------------------------------------------------------------------------- #
def log_a_dict(e: EntradaLog) -> dict:
    return asdict(e)


def resultado_a_dict(r: ResultadoAtencion) -> dict:
    """JSON seguro: la CURP solo viaja enmascarada."""
    return {
        "id": r.id,
        "texto": enmascarar_texto(r.texto),
        "analisis": r.analisis.to_dict(),
        "requiere_veto_humano": any(a.nivel == "alta" for a in r.alertas),
        "alertas": [a.to_dict() for a in r.alertas],
        "informes": {k: enmascarar_texto(v) for k, v in r.informes.items()},
        "borrador": r.borrador,
        "problemas_salida": r.problemas_salida,
        "modo_usado": r.modo_usado,
        "duracion_s": r.duracion_s,
        "error": r.error,
        "agentes_participantes": r.agentes_participantes,
        "logs": [log_a_dict(e) for e in r.logs],
    }


def resultado_desde_dict(d: dict) -> ResultadoAtencion:
    """Reconstruye el resultado en la GUI cuando viene de la API (CURP enmascarada)."""
    a = dict(d["analisis"])
    a["curp"] = a.pop("curp_enmascarada", None)
    alertas_entrada = [Alerta(**x) for x in a.pop("alertas", [])]
    analisis = AnalisisEntrada(**a)
    analisis.alertas = alertas_entrada
    return ResultadoAtencion(
        id=d["id"],
        texto=d["texto"],
        analisis=analisis,
        alertas=[Alerta(**x) for x in d.get("alertas", [])],
        informes=d.get("informes", {}),
        borrador=d.get("borrador", ""),
        problemas_salida=d.get("problemas_salida", []),
        modo_usado=d.get("modo_usado", ""),
        duracion_s=d.get("duracion_s", 0.0),
        error=d.get("error"),
        logs=[EntradaLog(**x) for x in d.get("logs", [])],
    )


# --------------------------------------------------------------------------- #
# Bitácora
# --------------------------------------------------------------------------- #
def registrar_atencion(r: ResultadoAtencion, conversacion: str | None = None, canal: str = "gui") -> dict:
    a = r.analisis
    return bitacora.registrar({
        "tipo": "atencion", "conversacion": conversacion, "id_ejecucion": r.id, "canal": canal,
        "texto": r.texto, "curp": enmascarar_curp(a.curp) if a.curp else None,
        "ciudadano": a.nombre_ciudadano, "intenciones": a.intenciones,
        "folios": a.folios_mencionados, "folios_autorizados": a.folios_autorizados,
        "folios_vetados": a.folios_vetados, "alertas": [x.to_dict() for x in r.alertas],
        "modo": r.modo_usado, "duracion_s": r.duracion_s, "agentes": r.agentes_participantes,
        "problemas_salida": r.problemas_salida, "bloqueada": r.bloqueada,
    })


def aplicar_decision(
    r: ResultadoAtencion,
    decision: str,
    texto: str,
    justificacion: str = "",
    conversacion: str | None = None,
    df: pd.DataFrame | None = None,
    canal: str = "gui",
) -> dict:
    """Valida y registra la decisión humana. Devuelve el evento guardado."""
    if decision not in DECISIONES:
        raise DecisionInvalida(f"Decisión desconocida: {decision}. Usa {DECISIONES}.")
    texto = (texto or "").strip()
    vetos = [a.codigo for a in r.alertas if a.nivel == "alta"]
    if decision == "aprobada":
        problemas = validar_respuesta(texto, r.analisis, df)
        if problemas:
            raise DecisionInvalida("El texto no pasa el guardrail de salida: " + " ".join(problemas))
        if vetos and not (justificacion or "").strip():
            raise DecisionInvalida("Hay un veto normativo: la aprobación requiere justificación.")
        if texto != r.borrador.strip():
            decision = "aprobada_con_edicion"
    return bitacora.registrar({
        "tipo": "decision", "conversacion": conversacion, "id_ejecucion": r.id, "canal": canal,
        "decision": decision, "editada": texto != r.borrador.strip(),
        "justificacion": justificacion or ("Escalada por el operador" if decision == "rechazada_escalada" else ""),
        "alertas_revisadas": vetos, "folios": r.analisis.folios_mencionados,
        "respuesta_final": texto if decision.startswith("aprobada") else None,
    })
