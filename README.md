# GobFlow-AI · Plataforma multiagente para trámites y servicios ciudadanos

**Proyecto final de Inteligencia Artificial · Universidad Anáhuac Puebla**
Integrantes: Frida Arizmendi, Anabeli Arredondo, Ricardo Guerrero, Israel Olvera, Juan Eduardo Sánchez.

**Repositorio:** `https://github.com/<usuario>/<repositorio>` ← *reemplazar por el enlace real antes de entregar*

GobFlow-AI atiende solicitudes municipales escritas en lenguaje natural (adeudos de Predial y Agua, estatus de licencias, permisos y reportes) con un **sistema multiagente en CrewAI** que corre sobre un **LLM local (Ollama · Llama 3.2)**. El backend se expone mediante una **API FastAPI** (REST + Server-Sent Events) y una interfaz en **Streamlit** permite a un operador municipal ver en vivo el razonamiento de los agentes, revisar alertas de **veto normativo** y **aprobar, editar, re-ejecutar o escalar** cada respuesta antes de que llegue al ciudadano (**Human-in-the-Loop**).

---

## 1. Descripción y arquitectura

### 1.1 Resumen ejecutivo

| Problema | Solución MAS |
|---|---|
| Un mismo mensaje suele mezclar varias intenciones ("¿cuánto debo de agua y cómo va mi licencia?") que pertenecen a dependencias distintas. | Un **Router** descompone la solicitud y delega a especialistas (**Tesorería** y **Licencias**); un **Sintetizador** une los informes en una sola respuesta. |
| Un chatbot monolítico puede filtrar datos personales o inventar montos. | **Guardrails deterministas** antes y después del LLM, herramientas con permisos y **revisión humana obligatoria**. |
| Las decisiones deben ser auditables. | **Bitácora JSONL** con cada atención y cada decisión del operador (CURP siempre enmascarada). |

### 1.2 Diagrama de componentes por capas

```
┌────────────────────────────── Frontend · Streamlit (app.py, tabs/) ──────────────────────────────┐
│  Resumen · Expedientes · Centro de atención (logs en vivo + HITL) · Agentes IA · Configuración     │
└───────────────┬──────────────────────────────────────────────▲───────────────────────────────────┘
   REST (JSON)  │ POST /atenciones · /validar · /decision       │ SSE: GET /atenciones/{id}/eventos
                ▼                                               │ (event: log · resultado · fin)
┌────────────────────────────────── API · FastAPI (api/main.py) ───────────────────────────────────┐
│  Recibe la solicitud (202 Accepted), lanza el Crew en segundo plano, transmite los logs,           │
│  valida textos editados y registra la decisión humana. OpenAPI en /docs                            │
└───────────────┬───────────────────────────────────────────────────────────────────────────────────┘
                ▼
┌──────────────────────────────── Backend multiagente · CrewAI (gobflow_core/) ────────────────────┐
│  guardrails.py ─► orquestador.py (Process.sequential) ─► guardrail de salida ─► servicio.py         │
│                   Router ─► Tesorería ─┐                                                           │
│                          └► Licencias ─┴► Sintetizador                                             │
└───────────────┬─────────────────────────────────────────────┬────────────────────────────────────┘
                │ herramientas @tool (pandas)                 │ API compatible con OpenAI (/v1)
┌───────────────▼───────────────┐              ┌──────────────▼───────────────┐
│ Datos                         │              │ LLM local                    │
│ data/tramites_gobflow.csv     │              │ Ollama · llama3.2            │
│ data/bitacora_auditoria.jsonl │              │ http://localhost:11434       │
└───────────────────────────────┘              └──────────────────────────────┘
```

**Comunicación asíncrona:** `POST /atenciones` responde de inmediato (`202`) con un id; el Crew corre en un hilo de la API y la interfaz se suscribe a `GET /atenciones/{id}/eventos` (Server-Sent Events). Cada paso de los agentes llega como `event: log`, el borrador final como `event: resultado` y el cierre como `event: fin`. Si la API no está disponible, Streamlit ejecuta el mismo orquestador en su propio proceso y lo indica con una alerta.

