"""Cliente de la API de GobFlow-AI que usa la GUI (REST + Server-Sent Events)."""

from __future__ import annotations

import json
from typing import Iterator

import httpx


class ClienteAPI:
    def __init__(self, base_url: str, timeout: float = 10.0) -> None:
        self.base = base_url.rstrip("/")
        self.timeout = timeout

    def salud(self) -> dict:
        r = httpx.get(f"{self.base}/salud", timeout=3.0)
        r.raise_for_status()
        return r.json()

    def crear_atencion(self, texto: str, conversacion: str | None = None) -> str:
        r = httpx.post(f"{self.base}/atenciones", json={"texto": texto, "conversacion": conversacion},
                       timeout=self.timeout)
        r.raise_for_status()
        return r.json()["id"]

    def eventos(self, id_: str) -> Iterator[tuple[str, dict]]:
        """Lee el flujo SSE y devuelve tuplas (evento, datos)."""
        with httpx.stream("GET", f"{self.base}/atenciones/{id_}/eventos",
                          timeout=httpx.Timeout(self.timeout, read=600.0)) as r:
            r.raise_for_status()
            evento, datos = "message", []
            for linea in r.iter_lines():
                if linea.startswith(":"):
                    continue  # latido
                if linea.startswith("event:"):
                    evento = linea[6:].strip()
                elif linea.startswith("data:"):
                    datos.append(linea[5:].strip())
                elif linea == "":
                    if datos:
                        yield evento, json.loads("\n".join(datos))
                        if evento == "fin":
                            return
                    evento, datos = "message", []

    def validar(self, id_: str, texto: str) -> list[str]:
        r = httpx.post(f"{self.base}/atenciones/{id_}/validar", json={"texto": texto}, timeout=self.timeout)
        r.raise_for_status()
        return r.json()["problemas"]

    def decidir(self, id_: str, decision: str, texto: str, justificacion: str = "") -> dict:
        r = httpx.post(f"{self.base}/atenciones/{id_}/decision",
                       json={"decision": decision, "texto": texto, "justificacion": justificacion},
                       timeout=self.timeout)
        if r.status_code == 422:
            detalle = r.json().get("detail")
            raise ValueError(detalle if isinstance(detalle, str) else json.dumps(detalle, ensure_ascii=False))
        r.raise_for_status()
        return r.json()
