# -*- coding: utf-8 -*-
"""Suelos de Navarra para la ventana de descarga de suelos (descarga_suelos.py): mapa de suelos 1:25.000 de IDENA con
los análisis de laboratorio del Gobierno de Navarra. El complemento no lleva ningún dato: todo se descarga.

Fuentes:
- Mapa de suelos 1:25.000 (IDENA, WFS EDAFOL_Pol_Suelos25m, CC BY 4.0): polígonos con su unidad y hasta tres series de
  suelo, sin la proporción de cada una; se usa la primera (SERIE1). Cubre alrededor de un tercio de Navarra.
- Red de observaciones del mapa (IDENA, EDAFOL_Sym_RedObSuelos): coordenadas, unidad, serie y pedregosidad.
- Base de datos de muestras de suelo de España (ITACyL, Portal de Suelos de España): análisis de los mismos puntos
  (arena, limo, arcilla, materia orgánica y pH del horizonte superficial). Es un ZIP con toda España, sin API.
- SoilGrids: densidad aparente, capas por debajo de 30 cm y las zonas sin mapa o sin suelo (agua, roca, cascos urbanos).

Arcilla y arena por debajo de 30 cm: el valor de laboratorio más lo que cambian con la profundidad en SoilGrids. Con los
perfiles de las series publicados en PDF que se pudieron leer (10 a 30-60 cm y 7 a 60-100 cm), la arcilla de SoilGrids
tal cual no tenía relación con la medida (r -0,1; sesgo +3 y +5 puntos) y así sí (r 0,7; sesgo -0,8 y +0,2). Con
SoilGrids tal cual, además, todos los suelos de la zona de prueba salían del grupo hidrológico D.

Las muestras y las observaciones se unen por coordenadas (ETRS89 UTM 30N, al metro) y la tabla resultante se guarda en
una caché fuera del complemento. Los códigos de unidad son los mismos en toda Navarra: cada serie usa sus muestras de
toda la comunidad, no solo las de la zona del DEM. Arena/limo: límite de 0,05 mm (USDA), comprobado con el perfil
Pitillas 133 de la serie 13. La pedregosidad se toma de IDENA porque en la tabla de ITACyL "sin piedras" es un hueco.

No usa Qt, para poder probarlo sin QGIS.
"""

import csv
import json
import os
import shutil
import tempfile
import time
import zipfile
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from urllib.parse import urlencode
from urllib.request import Request

import numpy as np
from osgeo import gdal, ogr, osr
from . import red
from . import descarga_suelos as base
from .descarga_suelos import ErrorDescarga, _comprobar, _srs

URL_WFS = "https://idena.navarra.es/ogc/wfs"
URL_MUESTRAS = ("https://ftp.itacyl.es/cartografia/06_Edafologia/Muestras_Suelos/"
                "PtosMuestrasSuelosSpain_Etrs89_H30.zip")
ORIGEN = "Gobierno de Navarra"
EPSG = 25830
#Rectángulo de Navarra (EPSG:25830), para saber sin conexión si el DEM puede estar en el mapa
NAVARRA = (541000, 4640000, 687000, 4796000)
PAGINA = 1000 #máximo de elementos por petición del servidor de IDENA
MINIMO = 3 #muestras de la propia serie para no recurrir a las de sus unidades
DIAS_CACHE = 180
CACHE = "navarra_soil_samples.csv"
COLUMNAS = ["serie", "unidad", "clase", "arena", "limo", "arcilla", "mo", "ph", "gruesos"]


#DESCARGA

def _pedir(url, cancelado=None, intentos=3, avance=None, proxy=""):
    """Contenido de una URL (bytes), con reintentos. avance(bytes leídos, total); proxy: ver red.abrir"""
    for intento in range(intentos):
        _comprobar(cancelado)
        try:
            with red.abrir(Request(url, headers={"User-Agent": base.AGENTE}), timeout=40, proxy=proxy) as r:
                total, trozos, leido = int(r.headers.get("Content-Length") or 0), [], 0
                while True:
                    _comprobar(cancelado)
                    trozo = r.read(262144)
                    if not trozo:
                        break
                    trozos.append(trozo)
                    leido += len(trozo)
                    if avance:
                        avance(leido, total)
                if total and leido < total:
                    raise OSError("incomplete download")
                return b"".join(trozos)
        except OSError as e: #URLError, HTTPError y los tiempos de espera son OSError
            if intento == intentos - 1:
                sitio = "IDENA" if "idena" in url else "ITACyL"
                raise ErrorDescarga(f"The server of {sitio} did not answer ({e}). It may be down for a while: try "
                                    "again later or use SoilGrids.")
            time.sleep(1.5 * (intento + 1))


