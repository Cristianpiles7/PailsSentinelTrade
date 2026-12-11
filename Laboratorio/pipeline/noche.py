"""Tanda automática del Laboratorio (pensada para la noche, sin nadie delante).

Encargo del usuario (2026-12-10): "estar toda la noche haciendo pruebas sin preguntar".
Cada idea de la cola (JSON) se prueba así, con reglas fijadas ANTES de ver resultados:
  1. criba de cesta (criba_cesta.py) con los parámetros de fábrica escritos en la cola;
  2. se eligen como candidatos los símbolos con neto > 0, neto > p90 del azar H1,
     PF >= 1,10 y ops >= ops_min de la idea (100 por defecto); como mucho 4, por PF;
  3. cada candidato pasa el embudo en modo fijo (sin optimizar, sin examen del periodo reservado);
  4. si solo falla el Monte Carlo (y spread x2 > 0), se repite UNA vez con el riesgo
     bajado a 0,5 x 9 / DD95 (redondeado a 0,05 hacia abajo, mínimo 0,10).
No crea EAs reales ni toca nada fuera del Laboratorio: lo apto queda como "apta para demo".
El resumen se va escribiendo en datos/logs/noche_<fecha>.md.

Uso: python pipeline/noche.py cola.json
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import time
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
PY = sys.executable
AZAR = LAB / "datos" / "inventario" / "linea_azar_H1.json"
RE_FILA = re.compile(r"\s+(\S+)\s+neto\s+(-?[\d.]+)\s+\S\s+PF\s+([\d.]+)\s+(\d+)\s+ops\s+DD\s+([\d.]+)")


def leer(ruta: Path) -> str:
    """Los subprocesos van con -I (ignoran PYTHONIOENCODING) y escriben en cp1252."""
    b = ruta.read_bytes()
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("cp1252", errors="replace")


def ahora() -> str:
    return time.strftime("%H:%M:%S")


def anotar(md: Path, texto: str) -> None:
    with md.open("a", encoding="utf-8") as f:
        f.write(texto + "\n")
    print(texto, flush=True)


def criba(idea: dict, log: Path) -> list[dict]:
    cmd = [PY, "-I", "-u", str(LAB / "pipeline" / "criba_cesta.py"), "--fuente", idea["fuente"], "--tf", idea["tf"],
           "--estrategia", idea["estrategia"], "--simbolos", idea["simbolos"],
           "--inputs", json.dumps(idea.get("inputs", {})), "--hipotesis", idea["hipotesis"]]
    with log.open("w", encoding="utf-8", errors="replace") as f:
        subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=str(LAB), env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    az = json.loads(AZAR.read_text(encoding="utf-8"))["simbolos"]
    filas = []
    for l in leer(log).splitlines():
        m = RE_FILA.match(l)
        if m:
            s = m[1]
            p90 = (az.get(s) or {}).get("neto_p90")
            filas.append({"s": s, "neto": float(m[2]), "pf": float(m[3]), "ops": int(m[4]), "dd": float(m[5]), "p90": p90})
    return filas


def embudo(cand: dict, log: Path) -> str:
    if log.exists() and "RESULTADO" in leer(log):  # ya hecho en una tanda anterior: no se repite
        return leer(log)
    ruta = LAB / "plantilla" / f"candidato_{cand['id']}.json"
    ruta.write_text(json.dumps(cand, ensure_ascii=False, indent=1), encoding="utf-8")
    with log.open("w", encoding="utf-8", errors="replace") as f:
        subprocess.run([PY, "-I", "-u", str(LAB / "pipeline" / "embudo.py"), str(ruta), "--sin-cortar"],
                       stdout=f, stderr=subprocess.STDOUT, cwd=str(LAB), env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    return leer(log)


def linea(texto: str, clave: str) -> str:
    for l in texto.splitlines():
        if clave in l:
            return l[9:].strip()
    return ""


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cola = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    md = LAB / "datos" / "logs" / f"noche_{time.strftime('%Y%m%d')}.md"
    anotar(md, f"\n# Tanda automática {time.strftime('%Y-%m-%d %H:%M')} ({len(cola['ideas'])} ideas)\n")
    aptas = []
    for idea in cola["ideas"]:
        anotar(md, f"## {idea['nombre']} ({idea['tf']}) — {ahora()}\n\n_{idea['hipotesis']}_\n")
        filas = criba(idea, LAB / "datos" / "logs" / f"cesta_noche_{idea['clave']}.txt")
        if not filas:
            anotar(md, "- criba sin resultados (error): mira el log\n")
            continue
        positivos = [f for f in filas if f["neto"] > 0]
        supera = [f for f in filas if f["p90"] is not None and f["neto"] > f["p90"]]
        anotar(md, f"- criba: {len(positivos)}/{len(filas)} positivos, {len(supera)} superan el p90 del azar")
        ops_min = idea.get("ops_min", 100)
        cands = sorted([f for f in filas if f["neto"] > 0 and f["p90"] is not None and f["neto"] > f["p90"]
                        and f["pf"] >= 1.10 and f["ops"] >= ops_min], key=lambda f: -f["pf"])[:4]
        if not cands:
            anotar(md, "- ningún candidato (neto > 0, > p90 azar, PF >= 1,10, ops >= %d)\n" % ops_min)
            continue
        for f in cands:
            base = {"familia": idea.get("familia", "laboratorio"), "origen": "laboratorio", "estrategia": idea["estrategia"],
                    "fuente": idea["fuente"], "tf": idea["tf"], "modelo": 1, "deposito": 10000, "apalancamiento": 100,
                    "modo": "fijo", "inputs": dict(idea.get("inputs", {})), "is_desde": "2022-01-01",
                    "wfo": {"ventanas": 6, "meses_is": 12, "meses_oos": 3},
                    "umbrales": {"pf_min": 1.05, "ops_min": 30, "eficiencia_min": 0.5, "mc_dd95_max_pct": 10},
                    "simbolo": f["s"]}
            sim = re.sub(r"[^a-z0-9]", "", f["s"].split(".")[0].lower())
            cid = f"noche_{idea['clave']}_{sim}_{idea['tf'].lower()}_v1"
            cand = {**base, "id": cid, "texto_previo": (
                f"Tanda automática (modo FIJO, parámetros de fábrica de la cola, sin optimizar). {idea['hipotesis']} "
                f"Criba: {f['s']} neto {f['neto']:.0f} €, PF {f['pf']}, {f['ops']} ops, p90 azar {f['p90']:.0f} €.")}
            txt = embudo(cand, LAB / "datos" / "logs" / f"embudo_{cid}.txt")
            res = linea(txt, "RESULTADO")
            wfo, mc, sx2 = linea(txt, "WFO:"), linea(txt, "Monte Carlo ("), linea(txt, "spread x2:")
            anotar(md, f"- **{f['s']}** (criba PF {f['pf']}, {f['ops']} ops): {res[:160]}")
            anotar(md, f"    - {wfo[:150]}\n    - {sx2[-60:]}\n    - {mc[:120]}")
            m_dd = re.search(r"DD 95 % ([\d.]+) %", mc)
            m_x2 = re.search(r"neto (-?[\d.]+)", sx2.split("->")[-1]) if "->" in sx2 else None
            solo_mc = "DESCARTADA en estres: Monte Carlo" in res and "+0 fallos" in res
            if solo_mc and m_dd and m_x2 and float(m_x2[1]) > 0:
                riesgo = max(0.10, math.floor(0.5 * 9 / float(m_dd[1]) / 0.05) * 0.05)
                cand2 = {**cand, "id": cid.replace("_v1", f"_v2_r{int(round(riesgo * 100)):03d}"),
                         "inputs": {**cand["inputs"], "InpRiskPercent": round(riesgo, 2)},
                         "texto_previo": cand["texto_previo"] + f" v2 automática: solo falló el Monte Carlo "
                                         f"(DD95 {m_dd[1]} % con 0,5 %); único cambio, riesgo {riesgo:.2f} % (regla fija de la tanda)."}
                txt = embudo(cand2, LAB / "datos" / "logs" / f"embudo_{cand2['id']}.txt")
                res = linea(txt, "RESULTADO")
                anotar(md, f"    - v2 riesgo {riesgo:.2f} %: {res[:160]} | {linea(txt, "Monte Carlo (")[:90]}")
                cid = cand2["id"]
            if "APTA PARA DEMO" in res:
                aptas.append((idea["nombre"], f["s"], cid, linea(txt, "ticks reales: neto")[:90]))
        anotar(md, "")
    anotar(md, f"## Fin de la tanda {time.strftime('%H:%M')}: {len(aptas)} aptas para demo\n")
    for a in aptas:
        anotar(md, f"- {a[0]} · {a[1]} · `{a[2]}` · {a[3]}")


if __name__ == "__main__":
    main()
