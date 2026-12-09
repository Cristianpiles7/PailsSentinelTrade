"""
Pruebas de la taxonomia de errores y del diario unico (plan "IA que aprende de sus errores", fase 1).

Ejecutar desde la raiz del repo:  python -m unittest tests.test_diario_errores -v
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "PST_LLM"))

import diario    # noqa: E402
import errores   # noqa: E402


def op(**k):
    base = {"origen": "flota", "symbol": "US100.cash", "lado": "buy", "r_real": -1.0, "coste_r": 0.05,
            "marco_stop": "M15", "regimen": "H1+/H4+", "mae_r": -1.0, "mfe_r": 0.5, "motivo_salida": "SL"}
    base.update(k)
    return base


class Rasgos(unittest.TestCase):
    def test_coste_alto(self):
        self.assertIn("coste_alto", errores.rasgos(op(coste_r=0.2)))
        self.assertNotIn("coste_alto", errores.rasgos(op(coste_r=0.15)))

    def test_marco_corto(self):
        self.assertIn("marco_corto", errores.rasgos(op(marco_stop="m5")))
        self.assertNotIn("marco_corto", errores.rasgos(op(marco_stop="H1")))

    def test_contra_regimen_solo_si_los_dos_marcos_en_contra(self):
        self.assertTrue(errores.contra_regimen("buy", "H1-/H4-"))
        self.assertFalse(errores.contra_regimen("buy", "H1-/H4+"))
        self.assertTrue(errores.contra_regimen("sell", "H1+/H4+"))
        self.assertFalse(errores.contra_regimen("sell", "H1?/H4+"))
        self.assertFalse(errores.contra_regimen(None, None))

    def test_tras_perdida(self):
        self.assertIn("tras_perdida", errores.rasgos(op(min_desde_perdida=10)))
        self.assertNotIn("tras_perdida", errores.rasgos(op(min_desde_perdida=45)))


class Desenlaces(unittest.TestCase):
    def test_ganadora_no_tiene_desenlace(self):
        self.assertEqual(errores.desenlaces(op(r_real=1.2)), set())

    def test_ganancia_devuelta(self):
        self.assertIn("ganancia_devuelta", errores.desenlaces(op(mfe_r=1.3)))

    def test_nunca_a_favor_solo_con_stop(self):
        self.assertIn("nunca_a_favor", errores.desenlaces(op(mfe_r=0.1)))
        self.assertNotIn("nunca_a_favor", errores.desenlaces(op(mfe_r=0.1, motivo_salida="revisor", mae_r=-0.5)))

    def test_cerrada_antes_del_stop(self):
        self.assertIn("cerrada_antes_del_stop", errores.desenlaces(op(motivo_salida="revisor", mae_r=-0.6)))

    def test_otro_si_no_encaja(self):
        self.assertEqual(errores.etiquetar(op()), {"otro"})


class Agregados(unittest.TestCase):
    def test_comparar_rasgo(self):
        ops = [op(coste_r=0.3, r_real=-1.0), op(coste_r=0.3, r_real=-0.5), op(coste_r=0.01, r_real=1.0)]
        c = errores.comparar_rasgo(ops, "coste_alto")
        self.assertEqual((c["n_con"], c["r_con"], c["n_sin"], c["r_sin"]), (2, -0.75, 1, 1.0))
        self.assertEqual(c["diferencia"], -1.75)

    def test_coste_por_etiqueta(self):
        ops = [op(coste_r=0.3, r_real=-1.0), op(r_real=-1.0), op(r_real=2.0)]
        filas = {f["etiqueta"]: f for f in errores.coste_por_etiqueta(ops)}
        self.assertEqual(filas["coste_alto"]["n"], 1)
        self.assertEqual(filas["coste_alto"]["pct_perdida"], 50.0)
        self.assertEqual(filas["otro"]["n"], 1)


class Diario(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.db = d / "pst_trading.db"
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE llm_operaciones (ticket INTEGER, symbol TEXT, clase TEXT, lado TEXT, abierta TEXT,"
                    " marco_stop TEXT, coste_r REAL, r_real REAL, neto REAL, mae_r REAL, mfe_r REAL,"
                    " motivo_salida TEXT, regimen_h1_h4 TEXT, minutos INTEGER, fuente TEXT)")
        con.executemany("INSERT INTO llm_operaciones VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            (1, "GER40.cash", "indice", "buy", "2026-11-02 10:00:00", "M15", 0.05, -1.0, -50, -1.0, 0.1, "SL",
             "H1-/H4-", 30, "mt5"),
            (2, "GER40.cash", "indice", "buy", "2026-11-02 10:40:00", "M15", 0.05, 2.0, 100, -0.2, 2.1, "TP",
             "H1+/H4+", 60, "mt5"),
            (3, "GER40.cash", "indice", "sell", "2026-10-01 10:00:00", "M15", 0.05, 1.0, 50, None, None, None,
             None, None, "trades"),
        ])
        con.execute("CREATE TABLE trades (ticket INTEGER, time_out TEXT)")
        con.execute("INSERT INTO trades VALUES (3, '2026-10-01 11:00:00')")
        con.execute("INSERT INTO llm_operaciones VALUES (4,'GER40.cash','indice','buy','2026-11-05 09:00:00','M15',"
                    "NULL,-1.0,-50,NULL,NULL,NULL,'H1+/H4+',NULL,'trades')")
        con.execute("INSERT INTO trades VALUES (4, '2026-11-05 09:30:00')")
        con.commit()
        con.close()
        self.datos = d / "data"
        self.datos.mkdir()
        con = sqlite3.connect(self.datos / "llm_scalping.db")
        con.execute("CREATE TABLE operaciones (id INTEGER, symbol TEXT, modo TEXT, lado TEXT, abierta TEXT,"
                    " ticket INTEGER, cerrada TEXT, motivo_cierre TEXT, r_real REAL, coste_r REAL)")
        con.execute("INSERT INTO operaciones VALUES (1,'US30.cash','sim','sell','2026-11-03 15:00:00',NULL,"
                    "'2026-11-03 15:05:00','SL',-1.0,0.2)")
        con.commit()
        con.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_lee_solo_desde_la_fecha_y_no_escribe(self):
        antes = os.path.getmtime(self.db)
        ops = diario.leer_flota(self.db, "2026-10-30")
        self.assertEqual([o["id"] for o in ops], [1, 2, 4])
        self.assertEqual(ops[2]["cerrada"], datetime(2026, 11, 5, 9, 30))
        self.assertEqual(ops[0]["cerrada"], datetime(2026, 11, 2, 10, 30))
        self.assertEqual(os.path.getmtime(self.db), antes)

    def test_tras_perdida_y_informe(self):
        ops = diario.leer_flota(self.db, "2026-10-30") + diario.leer_scalping(self.datos, "2026-10-30")
        txt = diario.informe(ops, "2026-10-30")
        self.assertEqual(ops[1]["min_desde_perdida"], 10.0)
        self.assertIn("scalping-sim", txt)
        self.assertIn("contra_regimen", txt)
        self.assertIn("nunca_a_favor", txt)


class RegimenOrdenPendiente(unittest.TestCase):
    """La orden pendiente disparada se anota sin estado: el regimen sale de la llamada que la puso."""

    def test_toma_el_estado_de_la_llamada_anterior(self):
        import json
        import operaciones
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "llm_trader_X.db"
            con = sqlite3.connect(db)
            con.execute("CREATE TABLE decisions (id INTEGER PRIMARY KEY, ts TEXT, symbol TEXT, action TEXT, "
                        "sl_mult REAL, tp_r REAL, horizonte TEXT, prompt_version TEXT, ticket INTEGER, "
                        "exec_result TEXT, state_json TEXT, executed INTEGER, llm_called INTEGER)")
            estado = {"timeframes": {"H1": {"candles_ohlc": [[1, 2, 0, 1.5]], "ind": {"ema200": 1.0}},
                                     "H4": {"candles_ohlc": [[1, 2, 0, 0.5]], "ind": {"ema200": 1.0}}}}
            con.execute("INSERT INTO decisions VALUES (1,'2026-11-27 10:00:00','GER40.cash','buy',1.5,2,'M15',"
                        "'v',NULL,'orden puesta',?,0,1)", (json.dumps(estado),))
            con.execute("INSERT INTO decisions VALUES (2,'2026-11-27 10:20:00','GER40.cash','buy',1.5,2,'M15',"
                        "'v',777,'disparada',NULL,1,1)")
            con.commit()
            con.close()
            filas = operaciones._decisiones(db)
            self.assertEqual(operaciones.regimen(filas[0]["state_json"]), "H1+/H4-")


if __name__ == "__main__":
    unittest.main()
