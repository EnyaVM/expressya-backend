BEGIN;
SET LOCAL search_path TO expressya, public;

-- DECISION de Ian (30 nov 2026, ADR-C7 revisado): el acceso usa JWT como dice el diseno (6.1 y 7.1).
-- El servidor no guarda el token; solo guarda los identificadores (jti) revocados al cerrar sesion,
-- asi que cerrar sesion corta el acceso al instante aunque el token no haya vencido.
-- Desactivar una cuenta mueve tokens_desde: ningun token emitido antes vuelve a servir,
-- ni siquiera si la cuenta se reactiva.
ALTER TABLE cuenta ADD COLUMN tokens_desde TIMESTAMPTZ NOT NULL DEFAULT '-infinity';

CREATE TABLE token_revocado (
  jti          UUID PRIMARY KEY,
  cuenta_id    UUID NOT NULL REFERENCES cuenta,
  expira_en    TIMESTAMPTZ NOT NULL,
  revocado_en  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

DROP TABLE sesion;

COMMIT;