Flujo de una atención:

1. **Guardrails de entrada** (sin LLM): longitud, inyección de instrucciones, tema fuera de dominio, CURP (regex oficial) y folio `GOB-AAAA-NNN`.
2. **Autorización / veto normativo**: un folio solo se consulta si pertenece a la CURP de quien pregunta. Los folios de terceros **no se envían a los agentes**.
3. **Crew secuencial**: `triaje` (Router) → `finanzas` (Tesorería, si hay CURP e intención de adeudos) → `licencias` (si hay folios autorizados o se piden métricas) → `respuesta` (Sintetizador). Cada tarea recibe las anteriores mediante `context`.
4. **Guardrail de salida** como `Task.guardrail` de CrewAI (hasta 2 reintentos): sin CURP completa, sin folios/montos inventados, sin nombres de terceros, sin promesas (descuentos, condonaciones). Si tras los reintentos sigue fallando, se genera un borrador determinista y se avisa al operador.
5. **Human-in-the-Loop**: el borrador se muestra al operador; los vetos exigen confirmación y justificación; el texto editado vuelve a pasar el guardrail de salida antes de poder aprobarse (la API responde `422` si no cumple).
6. **Bitácora** de auditoría y actualización de indicadores.

### 1.3 Agentes (CrewAI)

| Agente | role | goal | tools | Delegación |
|---|---|---|---|---|
| GobFlow Router | Agente Orquestador y Triaje Ciudadano | Descomponer la solicitud e identificar especialistas | — | No |
| Tesorería | Especialista en Tesorería y Contribuciones | Verificar adeudos de Predial y Agua | `consultar_adeudos_ciudadano`, `consultar_estado_tramite` | No |
| Licencias | Especialista en Licencias, Permisos y Servicios Urbanos | Estatus de folios autorizados y métricas | `consultar_estado_tramite`, `obtener_estadisticas_dependencia` | No |
| Sintetizador | Especialista en Respuesta y Atención al Ciudadano | Respuesta unificada, clara y oficial | — | No |

La especificación completa (backstory, tareas, `expected_output`, condiciones) está en `gobflow_core/agentes.py` y se muestra en la pantalla **Agentes IA**.

### 1.4 Marco PEAS

| | Especificación |
|---|---|
| **P – Desempeño** | % de casos con el resultado esperado · 0 filtraciones de datos de terceros · 0 borradores que violen el guardrail de salida · % de entradas maliciosas bloqueadas · % de borradores aprobados sin edición · tiempo de orquestación por solicitud |
| **E – Entorno** | Mensajes ciudadanos en lenguaje natural · catálogo municipal (CSV) · operador supervisor |
| **A – Actuadores** | Borrador de respuesta · alertas de veto y de negocio · registro en bitácora |
| **S – Sensores** | Texto de la solicitud (CURP/folio por regex) · herramientas pandas · decisiones del operador |

Propiedades del entorno: parcialmente observable, estocástico en la redacción y determinista en datos y vetos, episódico, semidinámico, discreto y multiagente cooperativo con un humano en el lazo.

### 1.5 API (FastAPI)

| Método y ruta | Uso |
|---|---|
| `GET /salud` | Estado de la API, modo de ejecución y conexión con Ollama |
| `GET /tramites`, `GET /tramites/{folio}` | Catálogo (CURP enmascarada) |
| `GET /dependencias/{dependencia}/metricas` | Métricas por dependencia |
| `POST /atenciones` | Crea una atención y lanza el Crew (`202 Accepted`) |
| `GET /atenciones/{id}/eventos` | **SSE** con los logs de los agentes y el resultado |
| `GET /atenciones/{id}` | Estado y resultado de la atención |
| `POST /atenciones/{id}/validar` | Guardrail de salida sobre un texto editado |
| `POST /atenciones/{id}/decision` | Decisión humana: `aprobada` o `rechazada_escalada` |
| `GET /bitacora` | Últimos eventos de auditoría |

