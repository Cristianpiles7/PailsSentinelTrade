"""
Marcador de los agentes LLM (F0 del replanteo de los LLM, 2026-12-11): R por agente, por setup y por hora,
comparado con una ENTRADA TONTA en el mismo instante.

Entrada tonta: en el mismo simbolo y en el mismo segundo que la operacion real, entra a favor del movimiento del
dia (precio de entrada frente a la apertura del dia; si son iguales, compra). Usa la misma distancia de stop, el
mismo objetivo en R y el mismo coste en R que la real, y como mucho el mismo tiempo dentro. Si un agente no supera
a la entrada tonta, su lectura del mercado no aporta nada sobre "ir con el dia".

Fuentes (solo lectura salvo la tabla propia):
  * Flota: llm_operaciones (pst_trading.db), una fila por operacion cerrada (PST_LLM/operaciones.py).
  * Scalping: operaciones cerradas de .agents/data/llm_scalping.db (simulacion y demo).
  * Entrada tonta: tabla llm_marcador_tonta (pst_trading.db), la rellena actualizar() con velas M1 de MT5.
    La llama el revisor cada pocos minutos. Una fila por operacion; si no se puede calcular queda r_tonta NULL.

  python PST_LLM/marcador.py [--dias 30] [--por agente|setup|hora]      (sin MT5: solo lee)
  python PST_LLM/marcador.py --actualizar                                  (necesita MT5)
Principio de registro.py: nada de aqui puede parar a un agente (actualizar no lanza).
"""
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# Raiz del repo, para PST_Core.config (registro.central): con PST_DATA_ROOT fuera del repo no esta en el path.
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(1, str(Path(__file__).resolve().parents[1]))
import registro                                               # noqa: E402

DATA = registro.DATA
DB_SCALPING = DATA / "llm_scalping.db"
POR = ("agente", "setup", "hora", "simbolo")
MAX_MINUTOS = 3 * 24 * 60          # tope de velas M1 que se bajan para simular una entrada tonta


# ---------------------------------------------------------------- calculo puro (sin MT5 ni BBDD)

def lado_tonto(precio_entrada, apertura_dia):
    """Direccion del dia: compra si el precio esta por encima (o igual) de la apertura del dia."""
    return "buy" if precio_entrada >= apertura_dia else "sell"


def simular_r(velas, lado, precio, dist, tp_r, coste_r=0.0):
    """R de una entrada en `precio` con stop a `dist` y objetivo a `tp_r` R, recorriendo `velas`
    ([(high, low, close), ...], la primera ya posterior a la entrada). Si una vela toca stop y objetivo,
    cuenta el stop (lo prudente). Sin toque, se cierra al cierre de la ultima vela. Resta coste_r."""
    if not dist or dist <= 0 or not velas:
        return None
    buy = lado == "buy"
    stop = precio - dist if buy else precio + dist
    obj = precio + dist * tp_r if buy else precio - dist * tp_r
    r = None
    for h, l, _c in velas:
        toca_stop = l <= stop if buy else h >= stop
        toca_obj = h >= obj if buy else l <= obj
        if toca_stop:
            r = -1.0
            break
        if toca_obj:
            r = float(tp_r)
            break
    if r is None:
        ultimo = velas[-1][2]
        r = ((ultimo - precio) if buy else (precio - ultimo)) / dist
    return round(r - (coste_r or 0.0), 3)


def agregar(filas, por):
    """Resumen por la clave `por` de filas {agente, setup, hora, simbolo, r_real, r_tonta}.
    Devuelve una lista ordenada por R total, de peor a mejor."""
    grupos = defaultdict(list)
    for f in filas:
        if f.get("r_real") is None:
            continue
        clave = f.get(por)
        grupos["?" if clave is None else clave].append(f)
    out = []
    for clave, fs in grupos.items():
        rs = [f["r_real"] for f in fs]
        ts = [(f["r_real"], f["r_tonta"]) for f in fs if f.get("r_tonta") is not None]
        fila = {"clave": clave, "n": len(rs), "r_total": round(sum(rs), 2), "r_medio": round(sum(rs) / len(rs), 3),
                "aciertos_pct": round(100 * sum(1 for r in rs if r > 0) / len(rs), 1),
                "n_tonta": len(ts), "r_medio_tonta": None, "ventaja_r": None}
        if ts:
            fila["r_medio_tonta"] = round(sum(t for _, t in ts) / len(ts), 3)
            # Ventaja solo sobre las operaciones que tienen tonta, para comparar lo mismo con lo mismo.
            fila["ventaja_r"] = round(sum(r - t for r, t in ts) / len(ts), 3)
        out.append(fila)
    return sorted(out, key=lambda x: x["r_total"])


# ---------------------------------------------------------------- lectura

