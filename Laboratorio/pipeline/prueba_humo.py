"""Prueba de humo del Laboratorio: compila las 3 EAs activas en una copia de MT5 de pruebas
y repite su línea base de 2 años para comprobar que el laboratorio da los mismos números.

Uso (desde repo\\Laboratorio, con el terminal de pruebas CERRADO: el tester lo abre y lo cierra solo):
    .\\datos\\python\\python.exe -u pipeline\\prueba_humo.py --tester datos\\mt5\\tester_2

Lógica de compilación y de .ini copiada de PST_Core/ea/mt5cli.py (no se importa para no
arrastrar la configuración de la app ni el .env).
"""
from __future__ import annotations

import argparse
import csv
import html
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # con python -I no se añade solo
import registro  # noqa: E402

LAB = Path(__file__).resolve().parent.parent
REPO = LAB.parent
EXPERTS_REPO = REPO / "MT5" / "Experts"
INCLUDE_REPO = REPO / "MT5" / "Include"
DIR_RES = LAB / "datos" / "resultados"

SIN_FRENO_TOTAL = {"InpMaxTotalLossAmount": 1000000}  # = tester_sin_freno_total de la app

# id, carpeta, símbolo, TF, inputs extra, referencia (neto, PF, ops) de la línea base
EAS = [
    ("PST_DonchianVolumen_TSLA_H1", "Breakout", "TSLA", "H1", {}, (833.50, 2.61, 41)),
    ("PST_BollingerRsi_GBPUSD_H4", "MeanReversion", "GBPUSD", "H4", {}, (381.73, 1.28, 58)),
    ("PST_Ichimoku_GER40_H1", "TrendFollowing", "GER40.cash", "H1", {"InpRiskPercent": 0.5},
     (1168.12, 1.20, 168)),
]

ETIQUETAS = {
    "neto": ("Beneficio Neto", "Total Net Profit"),
    "pf": ("Factor de Beneficio", "Profit Factor"),
    "ops": ("Total de operaciones ejecutadas", "Total Trades"),
    "dd_equity_pct": ("Reducción relativa de la equidad", "Equity Drawdown Relative"),
    "calidad_pct": ("Calidad del historial", "History Quality"),
}


def leer_utf16(ruta: Path) -> str:
    raw = ruta.read_bytes()
    return raw.decode("utf-16", "ignore") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8", "ignore")


def compilar(tester: Path, ea: str, carpeta: str) -> tuple[bool, str]:
    inc = tester / "MQL5" / "Include" / "PST_V2"
    inc.mkdir(parents=True, exist_ok=True)
    for f in INCLUDE_REPO.glob("*.mqh"):
        shutil.copy2(f, inc / f.name)
    dst = tester / "MQL5" / "Experts" / "PST_V2"
    dst.mkdir(parents=True, exist_ok=True)
    mq5 = dst / f"{ea}.mq5"
    shutil.copy2(EXPERTS_REPO / carpeta / f"{ea}.mq5", mq5)
    ex5 = mq5.with_suffix(".ex5")
    ex5.unlink(missing_ok=True)
    log = mq5.with_suffix(".compile.log")
    log.unlink(missing_ok=True)
    subprocess.run([str(tester / "MetaEditor64.exe"), f"/compile:{mq5}", f"/inc:{tester / 'MQL5'}", f"/log:{log}"],
                   capture_output=True, timeout=300)
    texto = leer_utf16(log) if log.exists() else ""
    m = re.search(r"Result:\s*(\d+)\s*errors?,\s*(\d+)\s*warnings?", texto)
    resumen = m.group(0) if m else "sin log"
    return ex5.exists() and bool(m) and m.group(1) == "0", resumen


def metricas(informe: Path) -> dict:
    texto = leer_utf16(informe)
    celdas = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
              for c in re.findall(r"<td[^>]*>(.*?)</td>", texto, re.S)]
    pares = {}
    for i, c in enumerate(celdas[:-1]):
        if c.endswith(":") and celdas[i + 1]:
            pares.setdefault(c[:-1].strip(), celdas[i + 1])
    res = {}
    for k, etqs in ETIQUETAS.items():
        val = next((pares[e] for e in etqs if e in pares), None)
        n = re.search(r"-?\d[\d\s]*(?:[.,]\d+)?", (val or "").replace("\xa0", " "))
        res[k] = float(n.group(0).replace(" ", "").replace(",", ".")) if n else None
    return res


