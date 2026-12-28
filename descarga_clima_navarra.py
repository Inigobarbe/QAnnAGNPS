# -*- coding: utf-8 -*-
"""Clima diario medido en las estaciones de Meteo Navarra (Gobierno de Navarra), para la ventana de descarga_clima.

No hay nada guardado en el complemento: todo se pide al usarlo.
- Estaciones (nombre, tipo, posición, altitud): capas METEOR_Sym_EstMetAuto y METEOR_Sym_EstMetManu del WFS de IDENA.
  Su CESTACION es el IDEstacion de meteo.navarra.es.
- Datos: meteo.navarra.es publica un CSV por estación y año ("Descargar datos"). No hay API: la lista de ficheros se lee
  de la página de cada estación. Solo salen años terminados (el año en curso no está).

Las automáticas miden todo menos la nubosidad; las manuales, solo temperatura máxima y mínima y lluvia. Lo que no mide la
estación, y sus huecos, se completa con ERA5 (Open-Meteo) del mismo punto: la temperatura corregida con la diferencia
media con la estación y la lluvia con la razón de sus totales en los días comunes. El informe dice cuánto es medido.

También se pueden interpolar varias estaciones en el punto (combinar): media diaria ponderada con el inverso de la
distancia al cuadrado, y las temperaturas llevadas antes a la altitud del punto.

Sin Qt, para poder probarlo aparte."""

import datetime
import json
import math
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import descarga_clima as base
from . import red

URL_WFS = "https://idena.navarra.es/ogc/wfs"
CAPAS = {"METEOR_Sym_EstMetAuto": "Automatic", "METEOR_Sym_EstMetManu": "Manual"}
URL_METEO = "https://meteo.navarra.es"
#Lon/lat mínimas y máximas de Navarra, con un pequeño margen
CAJA = (-2.55, 41.88, -0.70, 43.35)
DISTANCIA_MAXIMA_KM = 40
#Estaciones con otro código en la web que en IDENA: Pamplona GN
CODIGO_WEB = {27: 455}
#Descenso de la temperatura con la altitud (°C/m), para interpolar
GRADIENTE = -0.0065
#Se conserva mientras QGIS está abierto: {código: estación} y {código: {año: [rutas]}}
_ESTACIONES = {}
_FICHEROS = {}

#Valores imposibles en Navarra: se tratan como huecos
RANGOS = {"tmax": (-30, 48), "tmin": (-35, 40), "precip": (0, 400), "rh": (1, 100), "solar": (0, 500), "wind": (0, 50)}
NOMBRES = (("precip", "precipitation"), ("tmax", "maximum temperature"), ("tmin", "minimum temperature"),
           ("dew", "dew point"), ("wind", "wind speed"), ("wind_dir", "wind direction"), ("solar", "solar radiation"),
           ("sky", "sky cover"))


def en_navarra(lat, lon):
    return CAJA[0] <= lon <= CAJA[2] and CAJA[1] <= lat <= CAJA[3]


def _pedir(url, cancelado=None, proxy="", intentos=3):
    """Contenido de una URL (bytes), o None si no existe (404)"""
    peticion = urllib.request.Request(url, headers={"User-Agent": base.AGENTE})
    for intento in range(1, intentos + 1):
        base._comprobar(cancelado)
        try:
            with red.abrir(peticion, timeout=30, proxy=proxy) as respuesta:
                return respuesta.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code == 404:
                return None
            if intento == intentos:
                raise base.ErrorDescarga(f"Could not get the data of {urllib.parse.urlsplit(url).hostname} "
                                         f"({getattr(e, 'reason', e)}). Check the internet connection (and the proxy, if "
                                         "your network uses one), or choose another source.")
            time.sleep(2 * intento)


def _texto(contenido):
    try:
        return contenido.decode("utf-8-sig")
    except UnicodeDecodeError:
        return contenido.decode("cp1252", "replace")


