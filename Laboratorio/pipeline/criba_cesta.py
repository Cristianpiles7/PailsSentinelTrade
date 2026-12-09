"""Criba de cesta: un EA con sus parámetros por defecto en todos los símbolos de una cesta.

Una idea que solo gana en uno o dos pares suele ser casualidad; una que gana en la mayoría
de la cesta con los MISMOS parámetros tiene más papeletas de ser una ventaja real. Este paso
va antes del embudo: los pares que salgan bien son los candidatos que merece la pena embudar.

Periodo: 2022-01-01 -> 2026-08-31 (nunca toca el periodo reservado). Cada backtest se registra
en experimentos con etapa 'criba_cesta'.

    .\\datos\\python\\python.exe -u pipeline\\criba_cesta.py --fuente Laboratorio/eas/LAB_PullbackRsi2.mq5 --tf H1
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # con python -I no se añade solo
import lanzador  # noqa: E402
import mt5lab  # noqa: E402
import registro  # noqa: E402

DIVISAS = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD",
           "EURGBP", "EURJPY", "GBPJPY", "AUDCAD", "GBPAUD", "CADJPY"]
DESDE, HASTA = "2022-01-01", "2026-08-31"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fuente", required=True, help="ruta del .mq5 relativa a repo\\")
    ap.add_argument("--tf", required=True)
    ap.add_argument("--simbolos", default=",".join(DIVISAS))
    ap.add_argument("--inputs", default="{}", help="inputs fijos en JSON")
    ap.add_argument("--estrategia", default=None)
    ap.add_argument("--hipotesis", default=None, help="texto de la hipótesis, escrito ANTES de ver resultados")
    ap.add_argument("--tester", default="tester_2")
    ap.add_argument("--nucleos", type=int, default=None)
    ap.add_argument("--prioridad", choices=("baja", "minima", "normal"), default=None)
    a = ap.parse_args()

    mt5lab.limitar_cpu(a.nucleos, a.prioridad)
    tester = mt5lab.resolver_tester(a.tester)
    con = registro.abrir()
    simbolos = [s.strip() for s in a.simbolos.split(",") if s.strip()]
    ea = Path(a.fuente).stem
    print(f"{time.strftime('%H:%M:%S')} criba de cesta {ea} {a.tf}: {len(simbolos)} símbolos, {DESDE} -> {HASTA}, "
          f"CPU {mt5lab.LIMITE['nucleos']} hilos / prioridad {mt5lab.LIMITE['prioridad']}", flush=True)
    filas = []
    for s in simbolos:
        spec = {"fuente": a.fuente, "simbolo": s, "tf": a.tf, "desde": DESDE, "hasta": HASTA,
                "modelo": 1, "deposito": 10000, "apalancamiento": 100, "inputs": json.loads(a.inputs),
                "tramo": "is", "etapa": "criba_cesta", "estrategia": a.estrategia, "hipotesis_previa": a.hipotesis}
        try:
            m = lanzador.correr(con, tester, spec)["metricas"]
        except Exception as e:  # noqa: BLE001
            print(f"   {s:8} ERROR {e}", flush=True)
            continue
        filas.append((s, m))
        print(f"   {s:8} neto {m['neto']:>9.2f} €  PF {m['pf'] or 0:5.2f}  {m['ops']:>4} ops  DD {m['dd_equity_pct'] or 0:5.2f} %",
              flush=True)
    if not filas:
        sys.exit("sin resultados")
    positivos = [s for s, m in filas if (m["neto"] or 0) > 0]
    pfs = [m["pf"] or 0 for _, m in filas]
    total = sum(m["neto"] or 0 for _, m in filas)
    print(f"{time.strftime('%H:%M:%S')} RESUMEN {ea} {a.tf}: {len(positivos)}/{len(filas)} símbolos positivos, "
          f"PF mediano {statistics.median(pfs):.2f}, neto total {total:.2f} €, "
          f"ops totales {sum(m['ops'] or 0 for _, m in filas)}", flush=True)
    print(f"   positivos: {', '.join(positivos) or '-'}", flush=True)
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "informe"))
    import generar_informe  # noqa: E402
    generar_informe.regenerar_silencioso()


if __name__ == "__main__":
    main()
