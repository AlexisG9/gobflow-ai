"""Ejecuta una atención completa desde la terminal (consola de supervisión).

Uso:
    python scripts/demo_consola.py                       # caso del cuaderno
    python scripts/demo_consola.py "Mi CURP es ... "     # solicitud propia
    GOBFLOW_MODO=simulacion python scripts/demo_consola.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gobflow_core.config import CONFIG  # noqa: E402
from gobflow_core.orquestador import MonitorEjecucion, ejecutar_atencion  # noqa: E402

CASO_CUADERNO = (
    "Hola, me llamo Frida Arizmendi (CURP: ARMF020315MMDFRR02). Quiero saber si tengo algún adeudo "
    "pendiente de agua o predial y también consultar en qué estatus va mi trámite con folio GOB-2026-003."
)

if __name__ == "__main__":
    texto = " ".join(sys.argv[1:]) or CASO_CUADERNO
    print(f"--- INICIANDO ORQUESTACIÓN MULTIAGENTE GOBFLOW-AI (modo {CONFIG.modo}) ---")
    r = ejecutar_atencion(texto, CONFIG, MonitorEjecucion(eco_consola=True))
    print("\n=================== ALERTAS ===================")
    for a in r.alertas:
        print(f"[{a.nivel.upper()}] {a.titulo}: {a.detalle}")
    print("\n========= BORRADOR (requiere aprobación humana) =========")
    print(r.borrador or r.error)
    print(f"\nModo: {r.modo_usado} · Duración: {r.duracion_s}s · Guardrail de salida: "
          f"{'OK' if not r.problemas_salida else r.problemas_salida}")
