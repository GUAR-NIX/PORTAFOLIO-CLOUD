-- Base transaccional de origen. No guarda quién edita (usuario o IP) ni los comentarios.
-- El título de una página de usuario sí puede contener su nombre: por eso el lago no se publica, solo los totales.
CREATE SCHEMA IF NOT EXISTS wiki;
CREATE SCHEMA IF NOT EXISTS control;

-- Estado actual de cada página editada durante la captura. Renombrar una página cambia su clave primaria.
CREATE TABLE IF NOT EXISTS wiki.pagina (
    wiki          text        NOT NULL,
    titulo        text        NOT NULL,
    espacio       int         NOT NULL,
    revision      bigint,
    bytes         int,
    ediciones     int         NOT NULL DEFAULT 1,
    ediciones_bot int         NOT NULL DEFAULT 0,
    nueva         boolean     NOT NULL DEFAULT false,
    actualizado   timestamptz NOT NULL,
    PRIMARY KEY (wiki, titulo)
);

-- Contadores por proyecto: pocas filas que se actualizan sin parar (el caso difícil para el orden del CDC).
CREATE TABLE IF NOT EXISTS wiki.proyecto (
    wiki          text        PRIMARY KEY,
    ediciones     bigint      NOT NULL DEFAULT 0,
    paginas_nuevas bigint     NOT NULL DEFAULT 0,
    borrados      bigint      NOT NULL DEFAULT 0,
    renombres     bigint      NOT NULL DEFAULT 0,
    bytes_netos   bigint      NOT NULL DEFAULT 0,
    actualizado   timestamptz NOT NULL
);

-- Marca de reanudación de la fuente: se guarda en la misma transacción que los cambios.
CREATE TABLE IF NOT EXISTS control.marca (
    id              int PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    ultimo_evento   text NOT NULL,
    eventos         bigint NOT NULL DEFAULT 0
);

-- Última posición aplicada de cada partición de la fuente: al reanudar, lo que ya se aplicó se descarta.
CREATE TABLE IF NOT EXISTS control.posicion (
    tema      text   NOT NULL,
    particion int    NOT NULL,
    posicion  bigint NOT NULL,
    PRIMARY KEY (tema, particion)
);

-- Testigo independiente del CDC: un trigger cuenta cada cambio dentro de la propia transacción.
CREATE TABLE IF NOT EXISTS control.conteo (
    tabla text NOT NULL,
    op    char(1) NOT NULL,
    n     bigint NOT NULL DEFAULT 0,
    PRIMARY KEY (tabla, op)
);

CREATE OR REPLACE FUNCTION control.contar() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO control.conteo AS c (tabla, op, n) VALUES (TG_TABLE_NAME, left(TG_OP, 1), 1)
    ON CONFLICT (tabla, op) DO UPDATE SET n = c.n + 1;
    RETURN NULL;
END $$;

DROP TRIGGER IF EXISTS contar ON wiki.pagina;
CREATE TRIGGER contar AFTER INSERT OR UPDATE OR DELETE ON wiki.pagina
    FOR EACH ROW EXECUTE FUNCTION control.contar();
DROP TRIGGER IF EXISTS contar ON wiki.proyecto;
CREATE TRIGGER contar AFTER INSERT OR UPDATE OR DELETE ON wiki.proyecto
    FOR EACH ROW EXECUTE FUNCTION control.contar();

-- Solo se publican las dos tablas de negocio.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_publication WHERE pubname = 'cdc') THEN
        CREATE PUBLICATION cdc FOR TABLE wiki.pagina, wiki.proyecto;
    END IF;
END $$;
