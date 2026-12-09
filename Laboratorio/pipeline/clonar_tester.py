"""Crea o actualiza una copia de MT5 de pruebas (tester_N) a partir de otra, sin pararla.

Copia programas, Config (login guardado y MaxBars) y MQL5, y de Bases\\<servidor> solo el historial
y los ticks de los símbolos que ya estén completos en el inventario (o los que se pidan).
Los ficheros que el terminal de origen tenga bloqueados se saltan y se avisa: el tester de destino
descargará del servidor lo que le falte.

    .\\datos\\python\\python.exe pipeline\\clonar_tester.py --origen tester_1 --destino tester_2
    .\\datos\\python\\python.exe pipeline\\clonar_tester.py --destino tester_2 --simbolos TSLA,MSFT
"""
from __future__ import annotations

import argparse
import csv
import shutil
import sys
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
DIR_MT5 = LAB / "datos" / "mt5"
CSV_INV = LAB / "datos" / "inventario" / "inventario.csv"
NO_COPIAR = {"Tester", "logs", "temp", "llm-agent", "informes"}  # caché del tester y logs: propios de cada copia


def copiar(src: Path, dst: Path, fallos: list[str]) -> int:
    """Copia src->dst si falta o cambió (tamaño o fecha). Devuelve bytes copiados."""
    try:
        st = src.stat()
        if dst.exists():
            dt = dst.stat()
            if dt.st_size == st.st_size and int(dt.st_mtime) >= int(st.st_mtime):
                return 0
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return st.st_size
    except OSError as e:
        fallos.append(f"{src}: {e.strerror or e}")
        return 0


def copiar_arbol(src: Path, dst: Path, fallos: list[str], excluir: set[Path] = frozenset()) -> int:
    total = 0
    for f in src.rglob("*"):
        if f.is_file() and not any(p in excluir for p in f.parents):
            total += copiar(f, dst / f.relative_to(src), fallos)
    return total


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--origen", default="tester_1")
    ap.add_argument("--destino", required=True)
    ap.add_argument("--servidor", default="FTMO-Demo")
    ap.add_argument("--simbolos", default="", help="por defecto: todos los del inventario")
    a = ap.parse_args()
    org, dst = DIR_MT5 / a.origen, DIR_MT5 / a.destino
    if not (org / "terminal64.exe").exists() or org == dst:
        sys.exit("origen/destino no válidos")
    bases_org = org / "Bases" / a.servidor
    fallos: list[str] = []

    excluir = {org / d for d in NO_COPIAR} | {bases_org / "history", bases_org / "ticks"}
    total = copiar_arbol(org, dst, fallos, excluir)

    if a.simbolos:
        simbolos = [s.strip() for s in a.simbolos.split(",") if s.strip()]
    else:
        with CSV_INV.open(encoding="utf-8-sig") as f:
            simbolos = [r["simbolo"] for r in csv.DictReader(f, delimiter=";")]
    for s in simbolos:
        for k in ("history", "ticks"):
            if (bases_org / k / s).exists():
                total += copiar_arbol(bases_org / k / s, dst / "Bases" / a.servidor / k / s, fallos)

    print(f"{a.destino}: {len(simbolos)} símbolos, {total / 1e9:.1f} GB copiados")
    if fallos:
        print(f"{len(fallos)} ficheros no copiados (bloqueados por {a.origen}; se descargarán solos):")
        for x in fallos[:20]:
            print("  ", x)


if __name__ == "__main__":
    main()
