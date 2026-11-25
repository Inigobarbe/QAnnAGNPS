# -*- coding: utf-8 -*-
"""Tipos de cultivo para la descarga de usos del suelo (descarga_usos.py): mapas de cultivos y una biblioteca de
cultivos con su calendario de manejo para AnnAGNPS.

Mapas de cultivos (un año, el tipo de cultivo de cada parcela):
- Unión Europea: EUCROPMAP 2022 del JRC (10 m, Sentinel-1, CC BY 4.0). Un GeoTIFF teselado de toda la UE en
  files de jeodpp.jrc.ec.europa.eu (se lee por internet con /vsicurl/: GDAL solo descarga la parte que hace falta).
- Estados Unidos: Cropland Data Layer del USDA NASS (30 m, dominio público). Primero de Microsoft Planetary Computer
  (COG en Azure, hasta 2021, sin clave: un token público firma las direcciones), que es estable; si falla, del
  servicio CropScape del USDA (años más recientes, pero lento y a veces caído: 502 durante horas). CropScape recorta
  el mapa y devuelve la dirección de un GeoTIFF; no funciona con el cURL de GDAL (cadena de certificados) ni con la
  configuración TLS por defecto de Python: se descarga con urllib y un contexto TLS permisivo (el certificado se sigue
  comprobando).
En el resto del mundo no hay un mapa de tipos de cultivo libre y global: el cultivo queda como la clase genérica de
WorldCover.

Biblioteca de cultivos: cada tipo es un monocultivo con un calendario anual típico de clima templado del hemisferio
norte (laboreo con chisel en otoño, grada, siembra, abonado, cosecha) y los parámetros de AnnAGNPS en unidades SI.
Las curvas de crecimiento (raíz, cubierta, altura de caída de la lluvia, cada 15 días) son las del maíz, la soja y el
trigo de invierno del ejemplo de AnnAGNPS de Ohio, estiradas a la duración de cada cultivo; las operaciones son las
de ese ejemplo (base de datos de RUSLE). Rendimientos, extracciones de N y P, residuos y coeficientes de cultivo (Kcb,
FAO-56) son valores medios habituales. Son un punto de partida para poder ejecutar el modelo, no el manejo real de
cada parcela (el mapa es de un solo año: no hay rotación).
"""

import os
import re
import ssl
import tempfile
import urllib.request

import numpy as np
from osgeo import gdal, osr
from . import red

AGENTE = "QAnnAGNPS (QGIS plugin)"
URL_EUCROPMAP = ("/vsicurl/https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/EUCROPMAP/2022/"
                 "EU_CropMap_22_v1_stratum_EU27-HR.tif")
URL_CDL = "https://nassgeodata.gmu.edu/axis2/services/CDLService/GetCDLFile?year={anio}&bbox={caja}"
URL_STAC_PC = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
URL_TOKEN_PC = "https://planetarycomputer.microsoft.com/api/sas/v1/token/usda-cdl"
#Clases de WorldCover en las que el mapa de cultivos manda (cultivo, y pastizal y suelo desnudo, que WorldCover
#confunde a menudo con parcelas en barbecho o recién cosechadas)
CLASES_SUSTITUIBLES = (30, 40, 60)
#Primer código de los cultivos en el ráster de cobertura (los de WorldCover llegan a 100)
CODIGO_BASE = 150

#Curvas del ejemplo de Ohio (cada 15 días desde la siembra): raíz en los 10 primeros cm (lb/acre), cubierta,
#altura de caída de la lluvia (ft). Se pasan a SI al usarlas
_CURVAS_OHIO = {
    "maiz": ([0, 50, 180, 350, 530, 840, 1060, 1060, 1060, 1060, 1060, 1060],
             [0, .05, .1, .5, .8, 1, 1, 1, 1, 1, .9, .7],
             [0, .1, .5, 1, 1.7, 2.5, 3, 3, 3, 3, 3, 3]),
    "soja": ([0, 30, 60, 110, 210, 430, 430, 430, 430, 430],
             [0, .05, .5, .85, 1, 1, 1, .95, .65, .45],
             [0, .1, .2, .5, 1, 1.4, 1.7, 1.7, 1.7, 1.7]),
    "trigo": ([0, 40, 160, 390] + [420] * 8 + [440, 520, 860, 1300, 1560, 1560],
              [0, .05, .2] + [.4] * 9 + [.5, .7, 1, 1, 1, 1],
              [0, .1] + [.2] * 10 + [.5, 1.1, 1.4, 1.6, 1.6, 1.6]),
}
#Fracciones acumuladas de tiempo y reparto de la absorción de N y P por fases (las del ejemplo de Ohio)
_FASES = {
    "maiz": ((.15, .65, .95, 1.0), (.58, .22, .17, .03), (.60, .22, .17, .01)),
    "soja": ((.15, .65, .95, 1.0), (.49, .24, .24, .03), (.50, .25, .24, .01)),
    "trigo": ((.15, .65, .95, 1.0), (.60, .23, .14, .03), (.62, .23, .14, .01)),
}

