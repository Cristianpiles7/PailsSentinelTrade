"""Sensibilidad de lo apto: ¿el resultado depende de un valor exacto de parámetro?

Para cada hipótesis apta en modo fijo, mueve UN parámetro clave por EA (fijado aquí, antes de ver
resultados) a un valor menor y otro mayor, y repite el backtest del periodo de trabajo (2022-01-01 ..
fin IS, modelo 1). Regla: es robusta si las dos variantes siguen con neto > 0 y PF >= 1,05.
No toca el periodo reservado ni cambia el estado de la hipótesis: solo informa.

Uso: python pipeline/sensibilidad.py [ids separados por coma | vacío = todas las aptas en modo fijo]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import criba_cesta  # noqa: E402
import lanzador  # noqa: E402
import mt5lab  # noqa: E402
import registro  # noqa: E402

LAB = mt5lab.LAB
# parámetro clave por EA y sus dos vecinos (decidido antes de ejecutar, ~±25 %)
CLAVE = {
    "LAB_KeltnerTendencia": ("InpBandMult", 1.6, 2.4),
    "LAB_Compresion": ("InpMargen", 1.0, 1.10),
    "LAB_DiaTendencia": ("InpExtremo", 0.10, 0.20),
    "LAB_PullbackRsi2": ("InpRsiEntry", 5.0, 15.0),
    "LAB_MomentumSerie": ("InpLookback", 90, 150),
    "LAB_ExtremoDiario": ("InpUmbralAtr", 1.2, 1.8),
    "LAB_IBS": ("InpIbsEntrada", 0.15, 0.25),
    "LAB_BarraInterior": ("InpObjetivoR", 1.5, 2.5),
    "LAB_RupturaSemana": ("InpStopFrac", 0.4, 0.6),
    "LAB_NR7": ("InpObjetivoR", 1.5, 2.5),
    "LAB_RupturaSesion": ("InpObjetivoR", 1.2, 1.8),
}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    con = registro.abrir()
    ids = [x for x in (sys.argv[1].split(",") if len(sys.argv) > 1 and sys.argv[1] else [])]
    if not ids:
        ids = [r[0] for r in con.execute("SELECT id FROM hipotesis WHERE estado='apta para demo' ORDER BY creado_en")]
    tester = mt5lab.resolver_tester("tester_2")
    hasta = criba_cesta.HASTA
    indice = {}
    for f in (LAB / "plantilla").glob("candidato_*.json"):
        try:
            indice.setdefault(json.loads(f.read_text(encoding="utf-8")).get("id"), f)
        except ValueError:
            pass
    print(f"{'hipótesis':58} {'parámetro':14} {'bajo':>16} {'base':>16} {'alto':>16}  veredicto")
    for hid in ids:
        ruta = indice.get(hid)
        if not ruta:
            continue
        cand = json.loads(ruta.read_text(encoding="utf-8"))
        if cand.get("modo") != "fijo":
            continue
        ea = Path(cand["fuente"]).stem
        if ea not in CLAVE:
            print(f"{hid:58} (sin parámetro clave definido para {ea})")
            continue
        par, bajo, alto = CLAVE[ea]
        res = {}
        for nombre, valor in (("bajo", bajo), ("base", None), ("alto", alto)):
            inputs = dict(cand.get("inputs", {}))
            if valor is not None:
                inputs[par] = valor
            spec = {"fuente": cand["fuente"], "simbolo": cand["simbolo"], "tf": cand["tf"],
                    "desde": cand.get("is_desde", "2022-01-01"), "hasta": hasta, "modelo": 1, "deposito": 10000,
                    "apalancamiento": 100, "inputs": inputs, "tramo": "is", "etapa": "sensibilidad",
                    "estrategia": cand.get("estrategia"),
                    "hipotesis_previa": f"Sensibilidad de {hid}: {par}={valor if valor is not None else 'fábrica'}."}
            try:
                m = lanzador.correr(con, tester, spec)["metricas"]
                res[nombre] = (m["neto"] or 0.0, m["pf"] or 0.0, m["ops"] or 0)
            except mt5lab.ErrorMT5 as e:
                res[nombre] = (0.0, 0.0, 0)
                print(f"   error {hid} {nombre}: {e}")
        robusta = all(res[k][0] > 0 and res[k][1] >= 1.05 for k in ("bajo", "alto"))
        f = lambda r: f"{r[0]:7.0f}€ PF{r[1]:4.2f}"
        print(f"{hid:58} {par:14} {f(res['bajo']):>16} {f(res['base']):>16} {f(res['alto']):>16}  "
              f"{'ROBUSTA' if robusta else 'FRÁGIL'}", flush=True)


if __name__ == "__main__":
    main()
