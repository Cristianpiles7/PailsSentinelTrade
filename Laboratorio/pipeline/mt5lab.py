"""Funciones comunes para manejar las copias de MT5 de pruebas (datos\\mt5\\tester_N).

Compilar con MetaEditor, escribir el .ini del Strategy Tester, lanzarlo con /portable /config
y leer el informe (.htm de un backtest, .xml de una optimización).
Basado en PST_Core/ea/mt5cli.py, sin depender de la app.
"""
from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
REPO = LAB.parent
DIR_MT5 = LAB / "datos" / "mt5"
INCLUDE_REPO = REPO / "MT5" / "Include"
TF_VALIDOS = ("M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1")
ALGORITMOS = {"no": 0, "completo": 1, "genetico": 2}


class ErrorMT5(RuntimeError):
    pass


def leer_texto(ruta: Path) -> str:
    raw = ruta.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "ignore")
    return raw.decode("utf-8-sig", "ignore")


def resolver_tester(nombre: str | Path) -> Path:
    p = Path(nombre)
    p = p if p.is_absolute() else (DIR_MT5 / p if not (LAB / p).exists() else LAB / p)
    p = p.resolve()
    if DIR_MT5.resolve() not in p.parents or not (p / "terminal64.exe").exists():
        raise ErrorMT5(f"no es una copia de pruebas del laboratorio: {p}")
    return p


def terminal_abierto(tester: Path) -> bool:
    """True si el terminal64.exe de esa copia está en marcha (un .exe en uso no se puede abrir para escribir)."""
    try:
        fd = os.open(tester / "terminal64.exe", os.O_RDWR)
        os.close(fd)
        return False
    except PermissionError:
        return True


# ------------------------------------------------------------------ compilar
def compilar(tester: Path, fuente: Path) -> tuple[bool, str]:
    """Copia includes (MQL5\\Include\\PST_V2) y la fuente (MQL5\\Experts\\PST_V2) y compila.

    Si el .ex5 ya está y es más nuevo que la fuente, no recompila."""
    inc = tester / "MQL5" / "Include" / "PST_V2"
    inc.mkdir(parents=True, exist_ok=True)
    for f in INCLUDE_REPO.glob("*.mqh"):
        if not (inc / f.name).exists() or (inc / f.name).read_bytes() != f.read_bytes():
            shutil.copy2(f, inc / f.name)
    dst = tester / "MQL5" / "Experts" / "PST_V2"
    dst.mkdir(parents=True, exist_ok=True)
    mq5 = dst / fuente.name
    ex5 = mq5.with_suffix(".ex5")
    if mq5.exists() and mq5.read_bytes() == fuente.read_bytes() and ex5.exists() \
            and ex5.stat().st_mtime >= max(f.stat().st_mtime for f in [mq5, *inc.glob("*.mqh")]):
        return True, "ya compilado"
    shutil.copy2(fuente, mq5)
    ex5.unlink(missing_ok=True)
    log = mq5.with_suffix(".compile.log")
    log.unlink(missing_ok=True)
    subprocess.run([str(tester / "MetaEditor64.exe"), f"/compile:{mq5}", f"/inc:{tester / 'MQL5'}", f"/log:{log}"],
                   capture_output=True, timeout=300)
    texto = leer_texto(log) if log.exists() else ""
    m = re.search(r"Result:\s*(\d+)\s*errors?,\s*(\d+)\s*warnings?", texto)
    resumen = m.group(0) if m else "sin log de compilación"
    if not (ex5.exists() and m and m.group(1) == "0"):
        errores = [l.strip() for l in texto.splitlines() if "error" in l.lower()][:10]
        return False, resumen + (" | " + " | ".join(errores) if errores else "")
    return True, resumen


# ------------------------------------------------------------------ ini y ejecución
def _valor_input(nombre: str, valor, rango: list | None) -> str:
    if rango is None:
        return f"{nombre}={valor}"
    ini, paso, fin = rango
    # formato del tester: valor||inicio||paso||fin||Y (Y = se optimiza)
    return f"{nombre}={ini}||{ini}||{paso}||{fin}||Y"


_RE_INPUT = re.compile(r"^\s*(?:sinput|input)\s+(?!group\b)[\w:]+\s+(\w+)\s*=\s*([^;]+);", re.M)


