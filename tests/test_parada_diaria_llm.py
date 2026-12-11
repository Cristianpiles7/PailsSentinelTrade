"""
Pruebas de la parada diaria de los agentes LLM en R (-2 R por agente, -4 R la flota; 2026-12-11).

Ejecutar desde la raiz del repo:  python -m unittest discover -s tests -v
"""
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "PST_LLM"))

import llm_trader as lt   # noqa: E402


def args(**k):
    base = dict(max_perdida_dia=1000000.0, max_perdida_flota_dia=1000000.0,
                max_perdida_dia_r=2.0, max_perdida_flota_dia_r=4.0)
    base.update(k)
    return SimpleNamespace(**base)


class ParadaDiaria(unittest.TestCase):
    R = 50.0   # 0,5 % de 10.000 EUR

    def test_r_en_eur_usa_balance_y_riesgo(self):
        viejo = lt.RIESGO_PCT
        try:
            lt.RIESGO_PCT = 0.5
            self.assertAlmostEqual(lt.r_en_eur(SimpleNamespace(balance=10000.0, equity=9000.0)), 50.0)
        finally:
            lt.RIESGO_PCT = viejo

    def test_dentro_de_los_topes_deja_abrir(self):
        self.assertIsNone(lt.parada_diaria(-99.0, -199.0, self.R, args()))

    def test_agente_en_menos_2r_para(self):
        m = lt.parada_diaria(-100.0, -100.0, self.R, args())
        self.assertIn("agente", m)
        self.assertIn("-2 R", m)

    def test_flota_en_menos_4r_para(self):
        m = lt.parada_diaria(0.0, -200.0, self.R, args())
        self.assertIn("flota", m)

    def test_tope_cero_desactiva(self):
        self.assertIsNone(lt.parada_diaria(-500.0, -900.0, self.R,
                                           args(max_perdida_dia_r=0, max_perdida_flota_dia_r=0)))

    def test_tope_en_eur_sigue_funcionando(self):
        m = lt.parada_diaria(-30.0, -30.0, self.R, args(max_perdida_dia=25.0))
        self.assertIn("agente", m)

    def test_sin_r_valido_no_para_por_r(self):
        self.assertIsNone(lt.parada_diaria(-500.0, -500.0, 0.0, args()))

    def test_args_sin_claves_nuevas(self):
        viejo = SimpleNamespace(max_perdida_dia=1000000.0, max_perdida_flota_dia=1000000.0)
        self.assertIsNone(lt.parada_diaria(-500.0, -500.0, self.R, viejo))


class EsquemaConfig(unittest.TestCase):
    def test_topes_en_r_editables_desde_la_app(self):
        import config_store
        self.assertEqual(config_store.rango("max_perdida_dia_r", "flota"), (0, 20))
        self.assertEqual(config_store.rango("max_perdida_flota_dia_r", "flota"), (0, 40))
        self.assertIn("max_perdida_dia_r", lt.CONFIG_CLAVES)
        self.assertIn("max_perdida_flota_dia_r", lt.CONFIG_CLAVES)


if __name__ == "__main__":
    unittest.main()
