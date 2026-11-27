# -*- coding: utf-8 -*-
"""Descarga automática del modelo digital del terreno (DEM) de una zona, listo para TopAGNPS: en metros (UTM), con
celdas cuadradas, en formato ASCII grid (.asc) y en la carpeta Preprocessing_inputs del proyecto.

Fuentes (todas probadas):
- IGN España (servicio WCS del IDEE): MDT de 5 m y de 25 m de toda España. Sin clave.
- USGS 3DEP (ImageServer): EE. UU., unos 10 m. Sin clave.
- Copernicus DEM GLO-30 (ESA, en AWS Open Data, una tesela COG por grado): todo el mundo, 30 m. Sin clave.
- OpenTopography (API globaldem): SRTM, NASADEM, ALOS y Copernicus, todo el mundo, 30 m. Necesita una clave gratuita.

Los huecos de las fuentes regionales (fuera de España o de EE. UU., p. ej. una cuenca que cruza a Francia) se rellenan
con Copernicus 30 m. La parte de descarga no usa Qt, para poder probarla sin QGIS; la ventana va al final.

No se llama a gdal.UseExceptions(): cambiaría el comportamiento de GDAL en el resto del plugin, que comprueba los None.
"""

import math
import os
import shutil
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

import numpy as np
from osgeo import gdal, osr
from . import red

NODATA = -9999.0
#Por encima de estas celdas TopAGNPS va muy lento (se avisa); por encima del máximo no se descarga
CELDAS_RECOMENDADAS = 10_000_000
CELDAS_MAXIMAS = 60_000_000
#Tamaño máximo (en píxeles por lado) de cada petición a los servicios WCS / ImageServer
LADO_TESELA = 4000
AGENTE = "QAnnAGNPS (QGIS plugin)"

#Zonas (lon_min, lat_min, lon_max, lat_max) en WGS84
ZONAS_ESPANA = [(-9.6, 35.8, 4.6, 44.0), (-18.4, 27.5, -13.3, 29.6)]  #península y Baleares; Canarias
ZONA_CANARIAS = (-18.4, 27.5, -13.3, 29.6)
ZONAS_EEUU = [(-125.0, 24.3, -66.8, 49.6)]

URL_IGN = "https://servicios.idee.es/wcs-inspire/mdt"
URL_USGS = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage"
URL_COPERNICUS = ("https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_{lat}_00_{lon}_00_DEM/"
                  "Copernicus_DSM_COG_10_{lat}_00_{lon}_00_DEM.tif")
URL_OPENTOPOGRAPHY = "https://portal.opentopography.org/API/globaldem"
URL_CLAVE_OPENTOPOGRAPHY = "https://portal.opentopography.org/requestService?service=api"

#Fuentes: clave -> datos. "zonas" None = todo el mundo
FUENTES = {
    "ign5": {"nombre": "IGN Spain - MDT05 (5 m)", "celda": 5, "zonas": ZONAS_ESPANA, "clave_api": False,
             "descripcion": "Official DEM of Spain from LiDAR, 5 m. Only Spain."},
    "ign25": {"nombre": "IGN Spain - MDT25 (25 m)", "celda": 25, "zonas": ZONAS_ESPANA, "clave_api": False,
              "descripcion": "Official DEM of Spain, 25 m. Only Spain; for large areas."},
    "usgs": {"nombre": "USGS 3DEP - United States (10 m)", "celda": 10, "zonas": ZONAS_EEUU, "clave_api": False,
             "descripcion": "Official DEM of the United States (1/3 arc-second, about 10 m). Only the USA."},
    "cop30": {"nombre": "Copernicus GLO-30 - worldwide (30 m)", "celda": 30, "zonas": None, "clave_api": False,
              "descripcion": "Global DEM of the European Space Agency, 30 m. Any place of the world."},
    "ot_COP30": {"nombre": "OpenTopography - Copernicus (30 m, API key)", "celda": 30, "zonas": None,
                 "clave_api": True, "descripcion": "Copernicus GLO-30 through OpenTopography."},
    "ot_SRTMGL1": {"nombre": "OpenTopography - SRTM (30 m, API key)", "celda": 30, "zonas": None, "clave_api": True,
                   "descripcion": "NASA Shuttle Radar Topography Mission, 30 m (between 60° N and 56° S)."},
    "ot_NASADEM": {"nombre": "OpenTopography - NASADEM (30 m, API key)", "celda": 30, "zonas": None,
                   "clave_api": True, "descripcion": "Reprocessed SRTM (NASA), 30 m (between 60° N and 56° S)."},
    "ot_AW3D30": {"nombre": "OpenTopography - ALOS AW3D30 (30 m, API key)", "celda": 30, "zonas": None,
                  "clave_api": True, "descripcion": "JAXA ALOS World 3D, 30 m."},
}


class ErrorDescarga(Exception):
    """Algo que impide la descarga, con un mensaje para el usuario"""


class Cancelado(Exception):
    """El usuario ha cancelado la descarga"""


#ZONA Y MALLA

def en_zonas(lon, lat, zonas):
    return zonas is None or any(x0 <= lon <= x1 and y0 <= lat <= y1 for x0, y0, x1, y1 in zonas)


