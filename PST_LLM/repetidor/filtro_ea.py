#!/usr/bin/env python
"""
E1 del backtest de LLM (F2 del replanteo, 2026-12-11): el LLM como FILTRO de las senales de los EAs del laboratorio.

Para cada operacion que un EA abrio en su backtest con ticks, se reconstruye el mercado en el instante de la entrada
(repetidor, anonimizado) y se le pregunta al modelo si la tomaria o la saltaria. Despues se compara el resultado de
las aceptadas con el de las vetadas. El filtro solo aporta si las vetadas son claramente peores que las aceptadas.

Criterio de aprobado (decidido en el plan antes de ver datos):
  * aceptadas - vetadas >= 0,10 R de media, con el intervalo de confianza del 90 % (bootstrap) por encima de 0;
  * PF de las aceptadas no peor que el del EA sin filtro;
  * veta menos del 50 % de las senales.
1 R = mediana de las perdidas del EA en EUR (con stop fijo, una perdida completa ~ 1 R).
Por defecto solo usa operaciones hasta el 2026-08-31: desde el 2026-09-01 es el periodo reservado del laboratorio.

  python PST_LLM/repetidor/filtro_ea.py senales --informe <ruta .htm>              (lista y cuenta, sin llamadas)
  python PST_LLM/repetidor/filtro_ea.py filtrar --informe <.htm> --simbolo USDJPY --regla "ruptura del rango de la primera hora de Londres" [--n 200] [--reps 3] [--max-llamadas 300]
  python PST_LLM/repetidor/filtro_ea.py informe --informe <.htm>                   (resultado con lo ya preguntado)
"""
import argparse
import hashlib
import html
import json
import random
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

import anonimizar as anon                                  # noqa: E402
import backtest_llm as bt                                  # noqa: E402

FIN_DESARROLLO = "2026-08-31 23:59"

FILTRO_PROMPT = (
    "You are a risk filter for an automated trading rule that has been backtested and has a small positive edge. "
    "The rule wants to open a position NOW. You receive the rule family, the side, and a multi-timeframe market "
    "snapshot (instrument name hidden, prices rescaled; distances in ATR are real). Decide 'take' or 'skip'. "
    "Take is the default: skip only when the context clearly argues against this specific entry (for example a strong "
    "higher-timeframe move against it, price stretched far from its averages in the direction of the trade, or the "
    "entry right into a nearby higher-timeframe level). Keep the reason short and name the timeframe and the number.")
FILTRO_SCHEMA = {"type": "object", "properties": {
    "decision": {"type": "string", "enum": ["take", "skip"]},
    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    "reason": {"type": "string", "maxLength": 200}}, "required": ["decision", "confidence", "reason"]}


# ---------------------------------------------------------------- senales del informe del tester

def leer_texto(ruta):
    datos = Path(ruta).read_bytes()
    for cod in ("utf-16", "utf-8-sig", "cp1252"):
        try:
            texto = datos.decode(cod)
            if "<" in texto:
                return texto
        except UnicodeDecodeError:
            continue
    return datos.decode("latin-1")


def _num(x):
    x = (x or "").replace("\xa0", "").replace(" ", "")
    if not x:
        return None
    try:
        return float(x)
    except ValueError:
        return None


def _epoch(fecha):
    """'2024.03.12 10:15:00' (hora del broker) -> epoch con la hora de pared del broker, como MT5."""
    f = fecha.strip()[:19].replace(".", "-")
    formato = "%Y-%m-%d %H:%M:%S" if len(f) == 19 else "%Y-%m-%d %H:%M"
    return int(datetime.strptime(f, formato).replace(tzinfo=timezone.utc).timestamp())


