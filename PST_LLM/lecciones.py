"""
Memoria de lecciones (plan "IA que aprende de sus errores", fase 2).

Una leccion es una hipotesis con evidencia: "en <ambito>, las operaciones con <rasgo> rinden X R menos (n=...)".
Sale del diario (diario.py + errores.py), nunca de la opinion del modelo, y pasa por estados:

    sospecha  -> la diferencia es negativa pero falta muestra (n_con < MIN_N) o no se confirma fuera de muestra
    validada  -> negativa en la parte antigua (IS) Y en la reciente (OOS), con muestra suficiente en las dos
    aplicada  -> se convirtio en un cambio aprobado (lo marca una persona; motor de cambios, fase 3)
    retirada  -> dejo de cumplirse o caduco sin reconfirmarse

Cada pasada recalcula todo y deja rastro de cada cambio de estado en `lecciones_log` (solo se anade).
Una leccion validada caduca a los CADUCIDAD_DIAS si una pasada posterior no la reconfirma.

Guarda en su propia SQLite (.agents/data/lecciones.db por defecto), NO en pst_trading.db: no toca la BBDD de la app.
La evaluacion es pura (evaluar) y se prueba sin BBDD.

  python PST_LLM/lecciones.py --actualizar [--desde 2026-10-01] [--db ...] [--salida lecciones.db]
  python PST_LLM/lecciones.py --listar [--salida lecciones.db]
"""
import argparse
import json
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diario                                                 # noqa: E402
import errores                                                # noqa: E402

MIN_N = 30            # operaciones con el rasgo para opinar
MIN_N_OOS = 10        # operaciones con el rasgo en el tramo reciente para validar
PARTE_IS = 2 / 3      # el tercio mas reciente de cada ambito es el tramo fuera de muestra
UMBRAL_R = -0.05      # diferencia minima (en R por operacion) para que cuente como error
CADUCIDAD_DIAS = 60


def _diferencia(ops, rasgo):
    return errores.comparar_rasgo(ops, rasgo)


def ambitos(ops):
    """Todo junto y cada clase de activo por separado (la clase antes que el simbolo: con 20 operaciones manda el azar)."""
    out = {"todo": ops}
    for clase in sorted({o.get("clase") for o in ops if o.get("clase")}):
        out[f"clase:{clase}"] = [o for o in ops if o.get("clase") == clase]
    return out


def evaluar(ops, rasgo):
    """Estado y evidencia de un rasgo sobre un conjunto de operaciones ordenables por fecha."""
    ops = sorted([o for o in ops if o.get("r_real") is not None], key=lambda o: o.get("abierta") or datetime.min)
    total = _diferencia(ops, rasgo)
    corte = int(len(ops) * PARTE_IS)
    is_, oos = _diferencia(ops[:corte], rasgo), _diferencia(ops[corte:], rasgo)
    evidencia = {"total": total, "is": is_, "oos": oos,
                 "desde": str(ops[0]["abierta"]) if ops else None, "hasta": str(ops[-1]["abierta"]) if ops else None}
    d = total["diferencia"]
    if d is None or d > UMBRAL_R:
        return None, evidencia                                 # no hay leccion
    if total["n_con"] < MIN_N:
        return "sospecha", evidencia
    confirma = (is_["diferencia"] is not None and is_["diferencia"] <= UMBRAL_R
                and oos["diferencia"] is not None and oos["diferencia"] <= UMBRAL_R and oos["n_con"] >= MIN_N_OOS)
    return ("validada" if confirma else "sospecha"), evidencia


def evaluar_todo(ops):
    diario.marcar_tras_perdida(ops)
    out = []
    for ambito, sub in ambitos(ops).items():
        for rasgo in errores.RASGOS:
            estado, ev = evaluar(sub, rasgo)
            if estado:
                out.append({"ambito": ambito, "rasgo": rasgo, "estado": estado, "evidencia": ev,
                            "texto": f"En {ambito}, «{errores.RASGOS[rasgo]}» rinde {ev['total']['diferencia']:+.3f} R "
                                     f"por operacion frente al resto (n={ev['total']['n_con']})."})
    return out


