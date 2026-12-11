# Precios de supermercados en Junín

Todos los días, cada supermercado de Argentina informa al Estado el precio de
cada producto en cada sucursal. El Estado lo publica en
[SEPA - Precios Claros](https://datos.produccion.gob.ar/dataset/sepa-precios):
un ZIP de unos 330 MB con todo el país.

Este repo hace una sola cosa: una vez por día baja ese archivo, se queda con
las sucursales de **Junín (provincia de Buenos Aires)** y publica el resultado
en GitHub Pages, en un archivo de unos 5 MB (700 KB comprimido). Lo usa la app
Gastos por Voz para comparar la lista de compras entre sucursales.

| Archivo | Qué tiene |
|---|---|
| [`v1/estado.json`](https://alejandro-martinez.github.io/precios-junin/v1/estado.json) | Fecha de los datos y sucursales incluidas |
| [`v1/junin.json`](https://alejandro-martinez.github.io/precios-junin/v1/junin.json) | Todos los precios |
| [`v1/cotizaciones.json`](https://alejandro-martinez.github.io/precios-junin/v1/cotizaciones.json) | Precio de los CEDEARs en pesos y del bitcoin en dólares, cada hora |

## Cotizaciones

Para que la app calcule cuánto valen los ahorros (CEDEARs, bitcoin), cada
hora se arma `v1/cotizaciones.json` (`scripts/cotizaciones.py`). La app baja
sólo ese archivo, del mismo sitio que los precios de Junín: el teléfono no
habla con BYMA ni con ninguna casa de cambio.

- **CEDEARs:** los datos abiertos de BYMA (`open.bymadata.com.ar`), con la
  demora de 20 minutos de sus datos gratuitos. El último precio operado en
  pesos, liquidación 24 horas; si en el día todavía no operó, el cierre
  anterior, marcado `"cierreAnterior": true`.
- **Bitcoin:** el último precio en dólares de Kraken; si no responde, el de
  Bitstamp y, si tampoco, el de Coinbase. El campo `fuente` dice cuál.
- **Si una fuente falla,** queda el valor anterior con su hora vieja, marcado
  `"arrastrado": true`. Nada se inventa.

En las corridas de cada hora los precios de Junín no se vuelven a armar: se
publican tal como estaban. Si no se pueden bajar, esa corrida no publica nada.

## Qué sucursales entran

Las de la provincia de Buenos Aires (`AR-B`) con código postal 6000 o a menos
de 8 km del centro de Junín. El nombre de la localidad no alcanza: hay calles
"Junín" en otras ciudades, hay un Junín de los Andes y DIA informa "BUENOS
AIRES" como localidad. El 8 de diciembre de 2026 eran 8: DIA (3), Vea (2),
La Anónima (2) y ChangoMás (1).

## Cómo se tratan los datos

- **Nada se inventa ni se corrige.** Los precios van tal como los informa cada
  comercio. Sólo se descartan filas sin precio o con precio 0.
- **Fecha de cada comercio:** la que el comercio pone al pie de su paquete de
  precios (`Última actualización`). La de `comercio.csv` a veces quedó vieja:
  ChangoMás declara ahí 2017.
- **Si un comercio no publica un día,** se conservan sus precios anteriores
  marcados `"arrastrado": true` y con su fecha vieja, hasta 30 días. Pasado
  ese plazo, se dejan de publicar.
- **Productos:** la clave es el código de barras (EAN) cuando el comercio lo
  informa. Si usa un código propio, la clave lleva el comercio adelante
  (`"9:0000000144704"`), porque ese código no sirve para comparar con otra cadena.
- **Promociones:** `promo1` es la de alcance general y `promo2` la que tiene
  condiciones (tarjeta, cantidad, jubilados). Se copian con su leyenda.
- Si el archivo del día es más viejo que lo ya publicado, no se publica nada.

## Formato de `v1/junin.json` (formato 1)

```json
{
  "formato": 1,
  "zona": {"nombre": "Junín, Buenos Aires", "provincia": "AR-B", "codigo_postal": "6000", "lat": -34.5939, "lon": -60.9465, "radio_km": 8.0},
  "fuente": {"dataset": "…", "licencia": "CC BY 4.0", "archivo": "…sepa_martes.zip", "archivo_modificado": "2026-12-08T16:18:41", "fecha_paquete": "2026-12-08"},
  "generado": "2026-12-09T21:20:00Z",
  "sucursales": [{"id": "15-1-5144", "comercio": "15", "bandera": "1", "cadena": "Supermercados DIA", "nombre": "5144 - JUNIN", "tipo": "Autoservicio", "direccion": "CORONEL SUAREZ 581", "lat": -34.59, "lon": -60.93, "actualizado": "2026-12-08T03:30:39-03:00", "arrastrado": false}],
  "leyendas": ["texto de una promo", "…"],
  "productos": [{"k": "7790742363008", "ean": 1, "d": "LA SERENISIMA LECHE ENTERA LARGA VIDA CLASICA 1L", "m": "LA SERENISIMA", "c": 1, "u": "l",
                 "p": [[0, 3249.0, null, null, null, null]]}]
}
```

`a` (opcional) tiene las otras descripciones con que otras cadenas informan
el mismo código; `d` es la más larga. Cada fila de `p` es `[índice de sucursal, precio de lista, precio promo1, índice de leyenda promo1, precio promo2, índice de leyenda promo2]`.

## Correrlo a mano

```bash
python3 scripts/armar.py --salida sitio/v1/junin.json            # baja el archivo más nuevo
python3 scripts/armar.py --zip sepa_martes.zip --salida sitio/v1/junin.json
```

Sólo usa la biblioteca estándar de Python 3.9 o más nuevo. El workflow
[`publicar.yml`](.github/workflows/publicar.yml) corre a las 18:17 y a las 08:47
(hora argentina).

Datos: Secretaría de Comercio, SEPA - Precios Claros, licencia
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.es).