def senales(ruta):
    """Operaciones del informe .htm del tester: [{entrada, salida, lado, precio, resultado, simbolo}], por orden.
    Empareja cada salida con la entrada abierta mas antigua del mismo simbolo (los EAs abren una a la vez)."""
    texto = leer_texto(ruta)
    i = max(texto.find(">Transacciones<"), texto.find(">Deals<"))
    if i < 0:
        raise ValueError(f"{ruta}: no hay tabla de transacciones")
    abiertas, out = {}, []
    for f in re.findall(r"<tr[^>]*>(.*?)</tr>", texto[i:], re.S):
        c = [html.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", f, re.S)]
        if len(c) < 12 or not re.match(r"\d{4}\.\d\d\.\d\d", c[0]) or _num(c[11]) is None:
            continue
        simbolo, tipo, direccion = c[2], c[3], c[4]
        comision, swap, beneficio = _num(c[8]) or 0.0, _num(c[9]) or 0.0, _num(c[10]) or 0.0
        if tipo not in ("buy", "sell"):
            continue
        if direccion == "in":
            abiertas.setdefault(simbolo, []).append({"entrada": _epoch(c[0]), "lado": tipo, "precio": _num(c[6]),
                                                     "simbolo": simbolo, "comision": comision})
        elif direccion in ("out", "in/out", "out by") and abiertas.get(simbolo):
            e = abiertas[simbolo].pop(0)
            out.append({"entrada": e["entrada"], "salida": _epoch(c[0]), "lado": e["lado"], "precio": e["precio"],
                        "simbolo": simbolo, "resultado": round(beneficio + swap + comision + e["comision"], 2)})
    return out


def r_eur(ops):
    """1 R en EUR: mediana de las perdidas."""
    perdidas = sorted(-o["resultado"] for o in ops if o["resultado"] < 0)
    return perdidas[len(perdidas) // 2] if perdidas else None


def muestra(ops, n, semilla=11, hasta=FIN_DESARROLLO):
    """Hasta n operaciones al azar (con semilla) anteriores al periodo reservado, en orden temporal."""
    limite = _epoch(hasta)
    validas = [o for o in ops if o["entrada"] <= limite]
    if len(validas) > n:
        validas = random.Random(semilla).sample(validas, n)
    return sorted(validas, key=lambda o: o["entrada"])


# ---------------------------------------------------------------- estadistica

def pf(vals):
    g = sum(v for v in vals if v > 0)
    p = -sum(v for v in vals if v < 0)
    return round(g / p, 3) if p else None


def bootstrap_diferencia(a, b, n=2000, semilla=5):
    """Intervalo del 90 % de media(a) - media(b) remuestreando cada grupo."""
    if not a or not b:
        return None
    rnd = random.Random(semilla)
    difs = sorted(sum(rnd.choices(a, k=len(a))) / len(a) - sum(rnd.choices(b, k=len(b))) / len(b) for _ in range(n))
    return round(difs[int(0.05 * n)], 3), round(difs[int(0.95 * n) - 1], 3)


def evaluar(decisiones, r):
    """decisiones: [{resultado (EUR), decision ('take'|'skip')}]. Devuelve el informe y si aprueba."""
    acept = [d["resultado"] / r for d in decisiones if d["decision"] == "take"]
    vetad = [d["resultado"] / r for d in decisiones if d["decision"] == "skip"]
    todas = [d["resultado"] / r for d in decisiones]
    media = lambda v: round(sum(v) / len(v), 3) if v else None      # noqa: E731
    ic = bootstrap_diferencia(acept, vetad)
    veto = len(vetad) / len(todas) if todas else 0
    dif = (media(acept) - media(vetad)) if acept and vetad else None
    criterios = {
        "ventaja_0_10_r": dif is not None and dif >= 0.10,
        "ic90_sobre_0": ic is not None and ic[0] > 0,
        "pf_no_peor": pf(acept) is not None and pf(todas) is not None and pf(acept) >= pf(todas),
        "veta_menos_50": veto < 0.5,
    }
    return {"n": len(todas), "aceptadas": len(acept), "vetadas": len(vetad), "veto_pct": round(100 * veto, 1),
            "r_medio_todas": media(todas), "r_medio_aceptadas": media(acept), "r_medio_vetadas": media(vetad),
            "diferencia_r": None if dif is None else round(dif, 3), "ic90": ic,
            "pf_todas": pf(todas), "pf_aceptadas": pf(acept), "r_total_todas": round(sum(todas), 2),
            "r_total_aceptadas": round(sum(acept), 2), "criterios": criterios, "aprueba": all(criterios.values())}


# ---------------------------------------------------------------- preguntas

def _db():
    bt.DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(bt.DIR / "filtro_ea.db", timeout=15)
    con.execute("""CREATE TABLE IF NOT EXISTS decisiones (
        informe TEXT, entrada INTEGER, rep INTEGER, modelo TEXT, lado TEXT, resultado REAL, decision TEXT,
        confianza REAL, motivo TEXT, coste_usd REAL, de_cache INTEGER, creado TEXT,
        PRIMARY KEY (informe, entrada, rep, modelo))""")
    return con


def _id_informe(ruta):
    return hashlib.sha256(Path(ruta).read_bytes()).hexdigest()[:12]


def filtrar(informe, simbolo, regla, n=200, reps=3, modelo="haiku", cadencia="M15", max_llamadas=300,
            semilla=11, llamar=None, falso=None, comprobar_cuota=True, log=print):
    """Pregunta al modelo por una muestra de senales del EA. Reanudable: lo ya preguntado sale de la cache."""
    ops = senales(informe)
    elegidas = muestra(ops, n, semilla)
    falso = falso or bt.falso_de([simbolo])
    ident = _id_informe(informe)
    con = _db()
    res = {"senales": len(ops), "muestra": len(elegidas), "sin_estado": 0, "llamadas": 0, "de_cache": 0, "parada": None}
    try:
        for o in elegidas:
            r = bt.estado_en(falso, simbolo, o["entrada"], cadencia)
            if r is None:
                res["sin_estado"] += 1
                continue
            estado, _ = anon.anonimizar(r[0])
            entrada = {"signal": {"side": o["lado"], "rule_family": regla}, "snapshot": estado}
            for rep in range(reps):
                if res["llamadas"] >= max_llamadas:
                    res["parada"] = f"tope de {max_llamadas} llamadas"
                    return res
                if comprobar_cuota and not _en_cache(entrada, modelo, rep):
                    ok, motivo, _ = bt.lt.cuota_ok()
                    if not ok:
                        res["parada"] = motivo
                        return res
                resp, uso, de_cache = bt.preguntar(entrada, FILTRO_PROMPT, FILTRO_SCHEMA, modelo, "low", rep, llamar)
                res["llamadas" if not de_cache else "de_cache"] += 1
                con.execute("INSERT OR REPLACE INTO decisiones VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (ident, o["entrada"], rep, modelo, o["lado"], o["resultado"], resp.get("decision"),
                             resp.get("confidence"), resp.get("reason"), uso.get("cost_usd"), int(de_cache),
                             datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                con.commit()
        return res
    finally:
        con.close()
        log(f"{Path(informe).name}: {res}")


def _en_cache(entrada, modelo, rep):
    con = bt._cache()
    try:
        clave = bt.clave_cache(modelo, "low", FILTRO_PROMPT, FILTRO_SCHEMA, entrada, rep)
        return con.execute("SELECT 1 FROM respuestas WHERE clave=?", (clave,)).fetchone() is not None
    finally:
        con.close()


def votos(filas):
    """{entrada: (resultado, decision por mayoria, acuerdo)} a partir de las repeticiones."""
    por = {}
    for entrada, resultado, decision in filas:
        por.setdefault(entrada, [resultado, []])[1].append(decision)
    out = {}
    for entrada, (resultado, ds) in por.items():
        skip = ds.count("skip")
        mayoria = "skip" if skip * 2 > len(ds) else "take"
        out[entrada] = (resultado, mayoria, max(skip, len(ds) - skip) / len(ds))
    return out


def informe(ruta, modelo="haiku", log=print):
    ops = senales(ruta)
    r = r_eur(ops)
    con = _db()
    filas = con.execute("SELECT entrada, resultado, decision FROM decisiones WHERE informe=? AND modelo=?",
                        (_id_informe(ruta), modelo)).fetchall()
    con.close()
    v = votos(filas)
    if not v or not r:
        log("Sin decisiones todavia.")
        return None
    inf = evaluar([{"resultado": res, "decision": d} for res, d, _ in v.values()], r)
    inf["r_eur"] = r
    inf["acuerdo_medio_pct"] = round(100 * sum(a for *_, a in v.values()) / len(v), 1)
    log(json.dumps(inf, ensure_ascii=False, indent=2))
    return inf


def main():
    ap = argparse.ArgumentParser(description="E1: LLM como filtro de las senales de un EA")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("senales")
    s.add_argument("--informe", required=True)
    f = sub.add_parser("filtrar")
    f.add_argument("--informe", required=True)
    f.add_argument("--simbolo", required=True)
    f.add_argument("--regla", required=True, help="familia de la regla en pocas palabras, sin nombres de activos")
    f.add_argument("--n", type=int, default=200)
    f.add_argument("--reps", type=int, default=3)
    f.add_argument("--modelo", default="haiku")
    f.add_argument("--cadencia", default="M15")
    f.add_argument("--max-llamadas", type=int, default=300)
    i = sub.add_parser("informe")
    i.add_argument("--informe", required=True)
    i.add_argument("--modelo", default="haiku")
    a = ap.parse_args()
    if a.cmd == "senales":
        ops = senales(a.informe)
        dev = muestra(ops, 10 ** 9)
        print(f"{len(ops)} operaciones, {len(dev)} antes del periodo reservado; 1 R = {r_eur(ops)} EUR; "
              f"PF {pf([o['resultado'] for o in ops])}")
        for o in ops[:5]:
            print(o)
    elif a.cmd == "filtrar":
        filtrar(a.informe, a.simbolo, a.regla, a.n, a.reps, a.modelo, a.cadencia, a.max_llamadas)
    elif a.cmd == "informe":
        informe(a.informe, a.modelo)


if __name__ == "__main__":
    main()