def inputs_por_defecto(fuente: Path) -> dict[str, str]:
    """Valores por defecto de todos los `input` del .mq5 (texto tal cual, sin comillas).

    Hace falta porque el tester, para cada input que el .ini NO nombra, usa el último valor
    guardado en MQL5\\Profiles\\Tester\\<EA>.set, es decir, el de la prueba anterior de ese EA
    (incidente 2026-12-09: la criba "por defecto" heredó los inputs de otra variante)."""
    texto = leer_texto(fuente)
    texto = re.sub(r"/\*.*?\*/", "", texto, flags=re.S)
    res = {}
    for nombre, valor in _RE_INPUT.findall(texto):
        valor = re.sub(r"//.*$", "", valor).strip()
        if valor.startswith('"') and valor.endswith('"'):
            valor = valor[1:-1]
        res[nombre] = valor
    return res


def escribir_ini(tester: Path, spec: dict, nombre: str) -> Path:
    if spec["tf"] not in TF_VALIDOS:
        raise ErrorMT5(f"TF no válido: {spec['tf']}")
    optim = spec.get("optimizar") or {}
    algoritmo = ALGORITMOS[spec.get("algoritmo", "completo" if optim else "no")] if optim else 0
    lineas = ["[Tester]", f"Expert=PST_V2\\{Path(spec['fuente']).stem}.ex5",
              f"Symbol={spec['simbolo']}", f"Period={spec['tf']}", f"Model={int(spec.get('modelo', 1))}",
              f"FromDate={spec['desde'].replace('-', '.')}", f"ToDate={spec['hasta'].replace('-', '.')}",
              f"Deposit={int(spec.get('deposito', 10000))}", f"Currency={spec.get('divisa', 'EUR')}",
              f"Leverage={int(spec.get('apalancamiento', 100))}",
              f"Optimization={algoritmo}", f"Report=informes\\{nombre}", "ReplaceReport=1",
              "ShutdownTerminal=1", "Visual=0"]
    if algoritmo:
        lineas.append(f"OptimizationCriterion={int(spec.get('criterio', 0))}")
    # TODOS los inputs explícitos: los del .mq5 por defecto, encima los del trabajo
    fuente = Path(spec["fuente"])
    fuente = fuente if fuente.is_absolute() else (REPO / fuente)
    entradas = {**inputs_por_defecto(fuente), **spec.get("inputs", {})}
    lineas.append("[TesterInputs]")
    lineas += [_valor_input(k, v, None) for k, v in entradas.items() if k not in optim]
    lineas += [_valor_input(k, entradas.get(k, r[0]), r) for k, r in optim.items()]
    (tester / "informes").mkdir(exist_ok=True)
    ini = tester / "informes" / f"{nombre}.ini"
    ini.write_text("\r\n".join(lineas) + "\r\n", encoding="utf-8")
    return ini


# Límite de CPU para no recalentar el PC (incidente 2026-12-09: CPU a 95 °C con 16 agentes al 100 %).
# MT5 no deja limitar los agentes locales por línea de comandos, así que mientras corre el tester se fija
# la afinidad (nº de núcleos) y la prioridad de terminal64/metatester64 de ESA copia de pruebas.
# Configurable con variables de entorno o con limitar_cpu().
LIMITE = {
    "nucleos": int(os.environ.get("LAB_NUCLEOS", "6")),  # 6 hilos: petición del usuario 2026-12-10 (tanda nocturna, PC menos al tope)
    "prioridad": os.environ.get("LAB_PRIORIDAD", "baja"),  # baja = por debajo de lo normal, minima = inactiva
    "reparto": os.environ.get("LAB_REPARTO", "seguidos"),  # seguidos = hilos 0..n-1 (menos núcleos físicos, menos calor); fisicos = uno por núcleo
}


def limitar_cpu(nucleos: int | None = None, prioridad: str | None = None) -> None:
    if nucleos is not None:
        LIMITE["nucleos"] = max(1, int(nucleos))
    if prioridad is not None:
        if prioridad not in ("baja", "minima", "normal"):
            raise ValueError("prioridad: baja, minima o normal")
        LIMITE["prioridad"] = prioridad


