from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.db import pool
from app.main import app
from app.modulos import alertas, pasarela_simulada
from app.modulos.pagos import enviar_reembolso, solicitar_reembolso
from escenarios_c3 import aplicar_faltante, crear_resolucion_faltante, lineas_de, pedido_pagado, tienda_con_productos
from escenarios_faltantes import contar, nuevo_usuario
from escenarios import nuevo_cliente

client = TestClient(app)


@pytest.fixture(autouse=True)
def restaurar_pasarela(monkeypatch):
    monkeypatch.delenv("EXPRESSYA_UMBRAL_CANCELACIONES", raising=False)
    pasarela_simulada.reiniciar_simulador()
    yield
    pasarela_simulada.reiniciar_simulador()


def avisos_del_responsable(tienda, usuario):
    respuesta = client.get(f"/v1/portal/pendientes/{tienda}", headers={"Usuario-Id": str(usuario)})
    assert respuesta.status_code == 200, respuesta.text
    return [a["tipo"] for a in respuesta.json()["avisos"]]


def pago_en_verificacion(tienda, producto):
    cliente = nuevo_cliente()
    checkout = client.post("/v1/checkouts", headers={"Clave-Operacion": str(uuid4()), "Cliente-Id": str(cliente)},
                           json={"darkstore_id": str(tienda), "lineas": [{"producto_id": str(producto), "cantidad": 1}]}).json()
    pasarela_simulada._estado_simulador["cobro"] = "NO_RESPONDER"
    pago = client.post(f"/v1/pedidos/{checkout['pedido']['pedido_id']}/intentos-pago",
                       headers={"Clave-Operacion": str(uuid4()), "Cliente-Id": str(cliente)},
                       json={"monto": checkout["pedido"]["total_vigente"]})
    assert pago.json()["estado"] == "EN_VERIFICACION"
    return pago.json()["intento_id"]


def envejecer_intento(intento_id, minutos):
    with pool.connection() as conn:
        conn.execute("UPDATE intento_pago SET fecha_inicio = clock_timestamp() - make_interval(mins => %s) "
                     "WHERE intento_id = %s", (minutos, intento_id))


def test_pv05_avisa_una_sola_vez_un_pago_en_verificacion_por_30_minutos():
    tienda, (producto,) = tienda_con_productos(1)
    responsable = nuevo_usuario(tienda, "RESPONSABLE")
    alertas.revisar()
    envejecer_intento(pago_en_verificacion(tienda, producto), 30)

    assert alertas.revisar() == 1
    assert alertas.revisar() == 0
    assert avisos_del_responsable(tienda, responsable).count("PAGO_EN_VERIFICACION_30_MIN") == 1


def test_pv05_no_avisa_antes_de_los_30_minutos():
    tienda, (producto,) = tienda_con_productos(1)
    responsable = nuevo_usuario(tienda, "RESPONSABLE")
    envejecer_intento(pago_en_verificacion(tienda, producto), 29)

    alertas.revisar()

    assert "PAGO_EN_VERIFICACION_30_MIN" not in avisos_del_responsable(tienda, responsable)


def test_pv05_avisa_un_reembolso_en_verificacion_por_30_minutos():
    tienda, (producto,) = tienda_con_productos(1)
    responsable = nuevo_usuario(tienda, "RESPONSABLE")
    _, _, intento = pedido_pagado(tienda, [(producto, 1)])
    pasarela_simulada._estado_simulador["reembolso"] = "NO_RESPONDER"
    with pool.connection() as conn, conn.transaction():
        reembolso = solicitar_reembolso(conn, intento, Decimal("50.00"), "PRUEBA_PV05")
    enviar_reembolso(reembolso)
    with pool.connection() as conn:
        conn.execute("UPDATE reembolso SET fecha_envio = clock_timestamp() - interval '31 minutes' WHERE reembolso_id = %s",
                     (reembolso,))

    alertas.revisar()

    assert "REEMBOLSO_EN_VERIFICACION_30_MIN" in avisos_del_responsable(tienda, responsable)


