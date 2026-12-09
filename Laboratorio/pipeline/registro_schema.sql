-- Registro de experimentos del Laboratorio (datos\laboratorio.db, SQLite).
-- Cada backtest que se lance, venga de donde venga, deja una fila en `experimentos`:
-- así se puede contar cuántos intentos se han hecho (sesgo de selección) y aprender de los fallos.
-- Periodo reservado común: 2026-09-01 hasta hoy, SOLO para la validación final.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS hipotesis (
    id            TEXT PRIMARY KEY,
    creado_en     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    origen        TEXT,
    familia       TEXT,                 -- reversión, tendencia, ruptura, estacionalidad...
    texto_previo  TEXT NOT NULL,        -- la idea escrita ANTES de ver ningún resultado
    estado        TEXT NOT NULL DEFAULT 'abierta'
);

CREATE TABLE IF NOT EXISTS costes_ftmo (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    simbolo             TEXT NOT NULL,
    vigente_desde       TEXT NOT NULL,
    spread_mediano_pts  REAL,
    spread_p90_pts      REAL,
    comision_eur_lote   REAL,
    swap_largo          REAL,
    swap_corto          REAL,
    fuente              TEXT,
    UNIQUE (simbolo, vigente_desde)
);

CREATE TABLE IF NOT EXISTS experimentos (
    id                      TEXT PRIMARY KEY,   -- uuid4
    creado_en               TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    origen                  TEXT NOT NULL CHECK (origen IN ('laboratorio', 'taller_eas', 'leccion', 'criterio_prompt')),
    hipotesis_id            TEXT REFERENCES hipotesis(id),
    hipotesis_previa        TEXT,               -- texto libre si no hay fila en `hipotesis`
    estrategia              TEXT,
    ea_id                   TEXT,
    version_codigo          TEXT,               -- commit git o hash del .mq5
    simbolo                 TEXT,
    tf                      TEXT,
    parametros_json         TEXT,
    modelo_tester           INTEGER,            -- 0 todos los ticks, 1 OHLC M1, 4 ticks reales
    tramo                   TEXT CHECK (tramo IN ('completo', 'is', 'oos', 'reservado') OR tramo GLOB 'wfo_[0-9]*'),
    periodo_desde           TEXT,
    periodo_hasta           TEXT,
    toca_periodo_reservado  INTEGER NOT NULL DEFAULT 0 CHECK (toca_periodo_reservado IN (0, 1)),
    coste_modelo_id         INTEGER REFERENCES costes_ftmo(id),
    metrica_principal       TEXT,
    neto_eur                REAL,
    pf                      REAL,
    sharpe                  REAL,
    r_medio                 REAL,
    dd_pct                  REAL,
    n_operaciones           INTEGER,
    veredicto               TEXT CHECK (veredicto IN ('aprobado', 'descartado', 'pendiente')),
    motivo                  TEXT,
    informe_ruta            TEXT,
    duracion_s              REAL,
    cola_id                 INTEGER,            -- trabajo del lanzador que lo produjo
    pasada                  INTEGER,            -- nº de pasada si viene de una optimización
    etapa                   TEXT                -- paso del embudo: criba, optimizacion, meseta, wfo_is, wfo_oos,
                                                -- estres_ticks, estres_spread, montecarlo, examen
);

CREATE INDEX IF NOT EXISTS ix_exp_creado ON experimentos (creado_en);
CREATE INDEX IF NOT EXISTS ix_exp_hipotesis ON experimentos (hipotesis_id);
CREATE INDEX IF NOT EXISTS ix_exp_ea ON experimentos (ea_id, simbolo, tf);

-- Cola de trabajos del lanzador (pipeline\lanzador.py). spec_json describe el backtest u optimización.
CREATE TABLE IF NOT EXISTS cola (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    creado_en     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    prioridad     INTEGER NOT NULL DEFAULT 5,          -- menor = antes
    estado        TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente', 'en_curso', 'hecho', 'error')),
    spec_json     TEXT NOT NULL,
    terminal      TEXT,
    inicio        TEXT,
    fin           TEXT,
    n_pasadas     INTEGER,
    resultado_json TEXT,
    error         TEXT
);
CREATE INDEX IF NOT EXISTS ix_cola_estado ON cola (estado, prioridad, id);

-- Intentos por origen y semana ISO (para vigilar cuántas pruebas se hacen).
CREATE VIEW IF NOT EXISTS v_intentos_semana AS
SELECT origen,
       strftime('%Y', date(creado_en, '-3 days', 'weekday 4')) || '-W' || printf('%02d', (strftime('%j', date(creado_en, '-3 days', 'weekday 4')) - 1) / 7 + 1) AS semana,
       COUNT(*) AS n
FROM experimentos
GROUP BY origen, semana;