def _wfs(capa, orden, inicio=0, caja=None, campos=None, contar=False):
    p = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": "IDENA:" + capa}
    if contar:
        p["resultType"] = "hits"
    else:
        p.update(outputFormat="application/json", count=PAGINA, startIndex=inicio, sortBy=orden)
    if caja:
        p["bbox"] = ",".join(f"{v:.1f}" for v in caja) + f",urn:ogc:def:crs:EPSG::{EPSG}"
    if campos:
        p["propertyName"] = ",".join(campos)
    return URL_WFS + "?" + urlencode(p)


def _elementos(capa, orden, cancelado=None, caja=None, campos=None, avance=None):
    """Todos los elementos de una capa de IDENA (GeoJSON), página a página y de 4 en 4"""
    texto = _pedir(_wfs(capa, orden, caja=caja, contar=True), cancelado).decode("utf8", "replace")
    try:
        total = int(texto.split('numberMatched="')[1].split('"')[0])
    except (IndexError, ValueError):
        raise ErrorDescarga("IDENA gave an unexpected answer. Try again later or use SoilGrids.")
    if not total:
        return []
    proxy = red.proxy_qgis(URL_WFS) #aquí y no en cada hilo: el gestor de red de QGIS es un objeto de Qt por hilo
    paginas, hechas = {}, 0
    with ThreadPoolExecutor(max_workers=4) as grupo:
        futuros = {grupo.submit(_pedir, _wfs(capa, orden, i, caja, campos), cancelado, proxy=proxy): i
                   for i in range(0, total, PAGINA)}
        pendientes = set(futuros)
        try:
            while pendientes:
                _comprobar(cancelado)
                listos, pendientes = wait(pendientes, timeout=0.3, return_when=FIRST_COMPLETED)
                for f in listos:
                    try:
                        paginas[futuros[f]] = json.loads(f.result().decode("utf8"))["features"]
                    except (ValueError, KeyError):
                        raise ErrorDescarga("IDENA gave an unexpected answer. Try again later or use SoilGrids.")
                    hechas += 1
                    if avance:
                        avance(hechas / len(futuros))
        except BaseException:
            for f in futuros:
                f.cancel()
            raise
    unicos = {e["id"]: e for i in sorted(paginas) for e in paginas[i]}
    if len(unicos) < total: #un mapa a medias daría huecos sin avisar
        raise ErrorDescarga(f"IDENA sent only {len(unicos)} of {total} elements. Try again.")
    return list(unicos.values())


def _numero(valor):
    """Número de un campo (los de IDENA pueden llevar coma decimal), o None si falta (-9999)"""
    try:
        n = float(str(valor).replace(",", "."))
    except ValueError:
        return None
    return n if n >= 0 else None


def _leer_muestras(zip_local, carpeta, cancelado):
    """Muestras del Gobierno de Navarra del ZIP de ITACyL: {(x, y): (arena, limo, arcilla, mo, ph)}"""
    try:
        with zipfile.ZipFile(zip_local) as z:
            nombres = {os.path.splitext(n)[1].lower(): n for n in z.namelist()}
            for ext in (".shp", ".shx", ".dbf", ".cpg"):
                if ext not in nombres:
                    if ext == ".cpg":
                        continue
                    raise ErrorDescarga("The soil samples of ITACyL have changed and could not be read. Use SoilGrids.")
                _comprobar(cancelado)
                #Descomprimido: leer el .dbf dentro del ZIP es mucho más lento
                with z.open(nombres[ext]) as origen, open(os.path.join(carpeta, "muestras" + ext), "wb") as copia:
                    shutil.copyfileobj(origen, copia, 1 << 20)
    except zipfile.BadZipFile:
        raise ErrorDescarga("The soil samples of ITACyL were not downloaded well. Try again.")
    ds = ogr.Open(os.path.join(carpeta, "muestras.shp"))
    capa = ds.GetLayer(0) if ds is not None else None
    campos = ["Origen", "Arena_Porc", "Limo_Porc", "Arcilla_Po", "MO_Porc", "pH", "COOR_X_ETR", "COOR_Y_ETR",
              "ProfIni_Mu"]
    if capa is None or any(capa.GetLayerDefn().GetFieldIndex(c) < 0 for c in campos):
        raise ErrorDescarga("The soil samples of ITACyL have changed and could not be read. Use SoilGrids.")
    muestras = {}
    for n, f in enumerate(capa):
        if n % 2000 == 0:
            _comprobar(cancelado)
        if f.GetField("Origen") != ORIGEN:
            continue
        arena, limo, arcilla = (_numero(f.GetField(c)) for c in campos[1:4])
        if None in (arena, limo, arcilla) or not 95 <= arena + limo + arcilla <= 105:
            continue
        if (_numero(f.GetField("ProfIni_Mu")) or 0) > 10: #solo el horizonte superficial
            continue
        suma = (arena + limo + arcilla) / 100
        mo, ph = _numero(f.GetField("MO_Porc")), _numero(f.GetField("pH"))
        muestras[(round(f.GetField("COOR_X_ETR")), round(f.GetField("COOR_Y_ETR")))] = (
            arena / suma, limo / suma, arcilla / suma, mo, ph if ph else None)
    capa = None
    ds = None
    return muestras