def tabla(con):
    con.execute("""CREATE TABLE IF NOT EXISTS lecciones (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ambito TEXT, rasgo TEXT, estado TEXT, texto TEXT, evidencia_json TEXT,
        creada TEXT, actualizada TEXT, valida_hasta TEXT, experimento_id TEXT, UNIQUE(ambito, rasgo))""")
    con.execute("""CREATE TABLE IF NOT EXISTS lecciones_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, leccion_id INTEGER, de TEXT, a TEXT, motivo TEXT)""")


def guardar(con, nuevas, ahora=None):
    """Aplica una pasada. Las que ya no salen pasan a 'retirada' (salvo 'aplicada', que decide una persona).
    Devuelve los cambios de estado [(ambito, rasgo, de, a)]."""
    ahora = ahora or datetime.now()
    ts = ahora.strftime("%Y-%m-%d %H:%M:%S")
    tabla(con)
    previas = {(a, r): (i, e, v) for i, a, r, e, v in con.execute(
        "SELECT id, ambito, rasgo, estado, valida_hasta FROM lecciones")}
    cambios, vistas = [], set()
    for n in nuevas:
        clave = (n["ambito"], n["rasgo"])
        vistas.add(clave)
        valida_hasta = (ahora + timedelta(days=CADUCIDAD_DIAS)).strftime("%Y-%m-%d") if n["estado"] == "validada" else None
        if clave not in previas:
            cur = con.execute("INSERT INTO lecciones (ambito, rasgo, estado, texto, evidencia_json, creada, actualizada,"
                              " valida_hasta) VALUES (?,?,?,?,?,?,?,?)",
                              (*clave, n["estado"], n["texto"], json.dumps(n["evidencia"], default=str), ts, ts,
                               valida_hasta))
            con.execute("INSERT INTO lecciones_log (ts, leccion_id, de, a, motivo) VALUES (?,?,?,?,?)",
                        (ts, cur.lastrowid, None, n["estado"], "nueva"))
            cambios.append((*clave, None, n["estado"]))
            continue
        lid, estado_prev, _ = previas[clave]
        estado = "aplicada" if estado_prev == "aplicada" else n["estado"]
        con.execute("UPDATE lecciones SET estado=?, texto=?, evidencia_json=?, actualizada=?, "
                    "valida_hasta=COALESCE(?, valida_hasta) WHERE id=?",
                    (estado, n["texto"], json.dumps(n["evidencia"], default=str), ts, valida_hasta, lid))
        if estado != estado_prev:
            con.execute("INSERT INTO lecciones_log (ts, leccion_id, de, a, motivo) VALUES (?,?,?,?,?)",
                        (ts, lid, estado_prev, estado, "recalculo"))
            cambios.append((*clave, estado_prev, estado))
    hoy = ahora.strftime("%Y-%m-%d")
    for clave, (lid, estado_prev, valida_hasta) in previas.items():
        caducada = estado_prev == "validada" and valida_hasta and valida_hasta < hoy and clave not in vistas
        if estado_prev in ("aplicada", "retirada") or (clave in vistas and not caducada):
            continue
        motivo = "caducada" if caducada else "ya no se cumple"
        con.execute("UPDATE lecciones SET estado='retirada', actualizada=? WHERE id=?", (ts, lid))
        con.execute("INSERT INTO lecciones_log (ts, leccion_id, de, a, motivo) VALUES (?,?,?,?,?)",
                    (ts, lid, estado_prev, "retirada", motivo))
        cambios.append((*clave, estado_prev, "retirada"))
    con.commit()
    return cambios


