"""
Pruebas del marcador de los agentes LLM frente a la entrada tonta (PST_LLM/marcador.py, 2026-12-11).

Ejecutar desde la raiz del repo:  python -m unittest discover -s tests -v
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "PST_LLM"))

import marcador as mc   # noqa: E402
import registro         # noqa: E402


class Simulacion(unittest.TestCase):
    def test_lado_tonto(self):
        self.assertEqual(mc.lado_tonto(101, 100), "buy")
        self.assertEqual(mc.lado_tonto(99, 100), "sell")
        self.assertEqual(mc.lado_tonto(100, 100), "buy")

    def test_objetivo(self):
        velas = [(101, 99.5, 100.5), (102.1, 100.4, 102)]
        self.assertEqual(mc.simular_r(velas, "buy", 100, 1, 2), 2.0)

    def test_stop_gana_si_la_vela_toca_los_dos(self):
        self.assertEqual(mc.simular_r([(103, 98, 100)], "buy", 100, 1, 2), -1.0)

    def test_venta_y_coste(self):
        self.assertEqual(mc.simular_r([(100.5, 97.9, 98)], "sell", 100, 1, 2, coste_r=0.1), 1.9)

    def test_sin_toque_cierra_al_ultimo_cierre(self):
        self.assertEqual(mc.simular_r([(100.6, 99.6, 100.5)], "buy", 100, 1, 2), 0.5)

    def test_sin_datos(self):
        self.assertIsNone(mc.simular_r([], "buy", 100, 1, 2))
        self.assertIsNone(mc.simular_r([(1, 1, 1)], "buy", 100, 0, 2))


class Agregar(unittest.TestCase):
    def test_ventaja_solo_con_tonta(self):
        filas = [{"agente": "A", "r_real": 1.0, "r_tonta": -1.0},
                 {"agente": "A", "r_real": -1.0, "r_tonta": None},
                 {"agente": "B", "r_real": -1.0, "r_tonta": 2.0}]
        out = {f["clave"]: f for f in mc.agregar(filas, "agente")}
        self.assertEqual(out["A"]["n"], 2)
        self.assertEqual(out["A"]["r_total"], 0.0)
        self.assertEqual(out["A"]["aciertos_pct"], 50.0)
        self.assertEqual(out["A"]["n_tonta"], 1)
        self.assertEqual(out["A"]["ventaja_r"], 2.0)
        self.assertEqual(out["B"]["ventaja_r"], -3.0)
        self.assertEqual(mc.agregar(filas, "agente")[0]["clave"], "B")   # de peor a mejor


def _rates(filas):
    dt = np.dtype([("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8")])
    return np.array(filas, dtype=dt)


class ConBBDD(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.central = Path(self.dir.name) / "central.db"
        self.scalp = Path(self.dir.name) / "llm_scalping.db"
        con = sqlite3.connect(self.scalp)
        con.execute("""CREATE TABLE operaciones (id INTEGER PRIMARY KEY, symbol TEXT, modo TEXT, lado TEXT, abierta TEXT,
            epoch_abre INTEGER, precio REAL, sl REAL, tp REAL, dist REAL, cerrada TEXT, r_real REAL, coste_r REAL, setup TEXT)""")
        con.execute("INSERT INTO operaciones VALUES (1,'US100.cash','sim','sell','2099-01-01 15:30:00',86400*10+3600,"
                    "100,101,98,1,'2099-01-01 15:35:00',-1.0,0.05,'breakout')")
        con.commit()
        con.close()
        self.parches = [mock.patch.object(registro, "_db_central_path", return_value=self.central),
                        mock.patch.object(mc, "DB_SCALPING", self.scalp)]
        for p in self.parches:
            p.start()

    def tearDown(self):
        for p in self.parches:
            p.stop()
        self.dir.cleanup()

    def test_marcador_y_entrada_tonta(self):
        m = mc.marcador(dias=30, por="setup")
        self.assertEqual(m["operaciones"], 1)
        self.assertEqual(m["filas"][0]["clave"], "scalping breakout")
        self.assertIsNone(m["filas"][0]["ventaja_r"])

        e = 86400 * 10 + 3600
        dia = _rates([(86400 * 10, 99, 99, 99, 99), (e, 100, 100, 100, 100)])     # el dia abrio en 99: tonta compra
        despues = _rates([(e + 60, 100, 102.2, 99.9, 102)])                         # toca el objetivo de 2 R
        fake = SimpleNamespace(TIMEFRAME_M1=1,
                               copy_rates_range=lambda s, tf, a, b: dia if b <= e else despues)
        self.assertEqual(mc.actualizar(fake, lote=10), 1)
        m = mc.marcador(dias=30, por="agente")
        fila = m["filas"][0]
        self.assertEqual(fila["r_medio_tonta"], 1.95)        # 2 R menos 0,05 de coste
        self.assertEqual(fila["ventaja_r"], -2.95)
        self.assertEqual(mc.actualizar(fake, lote=10), 0)    # ya calculada

    def test_por_no_valido(self):
        with self.assertRaises(ValueError):
            mc.marcador(por="luna")


if __name__ == "__main__":
    unittest.main()
