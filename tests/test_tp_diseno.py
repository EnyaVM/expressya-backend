from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.db import pool
from app.errores import ErrorDeNegocio
from app.main import app
from app.modulos import reservas
from escenarios import PICKER, nuevo_cliente
from escenarios_c3 import aplicar_faltante, crear_resolucion_faltante, lineas_de, pedido_pagado, tienda_con_productos

client = TestClient(app)


def test_tp007_la_disponibilidad_es_por_tienda_y_nunca_muestra_cantidades():
    sin_existencias, (producto_a,) = tienda_con_productos(1, unidades=1)
    con_existencias, (producto_b,) = tienda_con_productos(1, unidades=5)
    client.post("/v1/checkouts", headers={"Clave-Operacion": str(uuid4()), "Cliente-Id": str(nuevo_cliente())},
                json={"darkstore_id": str(sin_existencias), "lineas": [{"producto_id": str(producto_a), "cantidad": 1}]})

    agotado = client.get(f"/v1/darkstores/{sin_existencias}/productos/{producto_a}/disponibilidad").json()
    disponible = client.get(f"/v1/darkstores/{con_existencias}/productos/{producto_b}/disponibilidad").json()

    assert (agotado["disponibilidad"], disponible["disponibilidad"]) == ("agotado", "disponible")
    assert set(agotado) == set(disponible) == {"darkstore_id", "producto_id", "disponibilidad"}


def reserva_activa():
    tienda, (producto,) = tienda_con_productos(1)
    cliente = nuevo_cliente()
    respuesta = client.post("/v1/checkouts", headers={"Clave-Operacion": str(uuid4()), "Cliente-Id": str(cliente)},
                            json={"darkstore_id": str(tienda), "lineas": [{"producto_id": str(producto), "cantidad": 1}]})
    return respuesta.json()["reserva"]["reserva_id"]


@pytest.mark.parametrize("sentencia", [
    "UPDATE reserva SET t_vence = t_vence + interval '1 minute' WHERE reserva_id = %s",
    "UPDATE reserva SET estado = 'EXPIRADA', motivo_cierre = 'VENCIMIENTO' WHERE reserva_id = %s",
])
def test_tp009_el_plazo_no_se_mueve_y_no_se_expira_antes_de_tiempo(sentencia):
    reserva_id = reserva_activa()
    with pytest.raises(psycopg.errors.CheckViolation), pool.connection() as conn:
        conn.execute(sentencia, (reserva_id,))


def test_tp009_una_reserva_cerrada_no_se_reactiva():
    reserva_id = reserva_activa()
    with pool.connection() as conn:
        conn.execute("UPDATE reserva SET estado = 'LIBERADA', motivo_cierre = 'CANCELACION_CLIENTE' WHERE reserva_id = %s",
                     (reserva_id,))
    with pytest.raises(psycopg.errors.CheckViolation), pool.connection() as conn:
        conn.execute("UPDATE reserva SET estado = 'ACTIVA', motivo_cierre = NULL WHERE reserva_id = %s", (reserva_id,))


def test_tp013_separar_y_cancelar_a_la_vez_nunca_pasan_de_q():
    tienda, (producto,) = tienda_con_productos(1, unidades=10)
    pedido_id, _, _ = pedido_pagado(tienda, [(producto, 3)])
    linea_id = lineas_de(pedido_id)[producto]["linea_id"]
    separar = lambda cantidad: client.post(f"/v1/lineas-pedido/{linea_id}/separaciones",
                                           headers={"Usuario-Id": str(PICKER), "Clave-Operacion": str(uuid4())},
                                           json={"cantidad": cantidad})
    assert separar(2).status_code == 200
    resolucion = crear_resolucion_faltante(tienda, producto, linea_id, canceladas=1)
    salida = Barrier(2)

    def cancelar():
        salida.wait()
        try:
            aplicar_faltante(resolucion, linea_id)
            return "cancelada"
        except ErrorDeNegocio as error:
            return error.codigo

    def separar_una():
        salida.wait()
        respuesta = separar(1)
        return "separada" if respuesta.status_code == 200 else respuesta.json()["codigo"]

    with ThreadPoolExecutor(2) as hilos:
        resultados = sorted(f.result() for f in (hilos.submit(cancelar), hilos.submit(separar_una)))

    linea = lineas_de(pedido_id)[producto]
    assert resultados in (["ESTADO_INCOMPATIBLE", "cancelada"], ["ESTADO_INCOMPATIBLE", "separada"])
    assert linea["s"] + linea["k"] <= 3


def test_tp016_una_caida_antes_del_commit_no_deja_nada_y_la_repeticion_crea_una_sola_reserva(monkeypatch):
    tienda, (producto,) = tienda_con_productos(1)
    cliente, clave = nuevo_cliente(), str(uuid4())
    pedir = lambda: client.post("/v1/checkouts", headers={"Clave-Operacion": clave, "Cliente-Id": str(cliente)},
                                json={"darkstore_id": str(tienda), "lineas": [{"producto_id": str(producto), "cantidad": 1}]})

    def caida(*args):
        raise RuntimeError("el proceso se detuvo antes del COMMIT")

    with monkeypatch.context() as parche:
        parche.setattr(reservas, "Jsonb", caida)
        with pytest.raises(RuntimeError):
            pedir()
    with pool.connection() as conn:
        assert conn.execute("SELECT count(*) FROM reserva WHERE cliente_id = %s", (cliente,)).fetchone()[0] == 0

    primera, segunda = pedir(), pedir()

    assert (primera.status_code, segunda.status_code) == (201, 201)
    assert segunda.headers.get("Resultado-Previo") == "true"
    with pool.connection() as conn:
        assert conn.execute("SELECT count(*) FROM reserva WHERE cliente_id = %s", (cliente,)).fetchone()[0] == 1