#Operaciones (filas de Management operation del ejemplo de Ohio, en unidades inglesas: Input_Units_Code 0)
OPERACIONES = {
    "chisel; str points N": ["2", "8", "1", "1", "1", "70.", "", "100.", "1.5", "0.24", "6.", "", "", "", "", "", "",
                             "0"],
    "disk har-tand.fnsh N": ["2", "8", "1", "1", "1", "50.", "", "100.", "0.8", "0.24", "4.", "", "", "", "", "", "",
                             "0"],
    "planter;dbl.dsk.op N": ["2", "7", "1", "1", "1", "90.", "", "15.", "0.4", "0.24", "2.", "", "", "", "", "", "",
                             "0"],
    "drill; dbl dsk opn N": ["2", "7", "1", "1", "1", "90.", "", "85.", "0.4", "0.24", "2.", "", "", "", "", "", "",
                             "0"],
    "harvest": ["6", "3", "8", "1", "1", "", "", "", "", "", "", "", "", "", "", "", "", "0"],
}
CHISEL, GRADA, SEMBRADORA, SEMBRADORA_CEREAL, COSECHA = list(OPERACIONES)

#Números de curva (A, B, C, D) de la tabla del NRCS (TR-55), cultivos en buena condición hidrológica
NUMEROS_CURVA = {
    "Row_Crop_(SR_Good)": (67, 78, 85, 89), "Small_Grain_(SR_Good)": (63, 75, 83, 87),
    "Close-seeded_Legumes_(SR_Good)": (58, 72, 81, 85), "Pasture_(Good)": (39, 61, 74, 80),
    "Fallow_(CR_Good)": (74, 83, 88, 90),
}

#Abonos (Fertilizer reference): todo el producto es N o P mineral, así la dosis es la de N o P
ABONO_N, ABONO_P = "QA_Mineral_N", "QA_Mineral_P"


def _cultivo(ident, nombre, color, curva, siembra, cosecha, rendimiento, residuo_rendimiento, descomposicion,
             residuo_cubierta, cn, n, p, kcb, curva_numero, eventos, escala=(1, 1, 1)):
    """Un tipo de cultivo. siembra y cosecha: (mes, día). eventos: [(mes, día, operación, (abono, dosis kg/ha) o
    None)], sin la siembra ni la cosecha. escala: factores de raíz, cubierta y altura sobre la curva base"""
    return {"ident": ident, "nombre": nombre, "color": color, "curva": curva, "siembra": siembra, "cosecha": cosecha,
            "rendimiento": rendimiento, "residuo_rendimiento": residuo_rendimiento, "descomposicion": descomposicion,
            "residuo_cubierta": residuo_cubierta, "cn": cn, "n": n, "p": p, "kcb": kcb, "curva_numero": curva_numero,
            "eventos": eventos, "escala": escala}