def centro(rect):
    return (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2


def fuentes_disponibles(rect):
    """Claves de las fuentes que cubren el centro de la zona rect (lon_min, lat_min, lon_max, lat_max)"""
    lon, lat = centro(rect)
    return [clave for clave, f in FUENTES.items() if en_zonas(lon, lat, f["zonas"])]


def crs_destino(rect):
    """EPSG en metros de la zona: UTM del huso del centro (ETRS89 en Europa, REGCAN95 en Canarias, WGS84 fuera)"""
    lon, lat = centro(rect)
    if en_zonas(lon, lat, [ZONA_CANARIAS]):
        return 4083
    huso = min(max(int((lon + 180) // 6) + 1, 1), 60)
    if 34 <= lat <= 72 and -30 <= lon <= 45 and 28 <= huso <= 38:
        return 25800 + huso
    return (32600 if lat >= 0 else 32700) + huso


def _srs(epsg):
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(int(epsg))
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return srs


def transformar_limites(limites, epsg_origen, epsg_destino):
    """Rectángulo (xmin, ymin, xmax, ymax) en otro CRS: el que contiene todo el borde transformado"""
    if int(epsg_origen) == int(epsg_destino):
        return tuple(limites)
    transformacion = osr.CoordinateTransformation(_srs(epsg_origen), _srs(epsg_destino))
    return tuple(transformacion.TransformBounds(*limites, 21))


def preparar_malla(rect, celda, margen_pct=10, epsg=None):
    """Malla del DEM: la zona rect (WGS84) en metros, con un margen alrededor (porcentaje de su lado mayor) y ajustada
    a múltiplos del tamaño de celda"""
    epsg = epsg or crs_destino(rect)
    xmin, ymin, xmax, ymax = transformar_limites(rect, 4326, epsg)
    margen = max(xmax - xmin, ymax - ymin) * max(margen_pct, 0) / 100.0
    xmin, ymin, xmax, ymax = xmin - margen, ymin - margen, xmax + margen, ymax + margen
    xmin, ymin = math.floor(xmin / celda) * celda, math.floor(ymin / celda) * celda
    xmax, ymax = math.ceil(xmax / celda) * celda, math.ceil(ymax / celda) * celda
    ncol, nfil = int(round((xmax - xmin) / celda)), int(round((ymax - ymin) / celda))
    return {"epsg": epsg, "limites": (xmin, ymin, xmax, ymax), "celda": float(celda), "ncol": ncol, "nfil": nfil}


def celdas(malla):
    return malla["ncol"] * malla["nfil"]


def megas_asc(malla):
    #Unos 8 caracteres por celda en el .asc (valor con 2 decimales y separador)
    return celdas(malla) * 8 / 1e6


def fuente_automatica(rect, margen_pct=10):
    """Mejor fuente sin clave para la zona: IGN en España (5 m si no sale demasiado grande; si no, 25 m), USGS en
    EE. UU. y Copernicus 30 m en el resto"""
    disponibles = fuentes_disponibles(rect)
    if "ign5" in disponibles:
        return "ign5" if celdas(preparar_malla(rect, 5, margen_pct)) <= CELDAS_RECOMENDADAS else "ign25"
    if "usgs" in disponibles:
        return "usgs"
    return "cop30"


#DESCARGAS

def _comprobar(cancelado):
    if cancelado is not None and cancelado():
        raise Cancelado()


def descargar_url(url, destino, cancelado=None, intentos=3):
    """Descarga url en destino. Si el servidor no devuelve un GeoTIFF (p. ej. un mensaje de error en XML o JSON), lanza
    ErrorDescarga con ese mensaje"""
    peticion = urllib.request.Request(url, headers={"User-Agent": AGENTE})
    for intento in range(intentos):
        _comprobar(cancelado)
        try:
            with red.abrir(peticion, timeout=180) as respuesta, open(destino, "wb") as salida:
                while True:
                    _comprobar(cancelado)
                    bloque = respuesta.read(1 << 20)
                    if not bloque:
                        break
                    salida.write(bloque)
            break
        except urllib.error.HTTPError as e:
            cuerpo = e.read()[:600].decode("utf8", "ignore").strip()
            raise ErrorDescarga(f"The server answered with an error ({e.code} {e.reason}). {cuerpo}".strip())
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if intento == intentos - 1:
                raise ErrorDescarga(f"Could not connect to the server ({getattr(e, 'reason', e)}). Check the internet "
                                    "connection (and the proxy, if your network uses one).")
            time.sleep(2 * (intento + 1))
    with open(destino, "rb") as f:
        cabecera = f.read(4)
    if cabecera not in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
        with open(destino, "rb") as f:
            texto = f.read(600).decode("utf8", "ignore").strip()
        raise ErrorDescarga(f"The server did not return elevation data: {texto}")
    return destino


def _abrir(ruta):
    ds = gdal.Open(ruta)
    if ds is None:
        raise ErrorDescarga(f"GDAL could not open {ruta}: {gdal.GetLastErrorMsg()}")
    return ds


def _teselas_malla(limites, celda):
    """Trozos (xmin, ymin, xmax, ymax, ncol, nfil) de como mucho LADO_TESELA píxeles por lado"""
    xmin, ymin, xmax, ymax = limites
    paso = LADO_TESELA * celda
    trozos = []
    y = ymin
    while y < ymax - celda / 2:
        y2 = min(y + paso, ymax)
        x = xmin
        while x < xmax - celda / 2:
            x2 = min(x + paso, xmax)
            trozos.append((x, y, x2, y2, int(round((x2 - x) / celda)), int(round((y2 - y) / celda))))
            x = x2
        y = y2
    return trozos


def _origen_ign(malla, celda_fuente, carpeta, progreso, cancelado):
    """Teselas del MDT del IGN (WCS 2.0.1) que cubren la malla, en su CRS (ETRS89 UTM 30 o REGCAN95 UTM 28).
    Fuera de España el servicio devuelve 0: se toma como sin datos"""
    canarias = int(malla["epsg"]) == 4083
    epsg_ign = 4083 if canarias else 25830
    cobertura = f"Elevacion{epsg_ign}_{int(celda_fuente)}"
    limites = transformar_limites(malla["limites"], malla["epsg"], epsg_ign)
    c = float(celda_fuente)
    limites = (math.floor(limites[0] / c) * c - 2 * c, math.floor(limites[1] / c) * c - 2 * c,
               math.ceil(limites[2] / c) * c + 2 * c, math.ceil(limites[3] / c) * c + 2 * c)
    ficheros = []
    trozos = _teselas_malla(limites, c)
    for i, (x0, y0, x1, y1, _, _) in enumerate(trozos):
        progreso(0.05 + 0.6 * i / len(trozos), f"Downloading from the IGN ({i + 1} of {len(trozos)})...")
        parametros = [("SERVICE", "WCS"), ("VERSION", "2.0.1"), ("REQUEST", "GetCoverage"), ("COVERAGEID", cobertura),
                      ("FORMAT", "image/tiff"), ("SUBSET", f"x({x0:.0f},{x1:.0f})"), ("SUBSET", f"y({y0:.0f},{y1:.0f})")]
        destino = os.path.join(carpeta, f"ign_{i}.tif")
        descargar_url(URL_IGN + "?" + urllib.parse.urlencode(parametros), destino, cancelado)
        ficheros.append(destino)
    return ficheros, 0


def _origen_usgs(malla, carpeta, progreso, cancelado):
    """Teselas de USGS 3DEP pedidas directamente en la malla (el servidor reproyecta a la UTM)"""
    ficheros = []
    trozos = _teselas_malla(malla["limites"], malla["celda"])
    for i, (x0, y0, x1, y1, ncol, nfil) in enumerate(trozos):
        progreso(0.05 + 0.6 * i / len(trozos), f"Downloading from the USGS ({i + 1} of {len(trozos)})...")
        parametros = {"bbox": f"{x0},{y0},{x1},{y1}", "bboxSR": malla["epsg"], "imageSR": malla["epsg"],
                      "size": f"{ncol},{nfil}", "format": "tiff", "pixelType": "F32", "noData": NODATA,
                      "noDataInterpretation": "esriNoDataMatchAny",
                      "interpolation": "RSP_BilinearInterpolation", "f": "image"}
        destino = os.path.join(carpeta, f"usgs_{i}.tif")
        descargar_url(URL_USGS + "?" + urllib.parse.urlencode(parametros), destino, cancelado)
        ficheros.append(destino)
    return ficheros, NODATA


def _origen_copernicus(malla, progreso, cancelado):
    """Teselas COG de Copernicus GLO-30 (1 x 1 grado) que tocan la malla. Se leen por internet (/vsicurl/): GDAL solo
    descarga la parte que hace falta. Las del mar no existen (404) y se saltan"""
    gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    red.configurar_gdal()
    gdal.SetConfigOption("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif")
    lon0, lat0, lon1, lat1 = transformar_limites(malla["limites"], malla["epsg"], 4326)
    teselas = [(la, lo) for la in range(math.floor(lat0), math.floor(lat1) + 1)
               for lo in range(math.floor(lon0), math.floor(lon1) + 1)]
    if len(teselas) > 64:
        raise ErrorDescarga("The area is too large for a DEM download (more than 64 tiles of 1 degree).")
    rutas = []
    gdal.PushErrorHandler("CPLQuietErrorHandler")
    try:
        for i, (la, lo) in enumerate(teselas):
            _comprobar(cancelado)
            progreso(0.05 + 0.1 * i / len(teselas), "Looking for the Copernicus tiles...")
            nombre_lat = f"{'N' if la >= 0 else 'S'}{abs(la):02d}"
            nombre_lon = f"{'E' if lo >= 0 else 'W'}{abs(lo):03d}"
            ruta = "/vsicurl/" + URL_COPERNICUS.format(lat=nombre_lat, lon=nombre_lon)
            if gdal.Open(ruta) is not None:
                rutas.append(ruta)
    finally:
        gdal.PopErrorHandler()
    if not rutas:
        raise ErrorDescarga("Copernicus has no data for this area (it may be sea), or the server could not be "
                            "reached. Check the internet connection.")
    return rutas, None


def _origen_opentopography(malla, tipo, clave_api, carpeta, progreso, cancelado):
    if not clave_api:
        raise ErrorDescarga("OpenTopography needs an API key (free). Get one at " + URL_CLAVE_OPENTOPOGRAPHY +
                            " and type it in the window.")
    oeste, sur, este, norte = transformar_limites(malla["limites"], malla["epsg"], 4326)
    margen = 0.002
    parametros = {"demtype": tipo, "south": sur - margen, "north": norte + margen, "west": oeste - margen,
                  "east": este + margen, "outputFormat": "GTiff", "API_Key": clave_api}
    progreso(0.1, "Downloading from OpenTopography...")
    destino = os.path.join(carpeta, "opentopography.tif")
    try:
        descargar_url(URL_OPENTOPOGRAPHY + "?" + urllib.parse.urlencode(parametros), destino, cancelado)
    except ErrorDescarga as e:
        if "(401" in str(e) or "(403" in str(e):
            raise ErrorDescarga("OpenTopography did not accept the API key. Check it (" + URL_CLAVE_OPENTOPOGRAPHY + ").")
        raise
    return [destino], None


def _a_malla(ficheros, nodata_origen, malla, carpeta, nombre):
    """Lee las teselas descargadas (un mosaico virtual) remuestreadas a la malla: matriz float32 con NODATA"""
    vrt = os.path.join(carpeta, nombre + ".vrt")
    mosaico = gdal.BuildVRT(vrt, ficheros, **({"srcNodata": nodata_origen} if nodata_origen is not None else {}))
    if mosaico is None:
        raise ErrorDescarga(f"The downloaded tiles could not be joined: {gdal.GetLastErrorMsg()}")
    mosaico = None
    destino = os.path.join(carpeta, nombre + "_malla.tif")
    resultado = gdal.Warp(destino, vrt, dstSRS=f"EPSG:{malla['epsg']}", outputBounds=malla["limites"],
                          xRes=malla["celda"], yRes=malla["celda"], resampleAlg="bilinear",
                          dstNodata=NODATA, outputType=gdal.GDT_Float32, multithread=True,
                          **({"srcNodata": nodata_origen} if nodata_origen is not None else {}))
    if resultado is None:
        raise ErrorDescarga(f"The DEM could not be reprojected: {gdal.GetLastErrorMsg()}")
    matriz = resultado.GetRasterBand(1).ReadAsArray().astype(np.float32)
    resultado = None
    #Valores imposibles (sin datos no declarado de algunos servicios) también son sin datos
    matriz[(matriz < -1000) | (matriz > 9000) | ~np.isfinite(matriz)] = NODATA
    return matriz


def _origen(clave, malla, carpeta, clave_api, progreso, cancelado):
    if clave in ("ign5", "ign25"):
        return _origen_ign(malla, FUENTES[clave]["celda"], carpeta, progreso, cancelado)
    if clave == "usgs":
        return _origen_usgs(malla, carpeta, progreso, cancelado)
    if clave == "cop30":
        return _origen_copernicus(malla, progreso, cancelado)
    if clave.startswith("ot_"):
        return _origen_opentopography(malla, clave[3:], clave_api, carpeta, progreso, cancelado)
    raise ErrorDescarga(f"Unknown DEM source: {clave}")


def escribir_asc(matriz, malla, destino):
    """Escribe la matriz como ASCII grid (.asc, con su .prj), con celdas cuadradas (CELLSIZE) como pide TopAGNPS"""
    memoria = gdal.GetDriverByName("MEM").Create("", malla["ncol"], malla["nfil"], 1, gdal.GDT_Float32)
    xmin, _, _, ymax = malla["limites"]
    memoria.SetGeoTransform((xmin, malla["celda"], 0, ymax, 0, -malla["celda"]))
    memoria.SetProjection(_srs(malla["epsg"]).ExportToWkt())
    banda = memoria.GetRasterBand(1)
    banda.SetNoDataValue(NODATA)
    banda.WriteArray(matriz)
    salida = gdal.Translate(destino, memoria, format="AAIGrid",
                            creationOptions=["FORCE_CELLSIZE=TRUE", "DECIMAL_PRECISION=2"])
    if salida is None:
        raise ErrorDescarga(f"The DEM could not be written to {destino}: {gdal.GetLastErrorMsg()}")
    salida = None
    memoria = None


def descargar_dem(rect, clave_fuente, destino, celda=None, margen_pct=10, clave_api="", progreso=None, cancelado=None):
    """Descarga el DEM de la zona rect (lon_min, lat_min, lon_max, lat_max en WGS84) de la fuente clave_fuente y lo
    escribe en destino (.asc). Devuelve un informe (dict). progreso(fracción, texto); cancelado() -> True para parar"""
    progreso = progreso or (lambda fraccion, texto: None)
    fuente = FUENTES[clave_fuente]
    celda = float(celda or fuente["celda"])
    malla = preparar_malla(rect, celda, margen_pct)
    if celdas(malla) > CELDAS_MAXIMAS:
        raise ErrorDescarga(f"The DEM would have {celdas(malla):,} cells, too many for TopAGNPS. Choose a smaller "
                            "area or a larger cell size.")
    carpeta = tempfile.mkdtemp(prefix="qannagnps_dem_")
    try:
        progreso(0.02, f"Preparing the download ({fuente['nombre']})...")
        ficheros, nodata = _origen(clave_fuente, malla, carpeta, clave_api, progreso, cancelado)
        _comprobar(cancelado)
        progreso(0.7, "Reprojecting to meters...")
        matriz = _a_malla(ficheros, nodata, malla, carpeta, "principal")
        rellenado = 0.0
        huecos = matriz == NODATA
        #Huecos de una fuente regional (fuera de España / EE. UU.): se rellenan con Copernicus 30 m
        if huecos.any() and clave_fuente in ("ign5", "ign25", "usgs"):
            _comprobar(cancelado)
            progreso(0.75, "Filling the areas without data with Copernicus (30 m)...")
            try:
                relleno = _a_malla(*_origen_copernicus(malla, lambda f, t: None, cancelado), malla, carpeta, "relleno")
                usar = huecos & (relleno != NODATA)
                matriz[usar] = relleno[usar]
                rellenado = float(usar.mean())
            except ErrorDescarga:
                pass
        sin_datos = float((matriz == NODATA).mean())
        if sin_datos >= 0.999:
            raise ErrorDescarga(f"{fuente['nombre']} has no data for this area. Choose another source.")
        _comprobar(cancelado)
        progreso(0.9, "Writing the .asc file...")
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        escribir_asc(matriz, malla, destino)
        validos = matriz[matriz != NODATA]
        progreso(1.0, "Done")
        return {"destino": destino, "fuente": fuente["nombre"], "epsg": malla["epsg"], "celda": celda,
                "ncol": malla["ncol"], "nfil": malla["nfil"], "rellenado": rellenado, "sin_datos": sin_datos,
                "z_min": float(validos.min()), "z_max": float(validos.max())}
    finally:
        shutil.rmtree(carpeta, ignore_errors=True)


def cuenca_toca_borde(ruta_celdas):
    """True si alguna celda de la cuenca (AnnAGNPS_Cell_IDs.asc de TopAGNPS, en la malla del DEM) está en el borde del
    DEM: la cuenca puede estar cortada (le falta la parte que queda fuera del DEM). None si no se puede leer"""
    ds = gdal.Open(ruta_celdas)
    if ds is None:
        return None
    banda = ds.GetRasterBand(1)
    matriz = banda.ReadAsArray()
    nodata = banda.GetNoDataValue()
    ds = None
    if matriz is None or matriz.size == 0:
        return None
    cuenca = matriz > 0
    if nodata is not None:
        cuenca &= matriz != nodata
    if not cuenca.any():
        return None
    return bool(cuenca[0, :].any() or cuenca[-1, :].any() or cuenca[:, 0].any() or cuenca[:, -1].any())


#VENTANA (QGIS)

def _texto_area(rect):
    """ "3.2 x 2.1 km" de una zona en WGS84"""
    malla = preparar_malla(rect, 1, 0)
    xmin, ymin, xmax, ymax = malla["limites"]
    return f"{(xmax - xmin) / 1000:.1f} x {(ymax - ymin) / 1000:.1f} km"


def crear_ventana(iface, padre, estilo, carpeta_destino, al_terminar, ventanas_ocultar=()):
    """Ventana de descarga del DEM (no modal, para poder dibujar la zona en el mapa). carpeta_destino: carpeta del .asc
    (Preprocessing_inputs). al_terminar(informe): se llama al acabar bien la descarga. ventanas_ocultar: ventanas del
    plugin que se esconden mientras se dibuja en el mapa"""
    from qgis.PyQt import QtWidgets
    from qgis.PyQt.QtCore import Qt, pyqtSignal, QSettings
    from qgis.PyQt.QtGui import QColor
    from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry,
                           QgsMapLayerProxyModel, QgsPointXY, QgsProject, QgsRectangle, QgsTask, QgsWkbTypes)
    from qgis.gui import QgsMapLayerComboBox, QgsMapTool, QgsMapToolExtent, QgsRubberBand

    CLAVE_AJUSTES = "qannagnps/opentopography_api_key"
    WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")
    POLIGONO = QgsWkbTypes.PolygonGeometry
    #Widgets que se desactivan mientras se descarga
    ENTRADAS = ("b_rectangulo", "b_puntos", "b_vista", "b_capa", "combo_capa", "chk_margen", "spin_margen",
                "combo_fuente", "spin_celda", "linea_clave")

    def banda_goma(lienzo, color, discontinua=False):
        banda = QgsRubberBand(lienzo, POLIGONO)
        banda.setStrokeColor(QColor(color))
        relleno = QColor(color)
        relleno.setAlpha(0 if discontinua else 35)
        banda.setFillColor(relleno)
        banda.setWidth(2)
        if discontinua:
            banda.setLineStyle(Qt.PenStyle.DashLine)
        return banda

    class HerramientaRectangulo(QgsMapTool):
        """Arrastrar un rectángulo; Esc cancela. Mientras se arrastra: rectángulo azul translúcido con marcas en las
        esquinas, el resto del mapa oscurecido y, junto al cursor, el ancho x alto y la superficie de la zona"""
        extentChanged = pyqtSignal(QgsRectangle)
        cancelada = pyqtSignal()

        def __init__(self, lienzo):
            super().__init__(lienzo)
            self.lienzo = lienzo
            self.inicio = None
            self.setCursor(Qt.CursorShape.CrossCursor)
            #Sombra: la vista del mapa con un agujero en la zona elegida
            self.sombra = QgsRubberBand(lienzo, POLIGONO)
            self.sombra.setFillColor(QColor(15, 25, 40, 90))
            self.sombra.setStrokeColor(QColor(0, 0, 0, 0))
            self.sombra.setWidth(0)
            #Rectángulo: halo blanco debajo y borde azul encima, para que se vea sobre cualquier fondo (ortofoto, OSM)
            self.halo = QgsRubberBand(lienzo, POLIGONO)
            self.halo.setFillColor(QColor(0, 0, 0, 0))
            self.halo.setStrokeColor(QColor(255, 255, 255, 230))
            self.halo.setWidth(5)
            self.banda = QgsRubberBand(lienzo, POLIGONO)
            self.banda.setFillColor(QColor(0, 102, 255, 14))
            self.banda.setStrokeColor(QColor("#0066ff"))
            self.banda.setWidth(2)
            #Marcas en las esquinas
            self.esquinas = QgsRubberBand(lienzo, QgsWkbTypes.PointGeometry)
            icono = getattr(QgsRubberBand, "ICON_FULL_BOX", None)
            if icono is None:
                icono = QgsRubberBand.IconType.ICON_FULL_BOX
            self.esquinas.setIcon(icono)
            self.esquinas.setIconSize(9)
            self.esquinas.setColor(QColor("#0066ff"))
            self.esquinas.setFillColor(QColor("white"))
            self.esquinas.setStrokeColor(QColor("#0066ff"))
            self.esquinas.setWidth(2)
            #Etiqueta con las medidas, junto al cursor
            self.etiqueta = QtWidgets.QLabel(lienzo)
            self.etiqueta.setStyleSheet(
                "QLabel { background-color: rgba(20, 32, 48, 215); color: white; border-radius: 6px; "
                "padding: 4px 9px; font-size: 9pt; }")
            self.etiqueta.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.etiqueta.hide()

        def medidas(self, rect):
            """'2.35 x 1.80 km · 4.23 km²' (distancias sobre el elipsoide, en el CRS del mapa)"""
            from qgis.core import QgsDistanceArea
            distancia = QgsDistanceArea()
            distancia.setSourceCrs(self.lienzo.mapSettings().destinationCrs(), QgsProject.instance().transformContext())
            distancia.setEllipsoid(QgsProject.instance().ellipsoid() or "WGS84")
            try:
                ancho = distancia.measureLine(QgsPointXY(rect.xMinimum(), rect.center().y()),
                                              QgsPointXY(rect.xMaximum(), rect.center().y()))
                alto = distancia.measureLine(QgsPointXY(rect.center().x(), rect.yMinimum()),
                                             QgsPointXY(rect.center().x(), rect.yMaximum()))
            except Exception:
                return ""
            if max(ancho, alto) < 1000:
                return f"{ancho:,.0f} × {alto:,.0f} m  ·  {ancho * alto / 10000:,.1f} ha"
            return f"{ancho / 1000:,.2f} × {alto / 1000:,.2f} km  ·  {ancho * alto / 1e6:,.2f} km²"

        def mostrar_etiqueta(self, texto, posicion):
            self.etiqueta.setText(texto)
            self.etiqueta.adjustSize()
            x, y = posicion.x() + 16, posicion.y() + 16
            #Que no se salga del mapa
            x = min(x, self.lienzo.width() - self.etiqueta.width() - 4)
            y = min(y, self.lienzo.height() - self.etiqueta.height() - 4)
            self.etiqueta.move(max(x, 4), max(y, 4))
            self.etiqueta.show()
            self.etiqueta.raise_()

        def dibujar(self, rect):
            esquinas = [QgsPointXY(rect.xMinimum(), rect.yMinimum()), QgsPointXY(rect.xMaximum(), rect.yMinimum()),
                        QgsPointXY(rect.xMaximum(), rect.yMaximum()), QgsPointXY(rect.xMinimum(), rect.yMaximum())]
            for banda in (self.banda, self.halo):
                banda.setToGeometry(QgsGeometry.fromRect(rect), None)
            vista = self.lienzo.extent()
            vista = vista.buffered(max(vista.width(), vista.height()))
            exterior = [QgsPointXY(vista.xMinimum(), vista.yMinimum()), QgsPointXY(vista.xMaximum(), vista.yMinimum()),
                        QgsPointXY(vista.xMaximum(), vista.yMaximum()), QgsPointXY(vista.xMinimum(), vista.yMaximum())]
            self.sombra.setToGeometry(QgsGeometry.fromPolygonXY([exterior, esquinas]), None)
            self.esquinas.reset(QgsWkbTypes.PointGeometry)
            for punto in esquinas:
                self.esquinas.addPoint(punto)

        def limpiar(self):
            for banda in (self.sombra, self.halo, self.banda):
                banda.reset(POLIGONO)
            self.esquinas.reset(QgsWkbTypes.PointGeometry)
            self.etiqueta.hide()

        def canvasPressEvent(self, evento):
            if evento.button() == Qt.MouseButton.LeftButton:
                self.inicio = (QgsPointXY(evento.mapPoint()), evento.pos())

        def canvasMoveEvent(self, evento):
            if self.inicio is None:
                self.mostrar_etiqueta("Click and drag around the watershed", evento.pos())
                return
            rect = QgsRectangle(self.inicio[0], QgsPointXY(evento.mapPoint()))
            rect.normalize()
            self.dibujar(rect)
            self.mostrar_etiqueta(self.medidas(rect), evento.pos())

        def canvasReleaseEvent(self, evento):
            if self.inicio is None or evento.button() != Qt.MouseButton.LeftButton:
                return
            punto, pixel = self.inicio
            self.inicio = None
            #Un clic sin arrastrar no es una zona
            if (evento.pos() - pixel).manhattanLength() < 6:
                self.limpiar()
                return
            rect = QgsRectangle(punto, QgsPointXY(evento.mapPoint()))
            rect.normalize()
            self.limpiar()
            self.extentChanged.emit(rect)

        def keyPressEvent(self, evento):
            if evento.key() == Qt.Key.Key_Escape:
                self.limpiar()
                self.cancelada.emit()

        def deactivate(self):
            self.inicio = None
            self.limpiar()
            super().deactivate()


    class HerramientaPuntos(QgsMapTool):
        """Cuatro clics: la zona es el rectángulo que los contiene. Esc cancela, clic derecho quita el último punto"""
        terminada = pyqtSignal(list)
        cancelada = pyqtSignal()

        def __init__(self, lienzo):
            super().__init__(lienzo)
            self.puntos = []
            self.banda = banda_goma(lienzo, "#e69138")

        def dibujar(self, extra=None):
            puntos = self.puntos + ([extra] if extra is not None else [])
            self.banda.reset(POLIGONO)
            for punto in puntos:
                self.banda.addPoint(punto)

        def canvasMoveEvent(self, evento):
            if self.puntos:
                self.dibujar(QgsPointXY(evento.mapPoint()))

        def canvasReleaseEvent(self, evento):
            if evento.button() == Qt.MouseButton.RightButton:
                if self.puntos:
                    self.puntos.pop()
                self.dibujar()
                return
            self.puntos.append(QgsPointXY(evento.mapPoint()))
            self.dibujar()
            if len(self.puntos) == 4:
                puntos = list(self.puntos)
                self.puntos = []
                self.terminada.emit(puntos)

        def keyPressEvent(self, evento):
            if evento.key() == Qt.Key.Key_Escape:
                self.cancelada.emit()

        def deactivate(self):
            self.puntos = []
            self.banda.reset(POLIGONO)
            super().deactivate()

    class VentanaDescargaDem(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(padre)
            self.lienzo = iface.mapCanvas()
            self.rect = None
            self.tarea = None
            self.herramienta = None
            self.herramienta_anterior = None
            self.ocultas = []
            self.mensaje_mapa = None
            self.texto_estado = ""
            self.setWindowTitle("Download DEM")
            self.setStyleSheet(estilo)
            self.setMinimumWidth(620)
            gris = "color: #55606b;"
            caja = QtWidgets.QVBoxLayout(self)
            caja.setSpacing(8)

            intro = QtWidgets.QLabel(
                "Downloads the digital elevation model (DEM) of the area you choose, ready for TopAGNPS: in meters, "
                "with square cells, as an .asc file in the Preprocessing_inputs folder of the project. It is added to "
                "QGIS and chosen as the DEM raster.")
            intro.setWordWrap(True)
            intro.setStyleSheet(gris)
            caja.addWidget(intro)

            def titulo(texto):
                etiqueta = QtWidgets.QLabel(texto)
                etiqueta.setStyleSheet("font-weight: bold; font-size: 11pt; color: #1f3b5c; margin-top: 6px;")
                caja.addWidget(etiqueta)

            #1. Zona
            titulo("1. Area")
            fila = QtWidgets.QHBoxLayout()
            self.b_rectangulo = QtWidgets.QPushButton("Draw a rectangle")
            self.b_puntos = QtWidgets.QPushButton("Click 4 points")
            self.b_vista = QtWidgets.QPushButton("Current map view")
            self.b_rectangulo.setToolTip("Drag a rectangle on the QGIS map (Esc cancels).")
            self.b_puntos.setToolTip("Click 4 points around the watershed on the QGIS map; the DEM covers the rectangle "
                                     "that contains them. Right click removes the last point, Esc cancels.")
            self.b_vista.setToolTip("The area shown now in the QGIS map.")
            for boton in (self.b_rectangulo, self.b_puntos, self.b_vista):
                fila.addWidget(boton)
            caja.addLayout(fila)
            fila = QtWidgets.QHBoxLayout()
            fila.addWidget(QtWidgets.QLabel("Extent of a layer:"))
            self.combo_capa = QgsMapLayerComboBox()
            self.combo_capa.setFilters(QgsMapLayerProxyModel.RasterLayer | QgsMapLayerProxyModel.PolygonLayer |
                                       QgsMapLayerProxyModel.LineLayer | QgsMapLayerProxyModel.PointLayer)
            self.combo_capa.setAllowEmptyLayer(True)
            self.combo_capa.setLayer(None)
            self.combo_capa.setToolTip("For example a watershed boundary or a study area you already have.")
            fila.addWidget(self.combo_capa, 1)
            self.b_capa = QtWidgets.QPushButton("Use")
            self.b_capa.setToolTip("Use the extent of the chosen layer as the area.")
            fila.addWidget(self.b_capa)
            caja.addLayout(fila)
            self.lbl_area = QtWidgets.QLabel("No area chosen yet.")
            self.lbl_area.setWordWrap(True)
            caja.addWidget(self.lbl_area)
            fila = QtWidgets.QHBoxLayout()
            self.chk_margen = QtWidgets.QCheckBox("Add a margin of")
            self.chk_margen.setChecked(True)
            self.spin_margen = QtWidgets.QSpinBox()
            self.spin_margen.setRange(1, 100)
            self.spin_margen.setValue(10)
            self.spin_margen.setSuffix(" %")
            fila.addWidget(self.chk_margen)
            fila.addWidget(self.spin_margen)
            fila.addWidget(QtWidgets.QLabel("around the area (recommended)"))
            fila.addStretch(1)
            caja.addLayout(fila)
            nota = QtWidgets.QLabel(
                "The DEM must contain the whole watershed upstream of the outlet: TopAGNPS cannot delineate what is "
                "outside it. If unsure, choose a generous area. After running TopAGNPS, the plugin warns you if the "
                "watershed touches the edge of the DEM.")
            nota.setWordWrap(True)
            nota.setStyleSheet(gris)
            caja.addWidget(nota)

            #2. Fuente
            titulo("2. Source")
            self.combo_fuente = QtWidgets.QComboBox()
            self.combo_fuente.addItem("Automatic: the best one available for the area", "auto")
            for clave, fuente in FUENTES.items():
                self.combo_fuente.addItem(fuente["nombre"], clave)
            caja.addWidget(self.combo_fuente)
            self.lbl_fuente = QtWidgets.QLabel()
            self.lbl_fuente.setWordWrap(True)
            self.lbl_fuente.setStyleSheet(gris)
            caja.addWidget(self.lbl_fuente)
            fila = QtWidgets.QHBoxLayout()
            fila.addWidget(QtWidgets.QLabel("Cell size:"))
            self.spin_celda = QtWidgets.QDoubleSpinBox()
            self.spin_celda.setRange(1, 1000)
            self.spin_celda.setDecimals(1)
            self.spin_celda.setSuffix(" m")
            self.spin_celda.setToolTip("Side of the cells of the DEM. The source's own size gives the most detail; a "
                                       "larger one gives a smaller DEM that TopAGNPS processes faster.")
            fila.addWidget(self.spin_celda)
            self.lbl_celda = QtWidgets.QLabel()
            self.lbl_celda.setStyleSheet(gris)
            fila.addWidget(self.lbl_celda, 1)
            caja.addLayout(fila)
            self.fila_clave = QtWidgets.QWidget()
            fila = QtWidgets.QHBoxLayout(self.fila_clave)
            fila.setContentsMargins(0, 0, 0, 0)
            fila.addWidget(QtWidgets.QLabel("OpenTopography API key:"))
            self.linea_clave = QtWidgets.QLineEdit(QSettings().value(CLAVE_AJUSTES, "", type=str))
            self.linea_clave.setEchoMode(QtWidgets.QLineEdit.EchoMode.PasswordEchoOnEdit)
            self.linea_clave.setPlaceholderText("Paste your key here")
            self.linea_clave.setToolTip("Free key of OpenTopography. It is kept on this computer for the next time.")
            fila.addWidget(self.linea_clave, 1)
            enlace = QtWidgets.QLabel(f'<a href="{URL_CLAVE_OPENTOPOGRAPHY}">Get a free key</a>')
            enlace.setOpenExternalLinks(True)
            fila.addWidget(enlace)
            caja.addWidget(self.fila_clave)

            #3. Resultado
            titulo("3. Result")
            self.lbl_estimacion = QtWidgets.QLabel()
            self.lbl_estimacion.setWordWrap(True)
            caja.addWidget(self.lbl_estimacion)
            self.barra = QtWidgets.QProgressBar()
            self.barra.setRange(0, 100)
            self.barra.hide()
            caja.addWidget(self.barra)
            self.lbl_estado = QtWidgets.QLabel()
            self.lbl_estado.setWordWrap(True)
            self.lbl_estado.setStyleSheet(gris)
            caja.addWidget(self.lbl_estado)
            caja.addStretch(1)
            fila = QtWidgets.QHBoxLayout()
            fila.addStretch(1)
            self.b_descargar = QtWidgets.QPushButton("Download")
            self.b_cerrar = QtWidgets.QPushButton("Close")
            fila.addWidget(self.b_descargar)
            fila.addWidget(self.b_cerrar)
            caja.addLayout(fila)

            self.banda_area = banda_goma(self.lienzo, "#0066ff")
            self.banda_malla = banda_goma(self.lienzo, "#0066ff", discontinua=True)

            self.b_rectangulo.clicked.connect(self.dibujar_rectangulo)
            self.b_puntos.clicked.connect(self.marcar_puntos)
            self.b_vista.clicked.connect(self.usar_vista)
            self.b_capa.clicked.connect(self.usar_capa)
            self.chk_margen.toggled.connect(self.actualizar)
            self.spin_margen.valueChanged.connect(self.actualizar)
            self.combo_fuente.currentIndexChanged.connect(self.cambio_fuente)
            self.spin_celda.valueChanged.connect(self.celda_cambiada)
            self.linea_clave.textChanged.connect(self.actualizar)
            self.b_descargar.clicked.connect(self.descargar_o_cancelar)
            self.b_cerrar.clicked.connect(self.close)
            self.celda_elegida = None
            self.cambio_fuente()

        #------------------------------------------------------------------------------------------------- zona
        def margen(self):
            return self.spin_margen.value() if self.chk_margen.isChecked() else 0

        def poner_area(self, rectangulo, crs):
            """Zona elegida (QgsRectangle en el CRS crs) -> WGS84"""
            if rectangulo is None or rectangulo.isEmpty() or rectangulo.width() <= 0 or rectangulo.height() <= 0:
                self.lbl_estado.setText("The area is empty: choose it again.")
                return
            try:
                r = QgsCoordinateTransform(crs, WGS84, QgsProject.instance()).transformBoundingBox(rectangulo)
            except Exception:
                self.lbl_estado.setText("The area could not be converted to longitude/latitude.")
                return
            #Una vista que se sale de la zona válida del CRS (p. ej. el mapa muy alejado en UTM) da NaN o infinito, y con
            #NaN las comparaciones de abajo no lo paraban: fallaba con "cannot convert float NaN to integer"
            if not all(math.isfinite(v) for v in (r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum())):
                self.lbl_estado.setText("The area could not be converted to longitude/latitude (it goes beyond the valid "
                                        "area of the map CRS): zoom in to the watershed and choose it again.")
                return
            r = (max(r.xMinimum(), -180), max(r.yMinimum(), -85), min(r.xMaximum(), 180), min(r.yMaximum(), 85))
            if r[2] <= r[0] or r[3] <= r[1]:
                self.lbl_estado.setText("The area is empty: choose it again.")
                return
            if r[2] - r[0] > 5 or r[3] - r[1] > 5:
                self.lbl_estado.setText("The area is too large (more than 5 degrees): choose a smaller one.")
                return
            self.rect = r
            self.lbl_estado.setText("")
            self.ajustar_celda()
            self.actualizar()

        def empezar_en_mapa(self, herramienta, mensaje):
            self.herramienta_anterior = self.lienzo.mapTool()
            self.herramienta = herramienta
            self.ocultas = [v for v in list(ventanas_ocultar) + [self] if v is not None and v.isVisible()]
            for ventana in self.ocultas:
                ventana.hide()
            self.lienzo.setMapTool(herramienta)
            self.lienzo.setFocus()
            self.mensaje_mapa = iface.messageBar().createMessage("Download DEM", mensaje)
            iface.messageBar().pushWidget(self.mensaje_mapa, Qgis.Info)

        def terminar_en_mapa(self):
            if self.herramienta is not None and self.lienzo.mapTool() is self.herramienta:
                try:
                    if self.herramienta_anterior is not None:
                        self.lienzo.setMapTool(self.herramienta_anterior)
                    else:
                        self.lienzo.unsetMapTool(self.herramienta)
                except RuntimeError:
                    self.lienzo.unsetMapTool(self.herramienta)
            self.herramienta = None
            if self.mensaje_mapa is not None:
                try:
                    iface.messageBar().popWidget(self.mensaje_mapa)
                except RuntimeError:
                    pass
                self.mensaje_mapa = None
            for ventana in self.ocultas:
                ventana.show()
            self.ocultas = []
            self.raise_()
            self.activateWindow()

        def dibujar_rectangulo(self):
            herramienta = HerramientaRectangulo(self.lienzo)
            herramienta.extentChanged.connect(self.rectangulo_dibujado)
            herramienta.cancelada.connect(self.terminar_en_mapa)
            self.herramienta_rect = herramienta
            self.empezar_en_mapa(herramienta, "Drag a rectangle around the watershed on the map (Esc cancels).")

        def rectangulo_dibujado(self, rectangulo):
            if rectangulo.isEmpty():
                return
            self.terminar_en_mapa()
            self.poner_area(rectangulo, self.lienzo.mapSettings().destinationCrs())

        def marcar_puntos(self):
            herramienta = HerramientaPuntos(self.lienzo)
            herramienta.terminada.connect(self.puntos_marcados)
            herramienta.cancelada.connect(self.terminar_en_mapa)
            self.herramienta_puntos = herramienta
            self.empezar_en_mapa(herramienta, "Click 4 points around the watershed on the map (right click removes "
                                              "the last one, Esc cancels).")

        def puntos_marcados(self, puntos):
            self.terminar_en_mapa()
            self.poner_area(QgsGeometry.fromMultiPointXY(puntos).boundingBox(),
                            self.lienzo.mapSettings().destinationCrs())

        def usar_vista(self):
            self.poner_area(self.lienzo.extent(), self.lienzo.mapSettings().destinationCrs())

        def usar_capa(self):
            capa = self.combo_capa.currentLayer()
            if capa is None:
                self.lbl_estado.setText("Choose a layer first.")
                return
            self.poner_area(capa.extent(), capa.crs())

        #------------------------------------------------------------------------------------------------- fuente
        def fuente(self):
            clave = self.combo_fuente.currentData()
            if clave == "auto":
                return fuente_automatica(self.rect, self.margen()) if self.rect else None
            return clave

        def ajustar_celda(self):
            """Tamaño de celda de la fuente, salvo que el usuario haya puesto otro"""
            clave = self.fuente()
            if clave and self.celda_elegida is None:
                self.spin_celda.blockSignals(True)
                self.spin_celda.setValue(FUENTES[clave]["celda"])
                self.spin_celda.blockSignals(False)

        def cambio_fuente(self):
            self.celda_elegida = None
            self.ajustar_celda()
            self.actualizar()

        def celda_cambiada(self, valor):
            self.celda_elegida = valor
            self.actualizar()

        def actualizar(self):
            self.ajustar_celda()
            clave = self.fuente()
            automatica = self.combo_fuente.currentData() == "auto"
            elegida = self.combo_fuente.currentData() or ""
            self.fila_clave.setVisible(elegida.startswith("ot_"))
            if clave:
                texto = ("<b>Automatic:</b> " + FUENTES[clave]["nombre"] + ". " if automatica else "")
                texto += FUENTES[clave]["descripcion"]
                if self.rect and clave not in fuentes_disponibles(self.rect):
                    texto += " <span style='color:#a83232'>It does not cover this area.</span>"
                elif clave in ("ign5", "ign25", "usgs"):
                    texto += " The parts of the area outside its coverage are filled with Copernicus (30 m)."
                self.lbl_fuente.setText(texto)
                self.lbl_celda.setText(f"(the source's own: {FUENTES[clave]['celda']} m)")
            else:
                self.lbl_fuente.setText("Choose the area first: the best source depends on where it is (IGN in "
                                        "Spain, USGS in the USA, Copernicus elsewhere).")
                self.lbl_celda.setText("")
            self.dibujar_area()
            puede = False
            if self.rect is None:
                self.lbl_area.setText("No area chosen yet.")
                self.lbl_estimacion.setText("Choose an area to see the size of the DEM.")
            else:
                self.lbl_area.setText(f"<b>Area:</b> {_texto_area(self.rect)} (longitude {self.rect[0]:.4f} to "
                                      f"{self.rect[2]:.4f}, latitude {self.rect[1]:.4f} to {self.rect[3]:.4f}). "
                                      "It is drawn in blue on the map; the dashed line includes the margin.")
                malla = preparar_malla(self.rect, self.spin_celda.value(), self.margen())
                n = celdas(malla)
                megas = megas_asc(malla)
                tamano = "less than 1 MB" if megas < 1 else f"about {megas:,.0f} MB"
                texto = (f"DEM of {malla['ncol']:,} x {malla['nfil']:,} cells of {malla['celda']:g} m, in EPSG:"
                         f"{malla['epsg']} (UTM, meters), {tamano}.<br>File: Preprocessing_inputs"
                         f"{os.sep}{self.nombre_fichero()}")
                if n > CELDAS_MAXIMAS:
                    texto += ("<br><span style='color:#a83232'><b>Too large for TopAGNPS.</b> Choose a smaller area "
                              "or a larger cell size.</span>")
                else:
                    puede = True
                    if n > CELDAS_RECOMENDADAS:
                        texto += ("<br><span style='color:#b36b00'><b>Large DEM:</b> TopAGNPS will be slow. A larger "
                                  "cell size makes it faster.</span>")
                self.lbl_estimacion.setText(texto)
            if elegida.startswith("ot_") and not self.linea_clave.text().strip():
                puede = False
            if self.tarea is None:
                self.b_descargar.setEnabled(puede)
            self.ajustar_alturas()

        def ajustar_alturas(self):
            """Altura de las etiquetas de varias líneas para el ancho de la ventana: Qt no la calcula bien y se cortan.
            La ventana crece hasta su tamaño mínimo"""
            for etiqueta in self.findChildren(QtWidgets.QLabel):
                if etiqueta.wordWrap():
                    ancho = etiqueta.width() if etiqueta.isVisible() and etiqueta.width() > 50 else                         self.width() - 2 * self.layout().contentsMargins().left()
                    etiqueta.setMinimumHeight(etiqueta.heightForWidth(ancho) if etiqueta.text() else 0)

        def resizeEvent(self, evento):
            super().resizeEvent(evento)
            self.ajustar_alturas()

        def nombre_fichero(self):
            clave = self.fuente() or "dem"
            base = f"DEM_{clave}_{self.spin_celda.value():g}m".replace(".", "_")
            nombre, n = base + ".asc", 2
            while os.path.exists(os.path.join(carpeta_destino, nombre)):
                nombre, n = f"{base}_{n}.asc", n + 1
            return nombre

        def dibujar_area(self):
            self.banda_area.reset(POLIGONO)
            self.banda_malla.reset(POLIGONO)
            if self.rect is None:
                return
            crs_lienzo = self.lienzo.mapSettings().destinationCrs()
            try:
                a_lienzo = QgsCoordinateTransform(WGS84, crs_lienzo, QgsProject.instance())
                self.banda_area.setToGeometry(QgsGeometry.fromRect(a_lienzo.transformBoundingBox(
                    QgsRectangle(*self.rect))), None)
                malla = preparar_malla(self.rect, self.spin_celda.value(), self.margen())
                de_malla = QgsCoordinateTransform(QgsCoordinateReferenceSystem(f"EPSG:{malla['epsg']}"), crs_lienzo,
                                                  QgsProject.instance())
                self.banda_malla.setToGeometry(QgsGeometry.fromRect(de_malla.transformBoundingBox(
                    QgsRectangle(*malla["limites"]))), None)
            except Exception:
                pass

        #------------------------------------------------------------------------------------------------- descarga
        def descargar_o_cancelar(self):
            if self.tarea is not None:
                self.tarea.cancel()
                self.lbl_estado.setText("Cancelling...")
                return
            clave = self.fuente()
            if self.rect is None or clave is None:
                return
            api = self.linea_clave.text().strip()
            if api:
                QSettings().setValue(CLAVE_AJUSTES, api)
            destino = os.path.join(carpeta_destino, self.nombre_fichero())
            self.texto_estado = "Starting..."

            def trabajo(tarea, rect, clave, destino, celda, margen, api):
                def progreso(fraccion, texto):
                    self.texto_estado = texto
                    tarea.setProgress(fraccion * 100)
                return descargar_dem(rect, clave, destino, celda, margen, api, progreso, tarea.isCanceled)

            self.tarea = QgsTask.fromFunction("Downloading DEM", trabajo, self.rect, clave, destino,
                                              self.spin_celda.value(), self.margen(), api, on_finished=self.terminado)
            self.tarea.progressChanged.connect(self.progreso)
            for nombre in ENTRADAS:
                getattr(self, nombre).setEnabled(False)
            self.b_descargar.setText("Cancel")
            self.barra.setValue(0)
            self.barra.show()
            self.lbl_estado.setText(self.texto_estado)
            QgsApplication.taskManager().addTask(self.tarea)

        def progreso(self, valor):
            self.barra.setValue(int(valor))
            self.lbl_estado.setText(self.texto_estado)
            self.ajustar_alturas()

        def terminado(self, excepcion, informe=None):
            self.tarea = None
            for nombre in ENTRADAS:
                getattr(self, nombre).setEnabled(True)
            self.b_descargar.setText("Download")
            self.barra.hide()
            self.actualizar()
            if isinstance(excepcion, Cancelado) or (excepcion is None and informe is None):
                self.lbl_estado.setText("Download cancelled.")
                return
            if excepcion is not None:
                mensaje = str(excepcion) if isinstance(excepcion, ErrorDescarga) else \
                    f"Unexpected error while downloading the DEM: {excepcion}"
                self.lbl_estado.setText("<span style='color:#a83232'>" + mensaje + "</span>")
                QtWidgets.QMessageBox.warning(self, "Download DEM", mensaje)
                return
            self.lbl_estado.setText("Downloaded.")
            self.close()
            al_terminar(informe)

        def closeEvent(self, evento):
            if self.tarea is not None:
                self.tarea.cancel()
            if self.herramienta is not None:
                self.terminar_en_mapa()
            self.banda_area.reset(POLIGONO)
            self.banda_malla.reset(POLIGONO)
            super().closeEvent(evento)

        def showEvent(self, evento):
            super().showEvent(evento)
            self.ajustar_alturas()
            self.dibujar_area()

    return VentanaDescargaDem()
