import platform
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

import psycopg

from app.db import DATABASE_URL

RAIZ = Path(__file__).resolve().parent.parent
JUNIT = RAIZ / "evidencia" / "junit_final.xml"
SALIDA = RAIZ / "docs" / "matriz_trazabilidad.md"

CASOS = [
    ("AT-01", "Última unidad: dos compradores concurrentes, una sola reserva, sin saldo negativo",
     "RC-01, AT-1, SDD 5.1 (bloqueo de inventario)", "reservas.crear_checkout", "CL-02",
     ["test_checkout.py::test_la_ultima_unidad_la_gana_exactamente_un_cliente",
      "test_idempotencia_reservas.py::test_carrera_misma_clave_un_registro_y_un_solo_efecto"]),
    ("AT-02", "Reserva vigente a los 299 s y vencida a los 300 s; sin compromiso posterior",
     "RN-02, trigger controlar_reserva (TTL 300 s)", "reservas.exigir_reserva_vigente, pedidos.confirmar_compra", "CL-02, CL-07",
     ["test_at02_limite_300s.py::test_at02_a_los_299_s_la_reserva_sigue_vigente",
      "test_at02_limite_300s.py::test_at02_a_los_300_s_la_reserva_ya_vencio",
      "test_at02_limite_300s.py::test_at02_una_aprobacion_a_los_300_s_no_compromete_y_se_reembolsa"]),
    ("AT-03", "Pago rechazado: sin pedido pagado ni retención indefinida",
     "CL-04, RT-01", "pagos._cobrar, reservas.expirar_vencidas", "CL-04",
     ["test_c2_pagos.py::test_pago_rechazado_deja_la_reserva_activa_y_permite_reintentar",
      "test_ciclos.py::test_el_ciclo_de_vencimiento_expira_una_reserva_vencida"]),
    ("AT-04", "Pago confirmado después del TTL: no revive la reserva; reembolso",
     "CL-07 caso B, CL-16", "pedidos._reembolsar_pago_tardio", "CL-07",
     ["test_c2_confirmacion.py::test_caso_b_pago_tardio_reembolsa_el_100_por_ciento_sin_revivir_la_reserva",
      "test_c2_confirmacion.py::test_carrera_pago_contra_vencimiento_gana_una_sola_sentencia"]),
    ("AT-05", "Callback duplicado: no duplica cargo, compromiso ni reembolso",
     "CL-05, notificacion_pasarela (PK objeto+referencia)", "pagos.aplicar_notificacion", "CL-05",
     ["test_c2_pagos.py::test_notificacion_repetida_no_cambia_nada",
      "test_c2_confirmacion.py::test_evento_repetido_no_duplica_el_efecto",
      "test_c2_confirmacion.py::test_cobro_duplicado_se_reembolsa_y_el_inventario_se_compromete_una_sola_vez"]),
    ("AT-06", "Timeout financiero: estado desconocido hasta conciliar, sin reintento ciego",
     "CL-04 (202 EN_VERIFICACION), CL-06", "pagos._cerrar_intento, pagos.recuperar_intentos_iniciados", "CL-04, CL-06",
     ["test_c2_pagos.py::test_sin_respuesta_de_la_pasarela_responde_202_en_verificacion",
      "test_c2_recuperacion.py::test_repetir_la_peticion_por_timeout_no_duplica_el_cobro",
      "test_c2_recuperacion.py::test_un_intento_iniciado_viejo_pasa_a_en_verificacion_sin_volver_a_cobrar"]),
    ("AT-07", "Existencia lógica 10, física 8: incidencia y disponibilidad incierta bloqueada",
     "CL-09, CL-12, P4/P8 (unidades en revisión)", "faltantes.registrar_conteo, faltantes.resolver_discrepancia", "CL-09, CL-12",
     ["test_cl09_conteo.py::test_at07_diez_registradas_ocho_contadas_deja_dos_en_revision",
      "test_cl12_resolucion.py::test_at07_resolver_la_diferencia_ajusta_existencias_y_libera_lo_que_estaba_en_revision"]),
    ("AT-08", "Cinco líneas, una faltante: las otras cuatro continúan",
     "CL-10, D-05", "faltantes.reportar_faltante, faltantes.repartir", "CL-10, CL-12",
     ["test_cl10_faltante.py::test_at08_las_otras_lineas_se_siguen_separando_y_la_faltante_no",
      "test_cl12_resolucion.py::test_at08_cinco_lineas_una_faltante_cancela_solo_lo_que_falta_y_las_otras_continuan"]),
    ("AT-09", "Reembolso parcial repetido: efecto económico aplicado una vez",
     "CL-13 interno, CL-16, uq cancelacion_id", "cancelaciones.cancelar_cantidad_por_faltante", "CL-12, CL-13",
     ["test_cancelaciones.py::test_aplicar_dos_veces_el_mismo_faltante_no_duplica_el_reembolso",
      "test_cl12_resolucion.py::test_resolver_dos_veces_da_409_y_la_misma_clave_devuelve_la_respuesta_guardada"]),
    ("AT-10", "Caída tras persistir y antes de notificar: estado y evento recuperables",
     "EV-01 en la misma transacción, recuperación", "pedidos.procesar_eventos_pendientes, pagos.recuperar_reembolsos_sin_enviar", "CL-07, CL-16",
     ["test_c2_recuperacion.py::test_un_evento_sin_procesar_se_reprocesa_una_sola_vez",
      "test_robustez.py::test_caida_tras_el_cobro_conserva_la_clave_y_no_cobra_otra_vez",
      "test_robustez.py::test_caida_antes_de_enviar_el_reembolso_se_recupera"]),
    ("C3-HIST", "Historial: quién, qué, cuándo, por qué y cómo afectó al pedido",
     "movimiento_inventario de solo inserción, v_reconstruccion_saldos", "faltantes.registrar_movimiento", "CL-09 a CL-12",
     ["test_cl12_resolucion.py::test_la_resolucion_queda_en_el_historial_con_quien_la_autorizo",
      "test_reservas_cierre.py::test_el_saldo_se_reconstruye_desde_los_movimientos"]),
    ("C3-SEP", "Separación sin sobreseparar bajo concurrencia",
     "CL-08, AT-3 del SDD", "pedidos.separar_cantidad", "CL-08",
     ["test_cl08_separacion.py::test_cl08_concurrencia_no_sobresepara",
      "test_cl08_separacion.py::test_cl08_rechaza_cantidad_excesiva"]),
    ("C3-CANC", "Cancelación del cliente antes de preparar, con reembolso y aviso",
     "CL-13, PV-08", "cancelaciones.cancelar_pedido_cliente", "CL-13",
     ["test_portal.py::test_cancelacion_reembolso_y_aviso_visibles",
      "test_portal.py::test_cl08_real_impide_cancelacion_y_se_refleja_en_portal"]),
    ("C3-RETIRO", "Producto retirado durante el pago: se reembolsa lo retirado",
     "CL-11, CL-07, uq_reembolso_linea_quitada", "pedidos.reembolsar_productos_retirados", "CL-07, CL-11",
     ["test_cl11_sobrecobro.py::test_producto_retirado_durante_el_pago_se_reembolsa_al_confirmar",
      "test_cl11_sobrecobro.py::test_dos_productos_retirados_reembolsan_cada_uno_una_vez"]),
    ("C3-DANO", "Daño, inspección y reincorporación con dos personas distintas",
     "CL-14, CL-15, D-09", "danos.reportar_dano, danos.resolver_inspeccion", "CL-14, CL-15",
     ["test_cl14_cl15_danos.py::test_un_dano_que_deja_deficit_bloquea_y_abre_discrepancia_d05",
      "test_cl14_cl15_danos.py::test_at07_reincorporar_lo_apto_exige_una_segunda_persona",
      "test_cl14_cl15_danos.py::test_quien_inspecciona_no_puede_autorizar_su_propia_inspeccion"]),
    ("C4-E2E", "Flujo completo: checkout, pago, faltante, cancelación parcial y reembolso",
     "C1 a C3 integrados", "módulos M01 a M06", "CL-02 a CL-16",
     ["test_e2e_c4.py::test_flujo_completo_checkout_pago_faltante_cancelacion_y_reembolso"]),
    ("SEG-01", "Identidad por JWT: nadie opera como otro cliente o empleado",
     "RNF-06 (RBAC), 6.1 y securitySchemes jwt", "seguridad.Autenticacion", "Todos",
     ["test_cuentas.py::test_sin_sesion_un_id_de_cliente_inventado_no_sirve",
      "test_cuentas.py::test_con_sesion_no_se_puede_suplantar_a_otro_cliente",
      "test_cuentas.py::test_administracion_consulta_todo_pero_no_opera"]),
    ("SEG-02", "Perfiles validados en la tienda del pedido, sesiones por pestaña y cuentas auditadas",
     "asignacion_rol, auditoria_cuenta", "cuentas.dar_de_alta, cuentas.cambiar_acceso", "Cuentas",
     ["test_cuentas.py::test_administracion_da_de_alta_personal_con_perfiles_y_queda_auditado",
      "test_cuentas.py::test_desactivar_una_cuenta_corta_su_sesion_abierta",
      "test_permisos_por_tienda.py::test_un_responsable_de_otra_tienda_no_aprueba_el_pago",
      "test_cuentas.py::test_tienda_e_interno_conservan_su_propia_sesion_en_el_mismo_navegador",
      "test_cuentas.py::test_dos_cuentas_internas_conviven_en_pestanas_del_mismo_navegador"]),
    ("SEG-03", "JWT firmado; cerrar sesión lo revoca al instante y uno alterado o vencido no entra",
     "6.1, 7.1 (llaves JWT en Vault), ADR-C7", "seguridad.emitir_token, seguridad.leer_sesion", "Cuentas",
     ["test_cuentas.py::test_el_token_es_un_jwt_firmado_con_identificador_y_vencimiento",
      "test_cuentas.py::test_cerrar_sesion_revoca_el_jwt_aunque_no_haya_vencido",
      "test_cuentas.py::test_un_jwt_alterado_no_abre_sesion",
      "test_cuentas.py::test_un_jwt_vencido_no_abre_sesion",
      "test_cuentas.py::test_reactivar_una_cuenta_no_revive_sus_sesiones_anteriores"]),
    ("ALR-01", "Alertas: pago o reembolso 30 min en verificación, discrepancia nueva y tasa de cancelaciones",
     "PV-05, HU-09 (P11), RNF 8 / HU-18", "alertas.revisar, faltantes.abrir_discrepancia", "CL-18",
     ["test_alertas.py::test_pv05_avisa_una_sola_vez_un_pago_en_verificacion_por_30_minutos",
      "test_alertas.py::test_pv05_avisa_un_reembolso_en_verificacion_por_30_minutos",
      "test_alertas.py::test_hu09_abrir_una_discrepancia_avisa_al_supervisor_de_la_tienda",
      "test_alertas.py::test_rnf08_el_portal_muestra_la_tasa_de_cancelaciones_por_falta_de_inventario",
      "test_alertas.py::test_rnf08_sin_umbral_definido_no_hay_alerta"]),
    ("OBS-01", "Log JSON con correlación, contrato, clave, objeto, resultado y duración, sin datos sensibles",
     "8.4", "registro.RegistroDeSolicitudes", "Todos",
     ["test_registro_json.py::test_cada_solicitud_deja_una_linea_json_con_correlacion_contrato_clave_y_duracion",
      "test_registro_json.py::test_tp020_los_logs_no_llevan_claves_tokens_ni_cookies"]),
]

