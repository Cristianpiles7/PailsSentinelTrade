"""Vigía de temperatura del Laboratorio.

Lee la temperatura de la CPU (Tctl/Tdie) y la potencia de la memoria compartida de HWiNFO
(HWiNFO → Configuración → «Shared Memory Support» activado; en la versión gratuita se apaga
sola a las 12 h y hay que volver a marcarla). Cada INTERVALO s apunta una línea en
datos\\logs\\temperatura_<fecha>.csv. Si la temperatura pasa de --maximo durante --seguidos
lecturas seguidas, mata SOLO los procesos del tester del laboratorio (terminal64/metatester64
bajo datos\\mt5\\tester_N, nunca el MT5 vivo) y deja un aviso en el log. El trabajo que se
corte queda en 'en_curso'/'error' en la cola y se puede relanzar.

    .\\datos\\python\\python.exe -u pipeline\\vigia_temperatura.py [--maximo 92] [--intervalo 15]
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as w
import struct
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # con python -I no se añade solo
import mt5lab  # noqa: E402

NOMBRE_SM = "Global\\HWiNFO_SENS_SM2"
FILE_MAP_READ = 0x0004
ETIQUETAS_TEMP = ("CPU (Tctl/Tdie)",)
ETIQUETAS_POT = ("Potencia total de CPU", "CPU Package Power")


def leer_hwinfo() -> dict | None:
    """Devuelve {'temp': °C, 'potencia': W} o None si HWiNFO no comparte memoria."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenFileMappingW.restype = w.HANDLE
    k.MapViewOfFile.restype = ctypes.c_void_p
    h = k.OpenFileMappingW(FILE_MAP_READ, False, NOMBRE_SM)
    if not h:
        return None
    try:
        p = k.MapViewOfFile(h, FILE_MAP_READ, 0, 0, 0)
        if not p:
            return None
        try:
            _, _, _, _, _, _, _, off, tam, n = struct.unpack("<IIIqIIIIII", ctypes.string_at(p, 44))
            res: dict = {}
            for i in range(n):
                b = ctypes.string_at(p + off + i * tam, tam)
                orig = b[12:140].split(b"\0")[0].decode("latin-1")
                usuario = b[140:268].split(b"\0")[0].decode("latin-1")
                valor = struct.unpack("<d", b[284:292])[0]
                for et in (orig, usuario):
                    if et in ETIQUETAS_TEMP and "temp" not in res:
                        res["temp"] = valor
                    if et in ETIQUETAS_POT and "potencia" not in res:
                        res["potencia"] = valor
            return res or None
        finally:
            k.UnmapViewOfFile(ctypes.c_void_p(p))
    finally:
        k.CloseHandle(h)


def matar_tester() -> list[int]:
    import psutil
    raiz = str(mt5lab.LAB / "datos" / "mt5").lower() + "\\"
    muertos = []
    for pr in psutil.process_iter(["pid", "name", "exe"]):
        if pr.info["name"] in ("metatester64.exe", "terminal64.exe") and \
                (pr.info["exe"] or "").lower().startswith(raiz) and "tester_1" not in (pr.info["exe"] or ""):
            try:
                pr.kill()
                muertos.append(pr.info["pid"])
            except Exception:  # noqa: BLE001
                pass
    return muertos


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--maximo", type=float, default=92.0)
    ap.add_argument("--seguidos", type=int, default=2)
    ap.add_argument("--intervalo", type=int, default=15)
    a = ap.parse_args()
    dir_log = mt5lab.LAB / "datos" / "logs"
    dir_log.mkdir(parents=True, exist_ok=True)
    altos = 0
    avisado_sin_datos = False
    while True:
        d = leer_hwinfo()
        ahora = datetime.now()
        log = dir_log / f"temperatura_{ahora:%Y%m%d}.csv"
        nuevo = not log.exists()
        with log.open("a", encoding="utf-8") as f:
            if nuevo:
                f.write("hora;temp_c;potencia_w;accion\n")
            if d is None or "temp" not in d:
                if not avisado_sin_datos:
                    f.write(f"{ahora:%H:%M:%S};;;sin datos de HWiNFO (¿Shared Memory Support apagado?)\n")
                    avisado_sin_datos = True
            else:
                avisado_sin_datos = False
                altos = altos + 1 if d["temp"] >= a.maximo else 0
                accion = ""
                if altos >= a.seguidos:
                    accion = f"PARADA: {d['temp']:.1f} °C >= {a.maximo}; tester matado {matar_tester()}"
                    altos = 0
                f.write(f"{ahora:%H:%M:%S};{d['temp']:.1f};{d.get('potencia', 0):.1f};{accion}\n")
        time.sleep(a.intervalo)


if __name__ == "__main__":
    main()
