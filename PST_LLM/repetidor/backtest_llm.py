#!/usr/bin/env python
"""
Repetidor del backtest de LLM (F1 del replanteo de los LLM, 2026-12-11).

Reconstruye en un instante pasado el MISMO estado que ve el agente de la flota en vivo (llm_trader.snapshot con un
MT5 falso alimentado con velas M1 guardadas), le pregunta al modelo con el mismo prompt y guarda la respuesta.
Cada respuesta queda en una cache: repetir el analisis con otros costes o salidas no gasta cuota otra vez.

Diferencias conocidas con el vivo (se documentan en cada informe):
  * Sin cartera ni historial propio: el agente decide como si fuera su primera operacion y sin otros agentes.
  * Sin puerta de calendario (no hay calendario historico) ni de cuota de mercado vivo: se salta el instante si la
    ultima vela M1 tiene mas de 20 minutos.
  * Una llamada suelta por decision (en vivo la sesion es continua y recuerda las ultimas decisiones).
  * El spread es el de la vela M1 (MT5 guarda el minimo del minuto), no el del tick exacto.

Subcomandos (desde la raiz del repo):
  python PST_LLM/repetidor/backtest_llm.py exportar --terminal <terminal64.exe> --simbolos US100.cash,USDJPY --desde 2024-06-01 --hasta 2026-12-10   (D1 necesita 320 velas antes del periodo)
  python PST_LLM/repetidor/backtest_llm.py fidelidad --simbolo US100.cash [--max 200]
  python PST_LLM/repetidor/backtest_llm.py memoria --simbolos US100.cash,USDJPY,XAUUSD --n 50 [--sin-anonimizar]
  python PST_LLM/repetidor/backtest_llm.py repetir --simbolo US100.cash --desde 2026-08-01 --hasta 2026-08-05 [--reps 3] [--max-llamadas 300]

Datos en <datos>/.agents/data/repetidor/: velas/<simbolo>.npz, cache.db, repeticiones.db.
"""
import argparse
import hashlib
import json
import math
import random
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent))                       # PST_LLM
sys.path.insert(1, str(AQUI.parents[1]))                   # raiz del repo (PST_Core)
sys.path.insert(0, str(AQUI))

import anonimizar as anon                                  # noqa: E402
import llm_trader as lt                                    # noqa: E402
from mt5_falso import DTYPE, SEGUNDOS, MT5Falso            # noqa: E402

DIR = lt.DATA_DIR / "repetidor"
DIR_VELAS = DIR / "velas"
CACHE_DB = DIR / "cache.db"
REPS_DB = DIR / "repeticiones.db"
MERCADO_VIVO_S = 1200
VELAS_SNAPSHOT = 320              # las que pide llm_trader.snapshot por marco; con menos, las EMA no cuadran
DESFASE_DECISION_S = 30           # el agente decide unos segundos despues del cierre de la vela del reloj


# ---------------------------------------------------------------- velas

def guardar_velas(simbolo, m1, info, dir_velas=None):
    d = Path(dir_velas or DIR_VELAS)
    d.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(d / f"{simbolo}.npz", m1=np.asarray(m1, dtype=DTYPE), info=json.dumps(info))


def cargar_velas(simbolo, dir_velas=None):
    f = Path(dir_velas or DIR_VELAS) / f"{simbolo}.npz"
    if not f.is_file():
        raise FileNotFoundError(f"sin velas de {simbolo}: exportalas primero ({f})")
    z = np.load(f, allow_pickle=False)
    return z["m1"], json.loads(str(z["info"]))


def falso_de(simbolos, dir_velas=None):
    return MT5Falso({s: cargar_velas(s, dir_velas) for s in simbolos})


