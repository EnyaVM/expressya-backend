from uuid import uuid1, uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from escenarios import PICKER
from escenarios_c3 import lineas_de, pedido_pagado, tienda_con_productos

client = TestClient(app)


def test_cl01_responde_tienda_producto_y_disponibilidad():
    tienda, (producto,) = tienda_con_productos(1, unidades=2)

    respuesta = client.get(f"/v1/darkstores/{tienda}/productos/{producto}/disponibilidad")

    assert respuesta.status_code == 200
    assert respuesta.json() == {"darkstore_id": str(tienda), "producto_id": str(producto), "disponibilidad": "disponible"}


def test_cl08_responde_la_linea_con_q_s_k_y_estado():
    tienda, (producto,) = tienda_con_productos(1, unidades=10)
    pedido_id, _, _ = pedido_pagado(tienda, [(producto, 3)])
    linea_id = lineas_de(pedido_id)[producto]["linea_id"]

    respuesta = client.post(f"/v1/lineas-pedido/{linea_id}/separaciones",
                            headers={"Usuario-Id": str(PICKER), "Clave-Operacion": str(uuid4())}, json={"cantidad": 2})

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json() == {"linea_id": str(linea_id), "q": 3, "s": 2, "k": 0, "estado": "ASIGNADA"}


OPERACIONES = [
    ("/v1/checkouts", {"darkstore_id": str(uuid4()), "lineas": [{"producto_id": str(uuid4()), "cantidad": 1}]}),
    (f"/v1/reservas/{uuid4()}/cierre", {"motivo": "CANCELACION_CLIENTE"}),
    (f"/v1/pedidos/{uuid4()}/intentos-pago", {"monto": "10.00"}),
    (f"/v1/intentos-pago/{uuid4()}/verificacion", {"resultado": "APROBADO", "evidencia_fuente": "x", "evidencia": {"a": 1}}),
    (f"/v1/reembolsos/{uuid4()}/verificacion", {"resultado": "CONFIRMADO", "evidencia": {"a": 1}}),
    (f"/v1/reembolsos/{uuid4()}/reintentos", None),
    (f"/v1/lineas-pedido/{uuid4()}/separaciones", {"cantidad": 1}),
    (f"/v1/darkstores/{uuid4()}/productos/{uuid4()}/conteos", {"cantidad_contada": 1, "fecha_corte": "2026-11-30T10:00:00-06:00"}),
    (f"/v1/lineas-pedido/{uuid4()}/faltantes", {"evidencia": "x"}),
    (f"/v1/discrepancias/{uuid4()}/resolucion", {"conteo_id": str(uuid4()), "unidades_validadas": 0, "evidencia": "x", "motivo": "y"}),
    (f"/v1/pedidos/{uuid4()}/cancelacion", {"motivo": "x"}),
    (f"/v1/darkstores/{uuid4()}/productos/{uuid4()}/danos", {"cantidad": 1, "motivo": "x"}),
    (f"/v1/danos/{uuid4()}/inspecciones", {"cantidad": 1, "resultado": "APTA", "evidencia": "x"}),
    (f"/v1/inspecciones/{uuid4()}/resolucion", {"accion": "REINCORPORAR"}),
]


@pytest.mark.parametrize("ruta, cuerpo", OPERACIONES, ids=[r for r, _ in OPERACIONES])
def test_toda_operacion_rechaza_una_clave_que_no_es_uuid_v4(ruta, cuerpo):
    cabeceras = {"Clave-Operacion": str(uuid1()), "Cliente-Id": str(uuid4()), "Usuario-Id": str(uuid4())}

    respuesta = client.post(ruta, headers=cabeceras, json=cuerpo)

    assert respuesta.status_code == 400, respuesta.text
    assert respuesta.json()["codigo"] == "SOLICITUD_INVALIDA"
    assert "v4" in respuesta.json()["mensaje"]
