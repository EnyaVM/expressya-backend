# Anexo de cambios respecto del diseño de la Semana 3 (v1.1)

Base: SDD y OpenAPI 1.1 del Equipo 03. Convención: **[DD]** decisión del equipo, **[ST]** supuesto técnico, **PR-xx** propuesta no confirmada por el cliente, **Q-xx** pendiente.

## 1. Cobertura de contratos

| Contrato | Estado en el prototipo | Ruta o módulo |
|---|---|---|
| CL-01 Disponibilidad | Implementado; responde `darkstore_id`, `producto_id` y `disponibilidad` como el OpenAPI (la tabla 6.3 del PDF solo nombra `disponibilidad`; los tres campos cumplen ambos) | `GET /v1/darkstores/{id}/productos/{id}/disponibilidad` |
| CL-02 Checkout | Implementado (con PR-01) | `POST /v1/checkouts` |
| CL-03 Cierre de reserva | Implementado | `POST /v1/reservas/{id}/cierre` |
| CL-04 Intento de pago | Implementado | `POST /v1/pedidos/{id}/intentos-pago` |
| CL-05 Notificación de pasarela | Implementado | `POST /v1/pasarela/notificaciones` |
| CL-06 Verificación manual | Implementado | `POST /v1/intentos-pago/{id}/verificacion`, `POST /v1/reembolsos/{id}/verificacion` |
| CL-07 Confirmar compra | Interno | `pedidos.confirmar_compra` |
| CL-08 Separación | Implementado; responde el esquema `LineaPedido` (`linea_id`, `q`, `s`, `k`, `estado`) | `POST /v1/lineas-pedido/{id}/separaciones` |
| CL-09 Conteo físico | Implementado | `POST /v1/darkstores/{id}/productos/{id}/conteos` |
| CL-10 Reporte de faltante | Implementado | `POST /v1/lineas-pedido/{id}/faltantes` |
| CL-11 Retiro de reservas | Interno, síncrono | `faltantes.retirar_de_reservas_activas` |
| CL-12 Resolución D-05 | Implementado | `POST /v1/discrepancias/{id}/resolucion` |
| CL-13 Cancelación | Implementado (cliente) e interno (faltante) | `POST /v1/pedidos/{id}/cancelacion`, `cancelaciones.cancelar_cantidad_por_faltante` |
| CL-14 Daño | Implementado | `POST /v1/darkstores/{id}/productos/{id}/danos` |
| CL-15 Inspección y resolución | Implementado | `POST /v1/danos/{id}/inspecciones`, `POST /v1/inspecciones/{id}/resolucion` |
| CL-16 Reembolso | Interno | `pagos.solicitar_reembolso`, `pagos.enviar_reembolso` |
| CL-17 Reintento de reembolso | Implementado | `POST /v1/reembolsos/{id}/reintentos` |
| CL-18 Aviso | Interno; también lo usan las alertas de ADR-C11 | `avisos.registrar_aviso`, `alertas.revisar` |

Todas las operaciones exigen la Clave-Operacion como UUID v4 (ADR-11); una clave repetida mientras la primera sigue en curso espera su COMMIT y devuelve el mismo resultado (SDD 5.1).

## 2. Decisiones de construcción (ADR)

