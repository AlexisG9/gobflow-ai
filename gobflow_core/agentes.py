"""Especificación formal de los agentes, herramientas y tareas de GobFlow-AI.

Esta información se usa en dos lugares: para construir el Crew de CrewAI
(``orquestador.py``) y para mostrarla en la pantalla *Agentes IA* de la GUI,
de modo que la documentación y el código no se desincronicen.
"""

from __future__ import annotations

AGENTES = {
    "router": {
        "nombre": "GobFlow Router",
        "subtitulo": "Clasificación y triaje",
        "icono": "✦",
        "role": "Agente Orquestador y Triaje Ciudadano (GobFlow-Router)",
        "goal": (
            "Analizar la solicitud del ciudadano, descomponer peticiones compuestas e "
            "identificar qué especialistas deben intervenir."
        ),
        "backstory": (
            "Eres el punto de entrada principal del chatbot municipal GobFlow-AI. Recibes los "
            "identificadores ya validados por los guardrails de entrada y nunca solicitas ni "
            "revelas datos de personas distintas a quien pregunta."
        ),
        "tools": [],
        "delegacion": False,
    },
    "finanzas": {
        "nombre": "Tesorería",
        "subtitulo": "Predial y agua potable",
        "icono": "$",
        "role": "Especialista en Tesorería y Contribuciones",
        "goal": "Consultar y verificar adeudos de Predial y Agua Potable del ciudadano verificado.",
        "backstory": (
            "Eres un servidor público experto en Tesorería Municipal. Solo informas montos que "
            "devuelven tus herramientas; nunca ofreces descuentos ni condonaciones."
        ),
        "tools": ["consultar_adeudos_ciudadano", "consultar_estado_tramite"],
        "delegacion": False,
    },
    "licencias": {
        "nombre": "Licencias",
        "subtitulo": "Permisos y servicios",
        "icono": "▤",
        "role": "Especialista en Licencias, Permisos y Servicios Urbanos",
        "goal": (
            "Verificar el estatus de licencias de funcionamiento, permisos, alineamientos y "
            "reportes de servicios urbanos autorizados para el ciudadano."
        ),
        "backstory": (
            "Eres el encargado de Desarrollo Urbano, Licencias y Servicios Públicos. Consultas "
            "únicamente los folios que el guardrail de autorización te entrega."
        ),
        "tools": ["consultar_estado_tramite", "obtener_estadisticas_dependencia"],
        "delegacion": False,
    },
    "sintetizador": {
        "nombre": "Sintetizador",
        "subtitulo": "Respuesta ciudadana",
        "icono": "◯",
        "role": "Especialista en Respuesta y Atención al Ciudadano",
        "goal": "Redactar una respuesta unificada, clara y oficial combinando los informes.",
        "backstory": (
            "Eres la voz de cara al ciudadano de GobFlow-AI. Escribes en español claro y cordial, "
            "sin inventar datos. Tu borrador siempre lo revisa un servidor público antes de enviarse."
        ),
        "tools": [],
        "delegacion": False,
    },
}

HERRAMIENTAS = {
    "consultar_estado_tramite": (
        "Consulta un folio en el catálogo municipal. Solo responde folios autorizados "
        "(que pertenecen a la CURP verificada)."
    ),
    "consultar_adeudos_ciudadano": (
        "Lista adeudos de Predial y Agua (estados Pendiente de Pago / Adeudo Pendiente) de la "
        "CURP verificada. Cualquier otra CURP es rechazada."
    ),
    "obtener_estadisticas_dependencia": (
        "Métricas de una dependencia: total de trámites, conteo por estado y días promedio de "
        "resolución."
    ),
}

TAREAS = [
    {
        "clave": "triaje",
        "agente": "router",
        "description": "Analiza la solicitud con los identificadores validados y define qué especialista interviene.",
        "expected_output": "Resumen de triaje: intenciones, CURP enmascarada, folios autorizados/vetados y delegación.",
        "context": [],
        "condicion": "Siempre",
    },
    {
        "clave": "finanzas",
        "agente": "finanzas",
        "description": "Usa la CURP verificada para consultar adeudos de Predial y Agua.",
        "expected_output": "Informe con cada adeudo (folio, trámite, monto, estado) o la ausencia de adeudos.",
        "context": ["triaje"],
        "condicion": "Hay CURP verificada e intención de adeudos",
    },
    {
        "clave": "licencias",
        "agente": "licencias",
        "description": "Revisa el estatus de los folios autorizados y, si se pide, las métricas de la dependencia.",
        "expected_output": "Estatus detallado de cada folio autorizado (trámite, dependencia, estado, días).",
        "context": ["triaje"],
        "condicion": "Hay folios autorizados o se piden métricas",
    },
    {
        "clave": "respuesta",
        "agente": "sintetizador",
        "description": "Genera el borrador de respuesta unificada para el ciudadano.",
        "expected_output": "Mensaje final cordial en español, sin CURP completa ni datos de terceros.",
        "context": ["triaje", "finanzas", "licencias"],
        "condicion": "Siempre · guardrail de salida con hasta 2 reintentos",
    },
]

PEAS = {
    "Desempeño (P)": [
        "Respuestas sin datos inventados (0 violaciones del guardrail de salida tras revisión).",
        "0 filtraciones de datos de terceros (vetos aplicados / folios ajenos solicitados).",
        "% de borradores aprobados sin edición por el operador.",
        "Tiempo de orquestación por solicitud (segundos).",
    ],
    "Entorno (E)": [
        "Mensajes de ciudadanos en lenguaje natural (una o varias intenciones).",
        "Catálogo municipal de trámites (CSV sintético: Tesorería, Licencias, Desarrollo Urbano, Servicios Urbanos).",
        "Operador municipal que supervisa (Human-in-the-Loop).",
    ],
    "Actuadores (A)": [
        "Borrador de respuesta al ciudadano.",
        "Alertas de veto normativo y de negocio para el operador.",
        "Registro en la bitácora de auditoría.",
    ],
    "Sensores (S)": [
        "Texto de la solicitud (CURP y folio extraídos con expresiones regulares).",
        "Herramientas de consulta pandas sobre el CSV.",
        "Decisiones y ediciones del operador.",
    ],
}

PROPIEDADES_ENTORNO = {
    "Observabilidad": "Parcial: el sistema solo ve lo que el ciudadano escribe y lo que hay en el catálogo.",
    "Determinismo": "Estocástico en la redacción del LLM; determinista en datos, guardrails y vetos.",
    "Episódico / secuencial": "Episódico: cada solicitud se atiende de forma independiente.",
    "Estático / dinámico": "Semidinámico: el catálogo cambia entre solicitudes, no durante una.",
    "Discreto / continuo": "Discreto: estados de trámite y decisiones finitas.",
    "Agentes": "Multiagente cooperativo (4 agentes CrewAI) + un humano supervisor.",
}