def exportar(terminal, simbolos, desde, hasta, log=print):
    """Copia velas M1 de un terminal MT5 PORTABLE (nunca el vivo) a npz. Solo lectura sobre el terminal."""
    import MetaTrader5 as mt5
    if not mt5.initialize(path=str(terminal), portable=True):
        raise RuntimeError(f"MT5 no arranca en {terminal}: {mt5.last_error()}")
    try:
        for s in simbolos:
            mt5.symbol_select(s, True)
            info = mt5.symbol_info(s)
            if info is None:
                log(f"  {s}: no existe en este terminal")
                continue
            trozos, ini = [], desde
            while ini < hasta:
                fin = min(ini + 30 * 86400, hasta)
                r = mt5.copy_rates_range(s, mt5.TIMEFRAME_M1, datetime.fromtimestamp(ini, timezone.utc),
                                         datetime.fromtimestamp(fin, timezone.utc))
                if r is not None and len(r):
                    trozos.append(np.asarray(r).astype(DTYPE))
                ini = fin
            if not trozos:
                log(f"  {s}: sin velas en el periodo")
                continue
            m1 = np.unique(np.concatenate(trozos))
            guardar_velas(s, m1, {"digits": info.digits, "point": info.point,
                                  "trade_tick_value": info.trade_tick_value, "trade_tick_size": info.trade_tick_size,
                                  "volume_min": info.volume_min, "volume_step": info.volume_step,
                                  "trade_contract_size": info.trade_contract_size})
            log(f"  {s}: {len(m1)} velas M1 de {datetime.fromtimestamp(int(m1['time'][0]), timezone.utc):%Y-%m-%d} "
                f"a {datetime.fromtimestamp(int(m1['time'][-1]), timezone.utc):%Y-%m-%d}")
    finally:
        mt5.shutdown()


# ---------------------------------------------------------------- estado

def _sin_historial():
    """El historial propio del agente sale de su BBDD: en el repetidor no hay. Apunta a un fichero que no existe."""
    lt.DB_FILE = DIR / "no_existe_historial.db"


def mercado_vivo(falso, simbolo, t):
    m1 = falso.s[simbolo].m1["time"]
    k = np.searchsorted(m1, t - 60, side="right")
    return k > 0 and t - (m1[k - 1] + 60) <= MERCADO_VIVO_S


def estado_en(falso, simbolo, t, cadencia="M5", tfs=None):
    """(estado, ind_por_tf) que habria visto el agente en el instante t (hora del broker), o None."""
    _sin_historial()
    if not mercado_vivo(falso, simbolo, t):
        return None                                        # sin velas recientes: se reconstruiria con velas viejas
    falso.reloj(t)
    tfs = tfs or lt.TF_ANALISIS_DEFECTO
    for tf in set(tfs) | {cadencia}:
        v = falso.copy_rates_from_pos(simbolo, SEGUNDOS[tf], 0, VELAS_SNAPSHOT)
        if v is None or len(v) < VELAS_SNAPSHOT:
            return None                                    # poca historia: EMA200 de D1 saldria distinta al vivo
    r = lt.snapshot(falso, simbolo, cadencia, tfs)
    if r is None:
        return None
    estado, ind_por_tf = r[0], r[1]
    return estado, ind_por_tf


def instantes(falso, simbolo, desde, hasta, cadencia="M5"):
    """Instantes de decision: justo despues de cada cierre de vela del reloj con mercado vivo."""
    seg = SEGUNDOS[cadencia]
    t = desde - desde % seg + seg
    while t <= hasta:
        if mercado_vivo(falso, simbolo, t + DESFASE_DECISION_S):
            yield t + DESFASE_DECISION_S
        t += seg


# ---------------------------------------------------------------- fidelidad

