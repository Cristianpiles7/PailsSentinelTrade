"""Descarga e inventario del historial de FTMO para el Laboratorio.

Conecta con la copia portable de MT5 (datos\\mt5\\tester_1), recorre todos los
símbolos del servidor y fuerza la descarga de:
  - barras M1 de los últimos N años (copy_rates_range por meses),
  - ticks reales (copy_ticks_range por meses, sin guardarlos: solo se cuentan).

Los datos quedan en la caché del propio terminal (Bases\\<servidor>\\...), que es
la que usa el Strategy Tester. Este script no guarda barras ni ticks aparte:
solo deja un inventario y el progreso para poder reanudar.

Reanudable: cada mes ya completado se apunta en datos\\inventario\\progreso\\<símbolo>.json
y se salta en la siguiente ejecución (el mes en curso se repite siempre).

Uso (desde repo\\Laboratorio):
    .\\datos\\python\\python.exe -u pipeline\\descargar_datos.py
    .\\datos\\python\\python.exe -u pipeline\\descargar_datos.py --simbolos EURUSD,XAUUSD --solo-m1

Nunca llama a mt5.initialize() sin ruta: siempre la del terminal de pruebas.
"""
from __future__ import annotations

import argparse
import csv
import gc
import json
import logging
import os
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import MetaTrader5 as mt5
import numpy as np

LAB = Path(__file__).resolve().parent.parent
DATOS = LAB / "datos"
TERMINAL_DEF = DATOS / "mt5" / "tester_1" / "terminal64.exe"
DIR_INV = DATOS / "inventario"
DIR_PROG = DIR_INV / "progreso"
DIR_LOG = DATOS / "logs"
CSV_INV = DIR_INV / "inventario.csv"

CAMPOS_CSV = [
    "simbolo", "familia", "descripcion",
    "m1_primera", "m1_ultima", "m1_barras",
    "huecos_grandes", "hueco_max_horas", "hueco_max_desde",
    "ticks_primera", "ticks_aprox",
    "tamano_disco_mb", "meses_m1_ok", "meses_ticks_ok", "actualizado",
]

log = logging.getLogger("descargar_datos")


# ---------------------------------------------------------------- utilidades
def configurar_log() -> Path:
    DIR_LOG.mkdir(parents=True, exist_ok=True)
    ruta = DIR_LOG / f"descargar_datos_{datetime.now():%Y%m%d}.log"
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    log.setLevel(logging.INFO)
    for h in (logging.FileHandler(ruta, encoding="utf-8"), logging.StreamHandler(sys.stdout)):
        h.setFormatter(fmt)
        log.addHandler(h)
    return ruta


def meses(desde: datetime, hasta: datetime):
    """Devuelve (inicio, fin) de cada mes natural entre desde y hasta (UTC)."""
    ini = desde.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    while ini < hasta:
        sig = (ini.replace(year=ini.year + 1, month=1) if ini.month == 12
               else ini.replace(month=ini.month + 1))
        yield ini, min(sig, hasta)
        ini = sig


def clave_mes(d: datetime) -> str:
    return f"{d:%Y-%m}"


def iso(ts: int | float | None) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


def nombre_fichero(simbolo: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in simbolo)


def leer_lista(valor: str) -> list[str]:
    """'A,B,C' o ruta a un fichero con un símbolo por línea (# = comentario)."""
    if not valor:
        return []
    ruta = Path(valor)
    if not ruta.is_absolute():
        ruta = (Path.cwd() / ruta) if (Path.cwd() / ruta).exists() else LAB / valor
    if ruta.suffix.lower() == ".txt" and ruta.exists():
        lineas = ruta.read_text(encoding="utf-8").splitlines()
        return [x.split("#")[0].strip() for x in lineas if x.split("#")[0].strip()]
    return [s.strip() for s in valor.split(",") if s.strip()]


def cargar_progreso(simbolo: str) -> dict:
    ruta = DIR_PROG / f"{nombre_fichero(simbolo)}.json"
    if ruta.exists():
        try:
            return json.loads(ruta.read_text(encoding="utf-8"))
        except Exception:  # fichero a medio escribir: se rehace
            log.warning("%s: progreso ilegible, se empieza de cero", simbolo)
    return {"simbolo": simbolo, "m1": {}, "ticks": {}}


def guardar_progreso(prog: dict) -> None:
    DIR_PROG.mkdir(parents=True, exist_ok=True)
    ruta = DIR_PROG / f"{nombre_fichero(prog['simbolo'])}.json"
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(prog, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, ruta)


def tamano_mb(carpeta: Path) -> float:
    if not carpeta.exists():
        return 0.0
    total = sum(f.stat().st_size for f in carpeta.rglob("*") if f.is_file())
    return round(total / 1_048_576, 1)


