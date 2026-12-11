"""Prueba de carga/temperatura: repite una optimización en bucle durante N minutos y mide la CPU.

No registra experimentos. La temperatura se mira en el medidor del usuario (Windows no la da de forma fiable).

    .\\datos\\python\\python.exe -u pipeline\\prueba_carga.py --minutos 5 --nucleos 16 --prioridad normal
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mt5lab  # noqa: E402

LAB = Path(__file__).resolve().parent.parent


def main() -> None:
    import psutil
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", type=Path, default=LAB / "plantilla" / "ejemplo_optimizacion_gbpusd.json")
    ap.add_argument("--tester", default="tester_2")
    ap.add_argument("--minutos", type=float, default=5)
    ap.add_argument("--nucleos", type=int, default=16)
    ap.add_argument("--prioridad", default="normal", choices=("baja", "minima", "normal"))
    ap.add_argument("--desfase", type=int, default=0, help="días de desplazamiento inicial (evita la caché de pruebas previas)")
    a = ap.parse_args()
    mt5lab.limitar_cpu(a.nucleos, a.prioridad)
    tester = mt5lab.resolver_tester(a.tester)
    spec = json.loads(a.spec.read_text(encoding="utf-8"))
    spec = spec[0] if isinstance(spec, list) else spec
    ok, res = mt5lab.compilar(tester, (mt5lab.REPO / spec["fuente"]).resolve())
    if not ok:
        sys.exit(res)

    fin = time.time() + a.minutos * 60
    parar = threading.Event()
    muestras: list[float] = []

    def medir() -> None:
        psutil.cpu_percent(None)
        while not parar.wait(30):
            v = psutil.cpu_percent(None)
            muestras.append(v)
            print(f"{time.strftime('%H:%M:%S')} CPU {v:.0f} %", flush=True)

    hilo = threading.Thread(target=medir, daemon=True)
    hilo.start()
    t0, vueltas = time.time(), 0
    print(f"{time.strftime('%H:%M:%S')} inicio: {a.minutos} min, {mt5lab.LIMITE}", flush=True)
    try:
        while time.time() < fin:
            # se desplaza la fecha de inicio un día por vuelta para que el tester no use su caché de pasadas
            s = {**spec, "desde": (date.fromisoformat(spec["desde"]) + timedelta(days=a.desfase + vueltas)).isoformat()}
            ini = mt5lab.escribir_ini(tester, s, f"carga_{vueltas}")
            seg = mt5lab.ejecutar(tester, ini, 1800)
            vueltas += 1
            print(f"{time.strftime('%H:%M:%S')} vuelta {vueltas}: {seg:.0f} s", flush=True)
    finally:
        parar.set()
        print(f"FIN: {vueltas} optimizaciones en {time.time() - t0:.0f} s; CPU media "
              f"{sum(muestras) / max(1, len(muestras)):.0f} %, máx {max(muestras, default=0):.0f} %", flush=True)


if __name__ == "__main__":
    main()
