"""Bitácora de auditoría (JSONL): cada atención y cada decisión humana queda registrada.

La bitácora alimenta los indicadores de la pantalla Resumen y la trazabilidad
multiagente de cada expediente. Las CURP se guardan enmascaradas.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import CONFIG
from .guardrails import enmascarar_texto

_lock = threading.Lock()


def ahora() -> datetime:
    return datetime.now(ZoneInfo(CONFIG.zona_horaria))


def registrar(evento: dict, ruta: Path | None = None) -> dict:
    """Agrega un evento a la bitácora. Devuelve el evento con fecha."""
    ruta = Path(ruta or CONFIG.ruta_bitacora)
    evento = {"fecha": ahora().isoformat(timespec="seconds"), **evento}
    linea = enmascarar_texto(json.dumps(evento, ensure_ascii=False, default=str))
    with _lock:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with ruta.open("a", encoding="utf-8") as f:
            f.write(linea + "\n")
    return evento


def leer(ruta: Path | None = None) -> list[dict]:
    ruta = Path(ruta or CONFIG.ruta_bitacora)
    if not ruta.is_file():
        return []
    eventos = []
    with ruta.open(encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if linea:
                try:
                    eventos.append(json.loads(linea))
                except json.JSONDecodeError:
                    continue
    return eventos


def borrar(ruta: Path | None = None) -> None:
    ruta = Path(ruta or CONFIG.ruta_bitacora)
    with _lock:
        if ruta.is_file():
            ruta.unlink()