def _km(lat1, lon1, lat2, lon2):
    a, b = math.radians(lat1), math.radians(lat2)
    h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def _cargar_estaciones(cancelado):
    if _ESTACIONES:
        return
    estaciones = {}
    for capa, tipo in CAPAS.items():
        parametros = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": f"IDENA:{capa}",
                      "outputFormat": "application/json", "srsName": "EPSG:4326"}
        try:
            datos = json.loads(_texto(_pedir(URL_WFS + "?" + urllib.parse.urlencode(parametros), cancelado) or b""))
            for elemento in datos["features"]:
                p = elemento["properties"]
                lon, lat = elemento["geometry"]["coordinates"][:2]
                estaciones[int(p["CESTACION"])] = {"codigo": int(p["CESTACION"]), "nombre": str(p["ESTACION"]).strip(),
                                                   "tipo": tipo, "altitud": p.get("ALTITUD"), "lat": lat, "lon": lon}
        except (KeyError, TypeError, ValueError):
            raise base.ErrorDescarga("The list of weather stations of IDENA could not be read. Try again later or choose "
                                     "another source.")
    _ESTACIONES.update(estaciones)


def _ficheros(codigo, cancelado, proxy):
    """{año: [rutas]} de los ficheros diarios de la estación (algún año tiene dos, por un cambio de emplazamiento)"""
    if codigo not in _FICHEROS:
        pagina = _texto(_pedir(f"{URL_METEO}/estaciones/descargardatos_estacion.cfm?IDEstacion="
                               f"{CODIGO_WEB.get(codigo, codigo)}", cancelado, proxy) or b"")
        anos = {}
        for ruta in re.findall(r"'(/_data/[^']*/datos diarios/[^']+)'", pagina, re.IGNORECASE):
            ano = re.search(r"(\d{4})(_dia)?\.csv$", ruta, re.IGNORECASE)
            if ano:
                anos.setdefault(int(ano[1]), []).append(ruta)
        _FICHEROS[codigo] = anos
    return _FICHEROS[codigo]


def estaciones_cercanas(lat, lon, cancelado=None, cuantas=8):
    """Las estaciones con datos más cercanas al punto, por distancia: [{codigo, nombre, tipo, altitud, lat, lon, km,
    desde, hasta (años)}]"""
    _cargar_estaciones(cancelado)
    cercanas = sorted(({**e, "km": _km(lat, lon, e["lat"], e["lon"])} for e in _ESTACIONES.values()),
                      key=lambda e: e["km"])
    cercanas = [e for e in cercanas if e["km"] <= DISTANCIA_MAXIMA_KM][:cuantas]
    proxy = red.proxy_qgis(URL_METEO) #aquí y no en cada hilo: el gestor de red de QGIS es un objeto de Qt por hilo
    with ThreadPoolExecutor(max_workers=4) as grupo:
        listas = list(grupo.map(lambda e: _ficheros(e["codigo"], cancelado, proxy), cercanas))
    return [{**e, "desde": min(anos), "hasta": max(anos)} for e, anos in zip(cercanas, listas) if anos]


def mejor_estacion(estaciones, inicio, fin):
    """Posición de la más cercana con ficheros de todo el periodo; si no hay ninguna, la que más años tenga de él"""
    def anos(e):
        return max(0, min(e["hasta"], fin.year) - max(e["desde"], inicio.year) + 1)
    return max(range(len(estaciones)), key=lambda i: (anos(estaciones[i]), -i)) if estaciones else None


def combinar(estaciones, lat, lon):
    """Estación "virtual" en el punto: la interpolación de varias. Se usa igual que una de estaciones_cercanas"""
    return {"codigo": None, "nombre": "Meteo Navarra interpolated", "tipo": "Interpolated", "altitud": None, "lat": lat,
            "lon": lon, "km": 0.0, "desde": min(e["desde"] for e in estaciones),
            "hasta": max(e["hasta"] for e in estaciones), "partes": list(estaciones)}


def pesos(estaciones):
    """Peso de cada estación (suman 1): inverso de la distancia al cuadrado"""
    p = np.array([1 / max(e["km"], 0.1) ** 2 for e in estaciones])
    return p / p.sum()


