"""
Diario unico de operaciones (plan "IA que aprende de sus errores", fase 1).

Junta en un mismo formato las operaciones cerradas de la flota LLM (`llm_operaciones` de pst_trading.db) y del
scalping (`operaciones` de .agents/data/llm_scalping*.db), las etiqueta con errores.py y saca el informe semanal:
cobertura de datos, que errores cuestan mas R y que rasgos de entrada rinden peor.

SOLO LECTURA: abre todas las BBDD con mode=ro. No escribe nada, no llama a MT5 ni al modelo.
Pendiente: operaciones de los EAs (magics 100000-108999), cuando se confirme donde quedan registradas.

  python PST_LLM/diario.py                         # informe desde el 2026-10-30
  python PST_LLM/diario.py --desde 2026-11-15 --origen flota
  python PST_LLM/diario.py --db C:/ruta/pst_trading.db --datos C:/ruta/.agents/data
"""
import argparse
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import errores                                                # noqa: E402

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass

DESDE_DEFECTO = "2026-10-30"
CAMPOS_COBERTURA = ("r_real", "coste_r", "mae_r", "mfe_r", "motivo_salida", "regimen")


def _ro(ruta):
    return sqlite3.connect(f"file:{Path(ruta).as_posix()}?mode=ro", uri=True, timeout=15)


def _fecha(txt):
    if not txt:
        return None
    try:
        return datetime.fromisoformat(str(txt).replace("T", " ")[:19])
    except ValueError:
        return None


def _filas(con, sql, args=()):
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args)]
    except sqlite3.Error:
        return []


def leer_flota(db, desde):
    con = _ro(db)
    try:
        filas = _filas(con, "SELECT * FROM llm_operaciones WHERE abierta >= ? ORDER BY abierta", (desde,))
        # minutos solo existe en las filas con fuente 'mt5' (26 % en el PC antiguo): el cierre sale de trades
        cierres = {r["ticket"]: r["time_out"] for r in _filas(
            con, "SELECT ticket, time_out FROM trades WHERE ticket > 0 AND time_out IS NOT NULL AND time_out != ''")}
    finally:
        con.close()
    out = []
    for f in filas:
        abre = _fecha(f.get("abierta"))
        cierra = (abre + timedelta(minutes=f["minutos"]) if abre and f.get("minutos") is not None
                  else _fecha(cierres.get(f.get("ticket"))))
        out.append({"origen": "flota", "id": f.get("ticket"), "symbol": f.get("symbol"), "clase": f.get("clase"),
                    "lado": f.get("lado"), "abierta": abre, "cerrada": cierra, "marco_stop": f.get("marco_stop"),
                    "coste_r": f.get("coste_r"), "r_real": f.get("r_real"), "neto": f.get("neto"),
                    "mae_r": f.get("mae_r"), "mfe_r": f.get("mfe_r"), "motivo_salida": f.get("motivo_salida"),
                    "regimen": f.get("regimen_h1_h4"), "fuente": f.get("fuente")})
    return out


def leer_scalping(datos, desde):
    out = []
    for db in sorted(Path(datos).glob("llm_scalping*.db")):
        con = _ro(db)
        try:
            filas = _filas(con, "SELECT * FROM operaciones WHERE abierta >= ? AND r_real IS NOT NULL "
                                "ORDER BY abierta", (desde,))
        finally:
            con.close()
        for f in filas:
            out.append({"origen": f"scalping-{f.get('modo') or '?'}", "id": f.get("ticket") or f.get("id"),
                        "symbol": f.get("symbol"), "clase": None, "lado": f.get("lado"),
                        "abierta": _fecha(f.get("abierta")), "cerrada": _fecha(f.get("cerrada")),
                        "marco_stop": "M1", "coste_r": f.get("coste_r"), "r_real": f.get("r_real"), "neto": None,
                        "mae_r": None, "mfe_r": None, "motivo_salida": (f.get("motivo_cierre") or "").lower() or None,
                        "regimen": None, "fuente": db.name})
    return out


