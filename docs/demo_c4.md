# Guion de la demostración en vivo (C4)

Responsable: Ian Maximiliano Molina Zavala. Duración aproximada: 15 minutos. Todo corre en la Mac con PostgreSQL 16 (Docker) y la pasarela de prueba; no hay cargos reales.

## 0. Antes de empezar

1. Abre Docker Desktop y luego **Iniciar ExpressYa.command**. Si había una versión abierta, el lanzador la cierra y arranca la nueva.
2. En la terminal del repositorio, muestra el commit y las pruebas (exigencia del reporte del profesor del 24 de noviembre):
   ```bash
   git log -1 --oneline
   python -m pytest -q
   ```
3. Abre una pestaña nueva (Cmd+T, no duplicada) por cuenta. Las claves están en `cuentas_demo.txt`:

| Pestaña | Dirección | Cuenta |
|---|---|---|
| Cliente | http://127.0.0.1:8001 | `cliente.demo` |
| Picker | http://127.0.0.1:8001/interno/ | `picker.norte` |
| Supervisor | http://127.0.0.1:8001/interno/ | `supervisor.norte` |
| Responsable | http://127.0.0.1:8001/interno/ | `responsable.norte` |
| Administración | http://127.0.0.1:8001/interno/ | `admin` |

Cada pestaña conserva su propia cuenta (JWT por pestaña y portal).

## 1. C1: reserva de 300 s sin sobreventa

1. **Cliente:** elige Dark Store Norte, agrega dos productos a la bolsa y pulsa **Reservar y continuar** (CL-02).
2. El pedido queda `PENDIENTE_DE_PAGO` con su reserva `ACTIVA`; el contador de 300 s usa la hora del servidor.
3. **Picker:** en el panel de Norte, el inventario muestra R aumentado; el cliente solo ve «disponible» o «agotado» (P10).
4. La carrera por la última unidad se muestra con su prueba: `python -m pytest -q -k ultima_unidad` (TP-006).

## 2. C2: pago, verificación y alerta de 30 minutos

1. **Cliente:** pulsa **Pagar**. La pasarela de prueba aprueba y el pedido pasa a `CONFIRMADO` (CL-04, CL-07).
2. **Administración:** en «Pasarela de prueba», pon el cobro en `NO_RESPONDER`.
3. **Cliente:** reserva y paga otro pedido. La respuesta es 202 y el pago queda `EN_VERIFICACION`; un segundo intento recibe `INTENTO_ABIERTO` (TP-014, TP-017).
4. **Responsable:** abre el pedido y resuelve el pago con evidencia (CL-06). Si pasan 30 minutos sin resolverlo, el servidor deja el aviso «Pago en verificación por 30 minutos» (PV-05); se muestra con `python -m pytest -q -k pv05`.
5. **Administración:** regresa la pasarela a `APROBAR`.

## 3. C3: separación, faltante y cancelación parcial

1. **Picker:** abre el pedido confirmado y pulsa **Separar unidades** en la primera línea (CL-08). Con al menos una unidad separada, la cancelación del cliente ya no procede (PREPARACION_INICIADA, Q-07).
2. **Picker:** en la segunda línea, escribe la evidencia y pulsa **Reportar faltante (CL-10)**. El producto queda `BLOQUEADO` en Norte y la línea `NO_SURTIBLE`.
3. **Supervisor:** en «Avisos de la tienda» aparece «Nueva discrepancia de inventario» (HU-09). Registra el conteo físico (CL-09) y resuelve la discrepancia con D-05 (CL-12).
4. **Cliente:** el pedido muestra la línea cancelada, el aviso «Se canceló parte de tu pedido» y la devolución de esa línea (RF-18, P12). El resto del pedido sigue (P5).
5. **Responsable o supervisor:** el indicador «Cancelaciones por faltante» muestra la tasa de la tienda; el umbral aparece «sin definir» porque lo fija el cliente (RNF 8, Q-19).

## 4. Daños con dos personas

1. **Personal de tienda** (`personal.norte`): reporta un daño (CL-14).
2. **Inspector** (`inspector.norte`): lo marca APTA (CL-15).
3. **Autorizador** (`autorizador.norte`): lo reincorpora. Si el inspector intenta autorizarse a sí mismo, el servidor responde 422 (D-09, TP-008).

## 5. Seguridad

1. **Administración** puede ver todo, pero si intenta operar un pedido recibe 403.
2. **Cliente:** pulsa **Cerrar sesión**. El JWT queda revocado al instante aunque no haya vencido (SEG-03).
3. En la terminal del servidor, cada solicitud deja una línea JSON con `correlacion`, `contrato`, `clave_operacion`, `objeto`, `resultado` y `duracion_ms`, sin contraseñas, tokens ni cookies (TP-020).

## 6. Evidencia para cerrar

- `docs/matriz_trazabilidad.md`: casos AT-01 a AT-10, C3, C4, seguridad, alertas y log, y la tabla TP-001 a TP-020.
- `docs/defectos_y_regresiones.md`, `docs/defensa_ia.md`, `docs/anexo_cambios_semana3.md` y `docs/bitacora_ub_mode.md`.
