#!/usr/bin/env python3
"""
Arma los precios de las sucursales de Junín (provincia de Buenos Aires) a partir
del archivo oficial SEPA - Precios Claros que publica el Ministerio en
https://datos.produccion.gob.ar/dataset/sepa-precios (licencia CC BY 4.0).

No inventa nada: copia los precios tal como los informan los comercios y deja
anotada la fecha que cada comercio declara en su paquete. Si un comercio no
vino en el archivo del día, conserva sus precios anteriores marcados como
"arrastrado", con su fecha vieja, para que la app los muestre como tales.

Uso:
  armar.py --salida public/v1/junin.json [--zip archivo.zip] [--previo URL_o_archivo]
Sin --zip, busca en la API del portal el archivo diario más nuevo y lo baja.
Sólo usa la biblioteca estándar de Python.
"""
import argparse
import csv
import datetime as dt
import io
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

DATASET = "https://datos.produccion.gob.ar/dataset/sepa-precios"
API = "https://datos.produccion.gob.ar/api/3/action/package_show?id=sepa-precios"
UA = "precios-junin/1 (+https://github.com)"

# Junín, provincia de Buenos Aires. Una sucursal entra si está en la provincia
# (AR-B) y tiene el código postal 6000 o queda a menos de RADIO_KM del centro.
# El nombre de la localidad no sirve solo: hay calles "Junín" en otras
# ciudades, hay un Junín de los Andes y DIA informa "BUENOS AIRES" como localidad.
ZONA = {
    "nombre": "Junín, Buenos Aires",
    "provincia": "AR-B",
    "codigo_postal": "6000",
    "lat": -34.5939,
    "lon": -60.9465,
    "radio_km": 8.0,
}

FECHA_RE = re.compile(r"ltima\s+actualizaci[oó]n\s*:\s*(\S+)", re.IGNORECASE)


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def km(lat, lon):
    dy = math.radians(lat - ZONA["lat"])
    dx = math.radians(lon - ZONA["lon"]) * math.cos(math.radians(ZONA["lat"]))
    return 6371.0 * math.hypot(dx, dy)


def es_de_la_zona(s):
    if s.get("sucursales_provincia", "").strip().upper() != ZONA["provincia"]:
        return False
    cp = s.get("sucursales_codigo_postal", "").strip().lstrip("0")
    if cp == ZONA["codigo_postal"]:
        return True
    try:
        return km(float(s["sucursales_latitud"]), float(s["sucursales_longitud"])) <= ZONA["radio_km"]
    except (KeyError, ValueError):
        return False


def numero(txt):
    txt = (txt or "").strip()
    if not txt:
        return None
    try:
        v = float(txt)
    except ValueError:
        return None
    return round(v, 2) if v > 0 else None


def coordenada(txt):
    try:
        return round(float((txt or "").strip()), 6)
    except ValueError:
        return None


def leer_csv(texto):
    """Filas como diccionarios; corta en la línea de 'Última actualización'."""
    lineas = texto.splitlines()
    if not lineas:
        return [], None
    fecha = None
    utiles = []
    for ln in lineas:
        m = FECHA_RE.search(ln)
        if m and "|" not in ln:
            fecha = m.group(1)
            continue
        if ln.strip():
            utiles.append(ln)
    filas = list(csv.reader(utiles, delimiter="|", quotechar='"'))
    if not filas:
        return [], fecha
    cab = [c.strip().lstrip("﻿") for c in filas[0]]
    return [dict(zip(cab, [v.strip() for v in f])) for f in filas[1:] if len(f) >= 3], fecha


# El portal a veces rechaza (403), se satura (429, 5xx) o no contesta. Se
# reintenta esperando cada vez más; si sigue sin andar, se sale con este código
# para que el workflow sepa que es el portal y no un error de este script.
SIN_PORTAL = 75
ESPERAS = [int(x) for x in os.environ.get("ARMAR_ESPERAS", "30,60,120,240").split(",") if x.strip()]


def es_del_portal(e):
    """Un error de red o del servidor, que puede andar en un rato."""
    if isinstance(e, urllib.error.HTTPError):
        return e.code in (403, 408, 429) or e.code >= 500
    return isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError))


