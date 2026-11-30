import json
import logging
import sys
import time
from uuid import UUID, uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.routing import Match

CAMPOS = ("correlacion", "metodo", "ruta", "contrato", "clave", "objeto", "resultado", "duracion_ms")

CONTRATOS = {
    ("GET", "/v1/darkstores/{darkstore_id}/productos/{producto_id}/disponibilidad"): "CL-01",
    ("POST", "/v1/checkouts"): "CL-02",
    ("POST", "/v1/reservas/{reserva_id}/cierre"): "CL-03",
    ("POST", "/v1/pedidos/{pedido_id}/intentos-pago"): "CL-04",
    ("POST", "/v1/pasarela/notificaciones"): "CL-05",
    ("POST", "/v1/intentos-pago/{intento_id}/verificacion"): "CL-06",
    ("POST", "/v1/reembolsos/{reembolso_id}/verificacion"): "CL-06",
    ("POST", "/v1/lineas-pedido/{linea_id}/separaciones"): "CL-08",
    ("POST", "/v1/lineas-pedido/{linea_id}/separacion"): "CL-08",
    ("POST", "/v1/darkstores/{darkstore_id}/productos/{producto_id}/conteos"): "CL-09",
    ("POST", "/v1/lineas-pedido/{linea_id}/faltantes"): "CL-10",
    ("POST", "/v1/discrepancias/{discrepancia_id}/resolucion"): "CL-12",
    ("POST", "/v1/pedidos/{pedido_id}/cancelacion"): "CL-13",
    ("POST", "/v1/darkstores/{darkstore_id}/productos/{producto_id}/danos"): "CL-14",
    ("POST", "/v1/danos/{movimiento_id}/inspecciones"): "CL-15",
    ("POST", "/v1/inspecciones/{inspeccion_id}/resolucion"): "CL-15",
    ("POST", "/v1/reembolsos/{reembolso_id}/reintentos"): "CL-17",
}


class FormatoJSON(logging.Formatter):
    def format(self, registro):
        entrada = {"fecha": self.formatTime(registro, "%Y-%m-%dT%H:%M:%S%z"), "nivel": registro.levelname,
                   "origen": registro.name, "mensaje": registro.getMessage()}
        entrada |= {campo: getattr(registro, campo) for campo in CAMPOS if hasattr(registro, campo)}
        if registro.exc_info:
            entrada["excepcion"] = self.formatException(registro.exc_info)
        return json.dumps(entrada, ensure_ascii=False, default=str)


def configurar_registro():
    bitacora = logging.getLogger("expressya")
    if not any(isinstance(m.formatter, FormatoJSON) for m in bitacora.handlers):
        manejador = logging.StreamHandler(sys.stdout)
        manejador.setFormatter(FormatoJSON())
        bitacora.addHandler(manejador)
    bitacora.setLevel(logging.INFO)


def correlacion_de(cabeceras: Headers) -> str:
    try:
        return str(UUID(cabeceras.get("x-correlacion", "")))
    except ValueError:
        return str(uuid4())


def plantilla_de(app, scope) -> tuple[str | None, dict]:
    for ruta in getattr(app, "routes", []):
        coincidencia, hijo = ruta.matches(scope)
        if coincidencia == Match.FULL:
            return getattr(ruta, "path", None), {k: str(v) for k, v in hijo.get("path_params", {}).items()}
    return None, {}


class RegistroDeSolicitudes:
    def __init__(self, app, rutas):
        self.app = app
        self.rutas = rutas
        self.bitacora = logging.getLogger("expressya.solicitudes")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        cabeceras = Headers(scope=scope)
        correlacion = correlacion_de(cabeceras)
        inicio = time.perf_counter()
        resultado = {"estado": 500}

        async def enviar(mensaje):
            if mensaje["type"] == "http.response.start":
                resultado["estado"] = mensaje["status"]
                MutableHeaders(scope=mensaje).append("X-Correlacion", correlacion)
            await send(mensaje)

        try:
            await self.app(scope, receive, enviar)
        finally:
            plantilla, objeto = plantilla_de(self.rutas, scope)
            self.bitacora.info("solicitud", extra={
                "correlacion": correlacion, "metodo": scope["method"], "ruta": plantilla or "sin ruta",
                "contrato": CONTRATOS.get((scope["method"], plantilla)), "clave": cabeceras.get("clave-operacion"),
                "objeto": objeto, "resultado": resultado["estado"],
                "duracion_ms": round((time.perf_counter() - inicio) * 1000, 1)})
