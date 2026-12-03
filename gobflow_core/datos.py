"""Capa de datos: consultas pandas sobre el catálogo sintético ``tramites_gobflow.csv``.

Son las mismas tres consultas del cuaderno original (folio, adeudos por CURP y
resumen por dependencia), ahora parametrizadas por ruta y con resultados
estructurados (``dict``/``list``) para que la GUI y los guardrails puedan
reutilizarlos sin volver a interpretar texto.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .config import CONFIG

COLUMNAS = [
    "folio_tramite",
    "curp",
    "nombre_ciudadano",
    "tipo_tramite",
    "dep_encargada",
    "estado_tramite",
    "monto_pago",
    "dias_resolucion",
]

ESTADOS_ADEUDO = ["Pendiente de Pago", "Adeudo Pendiente"]
ESTADOS_CONCLUIDOS = ["Pagado", "Aprobado"]


def cargar_tramites(ruta: Path | None = None) -> pd.DataFrame:
    """Lee el CSV y valida que tenga las columnas esperadas."""
    ruta = Path(ruta or CONFIG.ruta_csv)
    df = pd.read_csv(ruta, dtype={"folio_tramite": str, "curp": str})
    faltantes = [c for c in COLUMNAS if c not in df.columns]
    if faltantes:
        raise ValueError(f"El CSV no tiene las columnas requeridas: {faltantes}")
    df["folio_tramite"] = df["folio_tramite"].str.strip().str.upper()
    df["curp"] = df["curp"].str.strip().str.upper()
    return df


def buscar_tramite_por_folio(folio: str, df: pd.DataFrame | None = None) -> dict | None:
    df = cargar_tramites() if df is None else df
    res = df[df["folio_tramite"] == folio.strip().upper()]
    if res.empty:
        return None
    return res.to_dict(orient="records")[0]


def tramites_por_curp(curp: str, df: pd.DataFrame | None = None) -> list[dict]:
    df = cargar_tramites() if df is None else df
    return df[df["curp"] == curp.strip().upper()].to_dict(orient="records")


def buscar_adeudos_por_curp(curp: str, df: pd.DataFrame | None = None) -> list[dict]:
    df = cargar_tramites() if df is None else df
    res = df[(df["curp"] == curp.strip().upper()) & (df["estado_tramite"].isin(ESTADOS_ADEUDO))]
    return res[["folio_tramite", "tipo_tramite", "monto_pago", "estado_tramite"]].to_dict(
        orient="records"
    )


def resumen_dependencia(dependencia: str, df: pd.DataFrame | None = None) -> dict | None:
    df = cargar_tramites() if df is None else df
    res = df[df["dep_encargada"].str.lower() == dependencia.strip().lower()]
    if res.empty:
        return None
    return {
        "dependencia": res["dep_encargada"].iloc[0],
        "total_tramites": int(len(res)),
        "estados": {k: int(v) for k, v in res["estado_tramite"].value_counts().items()},
        "promedio_dias_resolucion": round(float(res["dias_resolucion"].mean()), 2),
    }


def dependencias(df: pd.DataFrame | None = None) -> list[str]:
    df = cargar_tramites() if df is None else df
    return sorted(df["dep_encargada"].dropna().unique().tolist())