#Biblioteca de cultivos. Rendimiento en kg/ha (grano, tubérculo o raíz en fresco); residuo/rendimiento en masa;
#residuo para el 30, 60 y 90 % de cubierta en kg/ha; N y P absorbidos por la planta entera por kg de cosecha
CULTIVOS = [
    _cultivo("CR_Wheat", "Wheat and other cereals", "#e6c84b", "trigo", (10, 30), (7, 10), 6000, 1.3, .008,
             (673, 1738, 4316), 25, .028, .0045, (.15, 1.10, .25), "Small_Grain_(SR_Good)",
             [(2, 20, None, (ABONO_N, 150)), (9, 25, CHISEL, None), (10, 20, GRADA, (ABONO_P, 30))]),
    _cultivo("CR_Barley", "Barley and oats", "#f2dc8c", "trigo", (11, 5), (6, 25), 5000, 1.2, .008,
             (673, 1738, 4316), 25, .025, .0040, (.15, 1.10, .20), "Small_Grain_(SR_Good)",
             [(2, 10, None, (ABONO_N, 110)), (10, 1, CHISEL, None), (10, 25, GRADA, (ABONO_P, 25))]),
    _cultivo("CR_Maize", "Maize", "#f5a623", "maiz", (4, 25), (10, 15), 10000, 1.0, .016,
             (1065, 2690, 6782), 20, .020, .0040, (.15, 1.15, .50), "Row_Crop_(SR_Good)",
             [(4, 10, GRADA, (ABONO_P, 40)), (6, 5, None, (ABONO_N, 140)), (11, 15, CHISEL, None)]),
    _cultivo("CR_Rice", "Rice", "#7fc9c4", "maiz", (5, 10), (10, 5), 7000, 1.0, .010,
             (673, 1738, 4316), 25, .020, .0035, (.15, 1.15, .70), "Row_Crop_(SR_Good)",
             [(4, 20, GRADA, (ABONO_P, 30)), (11, 1, CHISEL, None)], escala=(.7, 1, .4)),
    _cultivo("CR_Sunflower", "Sunflower and other industrial crops", "#ffd700", "maiz", (4, 10), (9, 15), 2200, 2.0,
             .016, (1233, 3139, 7847), 25, .045, .0080, (.15, 1.00, .25), "Row_Crop_(SR_Good)",
             [(3, 25, GRADA, (ABONO_P, 25)), (10, 20, CHISEL, None)], escala=(.8, 1, .7)),
    _cultivo("CR_Rapeseed", "Rapeseed", "#c8e650", "trigo", (9, 5), (7, 1), 3200, 1.8, .012,
             (897, 2242, 5605), 25, .055, .0090, (.15, 1.00, .25), "Small_Grain_(SR_Good)",
             [(2, 15, None, (ABONO_N, 160)), (8, 10, CHISEL, None), (8, 25, GRADA, (ABONO_P, 30))]),
    _cultivo("CR_Soybean", "Soybean", "#9acd32", "soja", (5, 10), (10, 1), 3000, 1.25, .025,
             (673, 1794, 0), 15, .060, .0060, (.15, 1.10, .30), "Row_Crop_(SR_Good)",
             [(4, 25, GRADA, (ABONO_P, 25)), (11, 1, CHISEL, None)]),
    _cultivo("CR_Pulses", "Dry pulses", "#b5651d", "soja", (2, 20), (6, 30), 2000, 1.2, .020,
             (673, 1794, 0), 15, .045, .0045, (.15, 1.05, .25), "Close-seeded_Legumes_(SR_Good)",
             [(2, 10, GRADA, (ABONO_P, 20)), (10, 15, CHISEL, None)]),
    _cultivo("CR_Potato", "Potatoes", "#a0522d", "soja", (4, 5), (9, 1), 40000, .04, .025,
             (673, 1794, 0), 20, .0045, .0006, (.15, 1.10, .65), "Row_Crop_(SR_Good)",
             [(3, 20, GRADA, (ABONO_P, 50)), (10, 10, CHISEL, None)], escala=(1, .9, .4)),
    _cultivo("CR_Sugarbeet", "Sugar beet and other root crops", "#d45d79", "soja", (3, 25), (10, 25), 70000, .06,
             .025, (673, 1794, 0), 20, .0030, .0005, (.15, 1.15, .50), "Row_Crop_(SR_Good)",
             [(3, 10, GRADA, (ABONO_P, 40)), (11, 15, CHISEL, None)], escala=(1, 1, .3)),
]
#Abono de N en la siembra de los cultivos de primavera (los de invierno lo reciben en cobertera)
_N_SIEMBRA = {"CR_Maize": 60, "CR_Rice": 150, "CR_Sunflower": 60, "CR_Potato": 160, "CR_Sugarbeet": 130}
CULTIVO = {c["ident"]: c for c in CULTIVOS}

#Clases del mapa de cultivos que no son cultivos anuales: como usos no agrícolas (mismo formato que
#descarga_usos.CLASES sin el código: nombre, Field_ID, Landuse_Type_ID, Curve_Number_ID, USLE C, cubierta, altura)
NO_CULTIVOS = [
    ("Fodder crops and hay", "CR_Fodder", "Pasture", "Pasture_(Good)", 0.02, 0.9, 0.3, "#8fbc5a"),
    ("Fallow and bare arable land", "CR_Fallow", "Rangeland", "Fallow_(CR_Good)", 0.20, 0.3, 0.1, "#d2b48c"),
]

