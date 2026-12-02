import json
import logging
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.db import pool
from app.main import app
from app.modulos.cuentas import crear_cuenta
from app.registro import FormatoJSON
from escenarios import nuevo_cliente
from escenarios_c3 import tienda_con_productos

CLAVE = "clave-muy-secreta-987"


class Captura(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lineas = []
        self.setFormatter(FormatoJSON())

    def emit(self, registro):
        self.lineas.append(self.format(registro))

    def entradas(self):
        return [json.loads(linea) for linea in self.lineas]


@pytest.fixture
def captura():
    manejador = Captura()
    bitacora = logging.getLogger("expressya")
    bitacora.addHandler(manejador)
    yield manejador
    bitacora.removeHandler(manejador)


def checkout(cliente, tienda, producto, cabeceras):
    return cliente.post("/v1/checkouts", headers=cabeceras,
                        json={"darkstore_id": str(tienda), "lineas": [{"producto_id": str(producto), "cantidad": 1}]})


def test_cada_solicitud_deja_una_linea_json_con_correlacion_contrato_clave_y_duracion(captura):
    tienda, (producto,) = tienda_con_productos(1)
    clave = str(uuid4())

    respuesta = checkout(TestClient(app), tienda, producto, {"Clave-Operacion": clave, "Cliente-Id": str(nuevo_cliente())})

    entrada = [e for e in captura.entradas() if e.get("contrato") == "CL-02"][-1]
    assert respuesta.status_code == 201
    assert entrada["clave_operacion"] == clave
    assert (entrada["resultado"], entrada["estado_http"]) == ("APLICADA", 201)
    assert entrada["duracion_ms"] >= 0
    assert entrada["correlacion"] == respuesta.headers["X-Correlacion"]
    assert (entrada["objeto"], entrada["objeto_id"]) == (None, None)
    UUID(entrada["correlacion"])


def test_la_correlacion_del_cliente_se_conserva_si_es_un_uuid(captura):
    propia = str(uuid4())

    respuesta = TestClient(app).get("/v1/salud", headers={"X-Correlacion": propia})
    otra = TestClient(app).get("/v1/salud", headers={"X-Correlacion": "no-es-uuid"})

    assert respuesta.headers["X-Correlacion"] == propia
    assert otra.headers["X-Correlacion"] != "no-es-uuid"


def test_el_objeto_es_el_id_de_la_ruta(captura):
    pedido = uuid4()

    TestClient(app).post(f"/v1/pedidos/{pedido}/cancelacion", headers={"Clave-Operacion": str(uuid4()), "Cliente-Id": str(uuid4())},
                         json={"motivo": "x"})

    entrada = [e for e in captura.entradas() if e.get("contrato") == "CL-13"][-1]
    assert (entrada["objeto"], entrada["objeto_id"]) == ("pedido", str(pedido))
    assert (entrada["resultado"], entrada["estado_http"]) == ("RECHAZADA", 404)


def test_tp020_los_logs_no_llevan_claves_tokens_ni_cookies(captura, monkeypatch):
    monkeypatch.setenv("EXPRESSYA_ENCABEZADOS_DE_PRUEBA", "0")
    tienda, (producto,) = tienda_con_productos(1)
    usuario = f"cliente.{uuid4().hex[:10]}"
    with pool.connection() as conn:
        crear_cuenta(conn, usuario, "Cliente de prueba", CLAVE, "CLIENTE")
    navegador = TestClient(app)
    entrada = navegador.post("/v1/auth/login", json={"usuario": usuario, "clave": CLAVE, "portal": "cliente"})
    csrf = entrada.json()["csrf"]
    cookie = next(iter(navegador.cookies.values()))
    api = TestClient(app).post("/v1/auth/login", json={"usuario": usuario, "clave": CLAVE, "portal": "cliente", "entregar_token": True}).json()["token"]

    checkout(navegador, tienda, producto, {"Clave-Operacion": str(uuid4()), "X-CSRF-Token": csrf})
    checkout(TestClient(app), tienda, producto, {"Clave-Operacion": str(uuid4()), "Authorization": f"Bearer {api}"})
    navegador.post("/v1/auth/logout", json={}, headers={"X-CSRF-Token": csrf})

    texto = "\n".join(captura.lineas)
    assert len(captura.lineas) >= 5
    for secreto in (CLAVE, csrf, cookie, api):
        assert secreto not in texto
    assert all({"correlacion", "ts", "nivel"} <= e.keys() for e in captura.entradas())


def test_configurar_el_registro_dos_veces_no_duplica_las_lineas():
    from app.registro import configurar_registro
    configurar_registro()
    configurar_registro()
    assert sum(isinstance(m.formatter, FormatoJSON) for m in logging.getLogger("expressya").handlers) == 1


def test_un_archivo_de_la_pagina_se_registra_con_su_ruta(captura):
    TestClient(app).get("/js/comun.js")

    assert captura.entradas()[-1]["ruta"] == "/js/comun.js"
    assert captura.entradas()[-1]["contrato"] is None


def test_una_ruta_desconocida_no_tiene_plantilla():
    from app.registro import plantilla_de
    assert plantilla_de(object(), {"type": "http", "path": "/x", "method": "GET"}) == (None, {})


def test_si_la_aplicacion_falla_queda_registrado_un_500(captura):
    import asyncio
    from app.registro import RegistroDeSolicitudes

    async def falla(scope, receive, send):
        raise RuntimeError("caida")

    scope = {"type": "http", "method": "GET", "path": "/v1/falla", "headers": []}
    with pytest.raises(RuntimeError):
        asyncio.run(RegistroDeSolicitudes(falla, rutas=object())(scope, None, None))
    assert (captura.entradas()[-1]["resultado"], captura.entradas()[-1]["estado_http"]) == ("RECHAZADA", 500)
    assert captura.entradas()[-1]["ruta"] == "/v1/falla"


def test_una_solicitud_invalida_queda_como_rechazada(captura):
    TestClient(app).post("/v1/checkouts", headers={"Clave-Operacion": "no-es-uuid", "Cliente-Id": str(uuid4())},
                         json={"darkstore_id": str(uuid4()), "lineas": [{"producto_id": str(uuid4()), "cantidad": 1}]})

    assert (captura.entradas()[-1]["resultado"], captura.entradas()[-1]["estado_http"]) == ("RECHAZADA", 400)