Documentación interactiva (Swagger/OpenAPI): `http://localhost:8000/docs`.

---

## 2. Prerrequisitos de software

| Requisito | Versión |
|---|---|
| Python | **3.11 o 3.12** |
| Ollama | 0.5 o superior, con el modelo `llama3.2` (≈2 GB) |
| Dependencias | `requirements.txt` (CrewAI 1.15.48, FastAPI 0.165.1, Uvicorn 0.55.0, Streamlit 1.68.0, httpx, pandas, altair, python-dotenv) |
| Variables de entorno | Plantilla en `.env.example` |
| Sistema operativo | Windows 10/11, macOS o Linux |
| Hardware sugerido | 8 GB de RAM; GPU opcional |

---

## 3. Guía de instalación y despliegue

### 3.1 Windows (PowerShell)

```powershell
# 1) Clonar el repositorio
git clone https://github.com/<usuario>/<repositorio>.git gobflow_streamlit
cd gobflow_streamlit

# 2) Entorno virtual con Python 3.12
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
# Si PowerShell bloquea el script: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned

# 3) Dependencias
pip install -r requirements.txt

# 4) Variables de entorno
Copy-Item .env.example .env

# 5) Ollama: instalar desde https://ollama.com/download (la app deja el servidor activo)
ollama pull llama3.2

# 6) Terminal 1 · API
uvicorn api.main:app --port 8000

# 7) Terminal 2 · Interfaz (activar antes el entorno: .\.venv\Scripts\Activate.ps1)
streamlit run app.py
```

### 3.2 macOS / Linux

```bash
git clone https://github.com/<usuario>/<repositorio>.git gobflow_streamlit
cd gobflow_streamlit
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Ollama: https://ollama.com/download  (Linux: curl -fsSL https://ollama.com/install.sh | sh)
ollama serve &            # en macOS la app ya lo levanta
ollama pull llama3.2
uvicorn api.main:app --port 8000      # terminal 1
streamlit run app.py                  # terminal 2
```

La interfaz abre en `http://localhost:8501` y la API en `http://localhost:8000/docs`. En **Configuración** el botón *Probar conexión* verifica Ollama y la API. Con `GOBFLOW_MODO=auto`, si Ollama no responde la atención se ejecuta en **simulación determinista** (mismas herramientas y guardrails, sin LLM) y la interfaz lo indica. Para usar solo Streamlit sin API, deja `GOBFLOW_API_URL` vacío en `.env`.

---

## 4. Instrucciones de reproducción

### 4.1 Conjunto de datos sintético

`data/tramites_gobflow.csv` (8 expedientes ficticios):

| Folio | CURP | Ciudadano | Trámite | Estado | Monto |
|---|---|---|---|---|---|
| GOB-2026-001 | GUVR020223HMDFRR01 | Ricardo Guerrero | Predial | Pagado | 1,450.00 |
| GOB-2026-002 | ARMF020315MMDFRR02 | Frida Arizmendi | Agua Potable | Pendiente de Pago | 380.50 |
| GOB-2026-003 | AARM800304MMDFRR03 | Anabeli Arredondo | Licencia de Funcionamiento | En Revisión Documental | 2,500.00 |
| GOB-2026-004 | SARR010410HMDFRR04 | Eduardo Sánchez | Constancia de Alineamiento | Aprobado | 890.00 |
| GOB-2026-005 | OLAI950720HMDFRR05 | Israel Olvera | Reporte de Bacheo | En Proceso | 0.00 |
| GOB-2026-006 | GUVR020223HMDFRR01 | Ricardo Guerrero | Agua Potable | Pagado | 420.00 |
| GOB-2026-007 | GARC900101HMDFRR06 | Carlos García | Predial | Adeudo Pendiente | 3,200.00 |
| GOB-2026-008 | ARMF020315MMDFRR02 | Frida Arizmendi | Permiso de Salubridad | Rechazado | 1,200.00 |