def marcar_aplicada(con, ambito, rasgo, experimento_id=None, quien="usuario"):
    """Lo hace una persona al aprobar el cambio que sale de la leccion. El recalculo nunca la pisa."""
    tabla(con)
    fila = con.execute("SELECT id, estado FROM lecciones WHERE ambito=? AND rasgo=?", (ambito, rasgo)).fetchone()
    if not fila or fila[1] == "aplicada":
        return False
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    con.execute("UPDATE lecciones SET estado='aplicada', actualizada=?, experimento_id=COALESCE(?, experimento_id) "
                "WHERE id=?", (ts, experimento_id, fila[0]))
    con.execute("INSERT INTO lecciones_log (ts, leccion_id, de, a, motivo) VALUES (?,?,?,?,?)",
                (ts, fila[0], fila[1], "aplicada", f"aprobada por {quien}"))
    con.commit()
    return True


def listar(con):
    tabla(con)
    return [dict(zip(("ambito", "rasgo", "estado", "texto", "actualizada"), r)) for r in con.execute(
        "SELECT ambito, rasgo, estado, texto, actualizada FROM lecciones "
        "ORDER BY CASE estado WHEN 'validada' THEN 0 WHEN 'aplicada' THEN 1 WHEN 'sospecha' THEN 2 ELSE 3 END, ambito")]


def ruta_defecto():
    import rutas
    return rutas.DATOS / ".agents" / "data" / "lecciones.db"


def para_revisor(clase, ruta=None):
    """Lecciones que afectan a una clase (las de 'todo' y las de su clase), para el revisor de criterio.
    Solo lectura. Nunca lanza: sin fichero o con error devuelve listas vacias (el revisor sigue como antes)."""
    vacio = {"validadas": [], "en_sospecha": [], "descartadas": []}
    ruta = Path(ruta or ruta_defecto())
    if not ruta.exists():
        return vacio
    try:
        con = sqlite3.connect(f"file:{ruta.as_posix()}?mode=ro", uri=True, timeout=5)
        try:
            filas = con.execute("SELECT estado, texto FROM lecciones WHERE ambito IN ('todo', ?) "
                                "ORDER BY actualizada DESC", (f"clase:{clase}",)).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return vacio
    claves = {"validada": "validadas", "aplicada": "validadas", "sospecha": "en_sospecha", "retirada": "descartadas"}
    for estado, texto in filas:
        if estado in claves:
            vacio[claves[estado]].append(texto)
    return vacio


def actualizar(db=None, salida=None, desde=None):
    """Una pasada completa: lee el diario (solo lectura) y actualiza la SQLite de lecciones. Nunca lanza: la llama
    el bucle de mejora antes de revisar, y un fallo aqui no puede parar la revision. Devuelve los cambios o None."""
    try:
        if not db:
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
            from PST_Core.config import DB_PATH
            db = DB_PATH
        con = sqlite3.connect(salida or ruta_defecto(), timeout=15)
        try:
            return guardar(con, evaluar_todo(diario.leer_flota(db, desde or diario.DESDE_DEFECTO)))
        finally:
            con.close()
    except Exception as e:                                    # noqa: BLE001  (ver docstring)
        print(f"[lecciones] no se pudieron actualizar: {type(e).__name__}: {e}", flush=True)
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--actualizar", action="store_true")
    ap.add_argument("--listar", action="store_true")
    ap.add_argument("--desde", default=diario.DESDE_DEFECTO)
    ap.add_argument("--db", help="pst_trading.db (solo lectura)")
    ap.add_argument("--salida", help="SQLite de lecciones (por defecto .agents/data/lecciones.db)")
    a = ap.parse_args()
    a.salida = a.salida or ruta_defecto()
    if not a.db and a.actualizar:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from PST_Core.config import DB_PATH
        a.db = DB_PATH
    con = sqlite3.connect(a.salida, timeout=15)
    try:
        if a.actualizar:
            for c in guardar(con, evaluar_todo(diario.leer_flota(a.db, a.desde))):
                print(f"{c[0]} · {c[1]}: {c[2] or '-'} -> {c[3]}")
        for f in listar(con):
            print(f"[{f['estado']}] {f['texto']}")
    finally:
        con.close()


if __name__ == "__main__":
    main()
