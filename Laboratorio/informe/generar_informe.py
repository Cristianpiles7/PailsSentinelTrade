"""Genera el informe HTML del Laboratorio a partir de datos\\laboratorio.db.

Un Ãºnico fichero autocontenido (CSS y JS en lÃ­nea, sin internet):
    datos\\informes\\informe_<fecha>.html  y una copia  datos\\informes\\ultimo.html

    .\\datos\\python\\python.exe informe\\generar_informe.py [--abrir]
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LAB / "pipeline"))
import registro  # noqa: E402
import mt5lab  # noqa: E402

DIR_SALIDA = LAB / "datos" / "informes"
REFERENCIAS = Path(__file__).resolve().parent / "referencias.json"
PLANTILLA = Path(__file__).resolve().parent / "plantilla_informe.html"


IDEAS = Path(__file__).resolve().parent / "ideas.json"
ETAPAS_EMBUDO = [("criba", "Criba"), ("meseta", "Meseta"), ("wfo", "Walk-forward"), ("estres_ticks", "Ticks reales"),
                 ("estres_spread", "Spread ×2"), ("montecarlo", "Monte Carlo"), ("examen", "Examen")]
SIN_PASADAS = "pasada IS NULL AND COALESCE(etapa, '') NOT IN ('optimizacion', 'wfo_is', 'linea_azar')"


def _azar() -> dict:
    """Líneas del azar por TF: {'H1': {simbolo: {...}}, 'D1': {...}}."""
    res = {}
    for f in (LAB / "datos" / "inventario").glob("linea_azar_*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        res[d.get("tf", f.stem.split("_")[-1])] = d.get("simbolos", {})
    return res


def _cestas(con, trozos: list[str], azar: dict) -> list[dict]:
    """Cribas de cesta cuyo texto de hipótesis contiene alguno de los trozos (la más reciente por símbolo)."""
    grupos: dict[str, dict] = {}
    for trozo in trozos:
        filas = con.execute("SELECT * FROM experimentos WHERE etapa='criba_cesta' AND instr(hipotesis_previa, ?) > 0 "
                            "ORDER BY creado_en", (trozo,)).fetchall()
        for r in filas:
            g = grupos.setdefault(r["hipotesis_previa"], {"hipotesis": r["hipotesis_previa"], "ea": r["ea_id"],
                                                         "tf": r["tf"], "fecha": r["creado_en"][:10], "simbolos": {}})
            g["simbolos"][r["simbolo"]] = r
    salida = []
    for g in grupos.values():
        base = azar.get("D1" if g["tf"] in ("D1", "W1") else "H1", {})
        filas = []
        for s, r in g["simbolos"].items():
            a = base.get(s)
            filas.append({"simbolo": s, "neto": r["neto_eur"], "pf": r["pf"], "ops": r["n_operaciones"], "dd": r["dd_pct"],
                          "azar_p50": a and a["neto_p50"], "azar_p90": a and a["neto_p90"],
                          "supera": bool(a) and (r["neto_eur"] or 0) > a["neto_p90"]})
        g["filas"] = filas
        g["positivos"] = sum(1 for f in filas if (f["neto"] or 0) > 0)
        g["superan"] = sum(1 for f in filas if f["supera"])
        del g["simbolos"]
        salida.append(g)
    return salida


def _embudo(con, hid: str) -> dict | None:
    h = con.execute("SELECT * FROM hipotesis WHERE id=?", (hid,)).fetchone()
    if not h:
        return None
    pasos = []
    for etapa, nombre in ETAPAS_EMBUDO:
        r = con.execute(f"SELECT * FROM experimentos WHERE hipotesis_id=? AND etapa=? AND {SIN_PASADAS} "
                        "ORDER BY creado_en DESC LIMIT 1", (hid, etapa)).fetchone()
        if r is None:
            pasos.append({"etapa": etapa, "nombre": nombre, "estado": "no", "motivo": "no se llegó a hacer"})
            continue
        ok = r["veredicto"] == "aprobado"
        estado = "ok" if ok else "mal"
        if h["estado"] == f"descartada en {etapa}":
            estado = "mal"
        if etapa == "criba" and h["estado"] == "aprobada" and (r["pf"] or 0) < 1.05:
            estado = "aceptado"
        pasos.append({"etapa": etapa, "nombre": nombre, "estado": estado, "motivo": r["motivo"],
                      "neto": r["neto_eur"], "pf": r["pf"], "ops": r["n_operaciones"]})
    sim = con.execute("SELECT simbolo, tf FROM experimentos WHERE hipotesis_id=? LIMIT 1", (hid,)).fetchone()
    return {"id": hid, "estado": h["estado"], "texto": h["texto_previo"], "simbolo": sim and sim["simbolo"],
            "tf": sim and sim["tf"], "pasos": pasos}


def cargar_datos() -> dict:
    con = registro.abrir()
    con.row_factory = sqlite3.Row
    azar = _azar()
    ideas = json.loads(IDEAS.read_text(encoding="utf-8"))["ideas"] if IDEAS.exists() else []
    vistos = set()
    for i in ideas:
        i["cestas_det"] = _cestas(con, i.get("cestas", []), azar)
        i["embudos"] = [e for e in (_embudo(con, h) for h in i.get("hipotesis", [])) if e]
        vistos.update(i.get("hipotesis", []))
    # embudos que no están en ninguna idea: se enseñan aparte para que nada quede escondido
    sueltos = [e for e in (_embudo(con, r["id"]) for r in con.execute("SELECT id FROM hipotesis ORDER BY creado_en DESC"))
               if e and e["id"] not in vistos]
    recientes = [dict(r) for r in con.execute(
        f"SELECT creado_en, etapa, ea_id, simbolo, tf, tramo, neto_eur, pf, n_operaciones, dd_pct, veredicto, motivo, "
        f"hipotesis_id FROM experimentos WHERE {SIN_PASADAS} ORDER BY creado_en DESC LIMIT 200")]
    total = con.execute("SELECT COUNT(*) FROM experimentos").fetchone()[0]
    inv = LAB / "datos" / "inventario" / "inventario.csv"
    n_simbolos = max(0, len(inv.read_text(encoding="utf-8-sig").splitlines()) - 1) if inv.exists() else 0
    return {"generado": datetime.now().strftime("%Y-%m-%d %H:%M"), "ideas": ideas, "sueltos": sueltos,
            "recientes": recientes, "total_experimentos": total, "simbolos_descargados": n_simbolos,
            "periodo_reservado_desde": registro.PERIODO_RESERVADO_DESDE, "azar": azar}


def generar(abrir: bool = False) -> Path:
    """Regenera el informe y lo copia a ultimo.html. Lo llaman también el embudo y el lanzador al acabar."""
    datos = cargar_datos()
    js = json.dumps(datos, ensure_ascii=False).replace("</", "<\\/")
    pagina = PLANTILLA.read_text(encoding="utf-8").replace("/*__DATOS__*/null", js)
    DIR_SALIDA.mkdir(parents=True, exist_ok=True)
    salida = DIR_SALIDA / f"informe_{datetime.now():%Y%m%d_%H%M}.html"
    salida.write_text(pagina, encoding="utf-8")
    ultimo = DIR_SALIDA / "ultimo.html"
    shutil.copy2(salida, ultimo)
    print(f"{len(datos['ideas'])} ideas, {datos['total_experimentos']} experimentos -> {salida}")
    if abrir:
        os.startfile(ultimo)  # noqa: S606 (Windows: navegador predeterminado)
    return salida


def regenerar_silencioso() -> None:
    """Para llamar desde otros scripts: si falla el informe, no tumba el trabajo."""
    try:
        generar()
    except Exception as e:  # noqa: BLE001
        print(f"aviso: no se pudo regenerar el informe: {e}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--abrir", action="store_true", help="abre ultimo.html en el navegador predeterminado")
    generar(ap.parse_args().abrir)


if __name__ == "__main__":
    main()