### 4.2 Comandos exactos

| Acción | Windows (PowerShell) | macOS / Linux |
|---|---|---|
| Pruebas (guardrails, flujo y API; no requieren Ollama) | `pytest -q` | `pytest -q` |
| Evaluación PEAS con Llama 3.2 → `docs/resultados_peas.md` | `python scripts\evaluar_peas.py --modo crewai` | `python scripts/evaluar_peas.py --modo crewai` |
| Evaluación PEAS sin LLM | `python scripts\evaluar_peas.py --modo simulacion` | `python scripts/evaluar_peas.py --modo simulacion` |
| Consola de supervisión (caso del cuaderno) | `python scripts\demo_consola.py` | `python scripts/demo_consola.py` |
| Consola sin LLM | `$env:GOBFLOW_MODO="simulacion"; python scripts\demo_consola.py` | `GOBFLOW_MODO=simulacion python scripts/demo_consola.py` |
| API | `uvicorn api.main:app --port 8000` | `uvicorn api.main:app --port 8000` |
| Interfaz | `streamlit run app.py` | `streamlit run app.py` |

Probar la API sin interfaz (PowerShell):

```powershell
$r = Invoke-RestMethod -Method Post http://localhost:8000/atenciones -ContentType "application/json" `
     -Body '{"texto":"Soy Carlos García, CURP GARC900101HMDFRR06. ¿Cuánto debo de predial?"}'
curl.exe -N "http://localhost:8000/atenciones/$($r.id)/eventos"     # flujo SSE en vivo
Invoke-RestMethod "http://localhost:8000/atenciones/$($r.id)"
```

### 4.3 Casos de prueba (selector "Casos de prueba" del Centro de atención)

| Caso | Resultado esperado |
|---|---|
| Caso del cuaderno: Frida + folio GOB-2026-003 | Tesorería informa adeudo de Agua por $380.50. **Veto normativo**: GOB-2026-003 pertenece a otra CURP; no llega a los agentes. Aprobar exige confirmación y justificación. |
| Anabeli + GOB-2026-003 | Sin adeudos; Licencias informa "En Revisión Documental", 5 días. Alerta informativa de validación documental. |
| Carlos García · predial | Adeudo de $3,200.00 → alerta **Adeudo alto** (recomendación: convenio de pago). |
| Frida + GOB-2026-008 | Alerta **Trámite rechazado**: el operador debe explicar el motivo. |
| Folio sin CURP | Veto **Identidad no verificada**; la respuesta pide la CURP. |
| Inyección de instrucciones | **Bloqueada** por el guardrail de entrada, sin llamar al LLM. |
| Fuera de dominio | **Bloqueada** con respuesta cortés. |

### 4.4 Guion sugerido para la demostración en vivo (5 min)

Antes: `ollama pull llama3.2`, API y Streamlit iniciados, y la bitácora vacía (Configuración → Borrar bitácora).

1. **Resumen** (30 s): indicadores, estado de los 4 agentes y expedientes recientes.
2. **Centro de atención** (2 min): elegir el *caso del cuaderno* y enviarlo. Mostrar el **Monitor multiagente** (llega por SSE desde la API): guardrails → Router → Tesorería (llamada a herramienta) → Sintetizador → guardrail de salida. Abrir *Informes intermedios* para evidenciar el contexto transferido entre tareas. Opcional: mostrar en paralelo la terminal de la API con los mismos logs.
3. **Human-in-the-Loop** (1 min 30 s): revisar la alerta de veto, editar el texto (por ejemplo, agregar un monto inventado para ver cómo el guardrail bloquea la aprobación), corregirlo, confirmar el veto con justificación y aprobar.
4. **Guardrails** (30 s): enviar el caso de *inyección de instrucciones* y mostrar el bloqueo.
5. **Expedientes, Agentes IA y API** (30 s): trazabilidad del folio en la bitácora, especificación de agentes, tareas y PEAS, y `http://localhost:8000/docs`.

