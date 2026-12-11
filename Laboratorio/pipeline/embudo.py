"""Embudo de validación de una estrategia candidata (fase C del plan).

    .\\datos\\python\\python.exe -u pipeline\\embudo.py plantilla\\candidato_bollinger_gbpusd.json [--tester tester_2]

Pasos (cada uno deja filas en `experimentos` con hipotesis_id, etapa, tramo, veredicto y motivo):
  1. criba          parámetros por defecto en todo el IS. Descarta si PF < 1,05 o < 30 operaciones.
  2. optimizacion   rejilla de parámetros en todo el IS.
  3. meseta         elige el centro de una zona estable: el mejor punto cuyos vecinos (±1 paso en cada
                    parámetro) son todos positivos. Descarta si solo hay picos aislados.
  4. wfo            walk-forward rodante (por defecto 6 ventanas: optimizar 12 meses / probar 3) acabando
                    antes del periodo reservado. Exige eficiencia OOS/IS >= 50 % y mayoría de ventanas OOS > 0.
  5. estres         a) ticks reales (modelo 4) en todo el IS; b) spread x2 (se resta un spread mediano más por
                    operación, medido en los ticks de FTMO); c) Monte Carlo del orden de operaciones
                    (DD al 95 % <= límite).
  6. examen         una sola vez, en el periodo reservado (toca_periodo_reservado = 1).

El candidato (.json) es un trabajo del lanzador (fuente, símbolo, tf, inputs, optimizar...) más:
    "id": "bollrsi_gbpusd_h4",  "texto_previo": "la idea, escrita antes de ver resultados",
    "familia": "reversion",  "is_desde": "2022-01-01",
    "wfo": {"ventanas": 6, "meses_is": 12, "meses_oos": 3},
    "umbrales": {"pf_min": 1.05, "ops_min": 30, "eficiencia_min": 0.5, "mc_dd95_max_pct": 10}
"""
from __future__ import annotations

import argparse
import itertools
import json
import random
import statistics
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lanzador  # noqa: E402
import mt5lab  # noqa: E402
import registro  # noqa: E402

UMBRALES_DEF = {"pf_min": 1.05, "ops_min": 30, "eficiencia_min": 0.5, "mc_dd95_max_pct": 10.0,
                "mc_iteraciones": 5000}
FIN_IS = (date.fromisoformat(registro.PERIODO_RESERVADO_DESDE) - timedelta(days=1)).isoformat()


class Descartado(Exception):
    def __init__(self, etapa: str, motivo: str):
        super().__init__(f"{etapa}: {motivo}")
        self.etapa, self.motivo = etapa, motivo