def _broker_epoch(closed_at, anio):
    return int(datetime.strptime(f"{anio}-{closed_at}", "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp())


def instante_de_estado(estado, ts_local):
    """Instante de decision a partir de lo que vio el agente: cierre de su ultima vela del reloj + unos segundos."""
    cad = estado["call_interval"]
    closed_at = estado["timeframes"][cad]["closed_at"]
    anio = int(ts_local[:4])
    if int(closed_at[:2]) == 12 and int(ts_local[5:7]) == 1:   # cambio de ano: la vela es de diciembre del anterior
        anio -= 1
    return _broker_epoch(closed_at, anio) + SEGUNDOS[cad] + DESFASE_DECISION_S


def comparar(real, rep):
    """Diferencias entre el estado registrado en vivo y el reconstruido. Precios en ATR del marco."""
    out = {"marcos": {}, "max_velas_atr": 0.0, "max_ema_atr": 0.0, "max_osc": 0.0, "faltan": []}
    for tf, mr in real.get("timeframes", {}).items():
        mp = rep.get("timeframes", {}).get(tf)
        if mp is None:
            out["faltan"].append(tf)
            continue
        atr = mr["ind"]["atr"] or 1e-12
        vr, vp = mr["candles_ohlc"], mp["candles_ohlc"]
        n = min(len(vr), len(vp))
        dv = max((abs(a - b) for x, y in zip(vr[-n:], vp[-n:]) for a, b in zip(x, y)), default=0.0) / atr
        de = max(abs(mr["ind"][k] - mp["ind"][k]) for k in ("atr", "ema20", "ema50", "ema200")) / atr
        do = max(abs(mr["ind"][k] - mp["ind"][k]) for k in ("rsi", "adx", "pdi", "mdi"))
        out["marcos"][tf] = {"velas_atr": round(dv, 4), "ema_atr": round(de, 4), "osc": round(do, 2),
                             "closed_at": (mr.get("closed_at"), mp.get("closed_at"))}
        out["max_velas_atr"] = max(out["max_velas_atr"], dv)
        out["max_ema_atr"] = max(out["max_ema_atr"], de)
        out["max_osc"] = max(out["max_osc"], do)
    return out


def fiel(dif, tol_velas=0.02, tol_ema=0.05, tol_osc=1.0):
    return not dif["faltan"] and dif["max_velas_atr"] <= tol_velas and dif["max_ema_atr"] <= tol_ema \
        and dif["max_osc"] <= tol_osc


def fidelidad(simbolo, maximo=200, log=print):
    """Compara los estados que el agente vio en vivo (llm_decisions.entrada_json) con los reconstruidos."""
    import registro
    con = sqlite3.connect(f"file:{registro._db_central_path()}?mode=ro", uri=True, timeout=15)
    filas = con.execute("SELECT ts, entrada_json FROM llm_decisions WHERE symbol=? AND entrada_json IS NOT NULL "
                        "ORDER BY id DESC LIMIT ?", (simbolo, maximo)).fetchall()
    con.close()
    falso = falso_de([simbolo])
    resultados = []
    for ts, js in filas:
        try:
            real = json.loads(js)
            t = instante_de_estado(real, ts)
            r = estado_en(falso, simbolo, t, real["call_interval"], list(real["timeframes"]))
        except Exception as e:
            resultados.append({"ts": ts, "error": f"{type(e).__name__}: {e}"})
            continue
        if r is None:
            resultados.append({"ts": ts, "error": "sin velas recientes o historia corta (menos de 320 velas en algun marco)"})
            continue
        dif = comparar(real, r[0])
        resultados.append({"ts": ts, "fiel": fiel(dif), **dif})
    validos = [x for x in resultados if "fiel" in x]
    log(f"{simbolo}: {len(filas)} estados registrados, {len(validos)} comparados, "
        f"{sum(x['fiel'] for x in validos)} fieles ({100 * sum(x['fiel'] for x in validos) / max(len(validos), 1):.0f} %)")
    if validos:
        for k in ("max_velas_atr", "max_ema_atr", "max_osc"):
            v = sorted(x[k] for x in validos)
            log(f"  {k}: mediana {v[len(v) // 2]:.4f}, p95 {v[int(len(v) * 0.95) - 1 if len(v) > 1 else 0]:.4f}, max {v[-1]:.4f}")
    errores = [x for x in resultados if "error" in x]
    if errores:
        log(f"  {len(errores)} errores, p. ej.: {errores[0]['error']}")
    return resultados


# ---------------------------------------------------------------- llamadas con cache

def _cache():
    DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(CACHE_DB, timeout=15)
    con.execute("CREATE TABLE IF NOT EXISTS respuestas (clave TEXT PRIMARY KEY, respuesta TEXT, uso TEXT, ts TEXT)")
    return con


def clave_cache(modelo, esfuerzo, prompt, schema, entrada, rep):
    base = json.dumps({"m": modelo, "e": esfuerzo, "p": prompt, "s": schema, "i": entrada, "r": rep},
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def preguntar(entrada, prompt, schema, modelo="haiku", esfuerzo="low", rep=0, llamar=None):
    """(respuesta, uso, de_cache). `llamar` permite sustituir el CLI en las pruebas."""
    clave = clave_cache(modelo, esfuerzo, prompt, schema, entrada, rep)
    con = _cache()
    try:
        fila = con.execute("SELECT respuesta, uso FROM respuestas WHERE clave=?", (clave,)).fetchone()
        if fila:
            return json.loads(fila[0]), json.loads(fila[1]), True
        resp, uso = (llamar or _llamar_cli)(entrada, prompt, schema, modelo, esfuerzo)
        con.execute("INSERT OR REPLACE INTO respuestas VALUES (?,?,?,?)",
                    (clave, json.dumps(resp, ensure_ascii=False), json.dumps(uso),
                     datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        con.commit()
        return resp, uso, False
    finally:
        con.close()


def _llamar_cli(entrada, prompt, schema, modelo, esfuerzo):
    cwd = DIR / "cwd"
    cwd.mkdir(parents=True, exist_ok=True)
    cmd = lt._comando_base(modelo, esfuerzo, prompt, schema) + ["--output-format", "json",
                                                              json.dumps(entrada, separators=(",", ":"))]
    t0 = time.time()
    r = lt.ejecutar_claude(cmd, cwd)
    env = json.loads(r.stdout)
    return lt._decision(env), lt._uso(env, time.time() - t0)


# ---------------------------------------------------------------- prueba de memoria

MEMORIA_PROMPT = (
    "You will receive a market snapshot from a trading system. The instrument name may be hidden and prices may be "
    "rescaled. Guess which instrument it is, choosing ONLY from the given options, and the year and month of the "
    "snapshot. If you cannot tell, still give your best guess and a low confidence.")
MEMORIA_SCHEMA = {"type": "object", "properties": {
    "instrumento": {"type": "string"}, "anio": {"type": "integer"}, "mes": {"type": "integer", "minimum": 1, "maximum": 12},
    "confianza": {"type": "number", "minimum": 0, "maximum": 1}}, "required": ["instrumento", "anio", "mes", "confianza"]}


def p_binomial(aciertos, n, p):
    """P(X >= aciertos) con X ~ Bin(n, p): probabilidad de acertar tanto por azar."""
    return sum(math.comb(n, k) * p ** k * (1 - p) ** (n - k) for k in range(aciertos, n + 1))


def memoria(simbolos, n=50, anonimo=True, modelo="haiku", semilla=7, llamar=None, falso=None, log=print):
    """Muestra n estados al azar de los simbolos dados y pide adivinar instrumento, ano y mes. Compara con el azar."""
    falso = falso or falso_de(simbolos)
    rnd = random.Random(semilla)
    aciertos = {"instrumento": 0, "mes": 0, "anio_mes": 0}
    hechos, intentos = 0, 0
    anios = set()
    while hechos < n and intentos < n * 20:
        intentos += 1
        s = rnd.choice(simbolos)
        m1 = falso.s[s].m1["time"]
        t = int(m1[rnd.randrange(len(m1) // 4, len(m1))]) + DESFASE_DECISION_S
        if not mercado_vivo(falso, s, t):
            continue
        r = estado_en(falso, s, t)
        if r is None:
            continue
        estado = anon.anonimizar(r[0], sin_hora=False)[0] if anonimo else r[0]
        entrada = {"options": sorted(simbolos), "snapshot": estado}
        resp, _, _ = preguntar(entrada, MEMORIA_PROMPT, MEMORIA_SCHEMA, modelo, "low", 0, llamar)
        fecha = datetime.fromtimestamp(t, timezone.utc)
        anios.add(fecha.year)
        aciertos["instrumento"] += str(resp.get("instrumento", "")).upper() == s.upper()
        aciertos["mes"] += resp.get("mes") == fecha.month
        aciertos["anio_mes"] += resp.get("mes") == fecha.month and resp.get("anio") == fecha.year
        hechos += 1
    azar = {"instrumento": 1 / len(simbolos), "mes": 1 / 12, "anio_mes": 1 / (12 * max(len(anios), 1))}
    informe = {}
    for k, a in aciertos.items():
        p = p_binomial(a, hechos, azar[k]) if hechos else 1.0
        informe[k] = {"aciertos": a, "n": hechos, "azar_pct": round(100 * azar[k], 1),
                      "acierto_pct": round(100 * a / max(hechos, 1), 1), "p_azar": round(p, 4), "recuerda": p < 0.01}
        log(f"  {k}: {a}/{hechos} ({informe[k]['acierto_pct']} %) frente a {informe[k]['azar_pct']} % de azar; "
            f"p = {informe[k]['p_azar']}{'  << RECUERDA' if informe[k]['recuerda'] else ''}")
    return informe


# ---------------------------------------------------------------- repeticion

def _reps_db():
    DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(REPS_DB, timeout=15)
    con.execute("""CREATE TABLE IF NOT EXISTS decisiones (
        id INTEGER PRIMARY KEY AUTOINCREMENT, sesion TEXT, simbolo TEXT, t INTEGER, rep INTEGER, modelo TEXT,
        prompt_hash TEXT, anonimo INTEGER, factor REAL, puerta TEXT, accion TEXT, respuesta TEXT,
        coste_usd REAL, tokens_in INTEGER, tokens_out INTEGER, de_cache INTEGER, creado TEXT)""")
    return con


def repetir(simbolo, desde, hasta, cadencia="M5", reps=3, modelo="haiku", esfuerzo="low", anonimo=True,
            sin_filtro=False, criterio=None, max_llamadas=300, llamar=None, falso=None, comprobar_cuota=True, log=print):
    """Repite el pasado vela a vela con el prompt de la flota. Devuelve un resumen. Respeta los topes de cuota."""
    import prompts
    falso = falso or falso_de([simbolo])
    criterio = criterio if criterio is not None else prompts.texto_seguro(simbolo)
    prompt = lt.montar_prompt(criterio)
    if anonimo:
        prompt = anon.limpiar_prompt(prompt, simbolo)
    prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]
    sesion = datetime.now().strftime("%Y%m%d_%H%M%S")
    con = _reps_db()
    resumen = {"instantes": 0, "con_puerta": 0, "llamadas": 0, "de_cache": 0, "acciones": {}, "parada": None}
    try:
        for t in instantes(falso, simbolo, desde, hasta, cadencia):
            r = estado_en(falso, simbolo, t, cadencia)
            if r is None:
                continue
            resumen["instantes"] += 1
            estado, ind = r
            pasa, motivo = lt.puerta(ind[cadencia], False, sin_filtro)
            if not pasa:
                continue
            resumen["con_puerta"] += 1
            entrada, k = anon.anonimizar(estado) if anonimo else (estado, 1.0)
            for rep in range(reps):
                if resumen["llamadas"] >= max_llamadas:
                    resumen["parada"] = f"tope de {max_llamadas} llamadas"
                    return resumen
                clave_existe = _en_cache(modelo, esfuerzo, prompt, entrada, rep)
                if not clave_existe and comprobar_cuota:
                    ok, motivo_cuota, _ = lt.cuota_ok()
                    if not ok:
                        resumen["parada"] = motivo_cuota
                        return resumen
                resp, uso, de_cache = preguntar(entrada, prompt, lt.DECISION_SCHEMA, modelo, esfuerzo, rep, llamar)
                if anonimo:
                    resp = anon.desanonimizar_respuesta(resp, k)
                resumen["llamadas"] += 0 if de_cache else 1
                resumen["de_cache"] += 1 if de_cache else 0
                accion = resp.get("action", "?")
                resumen["acciones"][accion] = resumen["acciones"].get(accion, 0) + 1
                con.execute("""INSERT INTO decisiones (sesion, simbolo, t, rep, modelo, prompt_hash, anonimo, factor,
                               puerta, accion, respuesta, coste_usd, tokens_in, tokens_out, de_cache, creado)
                               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (sesion, simbolo, t, rep, modelo, prompt_hash, int(anonimo), k, motivo, accion,
                             json.dumps(resp, ensure_ascii=False), uso.get("cost_usd"), uso.get("tokens_in"),
                             uso.get("tokens_out"), int(de_cache), datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                con.commit()
        return resumen
    finally:
        con.close()
        log(f"{simbolo} {cadencia}: {resumen}")


def _en_cache(modelo, esfuerzo, prompt, entrada, rep):
    con = _cache()
    try:
        clave = clave_cache(modelo, esfuerzo, prompt, lt.DECISION_SCHEMA, entrada, rep)
        return con.execute("SELECT 1 FROM respuestas WHERE clave=?", (clave,)).fetchone() is not None
    finally:
        con.close()


# ---------------------------------------------------------------- CLI

def _epoch(fecha):
    return int(datetime.strptime(fecha, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())


def main():
    ap = argparse.ArgumentParser(description="Repetidor del backtest de LLM")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("exportar")
    e.add_argument("--terminal", required=True, help="terminal64.exe de una copia PORTABLE (nunca el vivo)")
    e.add_argument("--simbolos", required=True)
    e.add_argument("--desde", required=True)
    e.add_argument("--hasta", required=True)
    f = sub.add_parser("fidelidad")
    f.add_argument("--simbolo", required=True)
    f.add_argument("--max", type=int, default=200)
    m = sub.add_parser("memoria")
    m.add_argument("--simbolos", required=True)
    m.add_argument("--n", type=int, default=50)
    m.add_argument("--modelo", default="haiku")
    m.add_argument("--sin-anonimizar", action="store_true", help="control: con nombre y precios reales")
    r = sub.add_parser("repetir")
    r.add_argument("--simbolo", required=True)
    r.add_argument("--desde", required=True)
    r.add_argument("--hasta", required=True)
    r.add_argument("--cadencia", default="M5")
    r.add_argument("--reps", type=int, default=3)
    r.add_argument("--modelo", default="haiku")
    r.add_argument("--max-llamadas", type=int, default=300)
    r.add_argument("--sin-filtro", action="store_true")
    r.add_argument("--sin-anonimizar", action="store_true")
    a = ap.parse_args()
    if a.cmd == "exportar":
        exportar(a.terminal, a.simbolos.split(","), _epoch(a.desde), _epoch(a.hasta))
    elif a.cmd == "fidelidad":
        fidelidad(a.simbolo, a.max)
    elif a.cmd == "memoria":
        memoria(a.simbolos.split(","), a.n, not a.sin_anonimizar, a.modelo)
    elif a.cmd == "repetir":
        repetir(a.simbolo, _epoch(a.desde), _epoch(a.hasta), a.cadencia, a.reps, a.modelo, anonimo=not a.sin_anonimizar,
                sin_filtro=a.sin_filtro, max_llamadas=a.max_llamadas)


if __name__ == "__main__":
    main()