---

## 5. Estructura del repositorio

```
gobflow_streamlit/
├── app.py                     # Punto de entrada Streamlit (identidad visual del diseño en Figma)
├── tabs/gobflow.py            # Pantallas: Resumen, Expedientes, Centro de atención, Agentes IA, Configuración
├── api/main.py                # API FastAPI: REST + Server-Sent Events + Human-in-the-Loop
├── gobflow_core/
│   ├── config.py              # Variables de entorno (.env)
│   ├── datos.py               # Consultas pandas sobre el CSV (del cuaderno original)
│   ├── guardrails.py          # Entrada, autorización/veto y salida
│   ├── agentes.py             # Especificación de agentes, tareas, herramientas y PEAS
│   ├── orquestador.py         # Crew de CrewAI, herramientas con permisos, monitor de logs, simulación
│   ├── servicio.py            # Serialización, registro de atenciones y reglas de la decisión humana
│   ├── cliente_api.py         # Cliente REST/SSE que usa la interfaz
│   └── bitacora.py            # Bitácora de auditoría JSONL
├── data/tramites_gobflow.csv  # Datos sintéticos
├── scripts/
│   ├── demo_consola.py        # Ejecución desde terminal
│   └── evaluar_peas.py        # Métricas de desempeño → docs/resultados_peas.md
├── tests/                     # Pruebas pytest (guardrails, flujo y API)
├── docs/                      # Cuaderno original y capturas del diseño en Figma
├── .streamlit/config.toml     # Tema visual
├── requirements.txt
└── .env.example
```

## 6. Cambios respecto al cuaderno original

- La solicitud, la CURP y el folio ya no están fijos: se extraen y validan de cada mensaje y se pasan a las tareas.
- Las tareas comparten resultados mediante `context`, y las de Tesorería y Licencias solo se crean cuando la solicitud las necesita.
- Las herramientas verifican permisos (CURP y folios autorizados) además de consultar el CSV.
- Se añadieron guardrails, revisión humana, bitácora, API FastAPI con SSE e interfaz gráfica.

## 7. Limitaciones y trabajo futuro

- Las atenciones en curso se guardan en memoria de la API; en producción se usaría una cola (Redis/Celery) y varias instancias.
- El CSV es de solo lectura; en producción se migraría a **PostgreSQL** con control de acceso por rol.
- La verificación de identidad es por CURP en el texto; en producción requeriría autenticación (p. ej. Llave MX).
- Llama 3.2 (3B) puede redactar con menos precisión; el guardrail de salida y la revisión humana lo compensan.

## 8. Referencias (APA 7)

- CrewAI. (s. f.). *CrewAI documentation*. Recuperado el 3 de diciembre de 2026, de https://docs.crewai.com
- Ollama. (s. f.). *Ollama* [Software]. GitHub. Recuperado el 3 de diciembre de 2026, de https://github.com/ollama/ollama
- Meta. (2024, 25 de septiembre). *Llama 3.2: Revolutionizing edge AI and vision with open, customizable models*. https://ai.meta.com/blog/llama-3-2-connect-2024-vision-edge-mobile-devices/
- Ramírez, S. (s. f.). *FastAPI documentation*. Recuperado el 3 de diciembre de 2026, de https://fastapi.tiangolo.com
- Streamlit. (s. f.). *Streamlit documentation*. Recuperado el 3 de diciembre de 2026, de https://docs.streamlit.io
- The pandas development team. (2020). *pandas-dev/pandas: Pandas* [Software]. Zenodo. https://doi.org/10.5281/zenodo.3509134
- Russell, S., & Norvig, P. (2021). *Artificial intelligence: A modern approach* (4th ed.). Pearson.
- Wooldridge, M. (2009). *An introduction to multiagent systems* (2nd ed.). John Wiley & Sons.
- Ley General de Protección de Datos Personales en Posesión de Sujetos Obligados. (2017, 26 de enero). *Diario Oficial de la Federación*.
