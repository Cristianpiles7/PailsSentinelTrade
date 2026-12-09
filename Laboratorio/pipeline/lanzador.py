"""Lanzador de backtests y optimizaciones sobre un pool de copias de MT5 (datos\\mt5\\tester_N).

La cola vive en datos\\laboratorio.db (tabla `cola`). Cada terminal del pool atiende un trabajo
a la vez (el tester por CLI necesita el terminal cerrado); varios terminales trabajan en paralelo.
Cada backtest, y cada pasada de una optimización, se apunta en `experimentos`.

    # encolar desde un .json (un trabajo o una lista)
    .\\datos\\python\\python.exe pipeline\\lanzador.py encolar trabajos.json
    # procesar la cola con uno o varios terminales
    .\\datos\\python\\python.exe pipeline\\lanzador.py trabajar --pool tester_2,tester_3
    .\\datos\\python\\python.exe pipeline\\lanzador.py estado

Formato de un trabajo (spec):
    {"fuente": "MT5/Experts/MeanReversion/PST_BollingerRsi_GBPUSD_H4.mq5",   # relativo a repo\\
     "simbolo": "GBPUSD", "tf": "H4", "desde": "2023-01-01", "hasta": "2026-08-31",
     "modelo": 1, "deposito": 10000, "apalancamiento": 100,
     "inputs": {"InpMaxTotalLossAmount": 1000000},
     "optimizar": {"InpBbPeriod": [14, 2, 30]},      # [inicio, paso, fin]; sin esto = backtest simple
     "algoritmo": "completo" | "genetico", "criterio": 0,
     "tramo": "is", "origen": "laboratorio", "hipotesis_id": null, "hipotesis_previa": "...",
     "estrategia": "MeanReversion", "prioridad": 5}
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # con python -I no se añade solo
import mt5lab  # noqa: E402
import registro  # noqa: E402

TIMEOUT_BACKTEST_S = 1800
TIMEOUT_OPTIM_S = 6 * 3600
_lock_print = threading.Lock()


def ahora() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg: str) -> None:
    with _lock_print:
        print(f"{datetime.now():%H:%M:%S} {msg}", flush=True)


def validar(spec: dict) -> dict:
    for k in ("fuente", "simbolo", "tf", "desde", "hasta"):
        if not spec.get(k):
            raise ValueError(f"falta '{k}' en el trabajo")
    fuente = (mt5lab.REPO / spec["fuente"]).resolve()
    if not fuente.exists() or fuente.suffix != ".mq5":
        raise ValueError(f"no existe la fuente {fuente}")
    if spec["tf"] not in mt5lab.TF_VALIDOS:
        raise ValueError(f"TF no válido {spec['tf']}")
    for k, r in (spec.get("optimizar") or {}).items():
        if not (isinstance(r, list) and len(r) == 3):
            raise ValueError(f"rango de {k} debe ser [inicio, paso, fin]")
    return spec


def encolar(con: sqlite3.Connection, specs: list[dict]) -> list[int]:
    ids = []
    for s in specs:
        validar(s)
        cur = con.execute("INSERT INTO cola (prioridad, spec_json) VALUES (?, ?)",
                          (int(s.get("prioridad", 5)), json.dumps(s, ensure_ascii=False)))
        ids.append(cur.lastrowid)
    con.commit()
    return ids


def tomar_trabajo(con: sqlite3.Connection, terminal: str) -> sqlite3.Row | None:
    """Reserva de forma atómica el siguiente trabajo pendiente."""
    for _ in range(20):
        try:
            con.execute("BEGIN IMMEDIATE")
            fila = con.execute("SELECT * FROM cola WHERE estado='pendiente' ORDER BY prioridad, id LIMIT 1").fetchone()
            if fila is None:
                con.execute("COMMIT")
                return None
            con.execute("UPDATE cola SET estado='en_curso', terminal=?, inicio=? WHERE id=?",
                        (terminal, ahora(), fila["id"]))
            con.execute("COMMIT")
            return fila
        except sqlite3.OperationalError:  # BBDD ocupada por otro hilo
            con.execute("ROLLBACK") if con.in_transaction else None
            time.sleep(0.5)
    return None


def ejecutar_trabajo(con: sqlite3.Connection, tester: Path, fila: sqlite3.Row) -> dict:
    spec = json.loads(fila["spec_json"])
    fuente = (mt5lab.REPO / spec["fuente"]).resolve()
    ok, resumen = mt5lab.compilar(tester, fuente)
    if not ok:
        raise mt5lab.ErrorMT5(f"compilación: {resumen}")
    optim = spec.get("optimizar") or {}
    nombre = f"c{fila['id']}_{fuente.stem}_{time.strftime('%Y%m%d_%H%M%S')}"
    ini = mt5lab.escribir_ini(tester, spec, nombre)
    seg = mt5lab.ejecutar(tester, ini, TIMEOUT_OPTIM_S if optim else TIMEOUT_BACKTEST_S)
    base = dict(origen=spec.get("origen", "laboratorio"), hipotesis_id=spec.get("hipotesis_id"),
                hipotesis_previa=spec.get("hipotesis_previa"), estrategia=spec.get("estrategia"),
                ea_id=fuente.stem, version_codigo=registro.version_git(fuente), simbolo=spec["simbolo"],
                tf=spec["tf"], modelo_tester=int(spec.get("modelo", 1)), tramo=spec.get("tramo", "completo"),
                periodo_desde=spec["desde"], periodo_hasta=spec["hasta"],
                metrica_principal=spec.get("metrica_principal", "neto_eur"), veredicto="pendiente",
                cola_id=fila["id"], etapa=spec.get("etapa"))
    fijos = {k: v for k, v in (spec.get("inputs") or {}).items() if k not in optim}

    if not optim:
        informe = tester / "informes" / f"{nombre}.htm"
        if not informe.exists():
            raise mt5lab.ErrorMT5(f"el tester terminó sin informe (mira {tester / 'Tester' / 'logs'})")
        m = mt5lab.metricas_informe(informe)
        eid = registro.registrar_experimento(con, **base, parametros_json=fijos, neto_eur=m["neto"], pf=m["pf"],
                                             sharpe=m["sharpe"], dd_pct=m["dd_equity_pct"], n_operaciones=m["ops"],
                                             informe_ruta=str(informe), duracion_s=round(seg, 1))
        return {"segundos": round(seg, 1), "n_pasadas": 1, "metricas": m, "informe": str(informe),
                "experimento_id": eid}

    xml = tester / "informes" / f"{nombre}.xml"
    if not xml.exists():
        raise mt5lab.ErrorMT5(f"la optimización terminó sin {xml.name} (mira {tester / 'Tester' / 'logs'})")
    pasadas = mt5lab.leer_optimizacion(xml, list(optim))
    for p in pasadas:
        registro.registrar_experimento(con, commit=False, **base, parametros_json={**fijos, **p["params"]},
                                       neto_eur=p.get("neto"), pf=p.get("pf"), sharpe=p.get("sharpe"),
                                       dd_pct=p.get("dd_equity_pct"), n_operaciones=p.get("ops"),
                                       informe_ruta=str(xml), pasada=p.get("pasada"),
                                       duracion_s=round(seg / max(1, len(pasadas)), 2))
    con.commit()
    mejor = max(pasadas, key=lambda p: p.get("neto") or -1e18) if pasadas else None
    return {"segundos": round(seg, 1), "n_pasadas": len(pasadas),
            "pasadas_por_minuto": round(len(pasadas) / (seg / 60), 1) if seg else None,
            "mejor": mejor, "informe": str(xml), "pasadas": pasadas}


def correr(con: sqlite3.Connection, tester: Path, spec: dict) -> dict:
    """Encola un trabajo y lo ejecuta ya en ese terminal (uso síncrono, p. ej. desde el embudo)."""
    validar(spec)
    cid = encolar(con, [spec])[0]
    con.execute("UPDATE cola SET estado='en_curso', terminal=?, inicio=? WHERE id=?", (tester.name, ahora(), cid))
    con.commit()
    fila = con.execute("SELECT * FROM cola WHERE id=?", (cid,)).fetchone()
    try:
        res = ejecutar_trabajo(con, tester, fila)
    except Exception as e:
        con.execute("UPDATE cola SET estado='error', fin=?, error=? WHERE id=?", (ahora(), str(e), cid))
        con.commit()
        raise
    guardado = {k: v for k, v in res.items() if k != "pasadas"}
    con.execute("UPDATE cola SET estado='hecho', fin=?, n_pasadas=?, resultado_json=? WHERE id=?",
                (ahora(), res["n_pasadas"], json.dumps(guardado, ensure_ascii=False), cid))
    con.commit()
    res["cola_id"] = cid
    return res


_informe_lock = threading.Lock()


def _regenerar_informe() -> None:
    """Tras cada trabajo, ultimo.html se pone al día (con varios terminales, de uno en uno)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "informe"))
    import generar_informe  # noqa: E402
    with _informe_lock:
        generar_informe.regenerar_silencioso()


