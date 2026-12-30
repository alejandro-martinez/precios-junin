#!/usr/bin/env python3
"""
Cuando el portal de SEPA no responde, el workflow vuelve a publicar los precios
que ya estaban. Esto avisa si esos precios ya son viejos.

Uso: antiguedad.py estado.json DIAS
Sale con 0 (y un aviso) si el paquete publicado tiene hasta DIAS días; con 1 si
es más viejo o no se puede leer su fecha.
"""
import datetime as dt
import json
import sys


def main():
    estado, dias = sys.argv[1], int(sys.argv[2])
    try:
        with open(estado, encoding="utf-8") as f:
            fecha = dt.date.fromisoformat(json.load(f)["fuente"]["fecha_paquete"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"::error::No se pudo leer la fecha de los precios publicados: {e}")
        return 1
    edad = (dt.datetime.now(dt.timezone.utc).date() - fecha).days
    if edad > dias:
        print(f"::error::El portal de SEPA no responde y los precios publicados son del {fecha} (hace {edad} días).")
        return 1
    print(f"::warning::El portal de SEPA no respondió; quedan los precios del {fecha} (hace {edad} días).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
