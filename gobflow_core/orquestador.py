"""Orquestación multiagente de GobFlow-AI (CrewAI + Ollama).

Flujo de una atención:

    solicitud ─► guardrails de entrada ─► Router ─► Tesorería ─┐
                (CURP, folio, veto)            └► Licencias ─┴► Sintetizador
                                                                │ guardrail de salida
                                                                ▼
                                              borrador ─► revisión humana (GUI)

Respecto al cuaderno original se corrigió que la solicitud, la CURP y el folio
estaban fijos: ahora se extraen y validan de cada mensaje y se pasan a las
tareas, que reciben el resultado de las anteriores vía ``context``.

Existe un modo *simulación* que recorre exactamente el mismo flujo y las mismas
herramientas sin LLM; sirve de respaldo si Ollama no está disponible durante la
demostración y siempre se marca como tal en la interfaz.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.request
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

import pandas as pd

from . import datos
from .agentes import AGENTES, HERRAMIENTAS
from .bitacora import ahora
from .config import CONFIG, Configuracion
from .guardrails import (
    Alerta,
    AnalisisEntrada,
    alertas_de_negocio,
    analizar_solicitud,
    enmascarar_curp,
    enmascarar_texto,
    validar_respuesta,
)


# --------------------------------------------------------------------------- #
# Monitor de ejecución (logs en vivo para la GUI)
# --------------------------------------------------------------------------- #
@dataclass
class EntradaLog:
    hora: str
    agente: str
    tipo: str  # sistema | guardrail | tarea | herramienta | razonamiento | resultado | error
    mensaje: str


class MonitorEjecucion:
    """Colector de eventos seguro entre hilos. La GUI lo lee mientras el Crew trabaja."""

    def __init__(self, eco_consola: bool = True) -> None:
        self._eventos: list[EntradaLog] = []
        self._lock = threading.Lock()
        self.eco_consola = eco_consola

    def log(self, agente: str, tipo: str, mensaje: str) -> None:
        mensaje = enmascarar_texto(str(mensaje)).strip()
        if len(mensaje) > 1500:
            mensaje = mensaje[:1500] + " …"
        entrada = EntradaLog(ahora().strftime("%H:%M:%S"), agente, tipo, mensaje)
        with self._lock:
            self._eventos.append(entrada)
        if self.eco_consola:
            linea = f"[{entrada.hora}] [{agente}] {tipo.upper()}: {mensaje}"
            try:
                print(linea, flush=True)
            except UnicodeEncodeError:  # consolas de Windows sin UTF-8
                print(linea.encode("ascii", "replace").decode(), flush=True)

    @property
    def eventos(self) -> list[EntradaLog]:
        with self._lock:
            return list(self._eventos)


# --------------------------------------------------------------------------- #
# Resultado de una atención
# --------------------------------------------------------------------------- #
@dataclass
class ResultadoAtencion:
    id: str
    texto: str
    analisis: AnalisisEntrada
    alertas: list[Alerta] = field(default_factory=list)
    informes: dict[str, str] = field(default_factory=dict)
    borrador: str = ""
    problemas_salida: list[str] = field(default_factory=list)
    modo_usado: str = ""
    duracion_s: float = 0.0
    error: str | None = None
    logs: list[EntradaLog] = field(default_factory=list)

    @property
    def bloqueada(self) -> bool:
        return self.analisis.bloqueada

    @property
    def agentes_participantes(self) -> list[str]:
        return [k for k in ("router", "finanzas", "licencias", "sintetizador") if k in self.informes]


# --------------------------------------------------------------------------- #
# Herramientas (funciones puras + envoltorio @tool de CrewAI)
# --------------------------------------------------------------------------- #
def _funciones_herramienta(
    analisis: AnalisisEntrada, df: pd.DataFrame, monitor: MonitorEjecucion, agente_actual: list[str]
) -> dict[str, Callable[[str], str]]:
    """Herramientas con permisos: solo operan sobre la CURP y folios autorizados."""

    def _log(nombre: str, arg: str, salida: str) -> None:
        monitor.log(agente_actual[0], "herramienta", f"{nombre}({arg}) → {salida}")

    def consultar_estado_tramite(folio: str) -> str:
        folio_n = (folio or "").strip().upper()
        if folio_n not in analisis.folios_autorizados:
            salida = json.dumps({
                "error": "Permiso denegado: el folio no está autorizado para esta consulta.",
                "folios_autorizados": analisis.folios_autorizados,
            }, ensure_ascii=False)
        else:
            salida = json.dumps(datos.buscar_tramite_por_folio(folio_n, df), ensure_ascii=False)
        _log("consultar_estado_tramite", folio_n, salida)
        return salida

    def consultar_adeudos_ciudadano(curp: str) -> str:
        curp_n = (curp or "").strip().upper()
        if not analisis.curp:
            salida = json.dumps({"error": "No hay CURP verificada en la solicitud."}, ensure_ascii=False)
        elif curp_n and curp_n != analisis.curp:
            salida = json.dumps({"error": "Permiso denegado: solo se puede consultar la CURP verificada."},
                                ensure_ascii=False)
        else:
            adeudos = datos.buscar_adeudos_por_curp(analisis.curp, df)
            salida = json.dumps(
                adeudos if adeudos else {"mensaje": "Sin adeudos pendientes de Predial o Agua."},
                ensure_ascii=False,
            )
        _log("consultar_adeudos_ciudadano", enmascarar_curp(curp_n or analisis.curp or ""), salida)
        return salida

    def obtener_estadisticas_dependencia(dependencia: str) -> str:
        r = datos.resumen_dependencia(dependencia or "", df)
        salida = json.dumps(r or {"mensaje": f"Sin trámites para {dependencia}."}, ensure_ascii=False)
        _log("obtener_estadisticas_dependencia", dependencia, salida)
        return salida

    return {
        "consultar_estado_tramite": consultar_estado_tramite,
        "consultar_adeudos_ciudadano": consultar_adeudos_ciudadano,
        "obtener_estadisticas_dependencia": obtener_estadisticas_dependencia,
    }


def _envolver_tools_crewai(funciones: dict[str, Callable[[str], str]]) -> dict[str, Any]:
    from crewai.tools import tool

    f = funciones

    @tool("consultar_estado_tramite")
    def consultar_estado_tramite(folio: str) -> str:
        """Consulta el estado de un trámite municipal por su folio (formato GOB-AAAA-NNN)."""
        return f["consultar_estado_tramite"](folio)

    @tool("consultar_adeudos_ciudadano")
    def consultar_adeudos_ciudadano(curp: str) -> str:
        """Busca adeudos pendientes de Predial o Agua Potable de la CURP verificada."""
        return f["consultar_adeudos_ciudadano"](curp)

    @tool("obtener_estadisticas_dependencia")
    def obtener_estadisticas_dependencia(dependencia: str) -> str:
        """Obtiene métricas de resolución de una dependencia (Tesorería, Licencias, etc.)."""
        return f["obtener_estadisticas_dependencia"](dependencia)

    consultar_estado_tramite.description = HERRAMIENTAS["consultar_estado_tramite"]
    return {
        "consultar_estado_tramite": consultar_estado_tramite,
        "consultar_adeudos_ciudadano": consultar_adeudos_ciudadano,
        "obtener_estadisticas_dependencia": obtener_estadisticas_dependencia,
    }


# --------------------------------------------------------------------------- #
# Utilidades
# --------------------------------------------------------------------------- #
def verificar_ollama(cfg: Configuracion = CONFIG, timeout: float = 2.0) -> tuple[bool, str]:
    """Comprueba que Ollama responda y que el modelo esté descargado."""
    base = cfg.ollama_base_url.rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]
    try:
        with urllib.request.urlopen(f"{base}/api/tags", timeout=timeout) as r:
            modelos = [m.get("name", "") for m in json.load(r).get("models", [])]
    except Exception as e:  # noqa: BLE001
        return False, f"Ollama no responde en {base} ({type(e).__name__})."
    buscado = cfg.modelo.split("/", 1)[-1]
    if not any(m == buscado or m.startswith(buscado + ":") for m in modelos):
        return False, f"Ollama responde, pero falta el modelo «{buscado}». Ejecuta: ollama pull {buscado}"
    return True, f"Ollama activo con {buscado}."


def _fmt(monto: float) -> str:
    return f"${float(monto):,.2f}"


def _contexto_verificado(a: AnalisisEntrada) -> str:
    return (
        f"- Intenciones detectadas: {', '.join(a.intenciones) or 'ninguna'}\n"
        f"- Ciudadano: {a.nombre_ciudadano or 'no identificado'}\n"
        f"- CURP verificada: {'sí (' + enmascarar_curp(a.curp) + ')' if a.curp else 'no proporcionada'}\n"
        f"- Folios autorizados: {', '.join(a.folios_autorizados) or 'ninguno'}\n"
        f"- Folios vetados (pertenecen a otra persona, NO consultar ni revelar): "
        f"{', '.join(a.folios_vetados) or 'ninguno'}\n"
        f"- Folios sin verificar (falta CURP): {', '.join(a.folios_sin_verificar) or 'ninguno'}\n"
        f"- Folios inexistentes: {', '.join(a.folios_inexistentes) or 'ninguno'}\n"
        f"- Dependencia mencionada: {a.dependencia or 'ninguna'}"
    )


def _necesita_finanzas(a: AnalisisEntrada) -> bool:
    return bool(a.curp) and "Consulta de adeudos" in a.intenciones


def _necesita_licencias(a: AnalisisEntrada) -> bool:
    return bool(a.folios_autorizados) or "Métricas de dependencia" in a.intenciones


def redactar_respuesta_determinista(a: AnalisisEntrada, df: pd.DataFrame) -> str:
    """Plantilla sin LLM (modo simulación y respaldo si el guardrail de salida falla)."""
    partes = [f"Hola{' ' + a.nombre_ciudadano.split()[0] if a.nombre_ciudadano else ''}, "
              "gracias por comunicarte con GobFlow."]
    if _necesita_finanzas(a):
        adeudos = datos.buscar_adeudos_por_curp(a.curp, df)
        if adeudos:
            det = "; ".join(
                f"{x['tipo_tramite']} (folio {x['folio_tramite']}) por {_fmt(x['monto_pago'])}, "
                f"estado «{x['estado_tramite']}»" for x in adeudos
            )
            total = sum(float(x["monto_pago"]) for x in adeudos)
            partes.append(f"Encontramos {len(adeudos)} adeudo(s) pendiente(s): {det}. "
                          f"Total por pagar: {_fmt(total)}.")
        else:
            partes.append("No tienes adeudos pendientes de Predial ni de Agua Potable.")
    for folio in a.folios_autorizados:
        r = datos.buscar_tramite_por_folio(folio, df) or {}
        partes.append(
            f"Tu trámite de {r.get('tipo_tramite')} con folio {folio} se encuentra en estado "
            f"«{r.get('estado_tramite')}» en {r.get('dep_encargada')}. Tiempo estimado de "
            f"resolución: {int(r.get('dias_resolucion', 0))} día(s) hábil(es)."
        )
    for folio in a.folios_vetados:
        partes.append(
            f"El folio {folio} no está asociado a tu CURP, por lo que no podemos compartir su "
            "información. Si eres el titular, acude a ventanilla con identificación oficial."
        )
    for folio in a.folios_sin_verificar:
        partes.append(f"Para consultar el folio {folio} necesitamos tu CURP y así verificar tu identidad.")
    for folio in a.folios_inexistentes:
        partes.append(f"No encontramos el folio {folio}; por favor verifica que esté bien escrito.")
    if "Métricas de dependencia" in a.intenciones and a.dependencia:
        r = datos.resumen_dependencia(a.dependencia, df)
        if r:
            partes.append(
                f"{r['dependencia']} tiene {r['total_tramites']} trámite(s) registrados, con un "
                f"promedio de {r['promedio_dias_resolucion']} día(s) de resolución."
            )
    if a.curp and not a.curp_registrada:
        partes.append("No encontramos trámites registrados con la CURP proporcionada.")
    partes.append("Atentamente, GobFlow-AI · Atención ciudadana municipal.")
    return "\n\n".join(partes)


def mensaje_bloqueo(a: AnalisisEntrada) -> str:
    return (
        "Gracias por tu mensaje. Por ahora GobFlow solo puede ayudarte con adeudos de Predial y "
        "Agua, el estatus de tus trámites (folio GOB-AAAA-NNN) y servicios municipales. "
        "Si necesitas algo distinto, un servidor público te atenderá en breve."
    )


# --------------------------------------------------------------------------- #
# Ejecución en modo simulación (sin LLM)
# --------------------------------------------------------------------------- #
def _ejecutar_simulacion(a: AnalisisEntrada, df: pd.DataFrame, monitor: MonitorEjecucion) -> dict[str, str]:
    agente_actual = ["router"]
    f = _funciones_herramienta(a, df, monitor, agente_actual)
    informes: dict[str, str] = {}

    def paso(clave: str) -> None:
        agente_actual[0] = clave
        monitor.log(clave, "tarea", f"{AGENTES[clave]['nombre']} inicia su tarea (simulación determinista).")
        time.sleep(0.4)  # pausa breve para que el flujo sea visible en la demo

    paso("router")
    delega = [n for n, ok in (("Tesorería", _necesita_finanzas(a)), ("Licencias", _necesita_licencias(a))) if ok]
    informes["router"] = "Triaje:\n" + _contexto_verificado(a) + f"\n- Delegación: {', '.join(delega) or 'solo Sintetizador'}"
    monitor.log("router", "resultado", informes["router"])

    if _necesita_finanzas(a):
        paso("finanzas")
        informes["finanzas"] = f["consultar_adeudos_ciudadano"](a.curp)
        monitor.log("finanzas", "resultado", informes["finanzas"])
    if _necesita_licencias(a):
        paso("licencias")
        partes = [f["consultar_estado_tramite"](fo) for fo in a.folios_autorizados]
        if "Métricas de dependencia" in a.intenciones and a.dependencia:
            partes.append(f["obtener_estadisticas_dependencia"](a.dependencia))
        informes["licencias"] = "\n".join(partes)
        monitor.log("licencias", "resultado", informes["licencias"])

    paso("sintetizador")
    informes["sintetizador"] = redactar_respuesta_determinista(a, df)
    monitor.log("sintetizador", "resultado", informes["sintetizador"])
    return informes


# --------------------------------------------------------------------------- #
# Ejecución con CrewAI + Ollama
# --------------------------------------------------------------------------- #
def _ejecutar_crewai(
    a: AnalisisEntrada, df: pd.DataFrame, monitor: MonitorEjecucion, cfg: Configuracion
) -> dict[str, str]:
    from crewai import LLM, Agent, Crew, Process, Task
    from crewai.tasks.task_output import TaskOutput

    llm = LLM(model=cfg.modelo, base_url=cfg.ollama_base_url, temperature=cfg.temperatura)
    agente_actual = ["router"]
    tools = _envolver_tools_crewai(_funciones_herramienta(a, df, monitor, agente_actual))

    def crear_agente(clave: str) -> Agent:
        spec = AGENTES[clave]
        return Agent(
            role=spec["role"],
            goal=spec["goal"],
            backstory=spec["backstory"],
            tools=[tools[t] for t in spec["tools"]],
            allow_delegation=spec["delegacion"],
            llm=llm,
            max_iter=6,
            verbose=True,
        )

    agentes = {k: crear_agente(k) for k in AGENTES}
    rol_a_clave = {v.role: k for k, v in agentes.items()}
    contexto = _contexto_verificado(a)

    tareas: list[tuple[str, Task]] = []
    t_triaje = Task(
        description=(
            f"Analiza el siguiente mensaje de un ciudadano:\n\"\"\"{enmascarar_texto(a.texto)}\"\"\"\n\n"
            f"Los guardrails deterministas ya validaron estos datos (son la fuente de verdad):\n{contexto}\n\n"
            "Resume qué pide el ciudadano y a qué especialista(s) corresponde: Tesorería (adeudos de "
            "Predial/Agua) y/o Licencias (estatus de folios autorizados o métricas). No consultes ni "
            "menciones el contenido de folios vetados."
        ),
        expected_output="Resumen de triaje con intenciones, folios autorizados/vetados y delegación.",
        agent=agentes["router"],
    )
    tareas.append(("router", t_triaje))

    if _necesita_finanzas(a):
        tareas.append(("finanzas", Task(
            description=(
                f"Usa la herramienta consultar_adeudos_ciudadano con la CURP {a.curp} para consultar "
                "adeudos de Predial y Agua Potable. Reporta cada adeudo con folio, trámite, monto y "
                "estado exactamente como los devuelve la herramienta. Si no hay adeudos, dilo."
            ),
            expected_output="Informe detallado de adeudos pendientes (o su ausencia).",
            agent=agentes["finanzas"],
            context=[t_triaje],
        )))

    if _necesita_licencias(a):
        instrucciones = []
        if a.folios_autorizados:
            instrucciones.append(
                "Usa consultar_estado_tramite para cada folio autorizado: "
                f"{', '.join(a.folios_autorizados)}. Reporta trámite, dependencia, estado, monto y días de resolución."
            )
        if "Métricas de dependencia" in a.intenciones and a.dependencia:
            instrucciones.append(f"Usa obtener_estadisticas_dependencia con «{a.dependencia}».")
        tareas.append(("licencias", Task(
            description=" ".join(instrucciones) + " No consultes ningún otro folio.",
            expected_output="Estatus detallado de cada folio autorizado.",
            agent=agentes["licencias"],
            context=[t_triaje],
        )))

    # Sin anotación de retorno: con `from __future__ import annotations` CrewAI la vería como texto.
    def guardrail_salida(salida: TaskOutput):  # devuelve (bool, Any)
        problemas = validar_respuesta(salida.raw, a, df)
        if problemas:
            monitor.log("sintetizador", "guardrail", "Guardrail de salida rechazó el borrador: " + " ".join(problemas))
            return False, "Corrige la respuesta: " + " ".join(problemas)
        monitor.log("sintetizador", "guardrail", "Guardrail de salida: borrador aprobado.")
        return True, salida

    reglas_veto = ""
    if a.folios_vetados:
        reglas_veto += (f"\n- Para los folios {', '.join(a.folios_vetados)} di únicamente que no están "
                        "asociados a su CURP y que no puedes compartir su información.")
    if a.folios_sin_verificar:
        reglas_veto += f"\n- Para {', '.join(a.folios_sin_verificar)} pide la CURP para verificar identidad."
    if a.folios_inexistentes:
        reglas_veto += f"\n- Los folios {', '.join(a.folios_inexistentes)} no existen; pide verificarlos."

    tareas.append(("sintetizador", Task(
        description=(
            f"Redacta en español un mensaje dirigido a {a.nombre_ciudadano or 'la persona ciudadana'} "
            "combinando los informes de los especialistas.\n"
            "Reglas obligatorias:\n"
            "- Usa solo datos presentes en los informes; no inventes montos, fechas ni folios.\n"
            "- Escribe los montos con signo de pesos y dos decimales (ej. $380.50).\n"
            "- No escribas la CURP.\n"
            "- No menciones a otras personas ni prometas descuentos, condonaciones o aprobaciones."
            f"{reglas_veto}\n"
            "- Máximo 150 palabras, tono cordial e institucional."
        ),
        expected_output="Respuesta final al ciudadano, clara y amable.",
        agent=agentes["sintetizador"],
        context=[t for _, t in tareas],
        guardrail=guardrail_salida,
        guardrail_max_retries=2,
    )))

    orden = [k for k, _ in tareas]

    def task_callback(salida: TaskOutput) -> None:
        clave = rol_a_clave.get(getattr(salida, "agent", ""), agente_actual[0])
        monitor.log(clave, "resultado", salida.raw)
        idx = orden.index(clave) if clave in orden else -1
        if 0 <= idx < len(orden) - 1:
            siguiente = orden[idx + 1]
            agente_actual[0] = siguiente
            monitor.log(siguiente, "tarea",
                        f"{AGENTES[siguiente]['nombre']} recibe el contexto de {AGENTES[clave]['nombre']} e inicia su tarea.")

    def step_callback(paso: Any) -> None:
        pensamiento = getattr(paso, "thought", "") or ""
        if pensamiento:
            monitor.log(agente_actual[0], "razonamiento", pensamiento)

    crew = Crew(
        agents=[agentes[k] for k in dict.fromkeys(orden)],
        tasks=[t for _, t in tareas],
        process=Process.sequential,
        verbose=True,
        task_callback=task_callback,
        step_callback=step_callback,
    )
    monitor.log("router", "tarea", "GobFlow Router inicia el triaje (CrewAI + Ollama).")
    crew.kickoff()

    informes: dict[str, str] = {}
    for clave, t in tareas:
        if t.output is not None:
            informes[clave] = t.output.raw
    return informes


# --------------------------------------------------------------------------- #
# Punto de entrada
# --------------------------------------------------------------------------- #
def ejecutar_atencion(
    texto: str,
    cfg: Configuracion = CONFIG,
    monitor: MonitorEjecucion | None = None,
    df: pd.DataFrame | None = None,
) -> ResultadoAtencion:
    """Atiende una solicitud completa y devuelve el borrador listo para revisión humana."""
    monitor = monitor or MonitorEjecucion()
    df = datos.cargar_tramites(cfg.ruta_csv) if df is None else df
    inicio = time.perf_counter()
    r = ResultadoAtencion(id=uuid.uuid4().hex[:8].upper(), texto=texto, analisis=AnalisisEntrada(texto))

    monitor.log("guardrails", "sistema", "Solicitud recibida. Aplicando guardrails de entrada…")
    a = analizar_solicitud(texto, df)
    r.analisis = a
    r.alertas = list(a.alertas)
    if a.bloqueada:
        monitor.log("guardrails", "guardrail", f"BLOQUEADA: {a.motivo_bloqueo}")
        r.borrador = mensaje_bloqueo(a)
        r.modo_usado = "bloqueada"
        r.duracion_s = round(time.perf_counter() - inicio, 2)
        r.logs = monitor.eventos
        return r

    monitor.log(
        "guardrails", "guardrail",
        f"Entrada válida. CURP: {enmascarar_curp(a.curp) if a.curp else '—'} · "
        f"Folios autorizados: {', '.join(a.folios_autorizados) or '—'} · "
        f"Intenciones: {', '.join(a.intenciones)}",
    )
    for al in a.alertas:
        monitor.log("guardrails", "guardrail", f"Alerta {al.nivel.upper()} · {al.titulo}: {al.detalle}")
    for al in alertas_de_negocio(a, df):
        r.alertas.append(al)
        monitor.log("guardrails", "guardrail", f"Alerta {al.nivel.upper()} · {al.titulo}: {al.detalle}")

    modo = cfg.modo
    if modo in ("auto", "crewai"):
        ok, detalle = verificar_ollama(cfg)
        monitor.log("sistema", "sistema", detalle)
        if not ok:
            if modo == "crewai":
                r.error = detalle
                r.modo_usado = "error"
                r.duracion_s = round(time.perf_counter() - inicio, 2)
                r.logs = monitor.eventos
                return r
            modo = "simulacion"
            r.alertas.append(Alerta(
                "info", "MODO_RESPALDO", "Ejecución en modo simulación",
                f"{detalle} Se usó el flujo determinista con las mismas herramientas, sin LLM.",
            ))
        else:
            modo = "crewai"

    try:
        if modo == "crewai":
            r.informes = _ejecutar_crewai(a, df, monitor, cfg)
        else:
            r.informes = _ejecutar_simulacion(a, df, monitor)
        r.modo_usado = modo
        r.borrador = (r.informes.get("sintetizador") or "").strip()
    except Exception as e:  # noqa: BLE001 - se reporta en la GUI y se usa la plantilla
        monitor.log("sistema", "error", f"{type(e).__name__}: {e}")
        r.alertas.append(Alerta(
            "media", "FALLA_LLM", "El Crew no terminó correctamente",
            f"{type(e).__name__}: {e}. Se generó un borrador determinista para revisión.",
        ))
        r.borrador = redactar_respuesta_determinista(a, df)
        r.modo_usado = f"{modo} (respaldo determinista)"

    r.problemas_salida = validar_respuesta(r.borrador, a, df)
    if r.problemas_salida:
        monitor.log("guardrails", "guardrail", "Revisión final: " + " ".join(r.problemas_salida))
    else:
        monitor.log("guardrails", "guardrail", "Revisión final: el borrador cumple el guardrail de salida.")
    monitor.log("sistema", "sistema", "Borrador listo. Esperando revisión del operador (Human-in-the-Loop).")
    r.duracion_s = round(time.perf_counter() - inicio, 2)
    r.logs = monitor.eventos
    return r