def _clase(texto):
    """Clase de textura de CLASIF_HS ("Arcillo limosa, Mixta" -> "Arcillo limosa")"""
    return (texto or "").split(",")[0].strip()


def tabla_muestras(carpeta_cache, progreso, cancelado=None, desde=0.0, hasta=1.0):
    """Análisis de Navarra con su serie y su unidad (lista de diccionarios con COLUMNAS), de la caché si es reciente"""
    ruta = os.path.join(carpeta_cache, CACHE)

    def leer():
        try:
            with open(ruta, newline="", encoding="utf8") as f:
                filas = list(csv.DictReader(f))
            if len(filas) < 1000 or list(filas[0]) != COLUMNAS:
                return None
            return [{k: (_numero(v) if k in COLUMNAS[3:] else v) for k, v in fila.items()} for fila in filas]
        except (OSError, ValueError):
            return None

    guardada = leer()
    if guardada and time.time() - os.path.getmtime(ruta) < DIAS_CACHE * 86400:
        progreso(hasta, "Reading the lab analyses saved on this computer...")
        return guardada
    tramo = hasta - desde
    temporal = tempfile.mkdtemp(prefix="qannagnps_suelos_")
    try:
        texto = "Downloading the lab analyses (only the first time)..."
        progreso(desde, texto)
        contenido = _pedir(URL_MUESTRAS, cancelado,
                           avance=lambda n, t: progreso(desde + tramo * 0.4 * (n / t if t else 0), texto))
        zip_local = os.path.join(temporal, "muestras.zip")
        with open(zip_local, "wb") as f:
            f.write(contenido)
        progreso(desde + tramo * 0.4, "Reading the lab analyses (only the first time)...")
        muestras = _leer_muestras(zip_local, temporal, cancelado)
        texto_obs = "Downloading the observation points of IDENA (only the first time)..."
        progreso(desde + tramo * 0.6, texto_obs)
        puntos = _elementos("EDAFOL_Sym_RedObSuelos", "ETIQUETA", cancelado,
                            campos=["CUNIDAD", "SERIE", "X25830", "Y25830", "CLASIF_HS", "PIEDRAS_HS"],
                            avance=lambda x: progreso(desde + tramo * (0.6 + 0.4 * x), texto_obs))
        filas = []
        for punto in puntos:
            p = punto["properties"]
            x, y = _numero(p.get("X25830")), _numero(p.get("Y25830"))
            if x is None or y is None:
                continue
            x, y = round(x), round(y)
            m = next((muestras[(x + i, y + j)] for i in (0, -1, 1) for j in (0, -1, 1)
                      if (x + i, y + j) in muestras), None)
            if m is None:
                continue
            filas.append(dict(zip(COLUMNAS, [str(p.get("SERIE") or ""), str(p.get("CUNIDAD") or ""),
                                             _clase(p.get("CLASIF_HS")), *m, _numero(p.get("PIEDRAS_HS"))])))
        if len(filas) < 1000:
            raise ErrorDescarga("The lab analyses could not be matched with the points of IDENA (their format may have "
                                "changed). Use SoilGrids.")
        try: #sin caché también funciona: solo se vuelve a descargar la próxima vez
            os.makedirs(carpeta_cache, exist_ok=True)
            with open(ruta + ".tmp", "w", newline="", encoding="utf8") as f:
                escritor = csv.DictWriter(f, fieldnames=COLUMNAS)
                escritor.writeheader()
                for fila in filas:
                    escritor.writerow({k: "" if v is None else (round(v, 3) if isinstance(v, float) else v)
                                       for k, v in fila.items()})
            os.replace(ruta + ".tmp", ruta)
        except OSError:
            pass
        return filas
    except ErrorDescarga:
        if guardada: #sin servidor, mejor la tabla antigua que nada
            return guardada
        raise
    finally:
        shutil.rmtree(temporal, ignore_errors=True)