def hilos_permitidos(n: int) -> list[int]:
    """Hilos lógicos a usar. Con SMT (2 hilos por núcleo, hermanos contiguos en Windows) se toma primero
    un hilo de cada núcleo físico (0, 2, 4...) para repartir el calor por todo el chip; si se piden más
    hilos que núcleos físicos, se completan con los hermanos (1, 3, 5...)."""
    import psutil
    logicos = psutil.cpu_count(logical=True) or 1
    fisicos = psutil.cpu_count(logical=False) or logicos
    n = max(1, min(n, logicos))
    if LIMITE.get("reparto", "seguidos") == "fisicos" and logicos == 2 * fisicos:
        orden = list(range(0, logicos, 2)) + list(range(1, logicos, 2))
    else:
        orden = list(range(logicos))
    return sorted(orden[:n])


def _aplicar_limites(tester: Path, vistos: set[int]) -> None:
    import psutil
    nucleos = hilos_permitidos(LIMITE["nucleos"])
    clase = {"baja": psutil.BELOW_NORMAL_PRIORITY_CLASS, "minima": psutil.IDLE_PRIORITY_CLASS,
             "normal": psutil.NORMAL_PRIORITY_CLASS}[LIMITE["prioridad"]]
    raiz = str(tester).lower().rstrip("\\") + "\\"  # con la barra: tester_1 no casa con tester_10
    for pr in psutil.process_iter(["pid", "name", "exe"]):
        try:
            if pr.info["pid"] in vistos or pr.info["name"] not in ("terminal64.exe", "metatester64.exe"):
                continue
            if not (pr.info["exe"] or "").lower().startswith(raiz):
                continue  # nunca se toca el MT5 vivo ni otras copias
            pr.cpu_affinity(nucleos)
            pr.nice(clase)
            vistos.add(pr.info["pid"])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue


def _cerrojo(tester: Path, espera_max_s: int = 3 * 3600):
    """Cerrojo exclusivo por copia del tester (incidente 2026-12-10: dos embudos a la vez chocaban).
    Si otro proceso del laboratorio usa esta copia, se espera en vez de fallar. El sistema libera
    el cerrojo si el proceso muere."""
    import msvcrt
    f = open(tester / "lab.lock", "a+b")
    t0 = time.time()
    while True:
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            return f
        except OSError:
            if time.time() - t0 > espera_max_s:
                f.close()
                raise ErrorMT5(f"{tester.name} lleva más de {espera_max_s // 60} min ocupado por otro proceso")
            time.sleep(5)


def ejecutar(tester: Path, ini: Path, timeout_s: int) -> float:
    cerrojo = _cerrojo(tester)
    try:
        return _ejecutar(tester, ini, timeout_s)
    finally:
        try:
            import msvcrt
            cerrojo.seek(0)
            msvcrt.locking(cerrojo.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        cerrojo.close()


def _ejecutar(tester: Path, ini: Path, timeout_s: int) -> float:
    for _ in range(12):  # un terminal que se está cerrando tarda unos segundos en soltar la copia
        if not terminal_abierto(tester):
            break
        time.sleep(5)
    if terminal_abierto(tester):
        raise ErrorMT5(f"{tester.name} ya está abierto: el tester por CLI necesita el terminal cerrado")
    t0 = time.time()
    proc = subprocess.Popen([str(tester / "terminal64.exe"), "/portable", f"/config:{ini}"], cwd=str(tester))
    vistos: set[int] = set()
    try:
        while proc.poll() is None:
            _aplicar_limites(tester, vistos)  # los agentes nacen al empezar la prueba: se revisa cada segundo
            if time.time() - t0 > timeout_s:
                proc.terminate()
                raise ErrorMT5(f"{tester.name}: el tester superó {timeout_s} s")
            time.sleep(1)
    finally:
        if proc.poll() is None:
            proc.kill()
    return time.time() - t0


# ------------------------------------------------------------------ lectura de informes
_ETIQUETAS = {
    "neto": ("Beneficio Neto", "Total Net Profit"),
    "pf": ("Factor de Beneficio", "Profit Factor"),
    "sharpe": ("Ratio de Sharpe", "Sharpe Ratio"),
    "ops": ("Total de operaciones ejecutadas", "Total Trades"),
    "dd_equity_pct": ("Reducción relativa de la equidad", "Equity Drawdown Relative"),
    "calidad_pct": ("Calidad del historial", "History Quality"),
}


def _num(texto: str | None) -> float | None:
    m = re.search(r"-?\d[\d\s]*(?:[.,]\d+)?", (texto or "").replace("\xa0", " "))
    return float(m.group(0).replace(" ", "").replace(",", ".")) if m else None


def metricas_informe(informe: Path) -> dict:
    texto = leer_texto(informe)
    celdas = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
              for c in re.findall(r"<td[^>]*>(.*?)</td>", texto, re.S)]
    pares: dict[str, str] = {}
    for i, c in enumerate(celdas[:-1]):
        if c.endswith(":") and celdas[i + 1]:
            pares.setdefault(c[:-1].strip(), celdas[i + 1])
    res = {k: _num(next((pares[e] for e in etqs if e in pares), None)) for k, etqs in _ETIQUETAS.items()}
    if res["ops"] is not None:
        res["ops"] = int(res["ops"])
    return res