def tabla(con):
    con.execute("""CREATE TABLE IF NOT EXISTS llm_marcador_tonta (
        fuente TEXT, id INTEGER, symbol TEXT, lado TEXT, r_tonta REAL, motivo TEXT, actualizado TEXT,
        PRIMARY KEY (fuente, id))""")


def _tontas(con):
    tabla(con)
    return {(f, i): r for f, i, r in con.execute("SELECT fuente, id, r_tonta FROM llm_marcador_tonta")}


def filas_flota(con, desde):
    from operaciones import tabla as tabla_ops
    tabla_ops(con)
    tontas = _tontas(con)
    out = []
    for t, sym, ag, hora, marco, r in con.execute(
            "SELECT ticket, symbol, agente, hora_entrada, marco_stop, r_real FROM llm_operaciones "
            "WHERE r_real IS NOT NULL AND abierta >= ?", (desde,)):
        out.append({"fuente": "flota", "id": t, "simbolo": sym, "agente": ag or sym, "hora": hora,
                    "setup": f"flota {marco or '?'}", "r_real": r, "r_tonta": tontas.get(("flota", t))})
    return out


def filas_scalping(desde, tontas):
    if not DB_SCALPING.is_file():
        return []
    con = sqlite3.connect(f"file:{DB_SCALPING}?mode=ro", uri=True, timeout=15)
    try:
        cols = {c[1] for c in con.execute("PRAGMA table_info(operaciones)")}
        setup = "setup" if "setup" in cols else "NULL"
        filas = con.execute(f"SELECT id, symbol, abierta, {setup}, r_real, modo FROM operaciones "
                            "WHERE r_real IS NOT NULL AND abierta >= ?", (desde,)).fetchall()
    finally:
        con.close()
    return [{"fuente": "scalping", "id": i, "simbolo": s, "agente": f"Scalping ({modo})",
             "hora": int(ab[11:13]) if ab and len(ab) >= 13 else None, "setup": f"scalping {st or '?'}",
             "r_real": r, "r_tonta": tontas.get(("scalping", i))} for i, s, ab, st, r, modo in filas]


def marcador(dias=30, por="agente"):
    """{por, desde, filas: [...]} para la app. Nunca lanza: sin BBDD devuelve filas vacias y el error."""
    if por not in POR:
        raise ValueError(f"por debe ser uno de {', '.join(POR)}")
    desde = (datetime.now() - timedelta(days=int(dias))).strftime("%Y-%m-%d")
    try:
        con = registro.central()
        try:
            filas = filas_flota(con, desde) + filas_scalping(desde, _tontas(con))
        finally:
            con.close()
    except Exception as e:
        return {"por": por, "desde": desde, "filas": [], "error": f"{type(e).__name__}: {e}"}
    return {"por": por, "desde": desde, "operaciones": len(filas),
            "con_tonta": sum(1 for f in filas if f["r_tonta"] is not None),
            "filas": agregar(filas, por), "total": (agregar([dict(f, todo="todo") for f in filas], "todo") or [None])[0]}


# ---------------------------------------------------------------- entrada tonta con MT5

def _velas(mt5, symbol, desde_epoch, hasta_epoch):
    """Velas M1 [time, high, low, close] entre dos instantes (hora del broker)."""
    r = mt5.copy_rates_range(symbol, mt5.TIMEFRAME_M1, int(desde_epoch), int(hasta_epoch))
    return [] if r is None else [(int(v["time"]), float(v["high"]), float(v["low"]), float(v["close"])) for v in r]


def _apertura_dia(mt5, symbol, epoch):
    r = mt5.copy_rates_range(symbol, mt5.TIMEFRAME_M1, int(epoch - epoch % 86400), int(epoch))
    return float(r[0]["open"]) if r is not None and len(r) else None


def _pendientes_flota(con, ya, lote):
    out = []
    for t, sym, tp_r, coste_r in con.execute(
            "SELECT ticket, symbol, tp_r, coste_r FROM llm_operaciones WHERE r_real IS NOT NULL ORDER BY abierta DESC"):
        if ("flota", t) not in ya:
            out.append((t, sym, tp_r, coste_r))
            if len(out) >= lote:
                break
    return out


def _datos_flota(mt5, ticket, tp_r, coste_r):
    """(epoch, precio, dist, tp_r, coste_r, minutos) de una posicion cerrada, desde el historial de MT5."""
    deals = mt5.history_deals_get(position=ticket) or []
    ent = [d for d in deals if d.entry == 0]
    sal = [d for d in deals if d.entry in (1, 2, 3)]
    ords = [o for o in (mt5.history_orders_get(position=ticket) or []) if getattr(o, "sl", 0)]
    if not ent or not sal or not ords:
        return None
    dist = abs(ent[0].price - ords[0].sl)
    return ent[0].time, ent[0].price, dist, tp_r, coste_r, int((sal[-1].time - ent[0].time) / 60)