def test_hu09_abrir_una_discrepancia_avisa_al_supervisor_de_la_tienda():
    tienda, (producto,) = tienda_con_productos(1, unidades=10)
    supervisor = nuevo_usuario(tienda, "SUPERVISOR")

    assert contar(tienda, producto, supervisor, 8).status_code == 201

    assert avisos_del_responsable(tienda, supervisor) == ["DISCREPANCIA_ABIERTA"]


def cancelacion_parcial_por_faltante(tienda, productos):
    pedido_id, _, _ = pedido_pagado(tienda, [(productos[0], 1), (productos[1], 1)])
    linea_id = lineas_de(pedido_id)[productos[1]]["linea_id"]
    aplicar_faltante(crear_resolucion_faltante(tienda, productos[1], linea_id, canceladas=1), linea_id)


def test_rnf08_el_portal_muestra_la_tasa_de_cancelaciones_por_falta_de_inventario():
    tienda, productos = tienda_con_productos(2)
    responsable = nuevo_usuario(tienda, "RESPONSABLE")
    pedido_pagado(tienda, [(productos[0], 1)])
    cancelacion_parcial_por_faltante(tienda, productos)

    indicador = client.get(f"/v1/portal/operacion/{tienda}", headers={"Usuario-Id": str(responsable)}).json()["cancelaciones"][0]

    assert indicador == {"pedidos_confirmados": 2, "pedidos_con_cancelacion": 1, "tasa": "0.5000", "umbral": None}


def test_rnf08_sin_umbral_definido_no_hay_alerta():
    tienda, productos = tienda_con_productos(2)
    responsable = nuevo_usuario(tienda, "RESPONSABLE")
    cancelacion_parcial_por_faltante(tienda, productos)

    alertas.revisar()

    assert "TASA_CANCELACIONES_ALTA" not in avisos_del_responsable(tienda, responsable)


def test_rnf08_con_umbral_definido_avisa_una_vez_al_superarlo(monkeypatch):
    monkeypatch.setenv("EXPRESSYA_UMBRAL_CANCELACIONES", "0.25")
    tienda, productos = tienda_con_productos(2)
    responsable = nuevo_usuario(tienda, "RESPONSABLE")
    cancelacion_parcial_por_faltante(tienda, productos)

    alertas.revisar()
    alertas.revisar()

    assert avisos_del_responsable(tienda, responsable).count("TASA_CANCELACIONES_ALTA") == 1


def test_rnf08_una_tasa_igual_al_umbral_no_lo_supera(monkeypatch):
    monkeypatch.setenv("EXPRESSYA_UMBRAL_CANCELACIONES", "0.5")
    tienda, productos = tienda_con_productos(2)
    responsable = nuevo_usuario(tienda, "RESPONSABLE")
    pedido_pagado(tienda, [(productos[0], 1)])
    cancelacion_parcial_por_faltante(tienda, productos)

    alertas.revisar()

    assert "TASA_CANCELACIONES_ALTA" not in avisos_del_responsable(tienda, responsable)


@pytest.mark.parametrize("valor, umbral", [("0", 0.0), ("1", 1.0), ("0.25", 0.25)])
def test_rnf08_el_umbral_acepta_valores_de_0_a_1(monkeypatch, valor, umbral):
    monkeypatch.setenv("EXPRESSYA_UMBRAL_CANCELACIONES", valor)
    assert alertas.umbral_de_cancelaciones() == umbral


@pytest.mark.parametrize("valor", ["", "abc", "-0.1", "1.5"])
def test_rnf08_un_umbral_invalido_cuenta_como_no_definido(monkeypatch, valor):
    monkeypatch.setenv("EXPRESSYA_UMBRAL_CANCELACIONES", valor)
    assert alertas.umbral_de_cancelaciones() is None
