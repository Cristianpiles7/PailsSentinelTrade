"""
Pruebas del filtro de rupturas del scalping (2026-12-11): solo a favor de la tendencia de M15 y H1.

Ejecutar desde la raiz del repo:  python -m unittest discover -s tests -v
"""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "PST_LLM"))

import scalping as sc          # noqa: E402
import scalping_config         # noqa: E402

SUBE = np.linspace(100, 130, 120)
BAJA = np.linspace(130, 100, 120)
PLANO = np.full(120, 100.0)


class Tendencia(unittest.TestCase):
    def test_alcista_bajista_lateral(self):
        self.assertEqual(sc.tendencia_de_cierres(SUBE), "alcista")
        self.assertEqual(sc.tendencia_de_cierres(BAJA), "bajista")
        self.assertEqual(sc.tendencia_de_cierres(PLANO), "lateral")

    def test_pocas_velas(self):
        self.assertIsNone(sc.tendencia_de_cierres(SUBE[:30]))


class MotivoRuptura(unittest.TestCase):
    A_FAVOR_COMPRA = {"M15": "alcista", "H1": "alcista"}

    def test_otros_setups_no_se_tocan(self):
        self.assertIsNone(sc.motivo_ruptura("ninguna", "pullback", "buy", {}))

    def test_a_favor_deja_pasar(self):
        self.assertIsNone(sc.motivo_ruptura("a_favor", "breakout", "buy", self.A_FAVOR_COMPRA))

    def test_contra_tendencia_frena(self):
        m = sc.motivo_ruptura("a_favor", "breakout", "sell", self.A_FAVOR_COMPRA)
        self.assertIn("M15 alcista", m)
        self.assertIn("H1 alcista", m)

    def test_un_marco_lateral_frena(self):
        self.assertIsNotNone(sc.motivo_ruptura("a_favor", "breakout", "buy", {"M15": "alcista", "H1": "lateral"}))

    def test_sin_datos_frena(self):
        self.assertIn("sin datos", sc.motivo_ruptura("a_favor", "breakout", "buy", {"M15": None, "H1": "alcista"}))

    def test_ninguna_y_todas(self):
        self.assertIsNotNone(sc.motivo_ruptura("ninguna", "breakout", "buy", self.A_FAVOR_COMPRA))
        self.assertIsNone(sc.motivo_ruptura("todas", "breakout", "sell", self.A_FAVOR_COMPRA))

    def test_defectos(self):
        self.assertEqual(scalping_config.DEFECTO["rupturas"], "a_favor")
        self.assertEqual(scalping_config.DEFECTO["max_perdida_dia_r"], 2.0)



class MigracionJson(unittest.TestCase):
    def test_parada_3_pasa_a_2_una_vez(self):
        d = {"max_perdida_dia_r": 3.0}
        self.assertTrue(scalping_config.migrar(d))
        self.assertEqual(d["max_perdida_dia_r"], 2.0)
        d["max_perdida_dia_r"] = 3.0                      # puesto otra vez a mano: ya no se toca
        self.assertFalse(scalping_config.migrar(d))
        self.assertEqual(d["max_perdida_dia_r"], 3.0)

    def test_otro_valor_se_respeta(self):
        d = {"max_perdida_dia_r": 5.0}
        scalping_config.migrar(d)
        self.assertEqual(d["max_perdida_dia_r"], 5.0)


if __name__ == "__main__":
    unittest.main()
