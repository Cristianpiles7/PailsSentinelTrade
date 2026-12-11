"""
Pruebas del repetidor del backtest de LLM (PST_LLM/repetidor, F1 del replanteo, 2026-12-11).

Ejecutar desde la raiz del repo:  python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

RAIZ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(RAIZ, "PST_LLM", "repetidor"))
sys.path.insert(0, os.path.join(RAIZ, "PST_LLM"))

import anonimizar as anon          # noqa: E402
import backtest_llm as rp       # noqa: E402
from mt5_falso import DTYPE, MT5Falso, agrupar   # noqa: E402

T0 = 1_700_000_000 - 1_700_000_000 % 86400      # medianoche del broker
TFS = ["M5", "M15", "H1"]


def m1_sintetico(dias=16, semilla=1, precio=18000.0):
    rnd = np.random.default_rng(semilla)
    n = dias * 1440
    c = precio + np.cumsum(rnd.normal(0, 3, n))
    o = np.r_[precio, c[:-1]]
    h = np.maximum(o, c) + rnd.random(n) * 2
    lo = np.minimum(o, c) - rnd.random(n) * 2
    out = np.zeros(n, dtype=DTYPE)
    out["time"] = T0 + 60 * np.arange(n)
    out["open"], out["high"], out["low"], out["close"] = o, h, lo, c
    out["tick_volume"] = 10
    out["spread"] = 150
    return out


INFO = {"digits": 2, "point": 0.01}


class Mt5Falso(unittest.TestCase):
    def setUp(self):
        self.m1 = m1_sintetico()
        self.f = MT5Falso({"US100.cash": (self.m1, INFO)})

    def test_vela_en_formacion_y_cerradas(self):
        t = T0 + 5 * 86400 + 7 * 60 + 30            # 2 M1 terminadas dentro de la vela M5 en curso
        self.f.reloj(t)
        r = self.f.copy_rates_from_pos("US100.cash", self.f.TIMEFRAME_M5, 0, 10)
        inicio = t - t % 300
        self.assertEqual(r["time"][-1], inicio)
        dentro = self.m1[(self.m1["time"] >= inicio) & (self.m1["time"] + 60 <= t)]
        self.assertEqual(len(dentro), 2)
        self.assertAlmostEqual(r["close"][-1], dentro["close"][-1])
        self.assertAlmostEqual(r["high"][-1], dentro["high"].max())
        completas, _ = agrupar(self.m1, 300)
        k = np.searchsorted(completas["time"], inicio)
        np.testing.assert_allclose(r["close"][:-1], completas["close"][k - 9:k])

    def test_cambio_de_vela_da_vela_plana(self):
        t = T0 + 5 * 86400 + 10 * 60
        self.f.reloj(t)
        r = self.f.copy_rates_from_pos("US100.cash", self.f.TIMEFRAME_M5, 0, 3)
        ultimo = self.m1[self.m1["time"] + 60 <= t][-1]
        self.assertEqual(r["open"][-1], r["close"][-1])
        self.assertAlmostEqual(r["close"][-1], ultimo["close"])

    def test_tick(self):
        t = T0 + 86400 + 3600
        self.f.reloj(t)
        tick = self.f.symbol_info_tick("US100.cash")
        self.assertAlmostEqual(tick.ask - tick.bid, 1.5)

    def test_sin_mirar_el_futuro(self):
        """El estado en t no cambia si se borran las velas posteriores a t."""
        t = T0 + 15 * 86400 + 13 * 3600 + 30
        e1 = rp.estado_en(self.f, "US100.cash", t, "M5", TFS)[0]
        corto = MT5Falso({"US100.cash": (self.m1[self.m1["time"] < t - 60], INFO)})
        e2 = rp.estado_en(corto, "US100.cash", t, "M5", TFS)[0]
        self.assertEqual(e1["timeframes"], e2["timeframes"])
        self.assertTrue(rp.fiel(rp.comparar(e1, e2)))

    def test_instante_de_estado_reproduce_el_mismo_estado(self):
        t = T0 + 15 * 86400 + 13 * 3600 + 30
        e = rp.estado_en(self.f, "US100.cash", t, "M5", TFS)[0]
        t2 = rp.instante_de_estado(e, "2023-11-26 15:00:00")
        e2 = rp.estado_en(self.f, "US100.cash", t2, "M5", TFS)[0]
        self.assertEqual(e["timeframes"]["M5"]["candles_ohlc"], e2["timeframes"]["M5"]["candles_ohlc"])


class Anonimizar(unittest.TestCase):
    def setUp(self):
        f = MT5Falso({"US100.cash": (m1_sintetico(), INFO)})
        self.e = rp.estado_en(f, "US100.cash", T0 + 15 * 86400 + 13 * 3600 + 30, "M5", TFS)[0]

    def test_quita_nombre_fecha_y_escala_precios(self):
        a, k = anon.anonimizar(self.e)
        self.assertEqual(a["symbol"], "ACTIVO_A")
        self.assertNotIn("US100", str(a))
        self.assertRegex(a["timeframes"]["M5"]["closed_at"], r"^\d{2}:\d{2}$")
        self.assertAlmostEqual(a["timeframes"]["M5"]["candles_ohlc"][-1][3], 1000.0, places=1)
        for tf in TFS:
            self.assertEqual(a["timeframes"][tf]["niveles"]["dist_maximo_20_atr"],
                             self.e["timeframes"][tf]["niveles"]["dist_maximo_20_atr"])
            self.assertEqual(a["timeframes"][tf]["ind"]["rsi"], self.e["timeframes"][tf]["ind"]["rsi"])
        self.assertEqual(self.e["symbol"], "US100.cash")             # el original no se toca

    def test_sin_hora_y_deshacer(self):
        a, k = anon.anonimizar(self.e, sin_hora=True)
        self.assertEqual(a["timeframes"]["M5"]["closed_at"], "")
        r = anon.desanonimizar_respuesta({"action": "hold", "orden": {"price": 1000.0, "invalidacion": 990.0}}, k)
        self.assertAlmostEqual(r["orden"]["price"], 1000.0 / k)

    def test_limpiar_prompt(self):
        self.assertEqual(anon.limpiar_prompt("En US100 y us100.cash", "US100.cash"), "En ACTIVO_A y ACTIVO_A")


class ConCache(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        d = Path(self.dir.name)
        self.p = [mock.patch.object(rp, "DIR", d), mock.patch.object(rp, "CACHE_DB", d / "c.db"),
                  mock.patch.object(rp, "REPS_DB", d / "r.db")]
        for p in self.p:
            p.start()
        self.llamadas = 0

    def tearDown(self):
        for p in self.p:
            p.stop()
        self.dir.cleanup()

    def falso_llm(self, entrada, prompt, schema, modelo, esfuerzo):
        self.llamadas += 1
        if "options" in entrada:
            return {"instrumento": entrada["options"][0], "anio": 2020, "mes": 1, "confianza": 0.1}, {"cost_usd": 0.001}
        return {"action": "hold", "confidence": 0.3, "reason": "prueba"}, {"cost_usd": 0.001}

    def test_cache_no_repite_llamadas(self):
        r1 = rp.preguntar({"a": 1}, "p", {}, rep=0, llamar=self.falso_llm)
        r2 = rp.preguntar({"a": 1}, "p", {}, rep=0, llamar=self.falso_llm)
        r3 = rp.preguntar({"a": 1}, "p", {}, rep=1, llamar=self.falso_llm)
        self.assertEqual((r1[2], r2[2], r3[2]), (False, True, False))
        self.assertEqual(self.llamadas, 2)

    def test_repetir_y_memoria(self):
        f = MT5Falso({"US100.cash": (m1_sintetico(), INFO), "USDJPY": (m1_sintetico(semilla=2, precio=150), INFO)})
        desde = T0 + 15 * 86400 + 13 * 3600
        with mock.patch.object(rp.lt, "TF_ANALISIS_DEFECTO", TFS):
            res = rp.repetir("US100.cash", desde, desde + 3600, reps=2, criterio="Regla de prueba para US100",
                             sin_filtro=True, max_llamadas=50, llamar=self.falso_llm, falso=f, comprobar_cuota=False,
                             log=lambda *_: None)
            self.assertEqual(res["instantes"], 12)
            self.assertEqual(res["llamadas"], 24)
            res2 = rp.repetir("US100.cash", desde, desde + 3600, reps=2, criterio="Regla de prueba para US100",
                              sin_filtro=True, max_llamadas=50, llamar=self.falso_llm, falso=f, comprobar_cuota=False,
                              log=lambda *_: None)
            self.assertEqual((res2["llamadas"], res2["de_cache"]), (0, 24))
            inf = rp.memoria(["US100.cash", "USDJPY"], n=10, llamar=self.falso_llm, falso=f, log=lambda *_: None)
        self.assertEqual(inf["instrumento"]["n"], 10)
        self.assertFalse(inf["mes"]["recuerda"])

    def test_p_binomial(self):
        self.assertAlmostEqual(rp.p_binomial(0, 10, 0.5), 1.0)
        self.assertLess(rp.p_binomial(10, 10, 0.5), 0.001)


class Descartes(unittest.TestCase):
    def test_sin_velas_recientes_o_historia_corta(self):
        m1 = m1_sintetico()
        f = MT5Falso({"US100.cash": (m1, INFO)})
        despues = int(m1["time"][-1]) + 3 * 3600                    # fuera de los datos
        self.assertIsNone(rp.estado_en(f, "US100.cash", despues, "M5", TFS))
        pronto = T0 + 2 * 86400 + 30                                  # menos de 320 velas H1
        self.assertIsNone(rp.estado_en(f, "US100.cash", pronto, "M5", TFS))


if __name__ == "__main__":
    unittest.main()