def con_reintentos(que, hacer):
    for intento, espera in enumerate(ESPERAS + [None], start=1):
        try:
            return hacer()
        except Exception as e:
            if not es_del_portal(e):
                raise
            if espera is None:
                log(f"::warning::El portal de datos no respondió ({que}): {e}")
                raise SystemExit(SIN_PORTAL)
            log(f"{que}: falló ({e}), reintento {intento} en {espera} s")
            time.sleep(espera)


def ultimo_archivo():
    def pedir():
        req = urllib.request.Request(API, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)

    datos = con_reintentos("lista de archivos", pedir)
    zips = [x for x in datos["result"]["resources"] if x.get("url", "").endswith(".zip")]
    if not zips:
        raise SystemExit("La API del portal no lista archivos .zip")
    mas_nuevo = max(zips, key=lambda x: x.get("last_modified") or "")
    return mas_nuevo["url"], mas_nuevo.get("last_modified"), mas_nuevo.get("name")


def bajar(url, destino):
    def pedir():
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r, open(destino, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
        if not zipfile.is_zipfile(destino):
            # una página de error en lugar del zip: es el portal, se reintenta
            raise urllib.error.URLError("lo bajado no es un zip")

    con_reintentos("descarga del archivo", pedir)


def procesar(zip_path):
    """Devuelve (sucursales, precios, fecha_paquete, comercios_presentes)."""
    sucursales = []   # dicts de salida
    precios = {}      # clave producto -> {"d","m","c","u","p":[...]}
    comercios = set()
    fecha_paquete = None
    with zipfile.ZipFile(zip_path) as externo:
        for nombre in externo.namelist():
            if not nombre.lower().endswith(".zip"):
                continue
            m = re.search(r"(\d{4}-\d{2}-\d{2})/", nombre)
            if m:
                fecha_paquete = fecha_paquete or m.group(1)
            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
                with externo.open(nombre) as src:
                    shutil.copyfileobj(src, tmp, 1 << 20)
                interno_path = tmp.name
            try:
                procesar_comercio(interno_path, nombre, sucursales, precios, comercios)
            except zipfile.BadZipFile:
                log("zip interno dañado, se saltea:", nombre)
            finally:
                os.unlink(interno_path)
    return sucursales, precios, fecha_paquete, comercios


def procesar_comercio(path, nombre, sucursales, precios, comercios):
    with zipfile.ZipFile(path) as z:
        nombres = {os.path.basename(n).lower(): n for n in z.namelist()}
        if "sucursales.csv" not in nombres or "productos.csv" not in nombres:
            log("paquete incompleto, se saltea:", nombre)
            return
        leer = lambda n: z.read(nombres[n]).decode("utf-8-sig", errors="replace")
        com_filas, _ = leer_csv(leer("comercio.csv")) if "comercio.csv" in nombres else ([], None)
        suc_filas, fecha_suc = leer_csv(leer("sucursales.csv"))
        for c in com_filas:
            if c.get("id_comercio"):
                comercios.add(c["id_comercio"])
        for s in suc_filas:
            if s.get("id_comercio"):
                comercios.add(s["id_comercio"])
        banderas = {(c.get("id_comercio"), c.get("id_bandera")): c for c in com_filas}
        elegidas = {}
        for s in suc_filas:
            if not es_de_la_zona(s):
                continue
            clave = (s["id_comercio"], s["id_bandera"], s["id_sucursal"])
            com = banderas.get((s["id_comercio"], s["id_bandera"]), {})
            calle = " ".join(x for x in [s.get("sucursales_calle", ""), s.get("sucursales_numero", "")] if x and x != "0")
            elegidas[clave] = {
                "id": "-".join(clave),
                "comercio": s["id_comercio"],
                "bandera": s["id_bandera"],
                "cadena": (com.get("comercio_bandera_nombre") or com.get("comercio_razon_social") or "").strip(),
                "nombre": s.get("sucursales_nombre", "").strip(),
                "tipo": s.get("sucursales_tipo", "").strip(),
                "direccion": calle.strip(),
                "lat": coordenada(s.get("sucursales_latitud")),
                "lon": coordenada(s.get("sucursales_longitud")),
                "actualizado": None,
                "arrastrado": False,
            }
        if not elegidas:
            return
        log("en la zona:", nombre, len(elegidas), "sucursales")
        # productos.csv puede pesar más de 1 GB: se lee en streaming y se
        # descartan sin parsear las filas de otras sucursales.
        fecha_prod = None
        cab = None
        with z.open(nombres["productos.csv"]) as crudo:
            texto = io.TextIOWrapper(crudo, encoding="utf-8-sig", errors="replace", newline="")
            for ln in texto:
                if cab is None:
                    cab = [c.strip().lstrip("﻿") for c in ln.rstrip("\r\n").split("|")]
                    continue
                if "|" not in ln:
                    m = FECHA_RE.search(ln)
                    if m:
                        fecha_prod = m.group(1)
                    continue
                partes = ln.split("|", 3)
                if len(partes) < 4:
                    continue
                clave = (partes[0].strip(), partes[1].strip(), partes[2].strip())
                if clave not in elegidas:
                    continue
                fila = next(csv.reader([ln.rstrip("\r\n")], delimiter="|", quotechar='"'))
                p = dict(zip(cab, [v.strip() for v in fila]))
                lista = numero(p.get("productos_precio_lista"))
                if lista is None or not p.get("id_producto"):
                    continue
                es_ean = p.get("productos_ean", "").strip() == "1"
                pid = p["id_producto"].strip()
                k = pid if es_ean else clave[0] + ":" + pid
                prod = precios.get(k)
                desc = p.get("productos_descripcion", "").strip()
                if prod is not None and desc and desc != prod["d"] and desc not in prod.setdefault("a", []):
                    # cada cadena describe el mismo código a su manera: se guardan
                    # todas para que la búsqueda lo encuentre por cualquiera
                    prod["a"].append(desc)
                if prod is None:
                    prod = precios[k] = {
                        "k": k,
                        "ean": 1 if es_ean else 0,
                        "d": p.get("productos_descripcion", "").strip(),
                        "m": p.get("productos_marca", "").strip(),
                        "c": numero(p.get("productos_cantidad_presentacion")),
                        "u": p.get("productos_unidad_medida_presentacion", "").strip(),
                        "p": [],
                    }
                prod["p"].append((
                    elegidas[clave]["id"], lista,
                    numero(p.get("productos_precio_unitario_promo1")), p.get("productos_leyenda_promo1", "").strip(),
                    numero(p.get("productos_precio_unitario_promo2")), p.get("productos_leyenda_promo2", "").strip(),
                ))
        # la fecha que el comercio declara al pie de su paquete de precios;
        # la de comercio.csv a veces quedó vieja (ChangoMás declara 2017)
        fecha = fecha_prod or fecha_suc
        for e in elegidas.values():
            if not e["actualizado"]:
                com = banderas.get((e["comercio"], e["bandera"]), {})
                e["actualizado"] = fecha or com.get("comercio_ultima_actualizacion")
            sucursales.append(e)


def cargar_previo(fuente):
    if not fuente:
        return None
    try:
        if fuente.startswith("http"):
            req = urllib.request.Request(fuente, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        with open(fuente, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        log("sin datos previos:", e)
        return None


DIAS_ARRASTRE = 30


def armar(sucursales, precios, comercios_hoy, previo, fecha_paquete=None):
    """Junta lo de hoy con lo arrastrado de comercios que hoy no vinieron."""
    hoy = dt.date.fromisoformat(fecha_paquete) if fecha_paquete else dt.date.today()
    limite_arrastre = (hoy - dt.timedelta(days=DIAS_ARRASTRE)).isoformat()
    arrastradas = []
    if previo and previo.get("formato") == 1:
        leyendas_prev = previo.get("leyendas", [])
        ley = lambda i: leyendas_prev[i] if isinstance(i, int) and 0 <= i < len(leyendas_prev) else ""
        for s in previo.get("sucursales", []):
            if s["comercio"] in comercios_hoy:
                continue
            # un comercio que dejó de publicar no se arrastra para siempre
            if (s.get("actualizado") or "")[:10] < limite_arrastre:
                continue
            s = dict(s, arrastrado=True)
            arrastradas.append(s)
        ids = {s["id"] for s in arrastradas}
        idx_prev = [s["id"] for s in previo.get("sucursales", [])]
        for prod in previo.get("productos", []):
            for fila in prod.get("p", []):
                sid = idx_prev[fila[0]]
                if sid not in ids:
                    continue
                nuevo = precios.get(prod["k"])
                if nuevo is None:
                    nuevo = precios[prod["k"]] = {k: prod.get(k) for k in ("k", "ean", "d", "m", "c", "u")} | {"a": list(prod.get("a") or []), "p": []}
                else:
                    for t in [prod.get("d")] + list(prod.get("a") or []):
                        if t and t != nuevo["d"] and t not in nuevo.setdefault("a", []):
                            nuevo["a"].append(t)
                nuevo["p"].append((sid, fila[1], fila[2], ley(fila[3]), fila[4], ley(fila[5])))
    todas = sorted(sucursales + arrastradas, key=lambda s: (s["cadena"].lower(), s["nombre"]))
    indice = {s["id"]: i for i, s in enumerate(todas)}
    leyendas, idx_ley = [], {}

    def id_ley(t):
        if not t:
            return None
        if t not in idx_ley:
            idx_ley[t] = len(leyendas)
            leyendas.append(t)
        return idx_ley[t]

    productos = []
    for prod in sorted(precios.values(), key=lambda p: p["k"]):
        filas = sorted(
            ([indice[sid], lista, p1, id_ley(l1), p2, id_ley(l2)] for sid, lista, p1, l1, p2, l2 in prod["p"]),
            key=lambda f: f[0],
        )
        salida = {k: prod[k] for k in ("k", "ean", "d", "m", "c", "u")}
        otras = sorted(set(prod.get("a") or []) - {prod["d"]})
        if otras:
            # la más completa como principal; las demás, aparte
            descs = sorted([prod["d"]] + otras, key=lambda t: (-len(t), t))
            salida["d"], salida["a"] = descs[0], descs[1:]
        productos.append(salida | {"p": filas})
    return todas, leyendas, productos


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--salida", required=True)
    ap.add_argument("--zip")
    ap.add_argument("--previo")
    a = ap.parse_args()

    archivo_url, modificado, dia = None, None, None
    if a.zip:
        zip_path = a.zip
    else:
        archivo_url, modificado, dia = ultimo_archivo()
        log("archivo más nuevo:", dia, modificado, archivo_url)
        zip_path = os.path.join(tempfile.gettempdir(), "sepa.zip")
        bajar(archivo_url, zip_path)

    sucursales, precios, fecha_paquete, comercios = procesar(zip_path)
    previo = cargar_previo(a.previo)
    if previo and fecha_paquete and (previo.get("fuente", {}).get("fecha_paquete") or "") > fecha_paquete:
        raise SystemExit("El archivo de hoy es más viejo que lo ya publicado: no se publica nada.")
    if not sucursales and not previo:
        raise SystemExit("No apareció ninguna sucursal de la zona: no se publica nada.")
    todas, leyendas, productos = armar(sucursales, precios, comercios, previo, fecha_paquete)

    salida = {
        "formato": 1,
        "zona": ZONA,
        "fuente": {
            "nombre": "SEPA - Precios Claros (Secretaría de Comercio)",
            "dataset": DATASET,
            "licencia": "CC BY 4.0",
            "archivo": archivo_url,
            "archivo_dia": dia,
            "archivo_modificado": modificado,
            "fecha_paquete": fecha_paquete,
        },
        "generado": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sucursales": todas,
        "leyendas": leyendas,
        "productos": productos,
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.salida)), exist_ok=True)
    with open(a.salida, "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False, separators=(",", ":"))
    estado = {k: salida[k] for k in ("formato", "zona", "fuente", "generado")}
    estado["sucursales"] = [{k: s[k] for k in ("id", "cadena", "nombre", "direccion", "actualizado", "arrastrado")} for s in todas]
    estado["productos"] = len(productos)
    estado["precios"] = sum(len(p["p"]) for p in productos)
    with open(os.path.join(os.path.dirname(os.path.abspath(a.salida)), "estado.json"), "w", encoding="utf-8") as f:
        json.dump(estado, f, ensure_ascii=False, indent=1)
    log("listo:", len(todas), "sucursales,", estado["productos"], "productos,", estado["precios"], "precios")


if __name__ == "__main__":
    main()
