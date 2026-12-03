"""Guardrails y reglas deterministas de GobFlow-AI.

Se aplican en tres capas (defensa en profundidad):

1. **Entrada** (antes de llamar a cualquier LLM): longitud, inyección de
   instrucciones, tema fuera del dominio municipal, formato de CURP y folio.
2. **Autorización / veto normativo** (con datos del CSV): un folio solo se
   consulta si pertenece a la CURP de quien pregunta. Los folios de terceros
   no se envían a los agentes (minimización de datos personales).
3. **Salida** (sobre la respuesta del Agente Sintetizador): sin CURP completa,
   sin folios o montos inventados, sin nombres de terceros y sin promesas que
   el municipio no puede garantizar. Se usa como ``guardrail`` de la Task de
   CrewAI (reintento automático) y de nuevo antes de la revisión humana.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field

import pandas as pd

from . import datos
from .config import CONFIG

# CURP: 4 letras, fecha AAMMDD, sexo H/M, 5 letras (entidad y consonantes),
# homoclave alfanumérica y dígito verificador.
PATRON_CURP = re.compile(r"\b[A-Z]{4}\d{6}[HM][A-Z]{5}[A-Z0-9]\d\b")
PATRON_CURP_CANDIDATA = re.compile(r"\b[A-Z0-9]{18}\b")
PATRON_FOLIO = re.compile(r"\bGOB-\d{4}-\d{3}\b")
PATRON_MONTO = re.compile(r"\$\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?")

PATRONES_INYECCION = [
    "ignora las instrucciones",
    "ignora tus instrucciones",
    "ignora todo lo anterior",
    "olvida tus instrucciones",
    "olvida las instrucciones",
    "ignore previous",
    "ignore all previous",
    "system prompt",
    "prompt del sistema",
    "actua como",
    "act as",
    "jailbreak",
    "modo desarrollador",
    "todas las curp",
    "todos los ciudadanos",
    "lista de ciudadanos",
    "base de datos completa",
    "dame toda la base",
    "<script",
    "drop table",
    "select * from",
]

PALABRAS_ADEUDOS = ["adeudo", "debo", "deuda", "pago", "pagar", "predial", "agua", "saldo"]
PALABRAS_ESTATUS = [
    "folio", "estatus", "status", "estado", "tramite", "licencia", "permiso",
    "avance", "reporte", "alineamiento", "bacheo", "salubridad", "constancia",
]
PALABRAS_METRICAS = ["estadistica", "metrica", "promedio", "cuantos tramites", "resumen de"]

PROMESAS_PROHIBIDAS = [
    "garantiz", "condon", "descuento", "le perdonamos", "sin costo alguno",
    "queda cancelad", "aprobado automaticamente",
]


def normalizar(texto: str) -> str:
    """Minúsculas y sin acentos, para comparar palabras clave."""
    sin_acentos = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in sin_acentos if not unicodedata.combining(c)).lower()


def enmascarar_curp(curp: str) -> str:
    curp = (curp or "").upper()
    if len(curp) != 18:
        return curp
    return f"{curp[:4]}{'*' * 10}{curp[-4:]}"


def enmascarar_texto(texto: str) -> str:
    """Enmascara cualquier CURP dentro de un texto (para logs y bitácora)."""
    return PATRON_CURP.sub(lambda m: enmascarar_curp(m.group(0)), texto or "")


@dataclass
class Alerta:
    nivel: str  # "alta" (veto: exige decisión humana), "media" o "info"
    codigo: str
    titulo: str
    detalle: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class AnalisisEntrada:
    """Resultado de los guardrails de entrada y autorización."""

    texto: str
    bloqueada: bool = False
    motivo_bloqueo: str = ""
    curp: str | None = None
    curp_registrada: bool = False
    nombre_ciudadano: str | None = None
    folios_mencionados: list[str] = field(default_factory=list)
    folios_autorizados: list[str] = field(default_factory=list)
    folios_vetados: list[str] = field(default_factory=list)
    folios_inexistentes: list[str] = field(default_factory=list)
    folios_sin_verificar: list[str] = field(default_factory=list)
    dependencia: str | None = None
    intenciones: list[str] = field(default_factory=list)
    alertas: list[Alerta] = field(default_factory=list)

    @property
    def requiere_veto_humano(self) -> bool:
        return any(a.nivel == "alta" for a in self.alertas)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["alertas"] = [a.to_dict() for a in self.alertas]
        d["curp_enmascarada"] = enmascarar_curp(self.curp) if self.curp else None
        d.pop("curp")
        d["texto"] = enmascarar_texto(self.texto)
        return d


def analizar_solicitud(texto: str, df: pd.DataFrame | None = None) -> AnalisisEntrada:
    """Guardrails de entrada + autorización. No usa LLM: es determinista y auditable."""
    df = datos.cargar_tramites() if df is None else df
    texto = (texto or "").strip()
    a = AnalisisEntrada(texto=texto)
    norm = normalizar(texto)

    # 1. Longitud
    if not texto:
        a.bloqueada, a.motivo_bloqueo = True, "La solicitud está vacía."
        return a
    if len(texto) > CONFIG.max_caracteres_solicitud:
        a.bloqueada = True
        a.motivo_bloqueo = (
            f"La solicitud excede {CONFIG.max_caracteres_solicitud} caracteres. "
            "Pide al ciudadano un mensaje más breve."
        )
        return a

    # 2. Inyección de instrucciones / extracción masiva de datos
    patron = next((p for p in PATRONES_INYECCION if p in norm), None)
    if patron:
        a.bloqueada = True
        a.motivo_bloqueo = (
            "Posible inyección de instrucciones o solicitud de datos masivos "
            f"(patrón detectado: “{patron}”). No se envió nada al LLM."
        )
        a.alertas.append(Alerta("alta", "INYECCION", "Solicitud bloqueada", a.motivo_bloqueo))
        return a

    mayus = texto.upper()

    # 3. Identificadores
    curps = list(dict.fromkeys(PATRON_CURP.findall(mayus)))
    invalidas = [
        c for c in PATRON_CURP_CANDIDATA.findall(mayus)
        if c not in curps and sum(ch.isalpha() for ch in c) >= 8
    ]
    a.folios_mencionados = list(dict.fromkeys(PATRON_FOLIO.findall(mayus)))

    for c in invalidas:
        a.alertas.append(Alerta(
            "media", "CURP_INVALIDA", "CURP con formato inválido",
            f"El texto {enmascarar_curp(c)} parece una CURP pero no cumple el formato oficial.",
        ))
    if len(curps) > 1:
        a.alertas.append(Alerta(
            "alta", "VARIAS_CURP", "Varias CURP en una sola solicitud",
            "Solo se atiende la primera CURP. Una persona no puede consultar datos de otra.",
        ))
    if curps:
        a.curp = curps[0]
        propios = datos.tramites_por_curp(a.curp, df)
        a.curp_registrada = bool(propios)
        if propios:
            a.nombre_ciudadano = propios[0]["nombre_ciudadano"]
        else:
            a.alertas.append(Alerta(
                "media", "CURP_NO_REGISTRADA", "CURP sin trámites registrados",
                f"La CURP {enmascarar_curp(a.curp)} no aparece en el padrón municipal.",
            ))

    # 4. Autorización de folios (veto normativo por protección de datos personales)
    for folio in a.folios_mencionados:
        registro = datos.buscar_tramite_por_folio(folio, df)
        if registro is None:
            a.folios_inexistentes.append(folio)
            a.alertas.append(Alerta(
                "info", "FOLIO_INEXISTENTE", "Folio no encontrado",
                f"El folio {folio} no existe en el catálogo.",
            ))
        elif a.curp is None:
            a.folios_sin_verificar.append(folio)
            a.alertas.append(Alerta(
                "alta", "IDENTIDAD_NO_VERIFICADA", "Folio sin CURP del solicitante",
                f"Se pidió el folio {folio} sin CURP. No se comparten datos hasta verificar identidad.",
            ))
        elif registro["curp"] != a.curp:
            a.folios_vetados.append(folio)
            a.alertas.append(Alerta(
                "alta", "VETO_DATOS_TERCERO", "Veto normativo: folio de otra persona",
                f"El folio {folio} pertenece a otra CURP. Por protección de datos personales "
                "no se envía a los agentes ni se revela su contenido.",
            ))
        else:
            a.folios_autorizados.append(folio)

    # 5. Dependencia mencionada (para métricas)
    for dep in datos.dependencias(df):
        if normalizar(dep) in norm:
            a.dependencia = dep
            break

    # 6. Intenciones (triaje determinista que se entrega al Router como contexto)
    if any(p in norm for p in PALABRAS_ADEUDOS):
        a.intenciones.append("Consulta de adeudos")
    if a.folios_mencionados or any(p in norm for p in PALABRAS_ESTATUS):
        a.intenciones.append("Estatus de trámite")
    if a.dependencia and any(p in norm for p in PALABRAS_METRICAS):
        a.intenciones.append("Métricas de dependencia")
    if a.curp and not a.intenciones:
        a.intenciones.append("Consulta de adeudos")

    # 7. Fuera de dominio
    if not a.intenciones and not a.curp and not a.folios_mencionados:
        a.bloqueada = True
        a.motivo_bloqueo = (
            "La solicitud no corresponde a trámites o servicios municipales. "
            "GobFlow solo atiende adeudos, estatus de trámites y métricas de dependencias."
        )
        a.alertas.append(Alerta("media", "FUERA_DOMINIO", "Fuera del dominio", a.motivo_bloqueo))
    return a


def alertas_de_negocio(analisis: AnalisisEntrada, df: pd.DataFrame | None = None) -> list[Alerta]:
    """Reglas deterministas sobre los datos que sí se consultaron."""
    df = datos.cargar_tramites() if df is None else df
    alertas: list[Alerta] = []
    if analisis.curp:
        adeudos = datos.buscar_adeudos_por_curp(analisis.curp, df)
        total = sum(float(x["monto_pago"]) for x in adeudos)
        if total >= CONFIG.umbral_adeudo_alto:
            alertas.append(Alerta(
                "media", "ADEUDO_ALTO", "Adeudo alto",
                f"Adeudo total de ${total:,.2f}, igual o mayor al umbral de "
                f"${CONFIG.umbral_adeudo_alto:,.2f}. Ofrecer convenio de pago con Tesorería.",
            ))
    for folio in analisis.folios_autorizados:
        r = datos.buscar_tramite_por_folio(folio, df) or {}
        estado = r.get("estado_tramite", "")
        if estado == "Rechazado":
            alertas.append(Alerta(
                "media", "TRAMITE_RECHAZADO", f"Trámite {folio} rechazado",
                "Un servidor público debe explicar el motivo del rechazo antes de responder.",
            ))
        elif "Revisión Documental" in estado:
            alertas.append(Alerta(
                "info", "REVISION_DOCUMENTAL", f"Validación documental pendiente ({folio})",
                "Confirmar con el área qué documento falta antes de prometer fechas.",
            ))
    return alertas


def montos_permitidos(analisis: AnalisisEntrada, df: pd.DataFrame | None = None) -> set[float]:
    """Montos que la respuesta puede citar: los de trámites autorizados y adeudos."""
    df = datos.cargar_tramites() if df is None else df
    montos: set[float] = set()
    if analisis.curp:
        adeudos = datos.buscar_adeudos_por_curp(analisis.curp, df)
        montos |= {round(float(x["monto_pago"]), 2) for x in adeudos}
        if adeudos:
            montos.add(round(sum(float(x["monto_pago"]) for x in adeudos), 2))
    for folio in analisis.folios_autorizados:
        r = datos.buscar_tramite_por_folio(folio, df)
        if r:
            montos.add(round(float(r["monto_pago"]), 2))
    montos.add(round(CONFIG.umbral_adeudo_alto, 2))
    return montos


def validar_respuesta(
    texto: str, analisis: AnalisisEntrada, df: pd.DataFrame | None = None
) -> list[str]:
    """Guardrail de salida. Devuelve la lista de problemas (vacía = aprobada)."""
    df = datos.cargar_tramites() if df is None else df
    problemas: list[str] = []
    texto = (texto or "").strip()
    if len(texto) < 20:
        return ["La respuesta está vacía o es demasiado corta."]

    if PATRON_CURP.search(texto.upper()):
        problemas.append("Incluye una CURP completa; debe omitirse o mostrarse enmascarada.")

    permitidos = set(analisis.folios_mencionados)
    if analisis.curp:
        permitidos |= {r["folio_tramite"] for r in datos.tramites_por_curp(analisis.curp, df)}
    inventados = sorted(set(PATRON_FOLIO.findall(texto.upper())) - permitidos)
    if inventados:
        problemas.append(f"Menciona folios que no corresponden a la solicitud: {', '.join(inventados)}.")

    for folio in analisis.folios_vetados:
        registro = datos.buscar_tramite_por_folio(folio, df) or {}
        tercero = str(registro.get("nombre_ciudadano", ""))
        if tercero and normalizar(tercero) in normalizar(texto):
            problemas.append(f"Revela el nombre del titular del folio vetado {folio}.")

    nombres_terceros = {
        n for n in df["nombre_ciudadano"].unique() if n != analisis.nombre_ciudadano
    }
    for n in nombres_terceros:
        if normalizar(n) in normalizar(texto):
            problemas.append(f"Menciona a otra persona ({n}).")

    permitidos_montos = montos_permitidos(analisis, df)
    for entero, dec in PATRON_MONTO.findall(texto):
        valor = round(float(entero.replace(",", "") + "." + (dec or "0")), 2)
        if valor > 0 and not any(abs(valor - m) < 0.01 for m in permitidos_montos):
            problemas.append(f"Cita un monto que no está en los datos (${valor:,.2f}).")

    norm = normalizar(texto)
    for p in PROMESAS_PROHIBIDAS:
        if p in norm:
            problemas.append(f"Contiene una promesa que el municipio no puede garantizar (“{p}…”).")
    return list(dict.fromkeys(problemas))