#Códigos del ráster de cobertura: CODIGO_BASE + posición en esta lista
TIPOS = [c["ident"] for c in CULTIVOS] + [n[1] for n in NO_CULTIVOS]
CODIGO = {ident: CODIGO_BASE + i for i, ident in enumerate(TIPOS)}

#Clases de EUCROPMAP 2022 y del Cropland Data Layer -> tipo
EUCROPMAP = {211: "CR_Wheat", 212: "CR_Wheat", 214: "CR_Wheat", 218: "CR_Wheat", 219: "CR_Wheat",
             213: "CR_Barley", 215: "CR_Barley", 216: "CR_Maize", 217: "CR_Rice", 221: "CR_Potato",
             222: "CR_Sugarbeet", 223: "CR_Sugarbeet", 230: "CR_Sunflower", 231: "CR_Sunflower", 232: "CR_Rapeseed",
             233: "CR_Soybean", 240: "CR_Pulses", 250: "CR_Fodder", 290: "CR_Fallow"}
CDL = {1: "CR_Maize", 12: "CR_Maize", 13: "CR_Maize", 4: "CR_Maize", 3: "CR_Rice", 5: "CR_Soybean",
       22: "CR_Wheat", 23: "CR_Wheat", 24: "CR_Wheat", 26: "CR_Wheat", 27: "CR_Wheat", 205: "CR_Wheat",
       21: "CR_Barley", 28: "CR_Barley", 6: "CR_Sunflower", 31: "CR_Rapeseed", 32: "CR_Rapeseed",
       33: "CR_Rapeseed", 34: "CR_Rapeseed", 41: "CR_Sugarbeet", 43: "CR_Potato", 42: "CR_Pulses",
       51: "CR_Pulses", 52: "CR_Pulses", 53: "CR_Pulses", 36: "CR_Fodder", 37: "CR_Fodder", 58: "CR_Fodder",
       59: "CR_Fodder", 61: "CR_Fallow"}


def clases_cobertura():
    """Entradas de los tipos para descarga_usos.CLASE: código -> (código, nombre, Field_ID, Landuse_Type_ID,
    Curve_Number_ID, USLE C, cubierta, altura). Los cultivos no usan C, cubierta ni altura (los calcula AnnAGNPS)"""
    clases = {}
    for c in CULTIVOS:
        clases[CODIGO[c["ident"]]] = (CODIGO[c["ident"]], c["nombre"], c["ident"], "Cropland", c["curva_numero"],
                                      None, None, None)
    for nombre, ident, uso, curva, c_usle, cubierta, altura, _ in NO_CULTIVOS:
        clases[CODIGO[ident]] = (CODIGO[ident], nombre, ident, uso, curva, c_usle, cubierta, altura)
    return clases


def colores():
    salida = {CODIGO[c["ident"]]: c["color"] for c in CULTIVOS}
    salida.update({CODIGO[n[1]]: n[7] for n in NO_CULTIVOS})
    return salida


#MAPAS DE CULTIVOS

def _srs(wkt_o_epsg):
    srs = osr.SpatialReference()
    if isinstance(wkt_o_epsg, int):
        srs.ImportFromEPSG(wkt_o_epsg)
    else:
        srs.ImportFromWkt(wkt_o_epsg)
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return srs


def _a_tipos(matriz, tabla):
    """Matriz de clases del mapa -> códigos de tipo (0 donde la clase no es un tipo)"""
    salida = np.zeros(matriz.shape, dtype=np.uint8)
    for clase, ident in tabla.items():
        salida[matriz == clase] = CODIGO[ident]
    return salida


def _a_malla(origen, malla, carpeta):
    nombre = os.path.join(carpeta, "cultivos_malla.tif")
    ds = gdal.Warp(nombre, origen, dstSRS=malla["wkt"], outputBounds=malla["limites"], xRes=malla["celda"],
                   yRes=malla["celda"], resampleAlg="mode", srcNodata=0, dstNodata=0, outputType=gdal.GDT_UInt16)
    if ds is None:
        return None
    matriz = ds.GetRasterBand(1).ReadAsArray()
    ds = None
    return matriz


