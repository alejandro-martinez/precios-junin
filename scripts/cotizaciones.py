#!/usr/bin/env python3
"""
Arma v1/cotizaciones.json: el precio de los CEDEARs en pesos y el del bitcoin
en dólares, para que la app Gastos por Voz calcule cuánto valen los ahorros.

- CEDEARs: los datos abiertos de BYMA (open.bymadata.com.ar), con la demora
  que BYMA aplica a sus datos gratuitos (20 minutos). Se toma el último precio
  operado en pesos y, si en el día todavía no operó, el cierre anterior,
  marcado como tal.
- Bitcoin: el último precio en dólares de Kraken; si no responde, el de
  Bitstamp y, si tampoco, el de Coinbase. Se anota de cuál salió.

No inventa nada: si una fuente no responde, conserva el valor anterior con su
hora vieja y lo marca "arrastrado", para que la app lo muestre como tal.

Uso:
  cotizaciones.py --salida sitio/v1/cotizaciones.json [--previo URL_o_archivo]
Sólo usa la biblioteca estándar de Python.
"""
import argparse
import datetime as dt
import json
import os
import sys
import urllib.request

UA = "precios-junin/1 (+https://github.com)"
BYMA = "https://open.bymadata.com.ar/vanoms-be-core/rest/api/bymadata/free/cedears"


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def ahora():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def pedir(url, datos=None, tiempo=30):
    req = urllib.request.Request(url, data=datos, headers={
        "User-Agent": UA,
        "Accept": "application/json",
        **({"Content-Type": "application/json"} if datos is not None else {}),
    })
    with urllib.request.urlopen(req, timeout=tiempo) as r:
        return json.loads(r.read().decode("utf-8"))


def numero(x):
    try:
        v = float(x)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def cedears():
    cuerpo = json.dumps({"excludeZeroPxAndQty": False, "T2": False, "T1": True, "T0": False}).encode()
    datos = pedir(BYMA, cuerpo)
    filas = datos.get("data", datos) if isinstance(datos, dict) else datos
    precios = {}
    for f in filas:
        simbolo = str(f.get("symbol") or "").strip().upper()
        if not simbolo or str(f.get("denominationCcy") or "ARS").upper() != "ARS":
            continue
        ultimo = numero(f.get("trade"))
        cierre = numero(f.get("previousClosingPrice"))
        if ultimo is None and cierre is None:
            continue
        p = {"ars": ultimo if ultimo is not None else cierre}
        if ultimo is None:
            p["cierreAnterior"] = True
        if cierre is not None:
            p["anterior"] = cierre
        precios[simbolo] = p
    if len(precios) < 50:
        raise RuntimeError(f"BYMA devolvió sólo {len(precios)} CEDEARs con precio")
    return {
        "fuente": "BYMA, datos abiertos (con 20 minutos de demora)",
        "hora": ahora(),
        "precios": dict(sorted(precios.items())),
    }


def btc_kraken():
    d = pedir("https://api.kraken.com/0/public/Ticker?pair=XBTUSD")
    par = next(iter(d["result"].values()))
    return float(par["c"][0])


def btc_bitstamp():
    return float(pedir("https://www.bitstamp.net/api/v2/ticker/btcusd/")["last"])


def btc_coinbase():
    return float(pedir("https://api.coinbase.com/v2/prices/BTC-USD/spot")["data"]["amount"])


def btc():
    for nombre, f in (("Kraken", btc_kraken), ("Bitstamp", btc_bitstamp), ("Coinbase", btc_coinbase)):
        try:
            v = f()
            if not 1_000 <= v <= 10_000_000:
                raise RuntimeError(f"precio fuera de rango: {v}")
            return {"usd": v, "fuente": nombre, "hora": ahora()}
        except Exception as e:  # noqa: BLE001 - se prueba la siguiente
            log(f"BTC de {nombre} no respondió: {e}")
    raise RuntimeError("ninguna fuente de BTC respondió")


def previo(fuente):
    if not fuente:
        return {}
    try:
        if fuente.startswith("http"):
            return pedir(fuente)
        with open(fuente, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:  # noqa: BLE001
        log(f"Sin cotizaciones anteriores ({e})")
        return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--salida", required=True)
    ap.add_argument("--previo")
    a = ap.parse_args()
    antes = previo(a.previo)
    salida = {"version": 1, "generado": ahora()}
    for clave, f in (("cedears", cedears), ("btc", btc)):
        try:
            salida[clave] = f()
        except Exception as e:  # noqa: BLE001
            log(f"{clave}: {e}")
            if clave in antes:
                salida[clave] = {**antes[clave], "arrastrado": True}
                log(f"{clave}: queda el anterior, de {antes[clave].get('hora')}")
    if "cedears" not in salida and "btc" not in salida:
        log("No hay ninguna cotización, ni nueva ni anterior")
        sys.exit(1)
    os.makedirs(os.path.dirname(a.salida) or ".", exist_ok=True)
    with open(a.salida, "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False, separators=(",", ":"))
    n = len(salida.get("cedears", {}).get("precios", {}))
    log(f"Listo: {n} CEDEARs, BTC {salida.get('btc', {}).get('usd')}")


if __name__ == "__main__":
    main()
