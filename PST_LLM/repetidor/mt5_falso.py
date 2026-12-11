"""
MT5 falso para el repetidor: responde como MetaTrader5 pero con velas M1 guardadas y un reloj que se mueve a mano.
Asi el estado del agente se construye con el MISMO codigo que en vivo (llm_trader.snapshot, scalping.snapshot) y no
con una copia que se desvie.

Semantica que imita (la que usa el codigo de los agentes):
  * copy_rates_from_pos(sym, tf, start, n): velas de la mas antigua a la mas reciente; la ultima es la que se esta
    formando en el instante del reloj. start=1 la quita.
  * La vela en formacion se construye con las M1 ya terminadas dentro de ella. Si aun no hay ninguna (justo en el
    cambio de vela), es una vela plana en el ultimo cierre: es lo que ve el agente unos segundos despues del cierre.
  * symbol_info_tick: bid = ultimo cierre M1 terminado; ask = bid + spread de esa vela.
  * Horas: epoch con la hora de pared del broker, como MT5. D1 y H4 se alinean a la medianoche del broker.
  * Sin posiciones ni historial de operaciones: el repetidor decide sin cartera (ver repetidor.py).
"""
from types import SimpleNamespace

import numpy as np

SEGUNDOS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400}
DTYPE = np.dtype([("time", "<i8"), ("open", "<f8"), ("high", "<f8"), ("low", "<f8"), ("close", "<f8"),
                  ("tick_volume", "<i8"), ("spread", "<i4"), ("real_volume", "<i8")])


def agrupar(m1, seg):
    """Velas de `seg` segundos a partir de M1 (todas, la ultima puede estar incompleta). Devuelve (velas, ultimo_m1)
    donde ultimo_m1[i] es la hora de la ultima M1 que entro en la vela i."""
    if seg == 60:
        return m1.copy(), m1["time"].copy()
    inicio = m1["time"] - m1["time"] % seg
    cortes = np.flatnonzero(np.diff(inicio)) + 1
    idx = np.r_[0, cortes]
    fin = np.r_[cortes, len(m1)] - 1
    out = np.empty(len(idx), dtype=DTYPE)
    out["time"] = inicio[idx]
    out["open"] = m1["open"][idx]
    out["high"] = np.maximum.reduceat(m1["high"], idx)
    out["low"] = np.minimum.reduceat(m1["low"], idx)
    out["close"] = m1["close"][fin]
    out["tick_volume"] = np.add.reduceat(m1["tick_volume"], idx)
    out["spread"] = m1["spread"][fin]
    out["real_volume"] = np.add.reduceat(m1["real_volume"], idx)
    return out, m1["time"][fin]


class Simbolo:
    def __init__(self, nombre, m1, info):
        m1 = np.sort(np.asarray(m1, dtype=DTYPE), order="time")
        self.nombre, self.m1, self.info = nombre, m1, info
        self.marcos = {seg: agrupar(m1, seg) for seg in SEGUNDOS.values()}

    def velas(self, seg, t):
        """Velas del marco hasta el instante t, con la vela en formacion al final."""
        velas, ultimo = self.marcos[seg]
        k = np.searchsorted(self.m1["time"], t - 60, side="right")      # M1 terminadas: time + 60 <= t
        if k == 0:
            return velas[:0]
        ultimo_m1 = self.m1["time"][k - 1]
        inicio_actual = t - t % seg
        j = np.searchsorted(velas["time"], inicio_actual, side="left")  # velas completas: empiezan antes
        completas = velas[:j]
        if seg != 60 and j < len(velas) and velas["time"][j] == inicio_actual and ultimo_m1 >= inicio_actual:
            dentro = self.m1[np.searchsorted(self.m1["time"], inicio_actual):k]
            actual = np.zeros(1, dtype=DTYPE)
            actual["time"] = inicio_actual
            actual["open"], actual["close"] = dentro["open"][0], dentro["close"][-1]
            actual["high"], actual["low"] = dentro["high"].max(), dentro["low"].min()
            actual["tick_volume"] = dentro["tick_volume"].sum()
            actual["spread"] = dentro["spread"][-1]
        else:
            if seg == 60:
                completas = self.m1[:k]
            cierre = self.m1["close"][k - 1]
            actual = np.zeros(1, dtype=DTYPE)
            actual["time"] = inicio_actual
            actual["open"] = actual["high"] = actual["low"] = actual["close"] = cierre
            actual["spread"] = self.m1["spread"][k - 1]
        return np.concatenate([completas, actual])


class MT5Falso:
    def __init__(self, simbolos, equity=10000.0):
        """simbolos: {nombre: (m1, info_dict)}. info_dict: digits, point y lo que haga falta de symbol_info."""
        self.s = {n: Simbolo(n, m1, info) for n, (m1, info) in simbolos.items()}
        self.t = None
        self.equity = equity
        for tf, seg in SEGUNDOS.items():
            setattr(self, f"TIMEFRAME_{tf}", seg)

    def reloj(self, t):
        self.t = int(t)

    # --- lo que usan los agentes
    def copy_rates_from_pos(self, symbol, tf, start, n):
        if symbol not in self.s:
            return None
        v = self.s[symbol].velas(tf, self.t)
        if start:
            v = v[:len(v) - start]
        return v[-n:] if len(v) else None

    def copy_rates_range(self, symbol, tf, desde, hasta):
        if symbol not in self.s:
            return None
        v = self.s[symbol].velas(tf, min(int(hasta) + tf, self.t))
        v = v[:-1]
        return v[(v["time"] >= int(desde)) & (v["time"] <= int(hasta))]

    def symbol_info_tick(self, symbol):
        if symbol not in self.s:
            return None
        sim = self.s[symbol]
        k = np.searchsorted(sim.m1["time"], self.t - 60, side="right")
        if k == 0:
            return None
        bid = float(sim.m1["close"][k - 1])
        ask = bid + float(sim.m1["spread"][k - 1]) * sim.info["point"]
        return SimpleNamespace(time=self.t, time_msc=self.t * 1000, bid=bid, ask=ask, last=bid, volume=0)

    def symbol_info(self, symbol):
        if symbol not in self.s:
            return None
        base = {"name": symbol, "visible": True, "trade_mode": 4, "volume_min": 0.01, "volume_step": 0.01,
                "volume_max": 100.0, "trade_tick_size": self.s[symbol].info["point"], "trade_tick_value": 1.0,
                "trade_contract_size": 1.0, "filling_mode": 1}
        base.update(self.s[symbol].info)
        return SimpleNamespace(**base)

    def account_info(self):
        return SimpleNamespace(equity=self.equity, balance=self.equity, margin_free=self.equity, currency="EUR",
                               login=0, trade_mode=0)

    def positions_get(self, *a, **k):
        return ()

    def history_deals_get(self, *a, **k):
        return ()

    def history_orders_get(self, *a, **k):
        return ()

    def last_error(self):
        return (1, "MT5 falso del repetidor")