def marcar_tras_perdida(ops):
    """Pone en cada operacion los minutos desde el cierre de la ultima perdida del mismo simbolo y origen."""
    ultima = {}
    for op in sorted(ops, key=lambda o: o["abierta"] or datetime.min):
        clave = (op["origen"], op["symbol"])
        previa = ultima.get(clave)
        op["min_desde_perdida"] = ((op["abierta"] - previa).total_seconds() / 60
                                   if previa and op["abierta"] else None)
        if (op.get("r_real") or 0) < 0 and op.get("cerrada"):
            ultima[clave] = op["cerrada"]
    return ops


def cobertura(ops):
    n = len(ops)
    return {c: round(100 * sum(1 for o in ops if o.get(c) is not None) / n, 1) if n else None
            for c in CAMPOS_COBERTURA}


def _tabla(filas, columnas):
    lineas = ["| " + " | ".join(columnas) + " |", "|" + "---|" * len(columnas)]
    lineas += ["| " + " | ".join("" if f.get(c) is None else str(f.get(c)) for c in columnas) + " |" for f in filas]
    return "\n".join(lineas)


def informe(ops, desde):
    marcar_tras_perdida(ops)
    con_r = [o for o in ops if o.get("r_real") is not None]
    ganadoras = sum(1 for o in con_r if o["r_real"] > 0)
    partes = [f"# Diario de operaciones desde {desde}", "",
              f"{len(ops)} operaciones ({len(con_r)} con R). "
              + (f"Aciertos {100 * ganadoras / len(con_r):.1f} %, R medio "
                 f"{sum(o['r_real'] for o in con_r) / len(con_r):+.3f}." if con_r else "Sin R."), ""]
    for origen in sorted({o["origen"] for o in ops}):
        sub = [o for o in ops if o["origen"] == origen]
        partes += [f"## Cobertura de datos: {origen} ({len(sub)})", "",
                   _tabla([cobertura(sub)], list(CAMPOS_COBERTURA)), ""]
    partes += ["## Que errores cuestan mas R (perdedoras; las etiquetas se solapan)", "",
               _tabla([dict(f, descripcion={**errores.RASGOS, **errores.DESENLACES}.get(f["etiqueta"], ""))
                       for f in errores.coste_por_etiqueta(con_r)],
                      ["etiqueta", "descripcion", "n", "r_total", "r_medio", "pct_perdida"]), "",
               "## Rasgos de entrada: con el rasgo frente a sin el (todas las operaciones)", "",
               "Un rasgo es candidato a leccion solo si la diferencia es negativa y hay muestra (n_con >= 30).", "",
               _tabla([errores.comparar_rasgo(con_r, r) for r in errores.RASGOS],
                      ["rasgo", "n_con", "r_con", "n_sin", "r_sin", "diferencia"])]
    return "\n".join(partes)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--desde", default=DESDE_DEFECTO)
    ap.add_argument("--origen", choices=["todo", "flota", "scalping"], default="todo")
    ap.add_argument("--db", help="ruta de pst_trading.db (por defecto la de PST_Core.config)")
    ap.add_argument("--datos", help="carpeta .agents/data (por defecto la de rutas.py)")
    a = ap.parse_args()
    if not a.db or not a.datos:
        import rutas
        datos_def = rutas.DATOS / ".agents" / "data"
        if not a.db:
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
            from PST_Core.config import DB_PATH
            a.db = DB_PATH
        a.datos = a.datos or datos_def
    ops = []
    if a.origen in ("todo", "flota"):
        ops += leer_flota(a.db, a.desde)
    if a.origen in ("todo", "scalping"):
        ops += leer_scalping(a.datos, a.desde)
    print(informe(ops, a.desde))


if __name__ == "__main__":
    main()