#ZONA

def _transformacion(origen, destino):
    return osr.CoordinateTransformation(origen, destino)


def _srs_navarra():
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(EPSG)
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return srs


def _rectangulo(xmin, ymin, xmax, ymax):
    anillo = ogr.Geometry(ogr.wkbLinearRing)
    for x, y in ((xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax), (xmin, ymin)):
        anillo.AddPoint_2D(x, y)
    g = ogr.Geometry(ogr.wkbPolygon)
    g.AddGeometry(anillo)
    return g


def caja_navarra(malla):
    """Rectángulo de la malla en EPSG:25830, o None si no toca Navarra"""
    g = _rectangulo(*malla["limites"])
    g.Segmentize((malla["limites"][2] - malla["limites"][0]) / 10)
    if g.Transform(_transformacion(_srs(malla["wkt"]), _srs_navarra())) != 0:
        return None
    x0, x1, y0, y1 = g.GetEnvelope()
    if x1 < NAVARRA[0] or x0 > NAVARRA[2] or y1 < NAVARRA[1] or y0 > NAVARRA[3]:
        return None
    return x0, y0, x1, y1


def cobertura_estimada(ruta_dem, cancelado=None):
    """Fracción aproximada de la zona del DEM con mapa de suelos (índice de municipios de IDENA, una petición corta)"""
    caja = caja_navarra(base.malla_de_dem(ruta_dem))
    if caja is None:
        return 0.0
    zona = _rectangulo(*caja)
    area = 0.0
    for e in _elementos("EDAFOL_Pol_Suelos25mMI", "CMUNICIPIO,GEOM_AREA", cancelado, caja):
        if e["properties"].get("SITUACION") == "Realizado" and e.get("geometry"):
            g = _valida(ogr.CreateGeometryFromJson(json.dumps(e["geometry"])))
            corte = g.Intersection(zona) if g is not None else None
            area += corte.GetArea() if corte is not None else 0.0
    return min(area / zona.GetArea(), 1.0)


def _valida(g):
    """Geometría sin errores (autointersecciones), o None"""
    if g is None or g.IsEmpty():
        return None
    if not g.IsValid():
        g = g.MakeValid() or g.Buffer(0)
    return g if g is not None and not g.IsEmpty() else None


def _solo_poligonos(g):
    """Parte poligonal de una geometría (los cortes pueden dejar líneas y puntos), o None"""
    if g is None or g.IsEmpty():
        return None
    if ogr.GT_Flatten(g.GetGeometryType()) == ogr.wkbPolygon:
        return g
    salida = ogr.Geometry(ogr.wkbMultiPolygon)
    for i in range(g.GetGeometryCount()):
        parte = _solo_poligonos(g.GetGeometryRef(i).Clone()) if ogr.GT_Flatten(
            g.GetGeometryRef(i).GetGeometryType()) != ogr.wkbLinearRing else None
        if parte is None:
            continue
        if ogr.GT_Flatten(parte.GetGeometryType()) == ogr.wkbPolygon:
            salida.AddGeometry(parte)
        else:
            for j in range(parte.GetGeometryCount()):
                salida.AddGeometry(parte.GetGeometryRef(j))
    return None if salida.IsEmpty() else salida


def _unir(geometrias):
    coleccion = ogr.Geometry(ogr.wkbMultiPolygon)
    for g in geometrias:
        if ogr.GT_Flatten(g.GetGeometryType()) == ogr.wkbPolygon:
            coleccion.AddGeometry(g)
        else:
            for i in range(g.GetGeometryCount()):
                coleccion.AddGeometry(g.GetGeometryRef(i))
    return coleccion.UnionCascaded()


#SUELOS

def sin_suelo(serie):
    """Recintos del mapa que no son un suelo: 0 agua y 900-999 roca, barrancos, canteras, vertederos y urbano"""
    return not serie.isdigit() or int(serie) == 0 or 900 <= int(serie) <= 999