def interpolar(series, estaciones, altitud):
    """DataFrame interpolado a partir de los de cada estación. Cada día y variable, con las estaciones que lo midieron"""
    p = pesos(estaciones)
    salida = pd.DataFrame(index=series[0].index)

    def media(valores):
        hay = valores.notna()
        suma = hay.mul(p, axis=1).sum(axis=1)
        return valores.fillna(0).mul(p, axis=1).sum(axis=1).where(suma > 0) / suma.where(suma > 0)
    for clave in ("tmax", "tmin", "precip", "dew", "wind", "solar"):
        valores = pd.concat([s[clave] for s in series], axis=1, keys=range(len(series)))
        if clave in ("tmax", "tmin") and altitud is not None:
            for i, e in enumerate(estaciones):
                if e["altitud"] is not None:
                    valores[i] += GRADIENTE * (float(altitud) - float(e["altitud"]))
        salida[clave] = media(valores)
    #La dirección es un ángulo: media de los vectores
    angulos = np.radians(pd.concat([s["wind_dir"] for s in series], axis=1, keys=range(len(series))))
    este, norte = media(np.sin(angulos)), media(np.cos(angulos))
    salida["wind_dir"] = np.degrees(np.arctan2(este, norte)) % 360
    return salida


def leer_csv(texto):
    """DataFrame por fecha con tmax, tmin, precip, dew, wind (a 2 m), wind_dir y solar (NaN donde no hay), o None"""
    lineas = [l for l in texto.splitlines() if l.strip()]
    if len(lineas) < 2 or not lineas[0].lower().startswith("fecha"):
        return None
    cabecera = [unicodedata.normalize("NFKD", c).encode("ascii", "ignore").decode().lower().strip()
                for c in lineas[0].split(";")]
    filas = [l.split(";") for l in lineas[1:]]
    fechas = pd.to_datetime(pd.Series([f[0].strip()[:10] for f in filas]), format="%d/%m/%Y", errors="coerce")

    def columna(patron):
        i = next((i for i, c in enumerate(cabecera) if re.match(patron, c)), None)
        if i is None:
            return pd.Series(np.nan, index=range(len(filas)))
        return pd.to_numeric(pd.Series([f[i].strip().replace(",", ".") if i < len(f) else "" for f in filas]),
                             errors="coerce").astype(float)

    d = pd.DataFrame({"tmax": columna(r"temperatura max"), "tmin": columna(r"temperatura min"),
                      "precip": columna(r"precipitacion"), "solar": columna(r"radiacion global w"),
                      "wind": columna(r"velocidad media viento 2 m")})
    a_10 = columna(r"velocidad media viento 10 m") * base.VIENTO_10_A_2
    d["wind"] = d["wind"].fillna(a_10)
    tmed, rh = columna(r"temperatura med"), columna(r"humedad relativa med")
    #Dirección: el sector de 45° más frecuente, 1 = N, 2 = NE... 8 = NO (comprobado con la dirección de la racha en
    #grados). Otros valores (9, decimales) son errores o calmas
    sector = columna(r"direccion viento 2 m")
    sector = sector.fillna(columna(r"direccion viento 10 m"))
    d["wind_dir"] = ((sector - 1) * 45).where(sector.isin(range(1, 9)))
    for clave, (minimo, maximo) in RANGOS.items():
        if clave == "rh":
            rh = rh.where(rh.between(minimo, maximo))
        else:
            d[clave] = d[clave].where(d[clave].between(minimo, maximo))
    #Punto de rocío con la temperatura y la humedad medias (Magnus, FAO-56)
    g = np.log(rh / 100) + 17.27 * tmed / (237.3 + tmed)
    d["dew"] = 237.3 * g / (17.27 - g)
    d.index = fechas
    d = d[d.index.notna()]
    return d[~d.index.duplicated()]


def _medidos(estacion, inicio, fin, progreso, cancelado):
    """Lo medido por la estación, con todos los días del periodo, o None si no tiene ningún fichero en él"""
    proxy = red.proxy_qgis(URL_METEO)
    ficheros = _ficheros(estacion["codigo"], cancelado, proxy)
    rutas = [r for ano in sorted(ficheros) if inicio.year <= ano <= fin.year for r in ficheros[ano]]
    partes = []
    with ThreadPoolExecutor(max_workers=4) as grupo:
        urls = [URL_METEO + urllib.parse.quote(r) for r in rutas]
        for i, contenido in enumerate(grupo.map(lambda u: _pedir(u, cancelado, proxy), urls)):
            progreso(0.05 + 0.6 * i / len(urls), f"Downloading {estacion['nombre']} from Meteo Navarra ({i + 1} of "
                                                 f"{len(urls)} files)...")
            d = leer_csv(_texto(contenido)) if contenido else None
            if d is not None:
                partes.append(d)
    if not partes:
        return None
    #Un año con dos ficheros: manda el último (el emplazamiento actual) y el otro rellena sus huecos
    datos = partes[0]
    for d in partes[1:]:
        datos = d.combine_first(datos)
    return datos.reindex(pd.date_range(inicio, fin, freq="D"))


