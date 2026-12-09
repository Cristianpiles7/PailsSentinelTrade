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


def cargar_datos() -> dict:
    con = registro.abrir()
    con.row_factory = sqlite3.Row
    refs = json.loads(REFERENCIAS.read_text(encoding="utf-8")) if REFERENCIAS.exists() else {}
    exps = []
    for r in con.execute("SELECT * FROM experimentos ORDER BY creado_en DESC"):
        d = dict(r)
        d["parametros"] = json.loads(d.pop("parametros_json") or "{}")
        d["referencia"] = refs.get(f"{d['ea_id']}|{d['periodo_desde']}|{d['periodo_hasta']}")
        ops = mt5lab.operaciones(d.get("informe_ruta")) if d.get("pasada") is None else None
        d["curva"] = ops["curva"] if ops else []
        d["resultados"] = [t["resultado"] for t in ops["trades"]] if ops else []
        exps.append(d)
    hipotesis = [dict(h) for h in con.execute("SELECT * FROM hipotesis ORDER BY creado_en DESC")]
    return {"generado": datetime.now().strftime("%Y-%m-%d %H:%M"), "hipotesis": hipotesis,
            "periodo_reservado_desde": registro.PERIODO_RESERVADO_DESDE, "experimentos": exps}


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
    print(f"{len(datos['experimentos'])} experimentos -> {salida}")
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