def elegir_muestras(serie, unidades, clase, muestras):
    """(muestras de una serie, de dónde salen): las suyas; si son pocas, también las de las unidades en las que es la
    serie principal; si no hay ninguna, las de su clase de textura. ([], "") si tampoco"""
    propias = [m for m in muestras if m["serie"] == serie]
    if len(propias) < MINIMO:
        propias += [m for m in muestras if not m["serie"] and m["unidad"] in unidades]
    if propias:
        return propias, "series"
    if clase:
        de_clase = [m for m in muestras if m["clase"] == clase]
        if len(de_clase) >= MINIMO:
            return de_clase, "texture"
    return [], ""


def valores_superficie(elegidas):
    """Valores del horizonte superficial en las unidades de SoilGrids. Fracciones: la media (siguen sumando 100);
    materia orgánica, pH y piedras: la mediana (unas pocas muestras muy altas no la mueven)"""
    def mediana(campo):
        v = [m[campo] for m in elegidas if m[campo] is not None]
        return float(np.median(v)) if v else None
    mo = mediana("mo")
    return {"clay": float(np.mean([m["arcilla"] for m in elegidas])),
            "sand": float(np.mean([m["arena"] for m in elegidas])),
            "soc": mo / 1.724 * 10 if mo is not None else None, #% de materia orgánica -> g/kg de carbono
            "phh2o": mediana("ph"), "cfvo": mediana("gruesos")}


def poner_laboratorio(valores, superficie):
    """Pone en los valores de SoilGrids de una serie los del laboratorio (0-30 cm); la arcilla y la arena de debajo
    cambian con la profundidad lo mismo que en SoilGrids, pero desde el valor de laboratorio"""
    peso = {"0-5cm": 5, "5-15cm": 10, "15-30cm": 15}
    for prop, valor in superficie.items():
        if valor is None:
            continue
        if prop in ("clay", "sand"):
            cambio = valor - sum(valores[prop][d] * w for d, w in peso.items()) / 30
            for d in ("30-60cm", "60-100cm"):
                valores[prop][d] = min(max(valores[prop][d] + cambio, 1.0), 98.0)
        for d in peso:
            valores[prop][d] = valor