TP = [
    ("TP-001", "Expiración a los 300 s", ["test_reservas_cierre.py::test_una_reserva_vencida_expira_y_regresa_las_unidades",
                                         "test_ciclos.py::test_el_ciclo_de_vencimiento_expira_una_reserva_vencida"]),
    ("TP-002", "Repeticiones de CL-04 y de la notificación", ["test_c2_pagos.py::test_misma_clave_devuelve_la_respuesta_guardada",
                                                            "test_c2_pagos.py::test_misma_clave_con_otro_monto_da_conflicto_de_clave",
                                                            "test_c2_pagos.py::test_notificacion_repetida_no_cambia_nada"]),
    ("TP-003", "Faltante: bloqueo, NO_SURTIBLE y retiro de reservas", ["test_cl10_faltante.py::test_picker_reporta_faltante_y_bloquea_solo_ese_producto",
                                                                      "test_cl10_faltante.py::test_el_faltante_marca_las_lineas_de_otros_pedidos_y_retira_reservas_activas"]),
    ("TP-004", "Asignación FIFO de D-05 y doble resolución", ["test_cl12_resolucion.py::test_d05_reparte_por_orden_de_compromiso_y_cancela_al_ultimo",
                                                             "test_cl12_resolucion.py::test_resolver_dos_veces_da_409_y_la_misma_clave_devuelve_la_respuesta_guardada"]),
    ("TP-005", "Pago tardío: caso B con reembolso del 100 %", ["test_c2_confirmacion.py::test_caso_b_pago_tardio_reembolsa_el_100_por_ciento_sin_revivir_la_reserva"]),
    ("TP-006", "Última unidad con compradores simultáneos", ["test_checkout.py::test_la_ultima_unidad_la_gana_exactamente_un_cliente"]),
    ("TP-007", "Disponible o agotado por tienda, sin cantidades", ["test_tp_diseno.py::test_tp007_la_disponibilidad_es_por_tienda_y_nunca_muestra_cantidades",
                                                                  "test_portal.py::test_catalogo_publico_no_expone_saldos"]),
    ("TP-008", "Reincorporar o desechar con dos personas", ["test_cl14_cl15_danos.py::test_at07_reincorporar_lo_apto_exige_una_segunda_persona",
                                                           "test_cl14_cl15_danos.py::test_quien_inspecciona_no_puede_autorizar_su_propia_inspeccion",
                                                           "test_cl14_cl15_danos.py::test_una_inspeccion_se_resuelve_una_sola_vez",
                                                           "test_cl14_cl15_danos.py::test_lo_no_apto_se_desecha_y_no_se_puede_reincorporar"]),
    ("TP-009", "TTL inmutable en el DDL", ["test_tp_diseno.py::test_tp009_el_plazo_no_se_mueve_y_no_se_expira_antes_de_tiempo",
                                         "test_tp_diseno.py::test_tp009_una_reserva_cerrada_no_se_reactiva"]),
    ("TP-010", "Empate pago contra vencimiento", ["test_c2_confirmacion.py::test_carrera_pago_contra_vencimiento_gana_una_sola_sentencia",
                                                 "test_at02_limite_300s.py::test_at02_una_aprobacion_a_los_300_s_no_compromete_y_se_reembolsa"]),
    ("TP-011", "Reembolso con respuesta perdida y uno a la vez", ["test_c2_reembolsos.py::test_reembolso_sin_respuesta_queda_en_verificacion_sin_reenviar_y_el_segundo_espera",
                                                                 "test_c2_reembolsos.py::test_cl17_solo_reintenta_desde_reembolso_fallido",
                                                                 "test_c2_reembolsos.py::test_el_reembolso_nunca_supera_lo_cobrado"]),
    ("TP-012", "PR-01: un checkout ACTIVA por cliente (propuesta, Q-18)", ["test_checkout.py::test_un_cliente_con_checkout_activo_no_puede_abrir_otro"]),
    ("TP-013", "Separar contra cancelar a la vez", ["test_tp_diseno.py::test_tp013_separar_y_cancelar_a_la_vez_nunca_pasan_de_q",
                                                   "test_cl08_separacion.py::test_cl08_concurrencia_no_sobresepara"]),
    ("TP-014", "Timeout de pasarela, intento abierto y alerta a los 30 min", ["test_c2_pagos.py::test_sin_respuesta_de_la_pasarela_responde_202_en_verificacion",
                                                                             "test_c2_pagos.py::test_con_intento_abierto_otro_pago_da_intento_abierto",
                                                                             "test_alertas.py::test_pv05_avisa_una_sola_vez_un_pago_en_verificacion_por_30_minutos"]),
    ("TP-015", "Saldos no negativos (tr_saldo_*)", ["test_cl14_cl15_danos.py::test_un_dano_que_deja_deficit_bloquea_y_abre_discrepancia_d05",
                                                   "test_checkout.py::test_pedir_mas_de_lo_disponible_da_sin_disponible"]),
    ("TP-016", "Caída antes del COMMIT", ["test_tp_diseno.py::test_tp016_una_caida_antes_del_commit_no_deja_nada_y_la_repeticion_crea_una_sola_reserva"]),
    ("TP-017", "Dos intentos distintos del mismo pedido", ["test_c2_pagos.py::test_con_intento_abierto_otro_pago_da_intento_abierto",
                                                          "test_c2_confirmacion.py::test_cobro_duplicado_se_reembolsa_y_el_inventario_se_compromete_una_sola_vez"]),
    ("TP-018", "Cancelación del cliente y preparación iniciada", ["test_cancelaciones.py::test_cliente_cancela_pedido_confirmado_y_recibe_reembolso_total",
                                                                 "test_cancelaciones.py::test_preparacion_iniciada_impide_la_cancelacion_del_cliente"]),
    ("TP-019", "Restauración con WAL", []),
    ("TP-020", "Log sin datos sensibles", ["test_registro_json.py::test_tp020_los_logs_no_llevan_claves_tokens_ni_cookies"]),
]