def _contexto_tls():
    """Contexto TLS que acepta servidores antiguos (CropScape), comprobando el certificado igualmente"""
    contexto = ssl.create_default_context()
    contexto.set_ciphers("DEFAULT@SECLEVEL=1")
    contexto.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)
    return contexto


def _pedir(url, datos=None, timeout=60, contexto=None):
    cabeceras = {"User-Agent": AGENTE}
    if datos is not None:
        cabeceras["Content-Type"] = "application/json"
    peticion = urllib.request.Request(url, data=datos, headers=cabeceras)
    return red.abrir(peticion, timeout=timeout, context=contexto).read()


def _cdl_planetary(malla, carpeta):
    """Cropland Data Layer de Microsoft Planetary Computer (el año más reciente que tenga, 2021): (matriz, año) o
    None"""
    import json
    transformacion = osr.CoordinateTransformation(_srs(malla["wkt"]), _srs(4326))
    caja = list(transformacion.TransformBounds(*malla["limites"], 21))
    try:
        busqueda = json.dumps({"collections": ["usda-cdl"], "bbox": caja, "limit": 100,
                               "query": {"usda_cdl:type": {"eq": "cropland"}}}).encode()
        elementos = json.loads(_pedir(URL_STAC_PC, busqueda))["features"]
        token = json.loads(_pedir(URL_TOKEN_PC))["token"]
    except (OSError, ValueError, KeyError):
        return None
    por_anio = {}
    for e in elementos:
        anio = re.search(r"cropland_(\d{4})_", e.get("id", ""))
        href = e.get("assets", {}).get("cropland", {}).get("href")
        if anio and href:
            por_anio.setdefault(int(anio.group(1)), []).append(f"/vsicurl/{href}?{token}")
    for anio in sorted(por_anio, reverse=True)[:2]:
        vrt = gdal.BuildVRT(os.path.join(carpeta, f"cdl_{anio}.vrt"), por_anio[anio])
        if vrt is None:
            continue
        vrt = None
        matriz = _a_malla(os.path.join(carpeta, f"cdl_{anio}.vrt"), malla, carpeta)
        if matriz is not None and (matriz > 0).any():
            return matriz, anio
    return None


def _cdl(malla, carpeta, cancelado):
    """Cropland Data Layer recortado a la malla, del año más reciente disponible. (matriz, año) o None"""
    resultado = _cdl_planetary(malla, carpeta)
    if resultado is not None or (cancelado is not None and cancelado()):
        return resultado
    transformacion = osr.CoordinateTransformation(_srs(malla["wkt"]), _srs(5070))
    xmin, ymin, xmax, ymax = transformacion.TransformBounds(*malla["limites"], 21)
    caja = f"{xmin - 60:.0f},{ymin - 60:.0f},{xmax + 60:.0f},{ymax + 60:.0f}"
    contexto = _contexto_tls()
    #Solo un año: si CropScape está caído tarda minutos en contestar
    for anio in (2024,):
        if cancelado is not None and cancelado():
            return None
        try:
            respuesta = _pedir(URL_CDL.format(anio=anio, caja=caja), timeout=90,
                               contexto=contexto).decode("utf8", "replace")
            enlace = re.search(r"<returnURL>(.*?)</returnURL>", respuesta)
            if not enlace:
                continue
            fichero = os.path.join(carpeta, f"cdl_{anio}.tif")
            with open(fichero, "wb") as f:
                f.write(_pedir(enlace.group(1), timeout=120, contexto=contexto))
        except OSError:
            continue
        matriz = _a_malla(fichero, malla, carpeta)
        if matriz is not None:
            return matriz, anio
    return None