def _pendientes_scalping(ya, lote):
    if not DB_SCALPING.is_file():
        return []
    con = sqlite3.connect(f"file:{DB_SCALPING}?mode=ro", uri=True, timeout=15)
    try:
        filas = con.execute("SELECT id, symbol, epoch_abre, precio, dist, tp, coste_r, abierta, cerrada "
                            "FROM operaciones WHERE r_real IS NOT NULL ORDER BY id DESC").fetchall()
    finally:
        con.close()
    out = []
    for i, sym, ep, precio, dist, tp, coste_r, ab, ce in filas:
        if ("scalping", i) in ya:
            continue
        try:
            minutos = int((datetime.strptime(ce, "%Y-%m-%d %H:%M:%S") -
                           datetime.strptime(ab, "%Y-%m-%d %H:%M:%S")).total_seconds() / 60)
        except (TypeError, ValueError):
            minutos = None
        tp_r = abs(tp - precio) / dist if dist and tp and precio else None
        out.append((i, sym, (ep, precio, dist, tp_r, coste_r, minutos)))
        if len(out) >= lote:
            break
    return out


def _calcular(mt5, symbol, datos):
    if datos is None:
        return None, None, "sin datos de la operacion en MT5"
    epoch, precio, dist, tp_r, coste_r, minutos = datos
    apertura = _apertura_dia(mt5, symbol, epoch)
    if apertura is None:
        return None, None, "sin velas del dia"
    lado = lado_tonto(precio, apertura)
    if not dist or not tp_r or minutos is None:
        return lado, None, "faltan stop, objetivo o duracion"
    minutos = max(1, min(int(minutos), MAX_MINUTOS))
    despues = [(h, l, c) for t, h, l, c in _velas(mt5, symbol, epoch, epoch + (minutos + 1) * 60) if t > epoch]
    if not despues:
        return lado, None, "sin velas despues de la entrada"
    return lado, simular_r(despues, lado, precio, dist, tp_r, coste_r), None


def actualizar(mt5, lote=20, log=print):
    """Calcula la entrada tonta de hasta `lote` operaciones que aun no la tienen. Nunca lanza."""
    try:
        con = registro.central()
        tabla(con)
        ya = set(_tontas(con))
        trabajos = [("flota", t, sym, _datos_flota(mt5, t, tp_r, coste_r))
                    for t, sym, tp_r, coste_r in _pendientes_flota(con, ya, lote)]
        trabajos += [("scalping", i, sym, d) for i, sym, d in _pendientes_scalping(ya, lote)]
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for fuente, i, sym, datos in trabajos:
            lado, r, motivo = _calcular(mt5, sym, datos)
            con.execute("INSERT OR REPLACE INTO llm_marcador_tonta VALUES (?,?,?,?,?,?,?)",
                        (fuente, i, sym, lado, r, motivo, ahora))
        con.commit()
        con.close()
        return len(trabajos)
    except Exception as e:
        log(f"[marcador] no se pudo actualizar: {type(e).__name__}: {e}")
        return 0


def imprimir(dias=30, por="agente", out=print):
    m = marcador(dias, por)
    if m.get("error"):
        out(f"Sin datos: {m['error']}")
        return
    out(f"Marcador desde {m['desde']} por {por}: {m['operaciones']} operaciones, {m['con_tonta']} con entrada tonta")
    out(f"{'':<28}{'n':>5}{'R total':>9}{'R medio':>9}{'aciertos':>10}{'tonta':>8}{'ventaja':>9}")
    for f in m["filas"] + ([dict(m["total"], clave="TOTAL")] if m.get("total") else []):
        tonta_txt = "-" if f["r_medio_tonta"] is None else f"{f['r_medio_tonta']:+.2f}"
        ventaja = "-" if f["ventaja_r"] is None else f"{f['ventaja_r']:+.2f}"
        out(f"{str(f['clave'])[:27]:<28}{f['n']:>5}{f['r_total']:>+9.2f}{f['r_medio']:>+9.3f}"
            f"{f['aciertos_pct']:>9.1f}%{tonta_txt:>8}{ventaja:>9}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Marcador de los agentes LLM frente a la entrada tonta")
    ap.add_argument("--dias", type=int, default=30)
    ap.add_argument("--por", choices=POR, default="agente")
    ap.add_argument("--actualizar", action="store_true", help="calcular entradas tontas pendientes (necesita MT5)")
    a = ap.parse_args()
    if a.actualizar:
        import MetaTrader5 as mt5
        from operaciones import _pst_conectar_mt5
        if not _pst_conectar_mt5(mt5):
            sys.exit(f"MT5 no disponible: {mt5.last_error()}")
        print(f"Entradas tontas calculadas: {actualizar(mt5, lote=500)}")
    imprimir(a.dias, a.por)