def p(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


def sumar_meses(d: date, n: int) -> date:
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


def marcar(con, cola_id: int, veredicto: str, motivo: str) -> None:
    con.execute("UPDATE experimentos SET veredicto=?, motivo=? WHERE cola_id=?", (veredicto, motivo, cola_id))
    con.commit()


def registrar_calculo(con, cand: dict, etapa: str, tramo: str, desde: str, hasta: str, params: dict,
                      veredicto: str, motivo: str, **metricas) -> None:
    """Fila para pasos que no son un backtest (meseta, spread, Monte Carlo, resumen WFO)."""
    registro.registrar_experimento(
        con, origen=cand.get("origen", "laboratorio"), hipotesis_id=cand["id"], estrategia=cand.get("estrategia"),
        ea_id=Path(cand["fuente"]).stem, simbolo=cand["simbolo"], tf=cand["tf"], parametros_json=params,
        modelo_tester=cand.get("modelo", 1), tramo=tramo, periodo_desde=desde, periodo_hasta=hasta, etapa=etapa,
        veredicto=veredicto, motivo=motivo, **metricas)


# ------------------------------------------------------------------ meseta
def rejilla(optim: dict) -> dict[str, list[float]]:
    out = {}
    for k, (ini, paso, fin) in optim.items():
        n = int(round((fin - ini) / paso)) + 1
        out[k] = [round(ini + i * paso, 10) for i in range(n)]
    return out


def elegir_meseta(pasadas: list[dict], optim: dict, pf_min: float) -> tuple[dict | None, str]:
    """Centro de la mejor zona estable. Devuelve (pasada elegida o None, explicación)."""
    ejes = rejilla(optim)
    idx = {}
    for q in pasadas:
        clave = tuple(ejes[k].index(min(ejes[k], key=lambda v: abs(v - float(q["params"][k])))) for k in optim)
        idx[clave] = q
    candidatos = []
    for clave, q in idx.items():
        vecinos = []
        for delta in itertools.product((-1, 0, 1), repeat=len(optim)):
            if any(delta):
                v = idx.get(tuple(c + d for c, d in zip(clave, delta)))
                if v is not None:
                    vecinos.append(v)
        if len(vecinos) < max(2, len(optim)):  # esquina sin vecinos suficientes: no se puede juzgar
            continue
        todos_ok = all((v.get("neto") or 0) > 0 and (v.get("pf") or 0) >= pf_min for v in vecinos)
        if (q.get("neto") or 0) > 0 and todos_ok:
            zona = [q.get("neto") or 0] + [v.get("neto") or 0 for v in vecinos]
            candidatos.append((statistics.median(zona), q, len(vecinos)))
    mejor_bruto = max(pasadas, key=lambda q: q.get("neto") or -1e18)
    if not candidatos:
        return None, (f"sin meseta: el mejor punto ({mejor_bruto['params']}, {mejor_bruto.get('neto')} €) "
                      "no tiene vecinos estables; picos aislados")
    candidatos.sort(key=lambda t: t[0], reverse=True)
    med, q, nv = candidatos[0]
    nota = "coincide con el mejor bruto" if q is mejor_bruto else \
        f"el mejor bruto era {mejor_bruto['params']} con {mejor_bruto.get('neto')} €"
    return q, f"centro de meseta {q['params']} (mediana de la zona {med:.2f} € con {nv} vecinos positivos; {nota})"


# ------------------------------------------------------------------ costes (spread)
def costes_simbolo(con, tester: Path, simbolo: str) -> dict:
    fila = con.execute("SELECT * FROM costes_ftmo WHERE simbolo=? ORDER BY vigente_desde DESC LIMIT 1",
                       (simbolo,)).fetchone()
    info_json = Path(tester.parent.parent / "inventario" / f"simbolo_{simbolo}.json")
    if fila and info_json.exists():
        return {**dict(fila), **json.loads(info_json.read_text(encoding="utf-8"))}
    import MetaTrader5 as mt5
    import numpy as np
    if mt5lab.terminal_abierto(tester):
        raise mt5lab.ErrorMT5(f"{tester.name} está abierto; ciérralo para medir costes")
    if not mt5.initialize(path=str(tester / "terminal64.exe"), portable=True, timeout=120_000):
        raise mt5lab.ErrorMT5(f"no conecta con {tester.name}: {mt5.last_error()}")
    try:
        mt5.symbol_select(simbolo, True)
        info = mt5.symbol_info(simbolo)
        hasta = date.fromisoformat(registro.PERIODO_RESERVADO_DESDE)
        desde = hasta - timedelta(days=90)
        from datetime import datetime, timezone
        ticks = mt5.copy_ticks_range(simbolo, datetime(desde.year, desde.month, desde.day, tzinfo=timezone.utc),
                                     datetime(hasta.year, hasta.month, hasta.day, tzinfo=timezone.utc),
                                     mt5.COPY_TICKS_INFO)
        if ticks is None or len(ticks) == 0:
            raise mt5lab.ErrorMT5(f"sin ticks de {simbolo} para medir el spread")
        spread = (ticks["ask"] - ticks["bid"]) / info.point
        med, p90 = float(np.median(spread)), float(np.percentile(spread, 90))
        valor_punto_lote = info.trade_tick_value * info.point / info.trade_tick_size
        if valor_punto_lote <= 0:  # el tester no convierte la divisa (p. ej. HK50 en HKD): se calcula a mano
            valor_punto_lote = info.trade_contract_size * info.point * _a_euros(mt5, info.currency_profit)
        extra = {"point": info.point, "valor_punto_lote": valor_punto_lote, "divisa_beneficio": info.currency_profit}
    finally:
        mt5.shutdown()
        cerrar_terminal(tester)
    if not fila:  # si ya había spread medido y solo faltaba el valor del punto, no se reescribe (FK)
      con.execute("INSERT OR REPLACE INTO costes_ftmo (simbolo, vigente_desde, spread_mediano_pts, spread_p90_pts, "
                "fuente) VALUES (?, ?, ?, ?, ?)", (simbolo, desde.isoformat(), med, p90,
                                                    f"ticks FTMO {desde}..{hasta} ({len(ticks)} ticks)"))
    con.commit()
    info_json.parent.mkdir(parents=True, exist_ok=True)
    info_json.write_text(json.dumps(extra), encoding="utf-8")
    fila = con.execute("SELECT * FROM costes_ftmo WHERE simbolo=? ORDER BY vigente_desde DESC LIMIT 1",
                       (simbolo,)).fetchone()
    return {**dict(fila), **extra}


def _a_euros(mt5, divisa: str) -> float:
    """Euros por 1 unidad de `divisa`, con los precios del terminal (incidente HK50 2026-12-11: valor 0)."""
    if divisa == "EUR":
        return 1.0
    def precio(s):
        mt5.symbol_select(s, True)
        tk = mt5.symbol_info_tick(s)
        return (tk.bid + tk.ask) / 2 if tk and tk.bid > 0 else None
    if (x := precio("EUR" + divisa)):
        return 1 / x
    eurusd = precio("EURUSD")
    if eurusd and divisa == "USD":
        return 1 / eurusd
    if eurusd and (x := precio("USD" + divisa)):
        return 1 / (x * eurusd)
    fijos = {"HKD": 1 / 8.4}  # HKD ligado al USD (~7,8) y EURUSD ~1,08
    if divisa in fijos:
        return fijos[divisa]
    raise mt5lab.ErrorMT5(f"no sé convertir {divisa} a euros para el spread x2")


def cerrar_terminal(tester: Path) -> None:
    """Cierra (WM_CLOSE) el terminal de esa copia de pruebas que haya abierto initialize()."""
    exe = str(tester / "terminal64.exe").replace("'", "''")
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"Get-CimInstance Win32_Process -Filter \"Name='terminal64.exe'\" | "
                    f"Where-Object {{ $_.ExecutablePath -eq '{exe}' }} | "
                    f"ForEach-Object {{ $pr = Get-Process -Id $_.ProcessId; $null = $pr.CloseMainWindow(); "
                    f"$pr.WaitForExit(60000) | Out-Null }}"], capture_output=True, timeout=120)
    for _ in range(30):
        if not mt5lab.terminal_abierto(tester):
            return
        time.sleep(2)
    raise mt5lab.ErrorMT5(f"{tester.name} no se cerró")