# ---------------------------------------------------------------- conexión MT5
def conectar(terminal: Path) -> None:
    if not terminal.exists():
        sys.exit(f"No existe el terminal de pruebas: {terminal}")
    for intento in range(1, 4):
        if mt5.initialize(path=str(terminal), portable=True, timeout=120_000):
            break
        log.warning("initialize falló (%s), intento %d/3", mt5.last_error(), intento)
        time.sleep(10)
    else:
        sys.exit("No se pudo conectar con el terminal de pruebas.")
    ti = mt5.terminal_info()
    if ti is None or Path(ti.path).resolve() != terminal.parent.resolve():
        mt5.shutdown()
        sys.exit(f"Conectado a un terminal inesperado ({ti.path if ti else '?'}). Abortado.")
    cuenta = mt5.account_info()
    if cuenta is None:
        mt5.shutdown()
        sys.exit("El terminal de pruebas no tiene sesión iniciada. Inicia sesión en FTMO-Demo y repite.")
    log.info("Conectado a %s | servidor %s | cuenta %s", ti.path, cuenta.server, cuenta.login)


def asegurar_conexion(terminal: Path) -> None:
    ti = mt5.terminal_info()
    if ti is not None and ti.connected:
        return
    log.warning("Terminal desconectado; reintentando conexión...")
    mt5.shutdown()
    for _ in range(30):  # hasta ~5 min
        time.sleep(10)
        if mt5.initialize(path=str(terminal), portable=True, timeout=120_000):
            ti = mt5.terminal_info()
            if ti is not None and ti.connected and mt5.account_info() is not None:
                log.info("Reconectado.")
                return
    sys.exit("Se perdió la conexión con el servidor y no volvió. Relanza el script más tarde.")


def con_reintentos(fn, *args, intentos: int = 3):
    """Llama a una función de MT5; si devuelve None reintenta (suele ser descarga en curso)."""
    for i in range(intentos):
        res = fn(*args)
        if res is not None:
            return res
        err = mt5.last_error()
        log.debug("%s%s -> None %s (intento %d)", fn.__name__, args[:1], err, i + 1)
        time.sleep(2 + 3 * i)
    return None


# ---------------------------------------------------------------- descarga
def descargar_m1(simbolo: str, prog: dict, desde: datetime, hasta: datetime,
                 umbral_hueco_s: int) -> None:
    mes_actual = clave_mes(hasta)
    for ini, fin in meses(desde, hasta):
        k = clave_mes(ini)
        if k in prog["m1"] and k != mes_actual:
            continue
        rates = con_reintentos(mt5.copy_rates_range, simbolo, mt5.TIMEFRAME_M1, ini, fin)
        if rates is None:
            log.warning("%s M1 %s: sin respuesta %s", simbolo, k, mt5.last_error())
            continue  # no se marca como hecho: se reintenta en la próxima ejecución
        n = len(rates)
        st = {"n": int(n), "primera": 0, "ultima": 0, "huecos": []}
        if n:
            t = rates["time"].astype(np.int64)
            st["primera"], st["ultima"] = int(t[0]), int(t[-1])
            d = np.diff(t)
            idx = np.nonzero(d > umbral_hueco_s)[0]
            st["huecos"] = [[int(t[i]), int(d[i])] for i in idx]
        prog["m1"][k] = st
        del rates
    guardar_progreso(prog)


def descargar_ticks(simbolo: str, prog: dict, desde: datetime, hasta: datetime) -> None:
    mes_actual = clave_mes(hasta)
    for ini, fin in meses(desde, hasta):
        k = clave_mes(ini)
        if k in prog["ticks"] and k != mes_actual:
            continue
        t0 = time.time()
        ticks = con_reintentos(mt5.copy_ticks_range, simbolo, ini, fin, mt5.COPY_TICKS_ALL)
        if ticks is None:
            log.warning("%s ticks %s: sin respuesta %s", simbolo, k, mt5.last_error())
            continue
        n = len(ticks)
        primera = int(ticks["time"][0]) if n else 0
        del ticks
        gc.collect()
        prog["ticks"][k] = {"n": int(n), "primera": primera}
        guardar_progreso(prog)  # tras cada mes: los ticks son lo lento
        if n:
            log.info("  %s ticks %s: %s (%.0fs)", simbolo, k, f"{n:,}".replace(",", "."), time.time() - t0)


# ---------------------------------------------------------------- inventario
def fila_inventario(prog: dict, info, dir_bases: Path, umbral_hueco_s: int) -> dict:
    m1 = prog["m1"]
    con_datos = [v for v in m1.values() if v["n"]]
    huecos = [h for v in m1.values() for h in v["huecos"]]
    # huecos entre un mes y el siguiente
    ordenados = [m1[k] for k in sorted(m1) if m1[k]["n"]]
    for a, b in zip(ordenados, ordenados[1:]):
        d = b["primera"] - a["ultima"]
        if d > umbral_hueco_s:
            huecos.append([a["ultima"], d])
    hmax = max(huecos, key=lambda h: h[1]) if huecos else None
    tk = prog["ticks"]
    tk_con = sorted(k for k in tk if tk[k]["n"])
    sim = prog["simbolo"]
    tam = tamano_mb(dir_bases / "history" / sim) + tamano_mb(dir_bases / "ticks" / sim)
    return {
        "simbolo": sim,
        "familia": getattr(info, "path", "") if info else "",
        "descripcion": getattr(info, "description", "") if info else "",
        "m1_primera": iso(min((v["primera"] for v in con_datos), default=0)),
        "m1_ultima": iso(max((v["ultima"] for v in con_datos), default=0)),
        "m1_barras": sum(v["n"] for v in m1.values()),
        "huecos_grandes": len(huecos),
        "hueco_max_horas": round(hmax[1] / 3600, 1) if hmax else "",
        "hueco_max_desde": iso(hmax[0]) if hmax else "",
        "ticks_primera": iso(tk[tk_con[0]]["primera"]) if tk_con else "",
        "ticks_aprox": sum(v["n"] for v in tk.values()),
        "tamano_disco_mb": round(tam, 1),
        "meses_m1_ok": len(m1),
        "meses_ticks_ok": len(tk),
        "actualizado": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }


def escribir_inventario(filas: dict) -> None:
    DIR_INV.mkdir(parents=True, exist_ok=True)
    tmp = CSV_INV.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS_CSV, delimiter=";")
        w.writeheader()
        for k in sorted(filas):
            w.writerow(filas[k])
    os.replace(tmp, CSV_INV)


def leer_inventario() -> dict:
    if not CSV_INV.exists():
        return {}
    with CSV_INV.open(encoding="utf-8-sig") as f:
        return {r["simbolo"]: r for r in csv.DictReader(f, delimiter=";")}


# ---------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--terminal", type=Path, default=TERMINAL_DEF)
    ap.add_argument("--anios", type=float, default=5.0, help="años de historial (por defecto 5)")
    ap.add_argument("--simbolos", default="",
                    help="lista separada por comas o ruta a un .txt (uno por línea); por defecto todos")
    ap.add_argument("--excluir", default="",
                    help="igual que --simbolos, para saltarse esos (p. ej. el núcleo ya descargado)")
    ap.add_argument("--solo-m1", action="store_true")
    ap.add_argument("--solo-ticks", action="store_true")
    ap.add_argument("--umbral-hueco-horas", type=float, default=96.0,
                    help="hueco M1 'grande' a partir de N horas (96 = más que un fin de semana largo)")
    ap.add_argument("--min-libre-gb", type=float, default=50.0,
                    help="se para si el disco baja de este espacio libre")
    a = ap.parse_args()

    ruta_log = configurar_log()
    terminal = a.terminal.resolve()
    log.info("=== Inicio descarga | log %s", ruta_log)
    conectar(terminal)

    servidor = mt5.account_info().server
    dir_bases = terminal.parent / "Bases" / servidor
    hasta = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    desde = hasta - timedelta(days=round(365.25 * a.anios))
    umbral_s = int(a.umbral_hueco_horas * 3600)

    todos = mt5.symbols_get() or ()
    infos = {s.name: s for s in todos}
    pedidos = leer_lista(a.simbolos)
    excluir = set(leer_lista(a.excluir))
    desconocidos = [s for s in pedidos if s not in infos]
    if desconocidos:
        log.warning("No existen en el servidor (se ignoran): %s", ", ".join(desconocidos))
    nombres = [s for s in (pedidos or sorted(infos)) if s in infos and s not in excluir]
    log.info("%d símbolos a procesar (%s -> %s)", len(nombres), desde.date(), hasta.date())

    filas = leer_inventario()
    t_ini = time.time()
    for i, sim in enumerate(nombres, 1):
        libre_gb = shutil.disk_usage(terminal.parent).free / 1e9
        if libre_gb < a.min_libre_gb:
            log.error("Quedan %.0f GB libres (< %.0f). Me paro.", libre_gb, a.min_libre_gb)
            break
        asegurar_conexion(terminal)
        if not mt5.symbol_select(sim, True):
            log.warning("[%d/%d] %s: symbol_select falló %s", i, len(nombres), sim, mt5.last_error())
            continue
        t0 = time.time()
        prog = cargar_progreso(sim)
        try:
            if not a.solo_ticks:
                descargar_m1(sim, prog, desde, hasta, umbral_s)
            if not a.solo_m1:
                descargar_ticks(sim, prog, desde, hasta)
        except KeyboardInterrupt:
            guardar_progreso(prog)
            raise
        except Exception:
            log.exception("%s: error inesperado; sigo con el siguiente", sim)
            guardar_progreso(prog)
        filas[sim] = fila_inventario(prog, infos.get(sim), dir_bases, umbral_s)
        escribir_inventario(filas)
        f = filas[sim]
        transcurrido = time.time() - t_ini
        restante = transcurrido / i * (len(nombres) - i)
        log.info("[%d/%d] %s: M1 %s barras desde %s | ticks %s desde %s | %.0f MB | %.0fs | quedan ~%.1f h",
                 i, len(nombres), sim, f["m1_barras"], f["m1_primera"] or "-", f["ticks_aprox"],
                 f["ticks_primera"] or "-", f["tamano_disco_mb"], time.time() - t0, restante / 3600)
        # no se deseleccionan los símbolos: la Observación de mercado del terminal de pruebas da igual

    mt5.shutdown()
    log.info("=== Fin. Inventario en %s (%.1f h)", CSV_INV, (time.time() - t_ini) / 3600)


if __name__ == "__main__":
    main()
