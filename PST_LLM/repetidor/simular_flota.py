#!/usr/bin/env python
"""
E3 del backtest de LLM: resultado de las decisiones de la flota repetidas con backtest_llm.py repetir.

Para cada instante se toma la decision por mayoria de las repeticiones (buy, sell o hold). Una compra o venta se
convierte en orden con las mismas reglas del vivo (llm_trader.calcular_orden: marco del stop, limites de sl_atr_mult y
tp_r, stop minimo por clase, freno por spread) y se sigue con velas M1 hasta el stop, el objetivo o el tiempo maximo.
Una posicion a la vez: las senales mientras hay una abierta se ignoran, como en vivo.

Se compara, en los MISMOS instantes de entrada y con el mismo stop y objetivo, con:
  * la entrada tonta: a favor del movimiento del dia (precio frente a la apertura del dia);
  * el azar: lado al azar, 200 semillas. Se da el percentil del agente dentro de esa distribucion.
Las ordenes pendientes ('orden' en un hold) no se simulan: se cuentan aparte.

  python PST_LLM/repetidor/simular_flota.py --simbolo US100.cash [--sesion 20261211_1300] [--modelo haiku] [--max-horas 24]
"""
import argparse
import json
import random
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

import backtest_llm as bt                                  # noqa: E402

lt = bt.lt


def orden(d, ind_por_tf, tick, simbolo):
    """(lado, precio, dist, tp_r) con las reglas de llm_trader.calcular_orden, o (None, motivo)."""
    tf = d.get("timeframe") if d.get("timeframe") in lt.STOP_TFS else lt.STOP_TFS[0]
    if tf not in ind_por_tf:
        return None, f"sin {tf}"
    sl_mult = min(max(float(d.get("sl_atr_mult") or 1.5), lt.SL_MULT[0]), lt.SL_MULT[1])
    tp_r = min(max(float(d.get("tp_r") or 2.0), lt.TP_R[0]), lt.TP_R[1])
    dist = ind_por_tf[tf]["atr"] * sl_mult
    min_atr = lt.STOP_MIN_ATR_M15.get(lt.clase_de(simbolo))
    if min_atr and "M15" in ind_por_tf:
        dist = max(dist, min_atr * ind_por_tf["M15"]["atr"])
    spread = tick.ask - tick.bid
    if spread > lt.MAX_SPREAD_SOBRE_STOP * dist:
        return None, "spread"
    lado = d["action"]
    return (lado, tick.ask if lado == "buy" else tick.bid, dist, tp_r), None


def mayoria(filas):
    """{t: decision} con la accion mas votada; en empate, hold."""
    por_t = defaultdict(list)
    for t, resp in filas:
        por_t[t].append(json.loads(resp))
    out = {}
    for t, rs in por_t.items():
        votos = Counter(r.get("action", "hold") for r in rs)
        accion, n = votos.most_common(1)[0]
        if list(votos.values()).count(n) > 1:
            accion = "hold"
        out[t] = next((r for r in rs if r.get("action") == accion), {"action": "hold"})
    return dict(sorted(out.items()))


def simular(simbolo, decisiones, falso, max_horas=24, semillas=200, punto=None):
    m1 = falso.s[simbolo].m1
    pt = punto or falso.s[simbolo].info["point"]
    agente, entradas, ocupado_hasta = [], [], 0
    pendientes, frenadas = 0, Counter()
    for t, d in decisiones.items():
        if d.get("orden"):
            pendientes += 1
        if d.get("action") not in ("buy", "sell") or t < ocupado_hasta:
            continue
        r = bt.estado_en(falso, simbolo, t)
        if r is None:
            continue
        falso.reloj(t)
        o, motivo = orden(d, r[1], falso.symbol_info_tick(simbolo), simbolo)
        if o is None:
            frenadas[motivo] += 1
            continue
        lado, precio, dist, tp_r = o
        res, fin = seguir(m1, t, lado, precio, dist, tp_r, max_horas, pt)
        ocupado_hasta = fin
        agente.append(res)
        k = np.searchsorted(m1["time"], t - t % 86400)
        apertura = float(m1["open"][k]) if k < len(m1) else precio
        entradas.append((t, precio, dist, tp_r, "buy" if precio >= apertura else "sell"))
    tonta = [seguir(m1, t, lt_, p, d_, tp, max_horas, pt)[0] for t, p, d_, tp, lt_ in entradas]
    azar = []
    for s in range(semillas):
        rnd = random.Random(s)
        azar.append(sum(seguir(m1, t, rnd.choice(("buy", "sell")), p, d_, tp, max_horas, pt)[0]
                        for t, p, d_, tp, _ in entradas))
    total = sum(agente)
    pct = 100 * sum(1 for a in azar if a < total) / len(azar) if azar else None
    media = lambda v: round(sum(v) / len(v), 3) if v else None      # noqa: E731
    return {"operaciones": len(agente), "r_total": round(total, 2), "r_medio": media(agente),
            "aciertos_pct": round(100 * sum(1 for x in agente if x > 0) / len(agente), 1) if agente else None,
            "r_total_tonta": round(sum(tonta), 2), "r_medio_tonta": media(tonta),
            "azar_p50": round(sorted(azar)[len(azar) // 2], 2) if azar else None,
            "azar_p90": round(sorted(azar)[int(len(azar) * 0.9)], 2) if azar else None,
            "percentil_frente_al_azar": None if pct is None else round(pct, 1),
            "supera_p90_azar_y_tonta": bool(azar) and total > sorted(azar)[int(len(azar) * 0.9)] and total > sum(tonta),
            "frenadas": dict(frenadas), "ordenes_pendientes_no_simuladas": pendientes}


def seguir(m1, t, lado, precio, dist, tp_r, max_horas, pt):
    """(R, fin) siguiendo velas M1 (bid) desde t. Ventas: se suma el spread de cada vela (pt = punto)."""
    k = np.searchsorted(m1["time"], t, side="left")
    fin = t + max_horas * 3600
    buy = lado == "buy"
    sl = precio - dist if buy else precio + dist
    tp = precio + dist * tp_r if buy else precio - dist * tp_r
    ultimo = precio
    for v in m1[k:]:
        if v["time"] >= fin:
            break
        sp = 0.0 if buy else float(v["spread"]) * pt
        h, lo, c = float(v["high"]) + sp, float(v["low"]) + sp, float(v["close"]) + sp
        if (lo <= sl) if buy else (h >= sl):
            return -1.0, int(v["time"]) + 60
        if (h >= tp) if buy else (lo <= tp):
            return float(tp_r), int(v["time"]) + 60
        ultimo = c
    return round(((ultimo - precio) if buy else (precio - ultimo)) / dist, 3), fin


def main():
    ap = argparse.ArgumentParser(description="E3: resultado de las decisiones repetidas de la flota")
    ap.add_argument("--simbolo", required=True)
    ap.add_argument("--sesion", help="sesion de backtest_llm repetir (por defecto todas)")
    ap.add_argument("--modelo", default="haiku")
    ap.add_argument("--max-horas", type=int, default=24)
    a = ap.parse_args()
    con = sqlite3.connect(bt.REPS_DB, timeout=15)
    sql = "SELECT t, respuesta FROM decisiones WHERE simbolo=? AND modelo=?"
    args = [a.simbolo, a.modelo]
    if a.sesion:
        sql += " AND sesion=?"
        args.append(a.sesion)
    filas = con.execute(sql, args).fetchall()
    con.close()
    res = simular(a.simbolo, mayoria(filas), bt.falso_de([a.simbolo]), a.max_horas)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