def trabajador(nombre_tester: str, una_vez: bool, db: Path) -> None:
    tester = mt5lab.resolver_tester(nombre_tester)
    con = registro.abrir(db)
    lock = tester / ".lab_lanzador.lock"
    try:
        fd = lock.open("x")  # bloqueo por terminal: falla si otro lanzador lo está usando
        fd.write(str(__import__("os").getpid()))
        fd.close()
    except FileExistsError:
        log(f"[{tester.name}] ya lo usa otro lanzador ({lock}); lo salto")
        return
    try:
        while True:
            fila = tomar_trabajo(con, tester.name)
            if fila is None:
                if una_vez:
                    return
                time.sleep(10)
                continue
            spec = json.loads(fila["spec_json"])
            log(f"[{tester.name}] trabajo {fila['id']}: {Path(spec['fuente']).stem} {spec['simbolo']} {spec['tf']}"
                f"{' (optimización)' if spec.get('optimizar') else ''}")
            try:
                res = ejecutar_trabajo(con, tester, fila)
                guardado = {k: v for k, v in res.items() if k != "pasadas"}
                con.execute("UPDATE cola SET estado='hecho', fin=?, n_pasadas=?, resultado_json=? WHERE id=?",
                            (ahora(), res["n_pasadas"], json.dumps(guardado, ensure_ascii=False), fila["id"]))
                log(f"[{tester.name}] trabajo {fila['id']} hecho: {res['n_pasadas']} pasada(s) en {res['segundos']} s"
                    + (f" ({res['pasadas_por_minuto']} pasadas/min)" if res.get("pasadas_por_minuto") else ""))
            except Exception as e:  # noqa: BLE001
                con.execute("UPDATE cola SET estado='error', fin=?, error=? WHERE id=?",
                            (ahora(), f"{e}\n{traceback.format_exc()[-1500:]}", fila["id"]))
                log(f"[{tester.name}] trabajo {fila['id']} ERROR: {e}")
            con.commit()
            _regenerar_informe()
    finally:
        lock.unlink(missing_ok=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("encolar")
    e.add_argument("fichero", type=Path)
    t = sub.add_parser("trabajar")
    t.add_argument("--pool", default="tester_2", help="terminales separados por comas")
    t.add_argument("--continuo", action="store_true", help="seguir esperando trabajos nuevos")
    t.add_argument("--nucleos", type=int, default=None, help="núcleos por terminal (por defecto 12, o LAB_NUCLEOS)")
    t.add_argument("--prioridad", choices=("baja", "minima", "normal"), default=None)
    sub.add_parser("estado")
    a = ap.parse_args()
    con = registro.abrir()

    if a.cmd == "encolar":
        datos = json.loads(a.fichero.read_text(encoding="utf-8"))
        ids = encolar(con, datos if isinstance(datos, list) else [datos])
        print(f"Encolados: {ids}")
    elif a.cmd == "trabajar":
        mt5lab.limitar_cpu(a.nucleos, a.prioridad)
        log(f"límite de CPU: {mt5lab.LIMITE['nucleos']} núcleos por terminal, prioridad {mt5lab.LIMITE['prioridad']}")
        hilos = [threading.Thread(target=trabajador, args=(n.strip(), not a.continuo, registro.DB_DEF), daemon=True)
                 for n in a.pool.split(",") if n.strip()]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        log("cola vacía, fin")
    else:
        for f in con.execute("SELECT estado, COUNT(*) n FROM cola GROUP BY estado"):
            print(f"{f['estado']}: {f['n']}")
        for f in con.execute("SELECT id, estado, terminal, n_pasadas, substr(error,1,120) err FROM cola "
                             "ORDER BY id DESC LIMIT 10"):
            print(dict(f))


if __name__ == "__main__":
    main()
