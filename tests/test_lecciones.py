"""
Pruebas de la memoria de lecciones (fase 2).  python -m unittest tests.test_lecciones -v
"""
import os
import sqlite3
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "PST_LLM"))

import lecciones   # noqa: E402


def serie(n_malas, n_buenas, r_malas=-0.5, r_buenas=0.2, clase="indice"):
    """Operaciones alternadas en el tiempo: las de marco corto pierden, el resto gana."""
    t0 = datetime(2026, 10, 1)
    ops, i = [], 0
    for k in range(max(n_malas, n_buenas)):
        for marco, r, cupo in (("M5", r_malas, n_malas), ("M15", r_buenas, n_buenas)):
            if k < cupo:
                ops.append({"origen": "flota", "symbol": "X", "clase": clase, "lado": "buy", "marco_stop": marco,
                            "r_real": r, "abierta": t0 + timedelta(hours=i), "cerrada": None, "regimen": "H1+/H4+"})
                i += 1
    return ops


class Evaluar(unittest.TestCase):
    def test_validada_con_muestra_y_confirmada_fuera_de_muestra(self):
        estado, ev = lecciones.evaluar(serie(60, 60), "marco_corto")
        self.assertEqual(estado, "validada")
        self.assertLess(ev["oos"]["diferencia"], 0)

    def test_sospecha_si_falta_muestra(self):
        self.assertEqual(lecciones.evaluar(serie(10, 60), "marco_corto")[0], "sospecha")

    def test_sin_leccion_si_el_rasgo_no_rinde_peor(self):
        self.assertIsNone(lecciones.evaluar(serie(60, 60, r_malas=0.3), "marco_corto")[0])

    def test_sospecha_si_no_se_confirma_en_lo_reciente(self):
        ops = serie(60, 60)
        for o in ops[80:]:                       # en el tramo reciente el marco corto deja de perder
            if o["marco_stop"] == "M5":
                o["r_real"] = 0.4
        self.assertEqual(lecciones.evaluar(ops, "marco_corto")[0], "sospecha")


class Guardar(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")

    def test_ciclo_de_vida(self):
        ahora = datetime(2026, 12, 9)
        cambios = lecciones.guardar(self.con, lecciones.evaluar_todo(serie(60, 60)), ahora)
        self.assertIn(("todo", "marco_corto", None, "validada"), cambios)
        self.assertEqual(lecciones.guardar(self.con, lecciones.evaluar_todo(serie(60, 60)), ahora), [])
        # 'aplicada' la pone una persona y el recalculo no la pisa
        self.assertTrue(lecciones.marcar_aplicada(self.con, "todo", "marco_corto", experimento_id="exp-1"))
        lecciones.guardar(self.con, lecciones.evaluar_todo(serie(60, 60)), ahora)
        self.assertEqual(self.con.execute("SELECT estado FROM lecciones WHERE ambito='todo'").fetchone()[0], "aplicada")
        # si deja de cumplirse, la de clase se retira
        cambios = lecciones.guardar(self.con, [], ahora + timedelta(days=1))
        self.assertIn(("clase:indice", "marco_corto", "validada", "retirada"), cambios)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM lecciones_log").fetchone()[0], 4)

    def test_caduca_sin_reconfirmar(self):
        ahora = datetime(2026, 12, 9)
        lecciones.guardar(self.con, lecciones.evaluar_todo(serie(60, 60)), ahora)
        self.con.execute("DELETE FROM lecciones WHERE ambito!='todo'")
        cambios = lecciones.guardar(self.con, [], ahora + timedelta(days=lecciones.CADUCIDAD_DIAS + 1))
        self.assertEqual(cambios, [("todo", "marco_corto", "validada", "retirada")])
        self.assertEqual(self.con.execute("SELECT motivo FROM lecciones_log ORDER BY id DESC").fetchone()[0], "caducada")


class ParaRevisor(unittest.TestCase):
    def test_lee_todo_y_su_clase_y_no_falla_sin_fichero(self):
        import tempfile
        from pathlib import Path
        self.assertEqual(lecciones.para_revisor("indice", "/no/existe.db"),
                         {"validadas": [], "en_sospecha": [], "descartadas": []})
        with tempfile.TemporaryDirectory() as d:
            ruta = Path(d) / "l.db"
            con = sqlite3.connect(ruta)
            lecciones.guardar(con, lecciones.evaluar_todo(serie(60, 60) + serie(5, 40, clase="cripto")),
                              datetime(2026, 12, 9))
            con.close()
            r = lecciones.para_revisor("indice", ruta)
            self.assertEqual(len(r["validadas"]), 2)          # 'todo' y 'clase:indice', no la de cripto
            self.assertFalse(any("cripto" in t for t in r["validadas"] + r["en_sospecha"]))


class Actualizar(unittest.TestCase):
    def test_no_lanza_si_la_bbdd_no_existe(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(lecciones.actualizar(db=Path(d) / "no.db", salida=Path(d) / "l.db"))


if __name__ == "__main__":
    unittest.main()
