"""Genera el informe HTML del Laboratorio a partir de datos\\laboratorio.db.

Un único fichero autocontenido (CSS y JS en línea, sin internet):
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
from mt5lab import leer_texto  # noqa: E402

DIR_SALIDA = LAB / "datos" / "informes"
REFERENCIAS = Path(__file__).resolve().parent / "referencias.json"
PLANTILLA = Path(__file__).resolve().parent / "plantilla_informe.html"


def _num(t: str) -> float | None:
    t = (t or "").replace("\xa0", " ").replace(" ", "")
    try:
        return float(t)
    except ValueError:
        return None


def operaciones_de_informe(ruta: str | None) -> dict | None:
    """Lee la tabla de transacciones (deals) del .htm del tester.

    Devuelve la curva de balance (fecha, balance) y el resultado de cada cierre
    (beneficio + swap + comisión de entrada y salida)."""
    if not ruta or not Path(ruta).exists():
        return None
    texto = leer_texto(Path(ruta))
    i = max(texto.find(">Transacciones<"), texto.find(">Deals<"))
    if i < 0:
        return None
    filas = re.findall(r"<tr[^>]*>(.*?)</tr>", texto[i:], re.S)
    curva, resultados = [], []
    comision_entrada: dict[str, float] = {}
    for f in filas:
        c = [html.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", f, re.S)]
        if len(c) < 12 or not re.match(r"\d{4}\.\d\d\.\d\d", c[0]):
            continue
        fecha, tipo, direccion, orden = c[0], c[3], c[4], c[7]
        comision, swap, beneficio, balance = _num(c[8]) or 0, _num(c[9]) or 0, _num(c[10]) or 0, _num(c[11])
        if balance is None:
            continue
        curva.append([fecha[:16].replace(".", "-"), round(balance, 2)])
        if tipo in ("buy", "sell"):
            if direccion == "in":
                comision_entrada[c[2]] = comision_entrada.get(c[2], 0) + comision
            elif direccion in ("out", "in/out", "out by"):
                resultados.append(round(beneficio + swap + comision + comision_entrada.pop(c[2], 0), 2))
    return {"curva": curva, "resultados": resultados}


def cargar_datos() -> dict:
    con = registro.abrir()
    con.row_factory = sqlite3.Row
    refs = json.loads(REFERENCIAS.read_text(encoding="utf-8")) if REFERENCIAS.exists() else {}
    exps = []
    for r in con.execute("SELECT * FROM experimentos ORDER BY creado_en DESC"):
        d = dict(r)
        d["parametros"] = json.loads(d.pop("parametros_json") or "{}")
        d["referencia"] = refs.get(f"{d['ea_id']}|{d['periodo_desde']}|{d['periodo_hasta']}")
        ops = operaciones_de_informe(d.get("informe_ruta")) if d.get("pasada") is None else None
        d["curva"] = ops["curva"] if ops else []
        d["resultados"] = ops["resultados"] if ops else []
        exps.append(d)
    return {"generado": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "periodo_reservado_desde": registro.PERIODO_RESERVADO_DESDE, "experimentos": exps}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--abrir", action="store_true", help="abre ultimo.html en el navegador predeterminado")
    a = ap.parse_args()
    datos = cargar_datos()
    js = json.dumps(datos, ensure_ascii=False).replace("</", "<\\/")
    pagina = PLANTILLA.read_text(encoding="utf-8").replace("/*__DATOS__*/null", js)
    DIR_SALIDA.mkdir(parents=True, exist_ok=True)
    salida = DIR_SALIDA / f"informe_{datetime.now():%Y%m%d_%H%M}.html"
    salida.write_text(pagina, encoding="utf-8")
    ultimo = DIR_SALIDA / "ultimo.html"
    shutil.copy2(salida, ultimo)
    print(f"{len(datos['experimentos'])} experimentos -> {salida}")
    if a.abrir:
        os.startfile(ultimo)  # noqa: S606 (Windows: navegador predeterminado)


if __name__ == "__main__":
    main()