| ADR | Decisión | Motivo | Efecto en el diseño |
|---|---|---|---|
| ADR-C1 [DD] | Python 3.12 + FastAPI + psycopg 3, SQL explícito (ADR-09 revisado) | Lenguaje que domina el equipo | Ninguno en DDL ni contratos |
| ADR-C2 [DD] | La Clave-Operacion de CL-04 se guarda en `intento_pago` antes de cobrar, con candado de sesión en conexión dedicada | Una caída a medio camino no debe permitir un segundo cobro (DEF-03) y el pool no debe agotarse (DEF-02) | Migración `db/03`; mismo contrato |
| ADR-C3 [DD] | CL-11 corre en la misma transacción que detecta el faltante; el EV-03 se registra ya procesado | Atomicidad sin un consumidor más | `x-operaciones-internas` CL-11 sin cambio de efecto |
| ADR-C4 PR | Un conteo menor que E pasa la diferencia de E a N «en revisión»; si no cubre R + C se bloquea el producto (AT-4) | Respuestas del cliente P4 y P8; AT-07 | Usa saldos y movimientos existentes |
| ADR-C5 [DD] | CL-12 usa una sola regla: `unidades_validadas` son las unidades físicas confirmadas | Evita dos significados de la misma cifra | Esquema `ResolucionSolicitud` sin cambio |
| ADR-C6 [DD] | Reembolso `PRODUCTO_RETIRADO` por línea retirada durante el pago, al confirmar | Lo cobrado no debe superar el total vigente (DEF-10) | Usa `reserva_origen_id`, `producto_origen_id` y `uq_reembolso_linea_quitada` del DDL |
| ADR-C7 [DD] (revisado el 30 nov) | JWT HS256 como pide el diseño (6.1, 7.1), con lista de revocados: el servidor no guarda el token, solo el `jti` de los cerrados. Cookie HttpOnly + CSRF por pestaña y portal, o Bearer para la API. Duración de 8 h, decisión del equipo (ni el cliente ni el diseño la fijan) | Ian eligió JWT y pidió que cerrar sesión corte el acceso al instante; desactivar una cuenta invalida sus tokens anteriores aunque se reactive | Migración `db/05`; el secreto viene de `EXPRESSYA_JWT_SECRETO` (Vault en producción, 7.1) |
| ADR-C8 [DD] | Cuentas de cliente, de personal y de administración; administración consulta y da de alta, pero no opera | Sin suplantación (DEF-11) | Migración `db/04` (cuenta y auditoria_cuenta; la tabla sesion la retira `db/05`) |
| ADR-C9 [ST] | Pasarela simulada en `/simulador/modo`, solo administración | El desafío permite simular pagos | Fuera de los CL |
| ADR-C10 [DD] | Consultas de interfaz en `/v1/portal/*` | La página necesita listas que el OpenAPI no define | Solo lectura, con permisos por perfil |
| ADR-C11 | Alertas con CL-18: PV-05 a los 30 min de un pago o reembolso en verificación; HU-09 al abrir cualquier discrepancia, sin umbral (P11 y correcciones); RNF 8 / HU-18 con la tasa por tienda = pedidos con una línea cancelada por faltante validado entre pedidos confirmados [DD] | PV-05 lo pide el diseño (5.4, 8.1, TP-014); P11 confirma HU-09; el umbral de RNF 8 no lo ha dado el cliente | La tasa se ve en el portal; su alerta solo se activa si `EXPRESSYA_UMBRAL_CANCELACIONES` tiene un valor, y se registra una vez por tienda (Q-19) |
| ADR-C12 [DD] | Log de la aplicación en JSON con los campos del ejemplo de 8.4: `ts`, `correlacion`, `contrato`, `clave_operacion`, `objeto`, `objeto_id`, `resultado` y `duracion_ms`; sin cuerpos, cookies, Authorization ni CSRF | Sección 8.4 y TP-020; Ian eligió implementarlo | `app/registro.py`; el jsonlog de PostgreSQL es configuración del servidor (README) |
| ADR-C13 | Excepción a AT-6: si la pasarela confirma un reembolso que estaba marcado como FALLIDO, se acepta el CONFIRMADO | Ian eligió proteger contra la doble devolución que señaló la revisión docente (ADV-004): si se ignora, un reintento con CL-17 devolvería dos veces | AT-6 se mantiene para intentos de pago; la capacidad real de la pasarela sigue en Q-13 |

## 3. Cambios en la base de datos

| Archivo | Cambio |
|---|---|
| `db/02_precio_producto.sql` | Precio del producto para calcular totales |
| `db/03_clave_intento_pago.sql` | Clave y huella en el intento (ADR-C2) |
| `db/04_cuentas_y_sesiones.sql` | Cuentas, sesiones y auditoría (ADR-C8) |
| `db/05_jwt_revocados.sql` | `token_revocado` y `cuenta.tokens_desde`; retira `sesion` (ADR-C7 revisado) |
| `db/91_catalogo_c1.sql` | Catálogo de C1 como upsert, para editar precios sin reconstruir la demo |