def mapa_cultivos(malla, cancelado=None):
    """Tipos de cultivo en la malla de la cobertura: (matriz de códigos de tipo, 0 sin tipo; texto de la fuente) o
    (None, motivo) si no hay mapa de cultivos para la zona"""
    transformacion = osr.CoordinateTransformation(_srs(malla["wkt"]), _srs(4326))
    xmin, ymin, xmax, ymax = malla["limites"]
    lon, lat, _ = transformacion.TransformPoint((xmin + xmax) / 2, (ymin + ymax) / 2)
    carpeta = tempfile.mkdtemp(prefix="qannagnps_cultivos_")
    gdal.SetConfigOption("GDAL_HTTP_USERAGENT", AGENTE)
    gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    red.configurar_gdal()
    try:
        if -125 <= lon <= -66 and 24 <= lat <= 50:
            resultado = _cdl(malla, carpeta, cancelado)
            if resultado is None:
                return None, ("the USDA Cropland Data Layer (CropScape) could not be downloaded; check the internet "
                              "connection")
            matriz, anio = resultado
            return _a_tipos(matriz, CDL), f"USDA NASS Cropland Data Layer {anio} (30 m)"
        if -32 <= lon <= 45 and 27 <= lat <= 72:
            gdal.PushErrorHandler("CPLQuietErrorHandler")
            try:
                matriz = _a_malla(URL_EUCROPMAP, malla, carpeta)
            finally:
                gdal.PopErrorHandler()
            if matriz is None:
                return None, "EUCROPMAP could not be read; check the internet connection"
            if not (matriz > 0).any():
                return None, "the area is outside EUCROPMAP (EU 27 only)"
            return _a_tipos(matriz, EUCROPMAP), "EUCROPMAP 2022, JRC (10 m)"
        return None, "there is no free crop type map for this region (only the EU and the USA)"
    finally:
        import shutil
        shutil.rmtree(carpeta, ignore_errors=True)


#FILAS DE AnnAGNPS

def _dias(desde, hasta):
    """Días de (mes, día) a (mes, día), pasando de año si hace falta"""
    import datetime
    a = datetime.date(2001, *desde)
    b = datetime.date(2001, *hasta)
    return (b - a).days % 365