def backtest(tester: Path, ea: str, simbolo: str, tf: str, inputs: dict, a) -> tuple[dict, float, Path]:
    (tester / "informes").mkdir(exist_ok=True)
    nombre = f"{ea}_{time.strftime('%Y%m%d_%H%M%S')}"
    lineas = ["[Tester]", f"Expert=PST_V2\\{ea}.ex5", f"Symbol={simbolo}", f"Period={tf}", f"Model={a.modelo}",
              f"FromDate={a.desde.replace('-', '.')}", f"ToDate={a.hasta.replace('-', '.')}",
              f"Deposit={a.deposito}", "Currency=EUR", f"Leverage={a.apalancamiento}",
              "Optimization=0", f"Report=informes\\{nombre}", "ReplaceReport=1", "ShutdownTerminal=1", "Visual=0",
              "[TesterInputs]"] + [f"{k}={v}" for k, v in {**SIN_FRENO_TOTAL, **inputs}.items()]
    ini = tester / "informes" / f"{nombre}.ini"
    ini.write_text("\r\n".join(lineas) + "\r\n", encoding="utf-8")
    t0 = time.time()
    subprocess.run([str(tester / "terminal64.exe"), "/portable", f"/config:{ini}"], cwd=str(tester), timeout=3600)
    informe = tester / "informes" / f"{nombre}.htm"
    if not informe.exists():
        raise RuntimeError(f"{ea}: el tester terminó sin informe (mira {tester / 'logs'} y {tester / 'Tester' / 'logs'})")
    return metricas(informe), time.time() - t0, informe


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tester", type=Path, default=LAB / "datos" / "mt5" / "tester_2")
    ap.add_argument("--desde", default="2024-11-01")
    ap.add_argument("--hasta", default="2026-11-01")
    ap.add_argument("--modelo", type=int, default=1, help="0 todos los ticks, 1 OHLC M1, 4 ticks reales")
    ap.add_argument("--deposito", type=int, default=10000)
    ap.add_argument("--apalancamiento", type=int, default=100)
    ap.add_argument("--eas", default="", help="filtro por texto, p. ej. GBPUSD,GER40 (por defecto las 3)")
    a = ap.parse_args()
    filtro = [x.strip() for x in a.eas.split(",") if x.strip()]
    eas = [e for e in EAS if not filtro or any(f in e[0] for f in filtro)]
    tester = a.tester.resolve()
    if "Laboratorio" not in str(tester) or not (tester / "terminal64.exe").exists():
        sys.exit(f"Terminal de pruebas no válido: {tester}")

    con = registro.abrir()
    filas = []
    for ea, carpeta, simbolo, tf, inputs, (r_neto, r_pf, r_ops) in eas:
        ok, resumen = compilar(tester, ea, carpeta)
        print(f"{ea}: compilación {resumen}", flush=True)
        if not ok:
            filas.append({"ea": ea, "compilacion": resumen})
            continue
        m, seg, informe = backtest(tester, ea, simbolo, tf, inputs, a)
        print(f"{ea}: neto {m['neto']} PF {m['pf']} ops {m['ops']} ({seg:.0f}s) -> {informe.name}", flush=True)
        coincide = (m["ops"] == r_ops and m["neto"] is not None and abs(m["neto"] - r_neto) < 0.01)
        registro.registrar_experimento(
            con, origen="laboratorio", hipotesis_previa="Prueba de humo: el laboratorio reproduce la línea base",
            estrategia=carpeta, ea_id=ea, version_codigo=registro.version_git(EXPERTS_REPO / carpeta / f"{ea}.mq5"),
            simbolo=simbolo, tf=tf, parametros_json={**SIN_FRENO_TOTAL, **inputs}, modelo_tester=a.modelo,
            tramo="completo", periodo_desde=a.desde, periodo_hasta=a.hasta, metrica_principal="neto_eur",
            neto_eur=m["neto"], pf=m["pf"], dd_pct=m["dd_equity_pct"],
            n_operaciones=int(m["ops"]) if m["ops"] is not None else None, veredicto="pendiente",
            motivo=("reproduce la línea base" if coincide else
                    f"difiere de la línea base (ref neto {r_neto}, PF {r_pf}, {r_ops} ops)"),
            informe_ruta=str(informe), duracion_s=round(seg, 1))
        filas.append({"ea": ea, "simbolo": simbolo, "tf": tf, "compilacion": resumen,
                      "neto": m["neto"], "ref_neto": r_neto, "pf": m["pf"], "ref_pf": r_pf,
                      "ops": m["ops"], "ref_ops": r_ops, "dd_equity_pct": m["dd_equity_pct"],
                      "calidad_pct": m["calidad_pct"], "segundos": round(seg), "informe": str(informe)})

    DIR_RES.mkdir(parents=True, exist_ok=True)
    salida = DIR_RES / f"prueba_humo_{datetime.now():%Y%m%d_%H%M}.csv"
    campos = sorted({k for f in filas for k in f}, key=lambda k: list(filas[-1]).index(k) if k in filas[-1] else 99)
    with salida.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=campos, delimiter=";")
        w.writeheader()
        w.writerows(filas)
    print(f"Resultados en {salida}")


if __name__ == "__main__":
    main()
