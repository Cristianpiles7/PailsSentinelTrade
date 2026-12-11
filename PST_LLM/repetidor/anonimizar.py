"""
Anonimizacion del estado del agente para el backtest de LLM.

El modelo ha leido precios y noticias del pasado. Si ve "US100, 2024-03-12, 18.000", puede acertar porque
recuerda lo que paso, no porque sepa leer el grafico. Aqui se quita lo que delata el activo y la fecha:
  * el simbolo pasa a una etiqueta ("ACTIVO_A");
  * todos los precios se multiplican por el mismo factor para que el ultimo cierre valga ~1000. Las relaciones
    (distancias en ATR, RSI, ADX, posicion en Bollinger) no cambian;
  * de las horas se quita el dia y el mes. La hora del dia se puede quitar tambien (sin_hora=True).
El factor se devuelve para deshacer el cambio en la respuesta (precios de ordenes, invalidaciones).
"""
import copy
import re

ESCALA_OBJETIVO = 1000.0
DECIMALES = 2
CLAVES_PRECIO_IND = ("atr", "ema20", "ema50", "ema200")
CLAVES_PRECIO_NIVELES = ("maximo_20", "minimo_20", "swing_alto", "swing_bajo")
CLAVES_PRECIO_DIA = ("maximo", "minimo", "cierre")
CLAVES_PRECIO_POS = ("open_price", "sl", "tp", "price", "invalidacion")


def factor_de(estado):
    """Factor que lleva el ultimo cierre del marco del reloj a ~1000."""
    marco = estado["timeframes"][estado["call_interval"]]
    ultimo = marco["candles_ohlc"][-1][3]
    return ESCALA_OBJETIVO / ultimo if ultimo else 1.0


def _p(x, k):
    return None if x is None else round(float(x) * k, DECIMALES)


def _hora(texto, sin_hora):
    """'12-03 14:35' -> '14:35' (o '' si sin_hora)."""
    if not isinstance(texto, str):
        return texto
    m = re.search(r"(\d{2}:\d{2})", texto)
    return "" if sin_hora or not m else m.group(1)


def anonimizar(estado, etiqueta="ACTIVO_A", sin_hora=False):
    """(estado anonimo, factor). No modifica el original."""
    e = copy.deepcopy(estado)
    k = factor_de(e)
    e["symbol"] = etiqueta
    if "spread_price" in e:
        e["spread_price"] = _p(e["spread_price"], k)
    for marco in e.get("timeframes", {}).values():
        if "closed_at" in marco:
            marco["closed_at"] = _hora(marco["closed_at"], sin_hora)
        marco["candles_ohlc"] = [[_p(x, k) for x in vela] for vela in marco.get("candles_ohlc", [])]
        for c in CLAVES_PRECIO_IND:
            if c in marco.get("ind", {}):
                marco["ind"][c] = _p(marco["ind"][c], k)
        for c in CLAVES_PRECIO_NIVELES:
            if c in marco.get("niveles", {}):
                marco["niveles"][c] = _p(marco["niveles"][c], k)
    if e.get("dia_anterior"):
        for c in CLAVES_PRECIO_DIA:
            e["dia_anterior"][c] = _p(e["dia_anterior"].get(c), k)
    for clave in ("position", "pending_order"):
        if e.get(clave):
            for c in CLAVES_PRECIO_POS:
                if c in e[clave]:
                    e[clave][c] = _p(e[clave][c], k)
    for op in e.get("own_history") or []:
        if "opened" in op:
            op["opened"] = _hora(op["opened"], sin_hora)
    if e.get("cartera"):
        e["cartera"]["posiciones"] = []          # nombres de otros simbolos: delatan el universo
    return e, k


def desanonimizar_respuesta(resp, k):
    """Deshace el factor en los precios de la respuesta (orden pendiente, invalidacion)."""
    r = copy.deepcopy(resp)
    for c in ("price", "invalidacion"):
        if isinstance(r.get(c), (int, float)):
            r[c] = r[c] / k
    if isinstance(r.get("orden"), dict):
        for c in ("price", "invalidacion"):
            if isinstance(r["orden"].get(c), (int, float)):
                r["orden"][c] = r["orden"][c] / k
    if isinstance(r.get("invalidated_by"), (int, float)):
        r["invalidated_by"] = r["invalidated_by"] / k
    return r


def limpiar_prompt(texto, simbolo, etiqueta="ACTIVO_A", alias=()):
    """Quita del prompt (criterio del simbolo) el nombre del activo y sus alias."""
    nombres = {simbolo, simbolo.replace(".cash", ""), *alias}
    for n in sorted(nombres, key=len, reverse=True):
        texto = re.sub(re.escape(n), etiqueta, texto, flags=re.I)
    return texto