def descargar_suelos_navarra(ruta_dem, destino, carpeta_cache, progreso=None, cancelado=None):
    """Mapa de suelos de IDENA de la zona del DEM con los análisis de Navarra, y SoilGrids donde no hay. Mismo informe
    que descarga_suelos.descargar_suelos, con "cobertura", "muestras" y "detalle" ({Soil_ID: (origen, muestras)})"""
    progreso = progreso or (lambda fraccion, texto: None)
    malla = base.malla_de_dem(ruta_dem)
    caja = caja_navarra(malla)
    if caja is None:
        raise ErrorDescarga("The DEM is not in Navarra. Use SoilGrids.")
    texto = "Downloading the soil map of IDENA..."
    progreso(0.01, texto)
    elementos = _elementos("EDAFOL_Pol_Suelos25m", "ETIQUETA,GEOM_AREA,GEOM_PERI", cancelado, caja,
                           avance=lambda x: progreso(0.01 + 0.19 * x, texto))
    if not elementos:
        raise ErrorDescarga("The soil map of Navarra has not been made yet in the area of the DEM. Use SoilGrids.")
    muestras = tabla_muestras(carpeta_cache, progreso, cancelado, 0.20, 0.55)
    datos, rellenadas = base.leer_soilgrids(malla, progreso, cancelado, 0.55, 0.88)

    progreso(0.89, "Joining the map and the analyses...")
    zona = _rectangulo(*malla["limites"])
    area_zona = zona.GetArea()
    a_dem = _transformacion(_srs_navarra(), _srs(malla["wkt"]))
    series = {}
    for e in elementos:
        p = e["properties"]
        serie = str(p.get("SERIE1") or "").strip()
        if sin_suelo(serie) or not e.get("geometry"):
            continue
        g = ogr.CreateGeometryFromJson(json.dumps(e["geometry"]))
        g.FlattenTo2D()
        if g.Transform(a_dem) != 0:
            continue
        g = _valida(g)
        g = _solo_poligonos(g.Intersection(zona)) if g is not None else None
        if g is None:
            continue
        s = series.setdefault(serie, {"geometrias": [], "unidades": set(), "clases": {}})
        s["geometrias"].append(g)
        s["unidades"].add(str(p.get("CUNIDAD")))
        clase = _clase(p.get("CLASIF_HS1"))
        s["clases"][clase] = s["clases"].get(clase, 0) + g.GetArea()

    nfil, ncol = datos[("clay", "0-5cm")].shape
    suelos, capas, porcentajes, detalle, poligonos, usadas = [], [], {}, {}, [], []
    for serie in sorted(series, key=int):
        _comprobar(cancelado)
        s = series[serie]
        elegidas, origen = elegir_muestras(serie, s["unidades"], max(s["clases"], key=s["clases"].get), muestras)
        if not elegidas:
            continue #sin datos: esa zona queda para SoilGrids
        union = _solo_poligonos(_valida(_unir(s["geometrias"])))
        if union is None:
            continue
        #Celdas de SoilGrids que toca la serie: capas profundas y densidad
        valores = base.medias(datos, _mascara(union, malla, nfil, ncol))
        poner_laboratorio(valores, valores_superficie(elegidas))
        ident = f"NA_{serie}"
        suelo, filas = base.filas_suelo(ident, f"Navarra soil series {serie}", valores)
        suelos.append(suelo)
        capas.extend(filas)
        porcentajes[ident] = union.GetArea() / area_zona
        detalle[ident] = (origen, len(elegidas))
        usadas.append(union)
        fuente = "IDENA map + lab analyses" if origen == "series" else "IDENA map + mean of its texture class"
        for i in range(union.GetGeometryCount() if ogr.GT_Flatten(union.GetGeometryType()) != ogr.wkbPolygon else 1):
            parte = union if ogr.GT_Flatten(union.GetGeometryType()) == ogr.wkbPolygon else union.GetGeometryRef(i)
            poligonos.append((suelo, parte.Clone(), (fuente, len(elegidas))))
    if not suelos:
        raise ErrorDescarga("The soil map of IDENA has no soils with data in the area of the DEM. Use SoilGrids.")
    cobertura = sum(porcentajes.values())

    progreso(0.94, "Filling the rest of the area with SoilGrids...")
    _comprobar(cancelado)
    resto = _solo_poligonos(_valida(zona.Difference(_unir(usadas))))
    if resto is not None:
        codigo, suelos_sg, capas_sg, _ = base.agrupar_texturas(datos)
        areas = {}
        for n, g in base.poligonos_malla(codigo, malla):
            _comprobar(cancelado)
            corte = _solo_poligonos(g.Intersection(resto))
            if corte is None:
                continue
            suelo = suelos_sg[n - 1]
            areas[suelo["Soil_ID"]] = areas.get(suelo["Soil_ID"], 0.0) + corte.GetArea()
            poligonos.append((suelo, corte, ("SoilGrids 250 m", 0)))
        for suelo in suelos_sg:
            if suelo["Soil_ID"] in areas:
                suelos.append(suelo)
                capas.extend(c for c in capas_sg if c["Soil_ID"] == suelo["Soil_ID"])
                porcentajes[suelo["Soil_ID"]] = areas[suelo["Soil_ID"]] / area_zona
                detalle[suelo["Soil_ID"]] = ("SoilGrids", 0)
    progreso(0.97, "Saving the soil map...")
    base.escribir_mapa(destino, malla, poligonos, (("Source", ogr.OFTString), ("Lab_samples", ogr.OFTInteger)))
    progreso(1.0, "Done")
    return {"fuente": "IDENA", "destino": destino, "suelos": suelos, "capas": capas, "porcentajes": porcentajes,
            "rellenadas": rellenadas, "cobertura": min(cobertura, 1.0), "detalle": detalle,
            "muestras": sum(n for origen, n in detalle.values() if origen == "series")}


def _mascara(geometria, malla, nfil, ncol):
    """Celdas de la malla que toca una geometría"""
    xmin, _, _, ymax = malla["limites"]
    raster = gdal.GetDriverByName("MEM").Create("", ncol, nfil, 1, gdal.GDT_Byte)
    raster.SetGeoTransform((xmin, malla["celda"], 0, ymax, 0, -malla["celda"]))
    raster.SetProjection(malla["wkt"])
    vector = ogr.GetDriverByName("MEM" if int(gdal.VersionInfo()) >= 3110000 else "Memory").CreateDataSource("")
    capa = vector.CreateLayer("m", srs=_srs(malla["wkt"]))
    f = ogr.Feature(capa.GetLayerDefn())
    f.SetGeometry(geometria)
    capa.CreateFeature(f)
    gdal.RasterizeLayer(raster, [1], capa, burn_values=[1], options=["ALL_TOUCHED=TRUE"])
    mascara = raster.GetRasterBand(1).ReadAsArray() == 1
    f = None
    capa = None
    vector = None
    return mascara if mascara.any() else np.ones((nfil, ncol), dtype=bool)
