"""Línea base del azar: distribución de resultados de entradas aleatorias por símbolo y TF.

Ejecuta LAB_Azar con muchas semillas (una optimización sobre InpSemilla) en cada símbolo de la
cesta y guarda percentiles de neto y PF en datos\\inventario\\linea_azar_<tf>.json. Sirve para
responder a "¿esta estrategia es mejor que tirar una moneda con el mismo riesgo y los mismos
costes?": una criba solo es buena señal si queda por encima del percentil 90 del azar.

    .\\datos\\python\\python.exe -u pipeline\\linea_azar.py --tf D1 --semillas 50
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # con python -I no se añade solo
import criba_cesta  # noqa: E402
import lanzador  # noqa: E402
import mt5lab  # noqa: E402
import registro  # noqa: E402

FUENTE = "Laboratorio/eas/LAB_Azar.mq5"


def percentil(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    i = int(k)
    return xs[i] if i + 1 >= len(xs) else xs[i] + (xs[i + 1] - xs[i]) * (k - i)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tf", required=True)
    ap.add_argument("--semillas", type=int, default=50)
    ap.add_argument("--simbolos", default=",".join(criba_cesta.DIVISAS))
    ap.add_argument("--inputs", default="{}", help="inputs fijos de LAB_Azar en JSON (prob., velas, stop...)")
    ap.add_argument("--tester", default="tester_2")
    ap.add_argument("--nucleos", type=int, default=None)
    ap.add_argument("--prioridad", choices=("baja", "minima", "normal"), default=None)
    a = ap.parse_args()
    mt5lab.limitar_cpu(a.nucleos, a.prioridad)
    tester = mt5lab.resolver_tester(a.tester)
    con = registro.abrir()
    salida: dict = {"tf": a.tf, "semillas": a.semillas, "desde": criba_cesta.DESDE, "hasta": criba_cesta.HASTA,
                    "inputs": json.loads(a.inputs), "simbolos": {}}
    print(f"{time.strftime('%H:%M:%S')} línea del azar {a.tf}: {a.semillas} semillas por símbolo", flush=True)
    for s in criba_cesta.expandir_simbolos(a.simbolos):
        spec = {"fuente": FUENTE, "simbolo": s, "tf": a.tf, "desde": criba_cesta.DESDE, "hasta": criba_cesta.HASTA,
                "modelo": 1, "deposito": 10000, "apalancamiento": 100, "inputs": json.loads(a.inputs),
                "optimizar": {"InpSemilla": [1, 1, a.semillas]}, "algoritmo": "completo", "criterio": 0,
                "tramo": "is", "etapa": "linea_azar", "estrategia": "Calibracion",
                "hipotesis_previa": "Línea base de entradas al azar (no es una estrategia)."}
        try:
            pas = lanzador.correr(con, tester, spec)["pasadas"]
        except mt5lab.ErrorMT5 as e:
            print(f"   {s:8} ERROR: {e}", flush=True)
            continue
        if not pas:  # símbolo sin datos u operaciones (incidente 2026-12-10 con ANT): se salta
            print(f"   {s:8} sin pasadas: se salta", flush=True)
            continue
        netos = [p.get("neto") or 0 for p in pas]
        pfs = [p.get("pf") or 0 for p in pas]
        salida["simbolos"][s] = {k: round(v, 3) for k, v in {
            "neto_p10": percentil(netos, .1), "neto_p50": percentil(netos, .5), "neto_p90": percentil(netos, .9),
            "pf_p10": percentil(pfs, .1), "pf_p50": percentil(pfs, .5), "pf_p90": percentil(pfs, .9),
            "ops_media": statistics.mean(p.get("ops") or 0 for p in pas)}.items()}
        r = salida["simbolos"][s]
        print(f"   {s:8} neto p10/p50/p90 {r['neto_p10']:>8.0f} / {r['neto_p50']:>7.0f} / {r['neto_p90']:>7.0f} €   "
              f"PF p10/p50/p90 {r['pf_p10']:.2f} / {r['pf_p50']:.2f} / {r['pf_p90']:.2f}   ~{r['ops_media']:.0f} ops",
              flush=True)
        guardar(a, salida)  # tras cada símbolo: un fallo posterior no pierde lo hecho


def guardar(a, salida: dict) -> None:
    salida = dict(salida)
    dest = mt5lab.LAB / "datos" / "inventario" / f"linea_azar_{a.tf}.json"
    if dest.exists():  # se añaden símbolos al fichero existente si la calibración es la misma
        previo = json.loads(dest.read_text(encoding="utf-8"))
        if previo.get("inputs") == salida["inputs"] and previo.get("semillas") == salida["semillas"]:
            salida["simbolos"] = {**previo.get("simbolos", {}), **salida["simbolos"]}
    dest.write_text(json.dumps(salida, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{time.strftime('%H:%M:%S')} guardado {dest}", flush=True)


if __name__ == "__main__":
    main()