## 4. Cambios respecto del análisis de la Semana 3

| Elemento del análisis | Qué cambió | Fuente |
|---|---|---|
| RF-08 y HU-03: un pago rechazado libera la reserva | La reserva sigue ACTIVA hasta su vencimiento y el cliente puede reintentar (RT-01) | Diseño final 5.4, paso 7 |
| RNF 1: descuento en 1 segundo como máximo | Se redacta como «la confirmación del pago y el compromiso del inventario ocurren en una sola operación atómica (CC-03)»; el segundo no lo dio el cliente | Documento de correcciones |
| RNF 3: asignar pedidos a otra tienda si una cae | Se reescribe como «la falla de una Dark Store no debe afectar la operación de las demás» (INV-08); no se reasignan pedidos | Respuesta del cliente P9; decisión 2 B de las correcciones, elegida por Ian |
| RF-18 y RF-19 | Se agregan desde las respuestas P12 y P4 | Documento de correcciones |
| Margen del disponible y nombre del rol | D = E − R − C; el rol que valida es SUPERVISOR | Documento de correcciones |

## 5. Lo que no se implementa, con razón, riesgo y efecto

| Elemento | Razón | Riesgo | Efecto en escenarios |
|---|---|---|---|
| Autenticación de la pasarela en CL-05 | Depende de Q-13 (capacidades del proveedor) | Una notificación falsa podría aplicarse | Ninguno en AT-05; se conserva cada notificación y su referencia |
| Entrega real de avisos (correo, SMS, push) | El desafío permite avisos visibles en bitácora | Ninguno para la demo | Los avisos se guardan y se ven en la página |
| Topología de producción (NGINX, dos nodos, réplica, Vault, TLS) | La construcción corre en el ambiente DEV de 7.2; proveedor y dimensionamiento dependen de Q-10 | Sin alta disponibilidad en la demo | Ninguno en AT-01 a AT-10 |
| Respaldos con WAL y restauración (TP-019) | Pertenecen a QA y dependen de Q-11 (RPO, RTO, frecuencia y custodia) | No hay compromiso de recuperación ante desastre | Ninguno en AT-01 a AT-10 |
| RNF 2 (99.5 % de disponibilidad) | Es una meta propuesta por el equipo que el cliente no ha aprobado (Q-12) y no se mide en una demo local | Ninguno para la demo | Ninguno |
| Umbral de la alerta de RNF 8 | El cliente no lo ha definido (P11 no fija umbral) | La tasa se ve, pero no avisa hasta tener el valor | Ninguno; se pregunta en Q-19 |
| Momento exacto de «inicio de preparación» | Q-07; se usa la primera unidad separada (s > 0) | Si el cliente define otro evento, cambia PREPARACION_INICIADA | AT de cancelación |
| Plazo máximo para validar un faltante | Q-16 | Un producto puede quedar bloqueado mientras no se resuelva | Ninguno en AT-07 y AT-08 |
| PR-01 una reserva activa por cliente | Propuesta del equipo pendiente de Q-18 | Si el cliente la rechaza, se retira el índice y el código `CHECKOUT_ACTIVO` | AT-01 no depende de ella |
| Quién es «persona» o «rol» en la doble autorización | Q-06; se exige que inspector y autorizador sean usuarios distintos | Si el cliente pide otra regla, cambia la validación D-09 | CL-15 |

## 6. Preguntas abiertas

Para el cliente: Q-18 (PR-01), Q-06 (doble autorización: personas o roles), Q-07 (inicio de preparación), Q-16 (plazo de faltantes), Q-11 (RPO, RTO y respaldos), Q-12 (metas de servicio) y **Q-19 (nueva): ¿qué tasa de cancelaciones parciales por falta de inventario debe disparar la alerta de RNF 8, y con qué frecuencia se repite?** Para el proveedor de pagos: Q-13. Ninguna se trata como aprobada; el código usa la opción indicada en la sección 5 hasta tener respuesta.
