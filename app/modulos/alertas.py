import os

from app.db import pool
from app.modulos.avisos import registrar_aviso

MINUTOS_EN_VERIFICACION = 30

TASA_DE_CANCELACIONES = """
    SELECT count(*) FILTER (WHERE confirmado)::int AS pedidos_confirmados,
           count(*) FILTER (WHERE cancelado)::int AS pedidos_con_cancelacion,
           round(coalesce(count(*) FILTER (WHERE cancelado)::numeric / nullif(count(*) FILTER (WHERE confirmado), 0), 0), 4)::text AS tasa
    FROM (SELECT p.pedido_id,
                 EXISTS (SELECT 1 FROM linea_pedido lp WHERE lp.pedido_id = p.pedido_id) AS confirmado,
                 EXISTS (SELECT 1 FROM cancelacion_linea cl WHERE cl.pedido_id = p.pedido_id
                         AND cl.causa = 'FALTANTE_VALIDADO') AS cancelado
          FROM pedido p WHERE p.darkstore_id = %s) pedidos
"""

VERIFICACIONES_VENCIDAS = {
    "PAGO_EN_VERIFICACION_30_MIN": """
        SELECT 'INTENTO_PAGO', i.intento_id, i.pedido_id FROM intento_pago i
        WHERE i.estado = 'EN_VERIFICACION' AND i.fecha_inicio <= clock_timestamp() - make_interval(mins => %s)
          AND NOT EXISTS (SELECT 1 FROM aviso a WHERE a.tipo = %s AND a.origen_id = i.intento_id)""",
    "REEMBOLSO_EN_VERIFICACION_30_MIN": """
        SELECT 'REEMBOLSO', r.reembolso_id, r.pedido_id FROM intento_pago i
        JOIN reembolso r ON r.reembolso_id = i.reembolso_actual_id
        WHERE i.estado = 'REEMBOLSO_EN_VERIFICACION' AND r.fecha_envio <= clock_timestamp() - make_interval(mins => %s)
          AND NOT EXISTS (SELECT 1 FROM aviso a WHERE a.tipo = %s AND a.origen_id = r.reembolso_id)""",
}


def umbral_de_cancelaciones() -> float | None:
    try:
        umbral = float(os.getenv("EXPRESSYA_UMBRAL_CANCELACIONES", ""))
    except ValueError:
        return None
    return umbral if 0 <= umbral <= 1 else None


def avisar_verificaciones_vencidas(conn) -> int:
    avisos = 0
    for tipo, consulta in VERIFICACIONES_VENCIDAS.items():
        for origen_tipo, origen_id, pedido_id in conn.execute(consulta, (MINUTOS_EN_VERIFICACION, tipo)).fetchall():
            registrar_aviso(conn, tipo, origen_tipo, origen_id, pedido_id=pedido_id)
            avisos += 1
    return avisos


def avisar_tasa_alta(conn) -> int:
    umbral = umbral_de_cancelaciones()
    if umbral is None:
        return 0
    tiendas = [fila[0] for fila in conn.execute(
        "SELECT d.darkstore_id FROM dark_store d WHERE NOT EXISTS "
        "(SELECT 1 FROM aviso a WHERE a.tipo = 'TASA_CANCELACIONES_ALTA' AND a.origen_id = d.darkstore_id)").fetchall()]
    altas = [t for t in tiendas if float(conn.execute(TASA_DE_CANCELACIONES, (t,)).fetchone()[2]) > umbral]
    for tienda in altas:
        registrar_aviso(conn, "TASA_CANCELACIONES_ALTA", "DARK_STORE", tienda)
    return len(altas)


def revisar() -> int:
    with pool.connection() as conn:
        return avisar_verificaciones_vencidas(conn) + avisar_tasa_alta(conn)
