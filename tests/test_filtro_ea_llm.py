"""
Pruebas de E1, el LLM como filtro de las senales de los EAs (PST_LLM/repetidor/filtro_ea.py, 2026-12-11).

Ejecutar desde la raiz del repo:  python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

RAIZ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(RAIZ, "PST_LLM", "repetidor"))
sys.path.insert(0, os.path.join(RAIZ, "PST_LLM"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import backtest_llm as bt          # noqa: E402
import filtro_ea as fe             # noqa: E402
from mt5_falso import MT5Falso     # noqa: E402
from test_repetidor_llm import INFO, T0, m1_sintetico   # noqa: E402


def fecha(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y.%m.%d %H:%M:%S")


def fila(*c):
    return "<tr>" + "".join(f"<td>{x}</td>" for x in c) + "</tr>"


def informe_htm(ruta, ops):
    """ops: [(entrada_epoch, salida_epoch, lado, resultado)]. Formato de la tabla de transacciones del tester."""
    filas, balance = [], 10000.0
    filas.append(fila(fecha(T0), 1, "", "balance", "", "", "", "", "0.00", "0.00", "10 000.00", "10 000.00", ""))
    for i, (e, s, lado, res) in enumerate(ops):
        filas.append(fila(fecha(e), 2 * i + 2, "USDJPY", lado, "in", "0.10", "150.000", 1, "-1.00", "0.00", "0.00",
                          f"{balance - 1:.2f}", ""))
        balance += res
        filas.append(fila(fecha(s), 2 * i + 3, "USDJPY", "sell" if lado == "buy" else "buy", "out", "0.10", "150.100",
                          2, "-1.00", "0.00", f"{res + 2:.2f}", f"{balance:.2f}", ""))
    html = "<html><body><table><tr><th>Transacciones</th></tr>" + "".join(filas) + "</table></body></html>"
    Path(ruta).write_bytes(html.replace("<th>Transacciones</th>", "<th>x</th><td>y</td>").replace(
        "<tr><th>x</th><td>y</td></tr>", "<tr><td>>Transacciones<</td></tr>").encode("utf-16"))


class Senales(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.htm = Path(self.dir.name) / "ea.htm"
        base = T0 + 15 * 86400 + 9 * 3600
        self.ops = [(base + i * 1800, base + i * 1800 + 900, "buy" if i % 2 else "sell", 30.0 if i % 2 else -20.0)
                    for i in range(8)]
        informe_htm(self.htm, self.ops)

    def tearDown(self):
        self.dir.cleanup()

    def test_lee_y_empareja(self):
        s = fe.senales(self.htm)
        self.assertEqual(len(s), 8)
        self.assertEqual(s[0]["lado"], "sell")
        self.assertEqual(s[0]["resultado"], -20.0)          # beneficio + comision de entrada y de salida
        self.assertEqual(s[1]["entrada"], self.ops[1][0])
        self.assertEqual(fe.r_eur(s), 20.0)

    def test_filtrar_e_informe(self):
        d = Path(self.dir.name)
        f = MT5Falso({"USDJPY": (m1_sintetico(precio=150.0), INFO)})
        llamadas = []

        def llm(entrada, prompt, schema, modelo, esfuerzo):
            llamadas.append(1)
            veta = entrada["signal"]["side"] == "sell"            # un filtro "perfecto" para este informe
            return {"decision": "skip" if veta else "take", "confidence": 0.7, "reason": "x"}, {"cost_usd": 0.0}

        with mock.patch.object(bt, "DIR", d), mock.patch.object(bt, "CACHE_DB", d / "c.db"), \
                mock.patch.object(bt.lt, "TF_ANALISIS_DEFECTO", ["M5", "M15", "H1"]):
            res = fe.filtrar(self.htm, "USDJPY", "ruptura de rango", n=50, reps=3, llamar=llm, falso=f,
                             comprobar_cuota=False, log=lambda *_: None)
            self.assertEqual(res["muestra"], 8)
            self.assertEqual(res["llamadas"], 24)
            inf = fe.informe(self.htm, log=lambda *_: None)
        self.assertEqual(inf["vetadas"], 4)
        self.assertEqual(inf["r_medio_aceptadas"], 1.5)
        self.assertEqual(inf["r_medio_vetadas"], -1.0)
        self.assertTrue(inf["criterios"]["ventaja_0_10_r"])
        self.assertFalse(inf["criterios"]["veta_menos_50"])        # vetar la mitad no se admite
        self.assertFalse(inf["aprueba"])


class Estadistica(unittest.TestCase):
    def test_votos_por_mayoria(self):
        v = fe.votos([(1, 10.0, "take"), (1, 10.0, "skip"), (1, 10.0, "skip"), (2, -5.0, "take")])
        self.assertEqual(v[1][1], "skip")
        self.assertAlmostEqual(v[1][2], 2 / 3)
        self.assertEqual(v[2][1], "take")

    def test_evaluar_sin_vetos_no_aprueba(self):
        inf = fe.evaluar([{"resultado": 10.0, "decision": "take"}, {"resultado": -10.0, "decision": "take"}], 10.0)
        self.assertIsNone(inf["diferencia_r"])
        self.assertFalse(inf["aprueba"])

    def test_muestra_respeta_periodo_reservado(self):
        lim = fe._epoch(fe.FIN_DESARROLLO)
        ops = [{"entrada": lim - 10}, {"entrada": lim + 10}]
        self.assertEqual(len(fe.muestra(ops, 10)), 1)


if __name__ == "__main__":
    unittest.main()
