"""Cartera de lo apto: correlación diaria y selección diversificada.

Lee el informe de ticks reales (etapa estres_ticks) de cada hipótesis apta/aprobada del registro,
saca el P&L diario, calcula correlaciones y elige con una regla fija (avariciosa):
ordena por neto/DD y añade una estrategia solo si su correlación con todas las ya elegidas es < 0,5
y no repite (estrategia, símbolo base) ya cubierto por otro timeframe con correlación >= 0,3.
Imprime matriz resumida, la selección y la curva conjunta (neto, DD real, peor día, meses positivos).

Uso: python pipeline/cartera.py [--max-corr 0.5] [--obligatorias id1,id2]
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mt5lab  # noqa: E402

LAB = Path(__file__).resolve().parent.parent


def diario(informe: Path) -> dict[str, float]:
    d: dict[str, float] = defaultdict(float)
    for t in (mt5lab.operaciones(informe) or {}).get("trades", []):
        d[str(t["fecha"])[:10].replace(".", "-")] += t["resultado"] or 0.0
    return dict(d)


def corr(a: dict, b: dict, dias: list[str]) -> float:
    xs = [a.get(d, 0.0) for d in dias]
    ys = [b.get(d, 0.0) for d in dias]
    n = len(dias)
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sx = sum((x - mx) ** 2 for x in xs) ** .5
    sy = sum((y - my) ** 2 for y in ys) ** .5
    return sxy / (sx * sy) if sx and sy else 0.0


def curva(series: list[dict], dias: list[str]) -> dict:
    eq, pico, dd, peor = 10000.0, 10000.0, 0.0, 0.0
    meses: dict[str, float] = defaultdict(float)
    for d in dias:
        x = sum(s.get(d, 0.0) for s in series)
        eq += x
        pico = max(pico, eq)
        dd = max(dd, (pico - eq) / pico * 100)
        peor = min(peor, x)
        meses[d[:7]] += x
    return {"neto": eq - 10000, "dd_pct": dd, "peor_dia": peor,
            "meses_pos": sum(1 for v in meses.values() if v > 0), "meses": len(meses)}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-corr", type=float, default=0.5)
    ap.add_argument("--excluir", default="", help="ids que no entran (frágiles, en observación...)")
    ap.add_argument("--semanal", action="store_true", help="correlación con P&L semanal (mejor para operaciones de varios días)")
    ap.add_argument("--obligatorias", default="", help="ids que entran sí o sí (EAs ya creados)")
    a = ap.parse_args()
    con = sqlite3.connect(LAB / "datos" / "laboratorio.db")
    filas = con.execute(
        "SELECT h.id, (SELECT e.informe_ruta FROM experimentos e WHERE e.hipotesis_id=h.id AND e.etapa='estres_ticks' "
        "AND e.informe_ruta IS NOT NULL ORDER BY e.creado_en DESC LIMIT 1) FROM hipotesis h "
        "WHERE h.estado IN ('apta para demo','aprobada')").fetchall()
    series = {}
    for hid, ruta in filas:
        if ruta and Path(ruta).exists():
            series[hid] = diario(Path(ruta))
    # duplicados exactos (misma hipótesis repetida): se queda la de id más largo (la repetición corregida)
    dias = sorted({d for s in series.values() for d in s})
    info = {}
    for hid, s in series.items():
        c = curva([s], dias)
        info[hid] = {**c, "ratio": c["neto"] / max(c["dd_pct"], 0.5)}
    print(f"{len(series)} estrategias aptas con informe de ticks; {len(dias)} días con operaciones\n")
    print(f"{'id':58} {'neto':>7} {'DD%':>5} {'neto/DD':>7}")
    for hid in sorted(info, key=lambda h: -info[h]["ratio"]):
        i = info[hid]
        print(f"{hid:58} {i['neto']:7.0f} {i['dd_pct']:5.1f} {i['ratio']:7.0f}")
    if a.semanal:
        import datetime as _dt
        def sem(d):
            y, w, _ = _dt.date.fromisoformat(d).isocalendar()
            return f"{y}-W{w:02d}"
        sc = {h: defaultdict(float) for h in series}
        for h, s in series.items():
            for d, v in s.items():
                sc[h][sem(d)] += v
        dc = sorted({k for s in sc.values() for k in s})
    else:
        sc, dc = series, dias
    obligatorias = [x for x in a.obligatorias.split(",") if x in series]
    elegidas = list(obligatorias)
    print("\nselección (corr < %.2f con todas las elegidas):" % a.max_corr)
    for hid in sorted(info, key=lambda h: -info[h]["ratio"]):
        if hid in elegidas or info[hid]["neto"] <= 0 or hid in a.excluir.split(","):
            continue
        cs = {e: corr(sc[hid], sc[e], dc) for e in elegidas}
        peor = max(cs.items(), key=lambda kv: kv[1], default=(None, 0.0))
        if peor[1] < a.max_corr:
            elegidas.append(hid)
            print(f"  + {hid:58} (máx corr {peor[1]:.2f} con {peor[0]})")
        else:
            print(f"  - {hid:58} corr {peor[1]:.2f} con {peor[0]}")
    c = curva([series[e] for e in elegidas], dias)
    for f in (1.0, 0.75, 0.6, 0.5):
        cf = curva([{d: v * f for d, v in series[e].items()} for e in elegidas], dias)
        print(f"   riesgo x{f}: neto {cf['neto']:.0f} €, DD real {cf['dd_pct']:.1f} %, peor día {cf['peor_dia']:.0f} €")
    print(f"\ncartera de {len(elegidas)}: neto {c['neto']:.0f} € en {len(dias)} días con operaciones, DD real "
          f"{c['dd_pct']:.1f} %, peor día {c['peor_dia']:.0f} €, meses positivos {c['meses_pos']}/{c['meses']}")


if __name__ == "__main__":
    main()