def operaciones(informe: Path) -> dict | None:
    """Tabla de transacciones (deals) del .htm del tester.

    Devuelve {"curva": [[fecha, balance], ...], "trades": [{"fecha", "simbolo", "volumen", "resultado"}, ...]}
    donde resultado = beneficio + swap + comisiones de entrada y salida de cada cierre."""
    if not informe or not Path(informe).exists():
        return None
    texto = leer_texto(Path(informe))
    i = max(texto.find(">Transacciones<"), texto.find(">Deals<"))
    if i < 0:
        return None
    curva, trades = [], []
    comision_entrada: dict[str, float] = {}
    for f in re.findall(r"<tr[^>]*>(.*?)</tr>", texto[i:], re.S):
        c = [html.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", f, re.S)]
        if len(c) < 12 or not re.match(r"\d{4}\.\d\d\.\d\d", c[0]):
            continue
        balance = _num(c[11])
        if balance is None:
            continue
        fecha, simbolo, tipo, direccion = c[0][:16].replace(".", "-"), c[2], c[3], c[4]
        comision, swap, beneficio = _num(c[8]) or 0.0, _num(c[9]) or 0.0, _num(c[10]) or 0.0
        curva.append([fecha, round(balance, 2)])
        if tipo in ("buy", "sell"):
            if direccion == "in":
                comision_entrada[simbolo] = comision_entrada.get(simbolo, 0.0) + comision
            elif direccion in ("out", "in/out", "out by"):
                trades.append({"fecha": fecha, "simbolo": simbolo, "volumen": _num(c[5]) or 0.0,
                               "resultado": round(beneficio + swap + comision + comision_entrada.pop(simbolo, 0.0), 2)})
    return {"curva": curva, "trades": trades}


# columnas del .xml de optimización (inglés / español), por contenido del encabezado
_COLS_OPT = [
    ("pasada", ("pass", "pasada")),
    ("pf", ("profit factor", "factor de beneficio")),
    ("sharpe", ("sharpe",)),
    ("dd_equity_pct", ("equity dd", "dd %", "reducción", "drawdown")),
    ("ops", ("trades", "operaciones", "transacciones")),
    ("esperado", ("expected payoff", "beneficio esperado", "rentabilidad esperada")),
    ("recuperacion", ("recovery", "recuperación")),
    ("resultado", ("result", "resultado")),
    ("neto", ("profit", "beneficio", "ganancia")),
]


def leer_optimizacion(xml: Path, parametros: list[str]) -> list[dict]:
    """Lee el informe de optimización (XML de Excel 2003) y devuelve una lista de pasadas."""
    ns = {"ss": "urn:schemas-microsoft-com:office:spreadsheet"}
    raiz = ET.fromstring(leer_texto(xml).encode("utf-8"))
    filas = []
    for fila in raiz.iterfind(".//ss:Row", ns):
        filas.append([(c.findtext("ss:Data", default="", namespaces=ns) or "").strip()
                      for c in fila.iterfind("ss:Cell", ns)])
    if not filas:
        return []
    cab = filas[0]
    asignadas: dict[int, str] = {}
    for i, h in enumerate(cab):
        if h in parametros:
            asignadas[i] = "param:" + h
            continue
        hl = h.lower()
        for clave, pistas in _COLS_OPT:
            if clave not in asignadas.values() and any(p in hl for p in pistas):
                asignadas[i] = clave
                break
    pasadas = []
    for f in filas[1:]:
        d: dict = {"params": {}}
        for i, v in enumerate(f):
            k = asignadas.get(i)
            if not k:
                continue
            if k.startswith("param:"):
                d["params"][k[6:]] = _num(v) if _num(v) is not None else v
            else:
                d[k] = _num(v)
        if d.get("ops") is not None:
            d["ops"] = int(d["ops"])
        if d.get("pasada") is not None:
            d["pasada"] = int(d["pasada"])
        pasadas.append(d)
    return pasadas