SIN_AUTOMATIZAR = {"TP-019": "No ejecutada: es de QA con la topología de la sección 7 y depende de Q-11 (RPO, RTO y respaldos); "
                             "declarada en el anexo de cambios"}


def correr_pruebas() -> None:
    subprocess.run([sys.executable, "scripts/reconstruir_base.py"], cwd=RAIZ, check=True)
    subprocess.run([sys.executable, "-m", "pytest", "-q", f"--junitxml={JUNIT}"], cwd=RAIZ)


def resultados() -> dict[str, str]:
    salida = {}
    for caso in ET.parse(JUNIT).getroot().iter("testcase"):
        archivo = caso.get("classname").split(".")[-1] + ".py"
        nombre = caso.get("name").split("[")[0]
        fallo = any(h.tag in ("failure", "error") for h in caso)
        previo = salida.get(f"{archivo}::{nombre}", "PASA")
        salida[f"{archivo}::{nombre}"] = "FALLA" if fallo or previo == "FALLA" else "PASA"
    return salida


def resultado_de(pruebas: list[str], obtenidos: dict[str, str]) -> str:
    estados = [obtenidos.get(p, "NO EJECUTADA") for p in pruebas]
    return "PASA" if all(e == "PASA" for e in estados) else "FALLA: " + ", ".join(
        p for p, e in zip(pruebas, estados) if e != "PASA")