def curva_crecimiento(cultivo):
    """24 valores (cada 15 días desde la siembra) de raíz (kg/ha), cubierta y altura de caída (m): la curva base
    estirada a la duración del cultivo, cero tras la cosecha"""
    raiz, cubierta, altura = (np.array(v, dtype=float) for v in _CURVAS_OHIO[cultivo["curva"]])
    dias_base = 15 * (len(raiz) - 1)
    dias = _dias(cultivo["siembra"], cultivo["cosecha"])
    n = min(int(dias // 15) + 1, 24)
    x_base = np.arange(len(raiz)) * 15.0
    x = np.arange(n) * 15.0 * dias_base / dias
    er, ec, ea = cultivo["escala"]
    filas = []
    for i in range(24):
        if i < n:
            filas.append((round(float(np.interp(x[i], x_base, raiz)) * 1.12085 * er, 1),
                          round(min(float(np.interp(x[i], x_base, cubierta)) * ec, 1.0), 3),
                          round(float(np.interp(x[i], x_base, altura)) * 0.3048 * ea, 3)))
        else:
            filas.append((0.0, 0.0, 0.0))
    return filas


def _vacia(columnas, **valores):
    fila = dict.fromkeys(columnas, "")
    fila.update({k: ("" if v is None else str(v)) for k, v in valores.items()})
    return fila


def n_siembra(cultivo):
    """kg/ha de N aplicados en la siembra (0: ninguno). Los cultivos editados en el editor de rotaciones lo llevan
    dentro; los de la biblioteca, en _N_SIEMBRA"""
    return cultivo.get("n_siembra", _N_SIEMBRA.get(cultivo["ident"], 0)) or 0


def op_siembra(cultivo):
    """Operación de la siembra: sembradora de cereal (en líneas estrechas) o de cultivos en hileras"""
    if cultivo.get("op_siembra") in OPERACIONES:
        return cultivo["op_siembra"]
    return SEMBRADORA_CEREAL if cultivo["curva"] == "trigo" or cultivo["ident"] in ("CR_Pulses", "CR_Rice") \
        else SEMBRADORA


def filas_cultivos(idents, biblioteca=None):
    """Filas de AnnAGNPS de los cultivos idents (los de CULTIVOS, o los de biblioteca {ident: cultivo} si se da, p. ej.
    los editados en el editor de rotaciones): {clave: [filas]} con crop, crop_growth, manoper, fert_app, fert_ref,
    mansched y manfield"""
    from .procesamiento_inputs import (crop_col, crop_growth_col, manoper_col, fert_app_col, fert_ref_col,
                                       mansched_col, manfield_col)
    biblioteca = biblioteca or CULTIVO
    filas = {k: [] for k in ("crop", "crop_growth", "manoper", "fert_app", "fert_ref", "mansched", "manfield")}
    abonos, operaciones = set(), set()
    for ident in idents:
        c = biblioteca[ident]
        tiempo, f_n, f_p = _FASES[c["curva"]]
        r30, r60, r90 = c["residuo_cubierta"]
        k_ini, k_mid, k_end = c["kcb"]
        filas["crop"].append(_vacia(
            crop_col, **{"Crop_ID": ident, "Yield_Units_Harvested": c["rendimiento"],
                         "Residue_Mass_Ratio": c["residuo_rendimiento"], "Surface_Decomp": c["descomposicion"],
                         "Sub-surface_Decomp": c["descomposicion"], "Crop_Residue_30%": r30, "Crop_Residue_60%": r60,
                         "Crop_Residue_90%": r90, "Annual_Crop_Code": 1, "Yield_Unit_Name": "kg",
                         "Yield_Unit_Mass": 1, "Harvest_C-N_Ratio": c["cn"], "Pre-Harvest_C-N_Ratio": c["cn"],
                         "N_Uptake": c["n"], "P_Uptake": c["p"], "Harvest_C-P_Ratio": 50,
                         "Growth_Time_Ini": tiempo[0], "Growth_Time_Dev": tiempo[1], "Growth_Time_Mat": tiempo[2],
                         "Growth_Time_Sen": tiempo[3], "Growth_N_Uptake_Ini": f_n[0], "Growth_N_Uptake_Dev": f_n[1],
                         "Growth_N_Uptake_Mat": f_n[2], "Growth_N_Uptake_Sen": f_n[3], "Growth_P_Uptake_Ini": f_p[0],
                         "Growth_P_Uptake_Dev": f_p[1], "Growth_P_Uptake_Mat": f_p[2], "Growth_P_Uptake_Sen": f_p[3],
                         "Basal_Crop_Coef_Ini": k_ini, "Basal_Crop_Coef_Mid": k_mid, "Basal_Crop_Coef_End": k_end,
                         "Input_Units_Code": 1}))
        for raiz, cubierta, altura in curva_crecimiento(c):
            filas["crop_growth"].append(_vacia(crop_growth_col, Crop_Growth_ID=ident, Root_Mass=raiz,
                                               Canopy_Cover=cubierta, Rain_Fall_Height=altura, Input_Units_Code=1))
        #Calendario de un año, ordenado por fecha: siembra (cultivo nuevo, abono de N si es de primavera), cosecha y
        #los demás eventos. El primero lleva el número de curva
        eventos = [(m, d, op, abono, None) for m, d, op, abono in c["eventos"]]
        siembra_op = op_siembra(c)
        abono_siembra = (ABONO_N, n_siembra(c)) if n_siembra(c) > 0 else None
        eventos.append((*c["siembra"], siembra_op, abono_siembra, ident))
        eventos.append((*c["cosecha"], COSECHA, None, None))
        eventos.sort(key=lambda e: (e[0], e[1]))
        for n, (mes, dia, op, abono, nuevo) in enumerate(eventos):
            id_abono = ""
            if abono is not None:
                id_abono = f"{ident}_{'N' if abono[0] == ABONO_N else 'P'}_{mes:02d}"
                abonos.add(abono[0])
                filas["fert_app"].append(_vacia(fert_app_col, Application_ID=id_abono, Name_ID=abono[0],
                                                Application_Rate=abono[1], Mixing_Code="Y", Input_Units_Code=1))
            if op:
                operaciones.add(op)
            filas["mansched"].append(_vacia(
                mansched_col, **{"Mgmt_Schd_ID": ident, "Event_Month": mes, "Event_Day": dia, "Event_Year": 1,
                                 "New_Crop_ID": nuevo, "Curve_Number_ID": c["curva_numero"] if n == 0 else None,
                                 "Fertilizer_Application_ID": id_abono, "Mgmt_Operation_ID": op or "",
                                 "Input_Units_Code": 1}))
        filas["manfield"].append(_vacia(manfield_col, Field_ID=ident, Landuse_Type_ID="Cropland",
                                        Mgmt_Schd_ID=ident, Input_Units_Code=1))
    for op in OPERACIONES:
        if op in operaciones:
            filas["manoper"].append(dict(zip(manoper_col, [op] + OPERACIONES[op])))
    for abono in (ABONO_N, ABONO_P):
        if abono in abonos:
            filas["fert_ref"].append(_vacia(fert_ref_col, Reference_ID=abono,
                                            **({"Inorganic_N": 1.0} if abono == ABONO_N else {"Inorganic_P": 1.0})))
    return filas
