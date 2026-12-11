"""
Pruebas de PST_LLM/repetidor/simular_flota.py (E3 del backtest de LLM, 2026-12-11).

Ejecutar desde la raiz del repo:  python -m unittest discover -s tests -v
"""
import json
import os
import sys
import unittest
from unittest import mock

import numpy as np

RAIZ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(RAIZ, "PST_LLM", "repetidor"))
sys.path.insert(0, os.path.join(RAIZ, "PST_LLM"))

import simular_flota as sf                      # noqa: E402
from mt5_falso import DTYPE                      # noqa: E402

T0 = 1_700_000_000 - 1_700_000_000 % 86400


def m1_rampa(n=600, paso=1.0, precio=1000.0, spread=0):
    """Velas M1 que suben 'paso' por minuto, con mecha de 0,5."""
    c = precio + paso * np.arange(1, n + 1)
    o = c - paso
    out = np.zeros(n, dtype=DTYPE)
    out["time"] = T0 + 60 * np.arange(n)
    out["open"], out["close"] = o, c
    out["high"] = np.maximum(o, c) + 0.5
    out["low"] = np.minimum(o, c) - 0.5
    out["spread"] = spread
    return out


class Seguir(unittest.TestCase):
    def test_compra_toca_objetivo(self):
        m1 = m1_rampa()
        r, fin = sf.seguir(m1, T0, "buy", 1000.0, 10.0, 2.0, 24, 0.01)
        self.assertEqual(r, 2.0)
        self.assertLess(fin, T0 + 30 * 60)

    def test_venta_toca_stop(self):
        m1 = m1_rampa()
        r, _ = sf.seguir(m1, T0, "sell", 1000.0, 10.0, 2.0, 24, 0.01)
        self.assertEqual(r, -1.0)

    def test_spread_adelanta_el_stop_de_la_venta(self):
        sin = sf.seguir(m1_rampa(), T0, "sell", 1000.0, 10.0, 2.0, 24, 0.01)[1]
        con = sf.seguir(m1_rampa(spread=500), T0, "sell", 1000.0, 10.0, 2.0, 24, 0.01)[1]
        self.assertLess(con, sin)

    def test_cierre_por_tiempo(self):
        m1 = m1_rampa(paso=0.0)
        r, fin = sf.seguir(m1, T0, "buy", 1000.0, 10.0, 2.0, 1, 0.01)
        self.assertEqual(r, 0.0)
        self.assertEqual(fin, T0 + 3600)


class Mayoria(unittest.TestCase):
    def test_voto_y_empate(self):
        filas = [(1, json.dumps({"action": "buy", "tp_r": 2})), (1, json.dumps({"action": "buy"})),
                 (1, json.dumps({"action": "hold"})),
                 (2, json.dumps({"action": "buy"})), (2, json.dumps({"action": "sell"}))]
        d = sf.mayoria(filas)
        self.assertEqual(d[1]["action"], "buy")
        self.assertEqual(d[1]["tp_r"], 2)
        self.assertEqual(d[2]["action"], "hold")


class Orden(unittest.TestCase):
    def test_limites_y_spread(self):
        tick = mock.Mock(ask=1000.5, bid=1000.0)
        ind = {tf: {"atr": 4.0} for tf in list(sf.lt.STOP_TFS) + ["M15"]}
        o, motivo = sf.orden({"action": "buy", "sl_atr_mult": 99, "tp_r": 99}, ind, tick, "US100.cash")
        self.assertIsNone(motivo)
        lado, precio, dist, tp_r = o
        self.assertEqual((lado, precio), ("buy", 1000.5))
        self.assertEqual(tp_r, sf.lt.TP_R[1])
        self.assertGreaterEqual(dist, 4.0 * sf.lt.SL_MULT[1] - 1e-9)
        tick = mock.Mock(ask=1100.0, bid=1000.0)
        self.assertEqual(sf.orden({"action": "sell"}, ind, tick, "US100.cash"), (None, "spread"))


class Simular(unittest.TestCase):
    def test_una_posicion_a_la_vez_y_comparacion(self):
        m1 = m1_rampa(n=2000)
        falso = mock.Mock()
        falso.s = {"X": mock.Mock(m1=m1, info={"point": 0.01})}
        falso.symbol_info_tick.side_effect = lambda s: mock.Mock(ask=1000.0, bid=1000.0)
        ind = {tf: {"atr": 5.0} for tf in list(sf.lt.STOP_TFS) + ["M15"]}
        decisiones = {T0 + 60: {"action": "buy", "tp_r": 2}, T0 + 120: {"action": "buy"},
                      T0 + 300 * 60: {"action": "hold", "orden": {"tipo": "limit"}}}
        with mock.patch.object(sf.bt, "estado_en", return_value=({}, ind)):
            res = sf.simular("X", decisiones, falso, max_horas=24, semillas=20)
        self.assertEqual(res["operaciones"], 1)          # la segunda llega con la primera abierta
        self.assertEqual(res["ordenes_pendientes_no_simuladas"], 1)
        self.assertGreater(res["r_total"], 0)
        self.assertIn("percentil_frente_al_azar", res)


if __name__ == "__main__":
    unittest.main()
