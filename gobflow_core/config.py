"""Configuración central de GobFlow-AI.

Los valores se leen de variables de entorno (archivo ``.env``) para que el
proyecto sea reproducible sin modificar código. Ver ``.env.example``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:  # python-dotenv es opcional en tiempo de ejecución
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
DIR_DATOS = RAIZ_PROYECTO / "data"


def _ruta(var: str, defecto: Path) -> Path:
    valor = os.getenv(var)
    if not valor:
        return defecto
    ruta = Path(valor)
    return ruta if ruta.is_absolute() else RAIZ_PROYECTO / ruta


def _float(var: str, defecto: float) -> float:
    try:
        return float(os.getenv(var, defecto))
    except ValueError:
        return defecto


@dataclass
class Configuracion:
    """Parámetros de ejecución. Se pueden ajustar desde la pantalla Configuración."""

    # "crewai": orquestación real con CrewAI + Ollama.
    # "simulacion": mismo flujo y mismas herramientas, sin LLM (respaldo para la demo).
    # "auto": intenta CrewAI y, si Ollama no responde, usa la simulación y lo avisa.
    modo: str = os.getenv("GOBFLOW_MODO", "auto").lower()
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    modelo: str = os.getenv("GOBFLOW_MODELO", "ollama/llama3.2")
    temperatura: float = _float("GOBFLOW_TEMPERATURA", 0.1)
    umbral_adeudo_alto: float = _float("GOBFLOW_UMBRAL_ADEUDO", 3000.0)
    max_caracteres_solicitud: int = int(_float("GOBFLOW_MAX_CARACTERES", 1000))
    ruta_csv: Path = _ruta("GOBFLOW_CSV", DIR_DATOS / "tramites_gobflow.csv")
    ruta_bitacora: Path = _ruta("GOBFLOW_BITACORA", DIR_DATOS / "bitacora_auditoria.jsonl")
    zona_horaria: str = os.getenv("GOBFLOW_ZONA_HORARIA", "America/Mexico_City")
    # URL de la API FastAPI. Si está vacía, la GUI llama al orquestador en el mismo proceso.
    api_url: str = os.getenv("GOBFLOW_API_URL", "").rstrip("/")


CONFIG = Configuracion()
