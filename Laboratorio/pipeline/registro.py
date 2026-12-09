"""Registro de experimentos del Laboratorio (SQLite en datos\\laboratorio.db).

    from registro import abrir, registrar_experimento
    con = abrir()
    registrar_experimento(con, origen="laboratorio", ea_id="PST_X", simbolo="EURUSD", ...)

Toda prueba se registra, también las que salen mal: el número de intentos es parte del resultado.
Periodo reservado común (PERIODO_RESERVADO_DESDE -> hoy): solo para la validación final.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import uuid
from datetime import date
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
DB_DEF = LAB / "datos" / "laboratorio.db"
SCHEMA = Path(__file__).resolve().parent / "registro_schema.sql"
PERIODO_RESERVADO_DESDE = "2026-09-01"

COLUMNAS = (
    "origen", "hipotesis_id", "hipotesis_previa", "estrategia", "ea_id", "version_codigo", "simbolo", "tf",
    "parametros_json", "modelo_tester", "tramo", "periodo_desde", "periodo_hasta", "toca_periodo_reservado",
    "coste_modelo_id", "metrica_principal", "neto_eur", "pf", "sharpe", "r_medio", "dd_pct", "n_operaciones",
    "veredicto", "motivo", "informe_ruta", "duracion_s", "cola_id", "pasada", "etapa",
)


def abrir(ruta: Path = DB_DEF) -> sqlite3.Connection:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA.read_text(encoding="utf-8"))
    # migración suave: columnas añadidas después de crear la BBDD
    actuales = {r[1] for r in con.execute("PRAGMA table_info(experimentos)")}
    for col, tipo in (("cola_id", "INTEGER"), ("pasada", "INTEGER"), ("etapa", "TEXT")):
        if col not in actuales:
            con.execute(f"ALTER TABLE experimentos ADD COLUMN {col} {tipo}")
    con.commit()
    return con


def toca_reservado(hasta: str | None) -> int:
    """1 si el periodo termina dentro del reservado (fechas 'YYYY-MM-DD' o 'YYYY.MM.DD')."""
    if not hasta:
        return 0
    return int(hasta.replace(".", "-")[:10] > PERIODO_RESERVADO_DESDE)


def version_git(ruta: Path) -> str | None:
    """Último commit que tocó el fichero (o None si no está en git)."""
    try:
        r = subprocess.run(["git", "log", "-1", "--format=%h", "--", str(ruta)], cwd=LAB,
                           capture_output=True, text=True, timeout=20)
        return r.stdout.strip() or None
    except Exception:
        return None


def registrar_experimento(con: sqlite3.Connection, commit: bool = True, **campos) -> str:
    desconocidos = set(campos) - set(COLUMNAS)
    if desconocidos:
        raise ValueError(f"campos desconocidos: {sorted(desconocidos)}")
    if isinstance(campos.get("parametros_json"), (dict, list)):
        campos["parametros_json"] = json.dumps(campos["parametros_json"], ensure_ascii=False, sort_keys=True)
    campos.setdefault("toca_periodo_reservado", toca_reservado(campos.get("periodo_hasta")))
    eid = str(uuid.uuid4())
    cols = ["id", *campos]
    con.execute(f"INSERT INTO experimentos ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                [eid, *campos.values()])
    if commit:
        con.commit()
    return eid


if __name__ == "__main__":
    c = abrir()
    n = c.execute("SELECT COUNT(*) FROM experimentos").fetchone()[0]
    print(f"{DB_DEF}: {n} experimentos | periodo reservado desde {PERIODO_RESERVADO_DESDE} (hoy {date.today()})")
    for f in c.execute("SELECT * FROM v_intentos_semana ORDER BY semana DESC LIMIT 10"):
        print(dict(f))