def descargar(estacion, inicio, fin, progreso, cancelado):
    """(DataFrame como los de descarga_clima._openmeteo, altitud, informe, fracción de días con lluvia medida)"""
    partes = estacion.get("partes") or [estacion]
    series = []
    for i, parte in enumerate(partes):
        d = _medidos(parte, inicio, fin, lambda f, texto, i=i: progreso((i * 0.65 + f) / len(partes), texto), cancelado)
        base._comprobar(cancelado)
        series.append((parte, d))
    #Al interpolar, una estación sin lluvia en el periodo no cuenta; con una sola, no se puede seguir
    vacias = [e["nombre"] for e, d in series if d is None or not d["precip"].notna().any()]
    series = [(e, d) for e, d in series if e["nombre"] not in vacias]
    if not series:
        raise base.ErrorDescarga(f"{', '.join(vacias)}: no precipitation data in this period. Choose another station.")
    era5, altitud = base._openmeteo(estacion["lat"], estacion["lon"], inicio, fin,
                              lambda f, texto: progreso(None if f is None else 0.65 + 0.25 * f, texto), cancelado)
    era5.index = pd.to_datetime(era5.pop("fecha"))
    era5 = era5.reindex(series[0][1].index).astype(float)
    interpolada = "partes" in estacion
    if interpolada:
        usadas = [e for e, _ in series]
        datos = interpolar([d for _, d in series], usadas, altitud)
    else:
        datos, altitud = series[0][1], estacion["altitud"]
    lluvia_medida = float(datos["precip"].notna().mean())
    datos["sky"] = np.nan
    for clave in ("tmax", "tmin"):
        diferencia = (datos[clave] - era5[clave]).dropna()
        if len(diferencia) >= 30:
            era5[clave] += diferencia.mean()
    comunes = datos["precip"].notna() & era5["precip"].notna()
    if comunes.sum() >= 365 and era5["precip"][comunes].sum() > 0:
        era5["precip"] *= min(2.0, max(0.5, datos["precip"][comunes].sum() / era5["precip"][comunes].sum()))
    medido = {clave: float(datos[clave].notna().mean()) for clave, _ in NOMBRES}
    datos = datos.fillna(era5)
    #El rocío de ERA5 no puede pasar de la temperatura media medida
    datos["dew"] = np.minimum(datos["dew"], (datos["tmax"] + datos["tmin"]) / 2)

    def porcentaje(x):
        return "100%" if x == 1 else f"{min(x * 100, 99.9):.1f}%"
    informe = []
    if interpolada:
        informe.append(("info", "Interpolated at the point from " + ", ".join(
            f"{e['nombre']} ({e['km']:.1f} km, weight {p * 100:.0f}%)" for e, p in zip(usadas, pesos(usadas)))
            + ", with the temperatures corrected for the elevation (6.5 °C per km)."))
        if vacias:
            informe.append(("warning", f"Not used, without rain data in this period: {', '.join(vacias)}."))
    informe += [("info", ("Measured by at least one station (days): " if interpolada else "Measured by the station (days): ")
                + ", ".join(f"{n} {porcentaje(medido[c])}" for c, n in NOMBRES if medido[c] > 0) + "."),
               ("info", "The remaining days"
                + (", and the " + ", ".join(n for c, n in NOMBRES if medido[c] == 0) + " of all of them,"
                   if any(medido[c] == 0 for c, _ in NOMBRES) else "")
                + " are from the ERA5 reanalysis at the "
                + ("point" if interpolada else "station") + " (temperature and rain adjusted to the measured data)."),
               ("info", "Data of Meteo Navarra, Government of Navarre (provisional, as they state).")]
    datos.insert(0, "fecha", datos.index.strftime("%Y-%m-%d"))
    return datos.reset_index(drop=True), altitud, informe, lluvia_medida
