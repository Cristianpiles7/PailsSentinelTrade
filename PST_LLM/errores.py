"""
Taxonomia de errores de las operaciones (plan "IA que aprende de sus errores", fase 1).

Funciones puras, sin MT5 ni BBDD: reciben una operacion normalizada por diario.py (un dict) y devuelven etiquetas.
Las etiquetas las calcula el codigo, no el LLM: asi se pueden contar, comparar entre semanas y probar.

Dos tipos de etiqueta:
  * RASGOS: caracteristicas de la entrada que se conocen al abrir (coste alto, marco corto, contra regimen,
    entrada justo despues de una perdida). Se calculan en TODAS las operaciones, ganadoras incluidas, porque un
    rasgo solo es un error si las operaciones que lo tienen rinden peor que las que no lo tienen.
  * DESENLACES: como acabo una operacion perdedora (devolvio una ganancia de +1 R, nunca fue a favor, se cerro a
    mano antes del stop). Solo tienen sentido en perdedoras.

Una operacion puede tener varias etiquetas. La que no tiene ninguna queda como 'otro' (la mira la autopsia).
"""

# Umbrales fijados antes de ver los datos (cambiarlos es un experimento: anotarlo en el registro)
COSTE_ALTO_R = 0.15          # coste (spread + comision) mayor que el 15 % del R
MARCOS_CORTOS = ("M1", "M5")  # stops en M1/M5: las operaciones de oct en esos marcos perdian
GANANCIA_DEVUELTA_R = 1.0    # llego a +1 R a favor y acabo en perdida
NUNCA_A_FAVOR_R = 0.2        # nunca paso de +0,2 R a favor y salto el stop
TRAS_PERDIDA_MIN = 30        # entrada en el mismo simbolo menos de 30 min despues de cerrar una perdida
CIERRES_MANUALES = ("agente", "revisor", "manual", "movil", "web")

RASGOS = {
    "coste_alto": "Coste de entrada mayor del 15 % del R",
    "marco_corto": "Stop calculado en M1 o M5",
    "contra_regimen": "Entrada contra H1 y H4 a la vez",
    "tras_perdida": "Entrada < 30 min despues de una perdida en el mismo simbolo",
}
DESENLACES = {
    "ganancia_devuelta": "Llego a +1 R a favor y acabo en perdida",
    "nunca_a_favor": "Salto el stop sin pasar de +0,2 R a favor",
    "cerrada_antes_del_stop": "Cerrada a mano o por el agente/revisor antes de tocar el stop",
}


def _num(v):
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def contra_regimen(lado, regimen):
    """True si H1 y H4 van los dos en contra del lado. regimen: 'H1+/H4-' (signo del cierre frente a la EMA200)."""
    if not regimen or "?" in regimen or not lado:
        return False
    lado = lado.lower()
    if lado in ("buy", "compra"):
        return "H1-" in regimen and "H4-" in regimen
    if lado in ("sell", "venta"):
        return "H1+" in regimen and "H4+" in regimen
    return False


def rasgos(op):
    """Etiquetas de entrada de una operacion (cualquier resultado)."""
    out = set()
    coste = _num(op.get("coste_r"))
    if coste is not None and coste > COSTE_ALTO_R:
        out.add("coste_alto")
    if (op.get("marco_stop") or "").upper() in MARCOS_CORTOS:
        out.add("marco_corto")
    if contra_regimen(op.get("lado"), op.get("regimen")):
        out.add("contra_regimen")
    gap = _num(op.get("min_desde_perdida"))
    if gap is not None and 0 <= gap < TRAS_PERDIDA_MIN:
        out.add("tras_perdida")
    return out


def desenlaces(op):
    """Etiquetas de como acabo una perdedora. Vacio si gano o no hay resultado."""
    r = _num(op.get("r_real"))
    if r is None or r >= 0:
        return set()
    out = set()
    mfe, mae = _num(op.get("mfe_r")), _num(op.get("mae_r"))
    motivo = (op.get("motivo_salida") or "").lower()
    if mfe is not None and mfe >= GANANCIA_DEVUELTA_R:
        out.add("ganancia_devuelta")
    if mfe is not None and mfe < NUNCA_A_FAVOR_R and motivo == "sl":
        out.add("nunca_a_favor")
    if motivo in CIERRES_MANUALES and (mae is None or mae > -1):
        out.add("cerrada_antes_del_stop")
    return out


def etiquetar(op):
    """Todas las etiquetas de una perdedora ('otro' si ninguna encaja); en ganadoras, solo sus rasgos."""
    r = _num(op.get("r_real"))
    etiquetas = rasgos(op) | desenlaces(op)
    if r is not None and r < 0 and not etiquetas:
        etiquetas.add("otro")
    return etiquetas


def comparar_rasgo(ops, rasgo):
    """R medio de las operaciones con el rasgo frente a las que no lo tienen. Es la evidencia de una leccion."""
    con, sin = [], []
    for op in ops:
        r = _num(op.get("r_real"))
        if r is None:
            continue
        (con if rasgo in rasgos(op) else sin).append(r)
    media = (lambda xs: round(sum(xs) / len(xs), 3) if xs else None)
    return {"rasgo": rasgo, "n_con": len(con), "r_con": media(con), "n_sin": len(sin), "r_sin": media(sin),
            "diferencia": (round(media(con) - media(sin), 3) if con and sin else None)}


def coste_por_etiqueta(ops):
    """Por etiqueta: n perdedoras, R perdido total y medio, y que parte de todo el R perdido toca.
    Las etiquetas se solapan: la suma de porcentajes puede pasar del 100 %."""
    perdedoras = [op for op in ops if (_num(op.get("r_real")) or 0) < 0]
    total = sum(_num(op["r_real"]) for op in perdedoras) or 0.0
    acum = {}
    for op in perdedoras:
        for e in etiquetar(op):
            n, s = acum.get(e, (0, 0.0))
            acum[e] = (n + 1, s + _num(op["r_real"]))
    filas = [{"etiqueta": e, "n": n, "r_total": round(s, 2), "r_medio": round(s / n, 3),
              "pct_perdida": round(100 * s / total, 1) if total else None} for e, (n, s) in acum.items()]
    return sorted(filas, key=lambda f: f["r_total"])