# ------------------------------------------------------------------ Monte Carlo
def montecarlo_dd(resultados: list[float], deposito: float, n: int, semilla: int = 12345) -> dict:
    rnd = random.Random(semilla)
    dds = []
    for _ in range(n):
        orden = resultados[:]
        rnd.shuffle(orden)
        saldo = pico = deposito
        peor = 0.0
        for r in orden:
            saldo += r
            pico = max(pico, saldo)
            peor = max(peor, (pico - saldo) / pico)
        dds.append(peor * 100)
    dds.sort()
    return {"dd50": dds[int(0.50 * (n - 1))], "dd95": dds[int(0.95 * (n - 1))], "dd99": dds[int(0.99 * (n - 1))]}


# ------------------------------------------------------------------ embudo
def ejecutar_embudo(cand: dict, tester: Path, sin_cortar: bool = False, con_examen: bool = False) -> None:
    con = registro.abrir()
    u = {**UMBRALES_DEF, **cand.get("umbrales", {})}
    # modo "fijo" (acordado con el usuario el 2026-12-10): los parámetros se deciden ANTES de mirar
    # datos y van en "inputs"; no hay optimización ni meseta, y el walk-forward mide esos mismos
    # parámetros en cada ventana (sin reoptimizar), con la misma exigencia.
    modo_fijo = cand.get("modo") == "fijo"
    optim = {} if modo_fijo else cand["optimizar"]
    fijos = cand.get("inputs", {})
    is_desde = cand.get("is_desde", "2022-01-01")
    base = {k: cand[k] for k in ("fuente", "simbolo", "tf", "estrategia", "origen", "deposito", "apalancamiento",
                                 "modelo", "algoritmo", "criterio") if k in cand}
    base.update(hipotesis_id=cand["id"], hipotesis_previa=cand.get("texto_previo"))
    if con.execute("SELECT 1 FROM hipotesis WHERE id=?", (cand["id"],)).fetchone() is None:
        con.execute("INSERT INTO hipotesis (id, origen, familia, texto_previo, estado) VALUES (?, ?, ?, ?, 'abierta')",
                    (cand["id"], cand.get("origen", "laboratorio"), cand.get("familia"), cand["texto_previo"]))
        con.commit()
    resumen = {}
    fallos: list[tuple[str, str]] = []

    def fallo(etapa: str, motivo: str) -> None:
        """Sin --sin-cortar, un fallo para el embudo. Con él, se anota y se sigue (para estudiar el candidato)."""
        if not sin_cortar:
            raise Descartado(etapa, motivo)
        fallos.append((etapa, motivo))
        p(f"   (sigo por --sin-cortar; fallo anotado en {etapa})")

    try:
        # 1. criba
        p(f"1/6 criba con parámetros por defecto ({is_desde} -> {FIN_IS})")
        r = lanzador.correr(con, tester, {**base, "inputs": fijos, "desde": is_desde, "hasta": FIN_IS,
                                          "tramo": "is", "etapa": "criba"})
        m = r["metricas"]
        resumen["criba"] = m
        if (m["pf"] or 0) < u["pf_min"] or (m["ops"] or 0) < u["ops_min"]:
            marcar(con, r["cola_id"], "descartado", f"criba: PF {m['pf']} / {m['ops']} ops (mín {u['pf_min']} / {u['ops_min']})")
            fallo("criba", f"PF {m['pf']} y {m['ops']} operaciones con parámetros por defecto")
        marcar(con, r["cola_id"], "aprobado", f"criba superada: PF {m['pf']}, {m['ops']} ops, neto {m['neto']} €")
        p(f"   PF {m['pf']}, {m['ops']} ops, neto {m['neto']} € -> pasa")

        if modo_fijo:
            params = dict(fijos)
            expl = f"modo fijo: sin optimización ni meseta; parámetros decididos de antemano {fijos}"
            registrar_calculo(con, cand, "meseta", "is", is_desde, FIN_IS, params, "aprobado", expl,
                              neto_eur=m["neto"], pf=m["pf"], n_operaciones=m["ops"])
            resumen["meseta"] = {"params": params, "neto": m["neto"], "pf": m["pf"]}
            p("2-3/6 " + expl)
        # 2. optimización en IS
        if not modo_fijo:
          p("2/6 optimización en todo el IS")
          r = lanzador.correr(con, tester, {**base, "inputs": fijos, "optimizar": optim, "desde": is_desde,
                                            "hasta": FIN_IS, "tramo": "is", "etapa": "optimizacion"})
          pasadas = r["pasadas"]
          marcar(con, r["cola_id"], "pendiente", f"pasada de optimización IS ({len(pasadas)} pasadas)")
          positivas = sum(1 for q in pasadas if (q.get("neto") or 0) > 0)
          p(f"   {len(pasadas)} pasadas en {r['segundos']} s; {positivas} con neto > 0")

          # 3. meseta
          p("3/6 meseta")
          elegida, expl = elegir_meseta(pasadas, optim, u["pf_min"])
          if elegida is None:
              registrar_calculo(con, cand, "meseta", "is", is_desde, FIN_IS, {}, "descartado", expl)
              fallo("meseta", expl)
              elegida = max(pasadas, key=lambda q: q.get("neto") or -1e18)
              expl = "sin meseta; para seguir se usa el mejor bruto " + str(elegida["params"])
          params = {**fijos, **elegida["params"]}
          registrar_calculo(con, cand, "meseta", "is", is_desde, FIN_IS, params, "aprobado", expl,
                            neto_eur=elegida.get("neto"), pf=elegida.get("pf"), sharpe=elegida.get("sharpe"),
                            dd_pct=elegida.get("dd_equity_pct"), n_operaciones=elegida.get("ops"))
          resumen["meseta"] = {"params": elegida["params"], "neto": elegida.get("neto"), "pf": elegida.get("pf")}
          p(f"   {expl}")

        # 4. walk-forward
        w = {"ventanas": 6, "meses_is": 12, "meses_oos": 3, **cand.get("wfo", {})}
        fin_oos = date.fromisoformat(registro.PERIODO_RESERVADO_DESDE)
        p(f"4/6 walk-forward: {w['ventanas']} ventanas, IS {w['meses_is']} meses / OOS {w['meses_oos']} meses")
        ventanas = []
        for k in range(w["ventanas"]):
            oos_ini = sumar_meses(fin_oos, -w["meses_oos"] * (w["ventanas"] - k))
            oos_fin = sumar_meses(oos_ini, w["meses_oos"]) - timedelta(days=1)
            is_ini = sumar_meses(oos_ini, -w["meses_is"])
            is_fin = oos_ini - timedelta(days=1)
            if modo_fijo:
                ro = lanzador.correr(con, tester, {**base, "inputs": fijos,
                                                   "desde": is_ini.isoformat(), "hasta": is_fin.isoformat(),
                                                   "tramo": f"wfo_{k + 1}", "etapa": "wfo_is"})
                el, ex = {"params": {}, "neto": ro["metricas"]["neto"]}, "parámetros fijos"
            else:
                ro = lanzador.correr(con, tester, {**base, "inputs": fijos, "optimizar": optim,
                                                   "desde": is_ini.isoformat(), "hasta": is_fin.isoformat(),
                                                   "tramo": f"wfo_{k + 1}", "etapa": "wfo_is"})
                el, ex = elegir_meseta(ro["pasadas"], optim, u["pf_min"])
                if el is None:  # sin meseta en esta ventana: se usa el mejor bruto, y se anota
                    el = max(ro["pasadas"], key=lambda q: q.get("neto") or -1e18)
                    ex = "sin meseta, se usa el mejor bruto: " + ex
            marcar(con, ro["cola_id"], "pendiente", f"ventana {k + 1} IS; elegido {el['params']} ({ex[:120]})")
            rt = lanzador.correr(con, tester, {**base, "inputs": {**fijos, **el["params"]},
                                               "desde": oos_ini.isoformat(), "hasta": oos_fin.isoformat(),
                                               "tramo": f"wfo_{k + 1}", "etapa": "wfo_oos"})
            mo = rt["metricas"]
            ef_mes_is = (el.get("neto") or 0) / w["meses_is"]
            ef_mes_oos = (mo["neto"] or 0) / w["meses_oos"]
            ventanas.append({"k": k + 1, "is": f"{is_ini}..{is_fin}", "oos": f"{oos_ini}..{oos_fin}",
                             "params": el["params"], "neto_is": el.get("neto"), "neto_oos": mo["neto"],
                             "pf_oos": mo["pf"], "ops_oos": mo["ops"], "mes_is": ef_mes_is, "mes_oos": ef_mes_oos})
            marcar(con, rt["cola_id"], "aprobado" if (mo["neto"] or 0) > 0 else "descartado",
                   f"ventana {k + 1} OOS: {mo['neto']} € (IS elegido {el.get('neto')} € en {w['meses_is']} meses)")
            p(f"   ventana {k + 1}: IS {is_ini}..{is_fin} -> {el['params']} ({el.get('neto')} €) | "
              f"OOS {oos_ini}..{oos_fin}: {mo['neto']} €, PF {mo['pf']}, {mo['ops']} ops")
        mes_is = statistics.mean(v["mes_is"] for v in ventanas)
        mes_oos = statistics.mean(v["mes_oos"] for v in ventanas)
        eficiencia = mes_oos / mes_is if mes_is > 0 else float("-inf")
        positivas = sum(1 for v in ventanas if (v["neto_oos"] or 0) > 0)
        neto_oos = sum(v["neto_oos"] or 0 for v in ventanas)
        ok = eficiencia >= u["eficiencia_min"] and positivas > len(ventanas) / 2
        motivo = (f"WFO: eficiencia {eficiencia:.0%} (mín {u['eficiencia_min']:.0%}), {positivas}/{len(ventanas)} "
                  f"ventanas OOS positivas, neto OOS total {neto_oos:.2f} €")
        registrar_calculo(con, cand, "wfo", "oos", ventanas[0]["oos"][:10], ventanas[-1]["oos"][-10:],
                          {"ventanas": ventanas}, "aprobado" if ok else "descartado", motivo,
                          neto_eur=round(neto_oos, 2), n_operaciones=sum(v["ops_oos"] or 0 for v in ventanas))
        resumen["wfo"] = {"eficiencia": eficiencia, "positivas": positivas, "neto_oos": neto_oos}
        p("   " + motivo)
        if not ok:
            fallo("wfo", motivo)

        # 5. estrés
        p("5/6 estrés: ticks reales, spread x2 y Monte Carlo")
        rr = lanzador.correr(con, tester, {**base, "modelo": 4, "inputs": params, "desde": is_desde,
                                           "hasta": FIN_IS, "tramo": "is", "etapa": "estres_ticks"})
        mr = rr["metricas"]
        ok_ticks = (mr["neto"] or 0) > 0 and (mr["pf"] or 0) >= u["pf_min"]
        marcar(con, rr["cola_id"], "aprobado" if ok_ticks else "descartado",
               f"ticks reales: neto {mr['neto']} €, PF {mr['pf']}, {mr['ops']} ops (calidad {mr['calidad_pct']} %)")
        p(f"   ticks reales: neto {mr['neto']} €, PF {mr['pf']}, {mr['ops']} ops, calidad historial {mr['calidad_pct']} %")
        if not ok_ticks:
            fallo("estres", f"con ticks reales neto {mr['neto']} € / PF {mr['pf']}")

        ops = mt5lab.operaciones(Path(rr["informe"]))["trades"]
        c = costes_simbolo(con, tester, cand["simbolo"])
        coste_extra = sum(c["spread_mediano_pts"] * c["valor_punto_lote"] * t["volumen"] for t in ops)
        neto_x2 = (mr["neto"] or 0) - coste_extra
        ok_spread = neto_x2 > 0
        motivo = (f"spread x2: se resta {coste_extra:.2f} € ({c['spread_mediano_pts']:.1f} pts medianos x "
                  f"{c['valor_punto_lote']:.4f} €/pt/lote x volumen) -> neto {neto_x2:.2f} €")
        registro.registrar_experimento(
            con, origen=cand.get("origen", "laboratorio"), hipotesis_id=cand["id"],
            estrategia=cand.get("estrategia"), ea_id=Path(cand["fuente"]).stem, simbolo=cand["simbolo"],
            tf=cand["tf"], parametros_json=params, modelo_tester=4, tramo="is", periodo_desde=is_desde,
            periodo_hasta=FIN_IS, etapa="estres_spread", veredicto="aprobado" if ok_spread else "descartado",
            motivo=motivo, neto_eur=round(neto_x2, 2), n_operaciones=len(ops), coste_modelo_id=c["id"])
        p("   " + motivo)
        if not ok_spread:
            fallo("estres", motivo)

        dep = float(cand.get("deposito", 10000))
        mc = montecarlo_dd([t["resultado"] for t in ops], dep, int(u["mc_iteraciones"]))
        ok_mc = mc["dd95"] <= u["mc_dd95_max_pct"]
        motivo = (f"Monte Carlo ({int(u['mc_iteraciones'])} órdenes al azar): DD mediano {mc['dd50']:.2f} %, "
                  f"DD 95 % {mc['dd95']:.2f} %, DD 99 % {mc['dd99']:.2f} % (máx {u['mc_dd95_max_pct']} %)")
        registro.registrar_experimento(
            con, origen=cand.get("origen", "laboratorio"), hipotesis_id=cand["id"], estrategia=cand.get("estrategia"),
            ea_id=Path(cand["fuente"]).stem, simbolo=cand["simbolo"], tf=cand["tf"], parametros_json=params,
            modelo_tester=4, tramo="is", periodo_desde=is_desde, periodo_hasta=FIN_IS, etapa="montecarlo",
            veredicto="aprobado" if ok_mc else "descartado", motivo=motivo, dd_pct=round(mc["dd95"], 2),
            n_operaciones=len(ops), metrica_principal="dd95_pct")
        resumen["estres"] = {"ticks": mr, "neto_spread_x2": neto_x2, "mc": mc}
        p("   " + motivo)
        if not ok_mc:
            fallo("estres", motivo)

        # 6. Decisión del usuario (2026-12-10): lo que pasa el embudo va a DEMO, no al examen del
        # periodo reservado. El examen solo se hace si se pide expresamente con --examen.
        aceptados = cand.get("aceptar_fallos") or {}
        if not con_examen:
            for et, mot in [f for f in fallos if f[0] in aceptados]:
                p(f"   fallo en {et} ACEPTADO por el usuario ({aceptados[et]}): {mot}")
            fallos = [f for f in fallos if f[0] not in aceptados]
            if fallos:
                raise Descartado(fallos[0][0], f"{fallos[0][1]} (+{len(fallos) - 1} fallos más)")
            con.execute("UPDATE hipotesis SET estado='apta para demo' WHERE id=?", (cand["id"],))
            con.commit()
            p(f"RESULTADO: APTA PARA DEMO (embudo superado; periodo reservado sin tocar) con {params}")
            print(json.dumps(resumen, ensure_ascii=False, default=str, indent=1))
            return
        p("6/6 examen final en el periodo reservado")
        previo = con.execute("SELECT 1 FROM experimentos WHERE hipotesis_id=? AND etapa='examen'",
                             (cand["id"],)).fetchone()
        aceptados = cand.get("aceptar_fallos") or {}
        for et, mot in [f for f in fallos if f[0] in aceptados]:
            p(f"   fallo en {et} ACEPTADO por el usuario ({aceptados[et]}): {mot}")
        fallos = [f for f in fallos if f[0] not in aceptados]
        if fallos:
            raise Descartado(fallos[0][0], f"{fallos[0][1]} (+{len(fallos) - 1} fallos más; examen no realizado)")
        if previo:
            raise Descartado("examen", "ya se hizo el examen de esta hipótesis: el periodo reservado no se repite")
        hoy = date.today().isoformat()
        rx = lanzador.correr(con, tester, {**base, "modelo": 4, "inputs": params,
                                           "desde": registro.PERIODO_RESERVADO_DESDE, "hasta": hoy,
                                           "tramo": "reservado", "etapa": "examen"})
        mx = rx["metricas"]
        ok_ex = (mx["neto"] or 0) > 0 and (mx["dd_equity_pct"] or 0) <= u["mc_dd95_max_pct"]
        motivo = f"examen {registro.PERIODO_RESERVADO_DESDE}..{hoy}: neto {mx['neto']} €, PF {mx['pf']}, {mx['ops']} ops, DD {mx['dd_equity_pct']} %"
        marcar(con, rx["cola_id"], "aprobado" if ok_ex else "descartado", motivo)
        resumen["examen"] = mx
        p("   " + motivo)
        if not ok_ex:
            raise Descartado("examen", motivo)
        con.execute("UPDATE hipotesis SET estado='aprobada' WHERE id=?", (cand["id"],))
        con.commit()
        p(f"RESULTADO: APROBADA con {params}")
    except Descartado as d:
        con.execute("UPDATE hipotesis SET estado=? WHERE id=?", (f"descartada en {d.etapa}", cand["id"]))
        con.commit()
        p(f"RESULTADO: DESCARTADA en {d.etapa}: {d.motivo}")
    print(json.dumps(resumen, ensure_ascii=False, default=str, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("candidato", type=Path)
    ap.add_argument("--tester", default="tester_2")
    ap.add_argument("--examen", action="store_true",
                    help="hacer el examen en el periodo reservado (por defecto NO: lo que pasa va a demo)")
    ap.add_argument("--sin-cortar", action="store_true",
                    help="no parar en el primer fallo (anota y sigue; nunca hace el examen si algo falló)")
    ap.add_argument("--nucleos", type=int, default=None, help="núcleos para el tester (por defecto 12)")
    ap.add_argument("--prioridad", choices=("baja", "minima", "normal"), default=None)
    ap.add_argument("--aceptar", action="append", default=[], metavar="ETAPA:MOTIVO",
                    help="fallo que el usuario acepta expresamente para llegar al examen (p. ej. 'criba:OK del usuario 2026-12-09')")
    ap.add_argument("--id", help="otro id de hipótesis (p. ej. para un estudio --sin-cortar aparte)")
    a = ap.parse_args()
    cand = json.loads(a.candidato.read_text(encoding="utf-8"))
    if a.id:
        cand["id"] = a.id
    for x in a.aceptar:
        et, _, mot = x.partition(":")
        cand.setdefault("aceptar_fallos", {})[et.strip()] = mot.strip() or "aceptado por el usuario"
    mt5lab.limitar_cpu(a.nucleos, a.prioridad)
    p(f"límite de CPU: {mt5lab.LIMITE['nucleos']} núcleos, prioridad {mt5lab.LIMITE['prioridad']}")
    for k in ("id", "texto_previo") + (() if cand.get("modo") == "fijo" else ("optimizar",)):
        if not cand.get(k):
            sys.exit(f"falta '{k}' en el candidato")
    ejecutar_embudo(cand, mt5lab.resolver_tester(a.tester), a.sin_cortar, a.examen)
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "informe"))
    import generar_informe  # noqa: E402
    generar_informe.regenerar_silencioso()


if __name__ == "__main__":
    main()