def ambiente() -> list[str]:
    with psycopg.connect(DATABASE_URL) as conn:
        postgres = conn.execute("SHOW server_version").fetchone()[0]
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=RAIZ, capture_output=True, text=True).stdout.strip()
    return [f"- Commit: `{commit}`", f"- Fecha: {datetime.now().isoformat(timespec='seconds')}",
            f"- Python {platform.python_version()}, PostgreSQL {postgres}, FastAPI {version('fastapi')}, "
            f"psycopg {version('psycopg')}, pytest {version('pytest')}"]


def conteo_junit() -> tuple[int, int]:
    raiz = ET.parse(JUNIT).getroot()
    suite = raiz if raiz.tag == "testsuite" else raiz.find("testsuite")
    return int(suite.get("tests")), int(suite.get("failures")) + int(suite.get("errors"))


def generar(obtenidos: dict[str, str]) -> str:
    casos, fallas = conteo_junit()
    filas = [f"| {i} | {req} | {dis} | `{cod}` ({cl}) | {'<br>'.join(f'`{p}`' for p in pr)} | Automatizada | {resultado_de(pr, obtenidos)} |"
             for i, req, dis, cod, cl, pr in CASOS]
    return "\n".join([
        "# Matriz Requisito → Diseño → Código → Prueba → Resultado",
        "",
        "Generada por `python -m scripts.evidencia_final` sobre una base reconstruida desde `db/*.sql`.",
        "",
        *ambiente(),
        f"- Suite completa: {casos - fallas} de {casos} casos pasan ({fallas} fallan)",
        "",
        "| ID | Requisito | Diseño | Código (contrato) | Pruebas | Tipo | Resultado |",
        "|---|---|---|---|---|---|---|",
        *filas,
        "",
        "## Pruebas críticas del diseño (TP-001 a TP-020, sección 10.2)",
        "",
        "| TP | Qué comprueba | Pruebas automáticas | Resultado |",
        "|---|---|---|---|",
        *[f"| {tp} | {que} | {'<br>'.join(f'`{p}`' for p in pr) or '—'} | {SIN_AUTOMATIZAR.get(tp) or resultado_de(pr, obtenidos)} |"
          for tp, que, pr in TP],
        "",
        "Además de lo automatizado, el recorrido en navegador (sección 9 del README) se hace a mano en la demostración.",
        "",
    ])


if __name__ == "__main__":
    correr_pruebas()
    SALIDA.write_text(generar(resultados()), encoding="utf-8")
    print(f"Matriz escrita en {SALIDA.relative_to(RAIZ)}")
