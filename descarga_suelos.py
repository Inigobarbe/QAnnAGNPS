# -*- coding: utf-8 -*-
"""Descarga automática de los suelos de la zona del DEM (SoilGrids) para el mapa de suelos de Preprocessing, con los
ficheros Soil y Soil layers de AnnAGNPS para Processing.

Fuente: SoilGrids 2.0 (ISRIC), todo el mundo, celdas de 250 m, sin clave, licencia CC BY 4.0. Mosaicos VRT de COG en
files.isric.org (se leen por internet con /vsicurl/: GDAL solo descarga la parte que hace falta). Propiedades por
profundidad (0-5, 5-15, 15-30, 30-60, 60-100 cm): arcilla, arena, carbono orgánico, densidad aparente, pH y elementos
gruesos. SoilGrids no predice en zonas urbanas ni en agua: esos huecos se rellenan con el suelo vecino.

Tipos de suelo: la clase de textura USDA de los primeros 30 cm (SG_Loam, SG_Clay_loam...); cada tipo toma el perfil
medio de sus celdas, en 4 capas (0-15, 15-30, 30-60 y 60-100 cm). Lo que AnnAGNPS pide y SoilGrids no da se calcula
con funciones de edafotransferencia:
- capacidad de campo (33 kPa), punto de marchitez (1500 kPa) y conductividad saturada: Saxton y Rawls (2006);
- factor K de la USLE: diámetro geométrico medio de las partículas (Renard et al., 1997, RUSLE);
- grupo hidrológico: umbrales de conductividad saturada del NRCS (National Engineering Handbook, parte 630, cap. 7),
  con la capa menos permeable de los primeros 100 cm.
Son valores estimados (escala 250 m): sirven para ejecutar el modelo sin datos de suelos, no sustituyen a un mapa de
suelos local.

La parte de descarga no usa Qt, para poder probarla sin QGIS; la ventana va al final.
"""

import csv
import math
import os
import shutil
import tempfile
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

import numpy as np
from osgeo import gdal, ogr, osr
from . import red

URL_SOILGRIDS = "/vsicurl/https://files.isric.org/soilgrids/latest/data/{p}/{p}_{d}_mean.vrt"
AGENTE = "QAnnAGNPS (QGIS plugin)"
CAPA = "soils"
CAMPO_ID = "Soil_ID"
CELDA = 250.0
#Profundidades de SoilGrids (cm) y capas de AnnAGNPS (fondo en mm, profundidades de SoilGrids que la forman y su peso)
PROFUNDIDADES = ["0-5cm", "5-15cm", "15-30cm", "30-60cm", "60-100cm"]
CAPAS = [(150, {"0-5cm": 5, "5-15cm": 10}), (300, {"15-30cm": 1}), (600, {"30-60cm": 1}), (1000, {"60-100cm": 1})]
#Propiedades: nombre en SoilGrids -> divisor para pasar a % (arcilla, arena, elementos gruesos), g/kg (carbono),
#g/cm3 (densidad) o pH
PROPIEDADES = {"clay": 10.0, "sand": 10.0, "soc": 10.0, "bdod": 100.0, "phh2o": 10.0, "cfvo": 10.0}
NODATA = -32768


class ErrorDescarga(Exception):
    """Algo que impide la descarga, con un mensaje para el usuario"""


class Cancelado(Exception):
    """El usuario ha cancelado la descarga"""


def _comprobar(cancelado):
    if cancelado is not None and cancelado():
        raise Cancelado()


def _srs(wkt):
    srs = osr.SpatialReference()
    srs.ImportFromWkt(wkt)
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return srs


#CÁLCULOS (sin descargas, para poder probarlos)

def textura_usda(arena, limo, arcilla):
    """Clase de textura USDA (en minúsculas, como en los ficheros de AnnAGNPS) con los porcentajes"""
    if limo + 1.5 * arcilla < 15:
        return "sand"
    if limo + 2 * arcilla < 30:
        return "loamy sand"
    if (7 <= arcilla < 20 and arena > 52) or (arcilla < 7 and limo < 50):
        return "sandy loam"
    if 7 <= arcilla < 27 and 28 <= limo < 50 and arena <= 52:
        return "loam"
    if (limo >= 50 and 12 <= arcilla < 27) or (50 <= limo < 80 and arcilla < 12):
        return "silt loam"
    if limo >= 80 and arcilla < 12:
        return "silt"
    if 20 <= arcilla < 35 and limo < 28 and arena > 45:
        return "sandy clay loam"
    if 27 <= arcilla < 40 and 20 < arena <= 45:
        return "clay loam"
    if 27 <= arcilla < 40 and arena <= 20:
        return "silty clay loam"
    if arcilla >= 35 and arena > 45:
        return "sandy clay"
    if arcilla >= 40 and limo >= 40:
        return "silty clay"
    if arcilla >= 40:
        return "clay"
    return "loam"


def saxton_rawls(arena, arcilla, mo):
    """(capacidad de campo a 33 kPa, punto de marchitez a 1500 kPa, conductividad saturada en mm/h) de la tierra fina,
    con arena y arcilla en % y materia orgánica en % (Saxton y Rawls, 2006, sin corrección de densidad). Las
    ecuaciones se ajustaron con arcilla <= 60 % y materia orgánica <= 8 %: se limitan a esos valores"""
    s, c, om = arena / 100.0, min(arcilla, 60.0) / 100.0, min(mo, 8.0)
    t1500 = -0.024 * s + 0.487 * c + 0.006 * om + 0.005 * s * om - 0.013 * c * om + 0.068 * s * c + 0.031
    pm = t1500 + (0.14 * t1500 - 0.02)
    t33 = -0.251 * s + 0.195 * c + 0.011 * om + 0.006 * s * om - 0.027 * c * om + 0.452 * s * c + 0.299
    cc = t33 + (1.283 * t33 ** 2 - 0.374 * t33 - 0.015)
    ts33 = 0.278 * s + 0.034 * c + 0.022 * om - 0.018 * s * om - 0.027 * c * om - 0.584 * s * c + 0.078
    s33 = ts33 + (0.636 * ts33 - 0.107)
    saturacion = cc + s33 - 0.097 * s + 0.043
    pm = max(pm, 0.005)
    cc = max(cc, pm + 0.01)
    b = (math.log(1500) - math.log(33)) / (math.log(cc) - math.log(pm))
    lam = 1.0 / b
    ks = 1930 * max(saturacion - cc, 0.0) ** (3 - lam)
    return cc, pm, ks


def factor_k(arena, limo, arcilla, carbono=None):
    """Factor K de la USLE en unidades SI (t ha h / (ha MJ mm)) con el diámetro geométrico medio de las partículas
    (Renard et al., 1997, RUSLE, Agriculture Handbook 703), con arena, limo y arcilla en %. Comparado con los 80 suelos
    del ejemplo de Ohio (K del NRCS): sesgo -0.035 y RMSE 0.074 (unidades de EE. UU.); la de Williams (EPIC) daba la
    mitad (sesgo -0.17), es decir, la mitad de erosión. carbono no se usa (se deja por compatibilidad)"""
    ln_dg = (arcilla * math.log(0.001) + limo * math.log(0.026) + arena * math.log(1.025)) / 100.0
    log_dg = ln_dg / math.log(10)
    return 0.0034 + 0.0405 * math.exp(-0.5 * ((log_dg + 1.659) / 0.7101) ** 2)


def grupo_hidrologico(ks_minima):
    """Grupo hidrológico del NRCS con la conductividad saturada (mm/h) de la capa menos permeable de los primeros
    100 cm (sin capa freática alta: 40, 10 y 1 µm/s)"""
    if ks_minima > 144:
        return "A"
    if ks_minima > 36:
        return "B"
    if ks_minima > 3.6:
        return "C"
    return "D"


def perfil(valores):
    """Filas de AnnAGNPS de un tipo de suelo con las propiedades medias por profundidad: valores[propiedad][profundidad]
    en %, g/kg, g/cm3 o pH. Devuelve (fila de Soil sin el ID, filas de Soil layers sin el ID)"""
    capas, ks_capas = [], []
    for fondo, partes in CAPAS:
        peso = sum(partes.values())

        def media(prop):
            return sum(valores[prop][d] * w for d, w in partes.items()) / peso

        arcilla, arena = media("clay"), media("sand")
        suma = arcilla + arena
        if suma > 100:
            arcilla, arena = arcilla * 100 / suma, arena * 100 / suma
        limo = 100 - arcilla - arena
        carbono = media("soc") / 10.0  #g/kg -> %
        mo = carbono * 1.724
        densidad = min(max(media("bdod"), 0.8), 2.0)
        gruesos = min(max(media("cfvo"), 0.0), 90.0) / 100.0  #fracción en volumen
        cc, pm, ks = saxton_rawls(arena, arcilla, mo)
        #La porosidad que AnnAGNPS calcula con la densidad (1 - densidad / 2.65) tiene que quedar por encima de la
        #capacidad de campo (si no, avisa y el balance de agua no tiene sentido). La densidad de SoilGrids en las capas
        #profundas suele ser alta (1.7-1.8) y no cuadra con el agua estimada: se baja lo justo (0.05 de margen)
        porosidad_minima = min(cc + 0.05, 0.7)
        if 1 - densidad / 2.65 < porosidad_minima:
            densidad = (1 - porosidad_minima) * 2.65
        #Elementos gruesos: la proporción en masa (densidad de la roca 2.65) y el agua del suelo entero
        masa_roca = gruesos * 2.65
        roca = masa_roca / (masa_roca + (1 - gruesos) * densidad)
        #AnnAGNPS exige que arcilla + limo + arena sumen exactamente 1: el limo es lo que falta tras redondear
        r_arcilla, r_arena = round(arcilla / 100, 4), round(arena / 100, 4)
        r_limo = round(1 - r_arcilla - r_arena, 4)
        capas.append({"Layer_Depth": fondo, "Bulk_Density": round(densidad, 3), "Clay_Ratio": r_arcilla,
                      "Silt_Ratio": r_limo, "Sand_Ratio": r_arena,
                      "Rock_Ratio": round(roca, 4), "Saturated_Conductivity": round(ks * (1 - gruesos), 3),
                      "Field_Capacity": round(cc * (1 - gruesos), 4), "Wilting_Point": round(pm * (1 - gruesos), 4),
                      "pH": round(min(max(media("phh2o"), 1.0), 14.0), 2),
                      "Organic_Matter_Ratio": round(min(mo / 100, 1.0), 4)})
        ks_capas.append(ks * (1 - gruesos))
        if fondo == 150:
            superficie = (arena, limo, arcilla, carbono)
    arena, limo, arcilla, carbono = superficie
    #Textura de los primeros 30 cm (la del tipo de suelo)
    a = (capas[0]["Sand_Ratio"] * 15 + capas[1]["Sand_Ratio"] * 15) / 30 * 100
    c = (capas[0]["Clay_Ratio"] * 15 + capas[1]["Clay_Ratio"] * 15) / 30 * 100
    suelo = {"Hydrologic_Soil_Group": grupo_hidrologico(min(ks_capas)),
             "K_Factor": round(factor_k(arena, limo, arcilla, carbono), 4),
             "Soil_Texture": textura_usda(a, 100 - a - c, c), "Number_of_Soil_Layers": len(capas)}
    return suelo, capas


#DESCARGA

def malla_de_dem(ruta_dem):
    ds = gdal.Open(ruta_dem)
    if ds is None:
        raise ErrorDescarga(f"The DEM could not be opened: {gdal.GetLastErrorMsg()}")
    x0, dx, _, y1, _, dy = ds.GetGeoTransform()
    ncol, nfil, wkt = ds.RasterXSize, ds.RasterYSize, ds.GetProjection()
    ds = None
    if not wkt:
        raise ErrorDescarga("The DEM has no coordinate reference system (CRS): set it in QGIS or add its .prj file.")
    srs = _srs(wkt)
    if not srs.IsProjected():
        raise ErrorDescarga("The DEM is in degrees; TopAGNPS needs it in meters. Use a projected DEM.")
    celda = CELDA / srs.GetLinearUnits()
    #Una celda de margen alrededor del DEM, con los límites ajustados a la celda de 250 m
    xmin, ymin = x0 - celda, y1 + nfil * dy - celda
    xmax, ymax = x0 + ncol * dx + celda, y1 + celda
    xmin, ymin = math.floor(xmin / celda) * celda, math.floor(ymin / celda) * celda
    xmax, ymax = math.ceil(xmax / celda) * celda, math.ceil(ymax / celda) * celda
    if (xmax - xmin) / celda * (ymax - ymin) / celda > 4_000_000:
        raise ErrorDescarga("The DEM covers too large an area for the soil download.")
    return {"wkt": wkt, "limites": (xmin, ymin, xmax, ymax), "celda": celda, "metros": srs.GetLinearUnits()}


def _leer(prop, profundidad, malla):
    """Matriz float32 (NaN sin datos) de una propiedad a una profundidad, en la malla"""
    nombre = f"/vsimem/soilgrids_{prop}_{profundidad}.tif"
    ds = gdal.Warp(nombre, URL_SOILGRIDS.format(p=prop, d=profundidad), dstSRS=malla["wkt"],
                   outputBounds=malla["limites"], xRes=malla["celda"], yRes=malla["celda"], resampleAlg="near",
                   dstNodata=NODATA, outputType=gdal.GDT_Int16)
    if ds is None:
        raise ErrorDescarga(f"SoilGrids ({prop}, {profundidad}) could not be read: {gdal.GetLastErrorMsg()}. Check "
                            "the internet connection.")
    matriz = ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
    ds = None
    gdal.Unlink(nombre)
    matriz[matriz == NODATA] = np.nan
    return matriz / PROPIEDADES[prop]


def _rellenar(matriz):
    """Huecos (NaN) rellenados con el valor de la celda con datos más cercana"""
    huecos = np.isnan(matriz)
    if not huecos.any():
        return matriz
    filas, columnas = np.nonzero(~huecos)
    if len(filas) == 0:
        return matriz
    hf, hc = np.nonzero(huecos)
    salida = matriz.copy()
    #Por bloques, para no crear matrices enormes
    for i in range(0, len(hf), 2000):
        df = hf[i:i + 2000, None] - filas[None, :]
        dc = hc[i:i + 2000, None] - columnas[None, :]
        cercana = np.argmin(df * df + dc * dc, axis=1)
        salida[hf[i:i + 2000], hc[i:i + 2000]] = matriz[filas[cercana], columnas[cercana]]
    return salida


def leer_soilgrids(malla, progreso, cancelado=None, desde=0.02, hasta=0.80):
    """Propiedades de SoilGrids en la malla: ({(propiedad, profundidad): matriz sin huecos}, fracción de celdas
    rellenadas con el suelo vecino). El avance va de desde a hasta"""
    gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    red.configurar_gdal()
    gdal.SetConfigOption("GDAL_HTTP_USERAGENT", AGENTE)
    trabajos = [(p, d) for p in PROPIEDADES for d in PROFUNDIDADES]
    datos, hechos = {}, 0
    progreso(desde, "Downloading the soil properties from SoilGrids...")
    with ThreadPoolExecutor(max_workers=6) as grupo:
        futuros = {grupo.submit(_leer, p, d, malla): (p, d) for p, d in trabajos}
        pendientes = set(futuros)
        try:
            while pendientes:
                _comprobar(cancelado)
                listos, pendientes = wait(pendientes, timeout=0.3, return_when=FIRST_COMPLETED)
                for futuro in listos:
                    datos[futuros[futuro]] = futuro.result()
                    hechos += 1
                if listos:
                    progreso(desde + (hasta - desde) * hechos / len(trabajos),
                             f"Downloading the soil properties from SoilGrids ({hechos} of {len(trabajos)})...")
        except BaseException:
            for f in futuros:
                f.cancel()
            raise
    _comprobar(cancelado)
    #Celdas sin datos (zonas urbanas, agua): se toma el suelo vecino
    validas = ~np.isnan(datos[("clay", "0-5cm")])
    if not validas.any():
        raise ErrorDescarga("SoilGrids has no soil data in the area of the DEM (it may be sea or a city).")
    for clave in datos:
        datos[clave] = _rellenar(datos[clave])
    return datos, float((~validas).mean())


def medias(datos, mascara):
    """Valores medios de las celdas de mascara, como los pide perfil: [propiedad][profundidad]"""
    return {p: {d: float(np.mean(datos[(p, d)][mascara])) for d in PROFUNDIDADES} for p in PROPIEDADES}


def filas_suelo(ident, nombre, valores):
    """(fila de Soil, filas de Soil layers) de un tipo de suelo"""
    suelo, filas = perfil(valores)
    return ({"Soil_ID": ident, "Soil_Name": nombre, **suelo},
            [{"Soil_ID": ident, "Layer_Number": n, **fila} for n, fila in enumerate(filas, start=1)])


def agrupar_texturas(datos):
    """Tipos de suelo de SoilGrids (clase de textura de los primeros 30 cm): (código de cada celda desde 1, filas de
    Soil, filas de Soil layers, {Soil_ID: fracción del área})"""
    peso = {"0-5cm": 5, "5-15cm": 10, "15-30cm": 15}
    arena = sum(datos[("sand", d)] * w for d, w in peso.items()) / 30
    arcilla = sum(datos[("clay", d)] * w for d, w in peso.items()) / 30
    nfil, ncol = arena.shape
    texturas = np.empty((nfil, ncol), dtype=object)
    for i in range(nfil):
        for j in range(ncol):
            a, c = float(arena[i, j]), float(arcilla[i, j])
            texturas[i, j] = textura_usda(a, max(100 - a - c, 0), c)
    clases = sorted(set(texturas.ravel()), key=lambda t: -(texturas == t).sum())
    codigo = np.zeros((nfil, ncol), dtype=np.int16)
    suelos, capas, porcentajes = [], [], {}
    for n, textura in enumerate(clases, start=1):
        mascara = texturas == textura
        codigo[mascara] = n
        ident = "SG_" + textura.capitalize().replace(" ", "_")
        suelo, filas = filas_suelo(ident, f"SoilGrids {textura} (estimated)", medias(datos, mascara))
        suelos.append(suelo)
        capas.extend(filas)
        porcentajes[ident] = float(mascara.mean())
    return codigo, suelos, capas, porcentajes


def poligonos_malla(codigo, malla):
    """Lista de (código, polígono de OGR) de una matriz de códigos en la malla (0 = nada)"""
    xmin, _, _, ymax = malla["limites"]
    nfil, ncol = codigo.shape
    memoria = gdal.GetDriverByName("MEM").Create("", ncol, nfil, 1, gdal.GDT_Int16)
    memoria.SetGeoTransform((xmin, malla["celda"], 0, ymax, 0, -malla["celda"]))
    memoria.SetProjection(malla["wkt"])
    banda = memoria.GetRasterBand(1)
    banda.WriteArray(codigo)
    banda.SetNoDataValue(0)
    #La fuente de datos tiene que seguir referenciada mientras se usa su capa (si no, GDAL la libera y se cierra QGIS)
    #GDAL 3.11 (QGIS 4) da por obsoleto el driver "Memory": los vectores en memoria van con "MEM"
    memoria_vectorial = ogr.GetDriverByName("MEM" if int(gdal.VersionInfo()) >= 3110000 else "Memory").CreateDataSource("")
    capa_tmp = memoria_vectorial.CreateLayer("tmp", srs=_srs(malla["wkt"]), geom_type=ogr.wkbPolygon)
    capa_tmp.CreateField(ogr.FieldDefn("codigo", ogr.OFTInteger))
    gdal.Polygonize(banda, banda, capa_tmp, 0)
    poligonos = [(f.GetField("codigo"), f.GetGeometryRef().Clone()) for f in capa_tmp if f.GetField("codigo")]
    capa_tmp = None
    memoria_vectorial = None
    return poligonos


def escribir_mapa(destino, malla, poligonos, extra=()):
    """GeoPackage destino con la capa soils. poligonos: (fila de Soil, geometría, valores de los campos extra);
    extra: (nombre, tipo de OGR) de los campos además de Soil_ID, Texture e Hydro_group"""
    if os.path.exists(destino):
        ogr.GetDriverByName("GPKG").DeleteDataSource(destino)
    salida = ogr.GetDriverByName("GPKG").CreateDataSource(destino)
    if salida is None:
        raise ErrorDescarga(f"The file {destino} could not be created.")
    capa = salida.CreateLayer(CAPA, srs=_srs(malla["wkt"]), geom_type=ogr.wkbMultiPolygon)
    for nombre, ancho in ((CAMPO_ID, 30), ("Texture", 30), ("Hydro_group", 2)):
        campo = ogr.FieldDefn(nombre, ogr.OFTString)
        campo.SetWidth(ancho)
        capa.CreateField(campo)
    for nombre, tipo in extra:
        capa.CreateField(ogr.FieldDefn(nombre, tipo))
    capa.StartTransaction()
    for suelo, geometria, valores in poligonos:
        nuevo = ogr.Feature(capa.GetLayerDefn())
        nuevo.SetField(CAMPO_ID, suelo["Soil_ID"])
        nuevo.SetField("Texture", suelo["Soil_Texture"])
        nuevo.SetField("Hydro_group", suelo["Hydrologic_Soil_Group"])
        for (nombre, _), valor in zip(extra, valores):
            nuevo.SetField(nombre, valor)
        nuevo.SetGeometry(ogr.ForceToMultiPolygon(geometria))
        capa.CreateFeature(nuevo)
    capa.CommitTransaction()
    capa = None
    salida = None


def descargar_suelos(ruta_dem, destino, progreso=None, cancelado=None):
    """Suelos de SoilGrids de la zona del DEM: polígonos en el GeoPackage destino (capa soils, columnas Soil_ID y
    Texture) y las filas de Soil y Soil layers. Devuelve un informe"""
    progreso = progreso or (lambda fraccion, texto: None)
    malla = malla_de_dem(ruta_dem)
    datos, rellenadas = leer_soilgrids(malla, progreso, cancelado)
    progreso(0.82, "Grouping the soils...")
    codigo, suelos, capas, porcentajes = agrupar_texturas(datos)
    _comprobar(cancelado)
    progreso(0.9, "Converting to polygons...")
    escribir_mapa(destino, malla, [(suelos[n - 1], g, ()) for n, g in poligonos_malla(codigo, malla)])
    progreso(1.0, "Done")
    return {"fuente": "SoilGrids", "destino": destino, "suelos": suelos, "capas": capas, "porcentajes": porcentajes,
            "rellenadas": rellenadas}


#FICHEROS

def escribir_suelos(carpeta, informe):
    """Escribe soil y soil_layer (SI) en carpeta (Processing_inputs/general). Devuelve (ruta de soil, de soil_layer)"""
    from .procesamiento_inputs import soil_col, soil_layer_col, fila_annagnps
    os.makedirs(carpeta, exist_ok=True)
    rutas = []
    fuente = informe.get("fuente", "SoilGrids")
    for base, columnas, filas in ((f"soil_{fuente}", soil_col, informe["suelos"]),
                                  (f"soil_layer_{fuente}", soil_layer_col, informe["capas"])):
        nombre, n = base + ".csv", 2
        while os.path.exists(os.path.join(carpeta, nombre)):
            nombre, n = f"{base}_{n}.csv", n + 1
        ruta = os.path.join(carpeta, nombre)
        with open(ruta, "w", newline="", encoding="utf8") as f:
            escritor = csv.DictWriter(f, fieldnames=columnas)
            escritor.writeheader()
            for fila in filas:
                completa = dict.fromkeys(columnas, "")
                completa.update({k: v for k, v in fila.items() if k in completa})
                completa["Input_Units_Code"] = "1"
                escritor.writerow(fila_annagnps(completa))
        rutas.append(ruta)
    return tuple(rutas)


def texto_suelos(informe, maximo=8):
    """Resumen de los tipos de suelo, de más a menos extenso (como mucho maximo)"""
    suelos = sorted(informe["suelos"], key=lambda s: -informe["porcentajes"][s["Soil_ID"]])
    resto = f"; and {len(suelos) - maximo} more" if len(suelos) > maximo else ""
    return "; ".join(f"{s['Soil_ID']} {informe['porcentajes'][s['Soil_ID']]:.0%} (group {s['Hydrologic_Soil_Group']}, "
                     f"K {s['K_Factor']:.3f})" for s in suelos[:maximo]) + resto


#VENTANA (QGIS)

def crear_ventana(padre, estilo, ruta_dem, nombre_dem, carpeta_destino, ficheros_suelo, al_terminar):
    """Ventana de descarga de los suelos. ficheros_suelo: nombres de los ficheros de suelo que ya tiene Processing.
    al_terminar(informe, crear_ficheros)"""
    from qgis.PyQt import QtCore, QtGui, QtWidgets
    from qgis.core import QgsApplication, QgsTask
    from . import descarga_suelos_navarra as navarra

    AZUL, TIERRA, GRIS = "#3f6ea5", "#c69c6d", "#d8dee4"

    class TarjetaFuente(QtWidgets.QFrame):
        """Tarjeta de una fuente de datos: se elige pulsando en cualquier parte"""
        def __init__(self, titulo, insignia, lineas, radio):
            super().__init__()
            self.setObjectName("tarjeta_fuente")
            self.radio = radio
            caja = QtWidgets.QVBoxLayout(self)
            caja.setContentsMargins(12, 10, 12, 10)
            caja.setSpacing(4)
            radio.setText(titulo)
            radio.setStyleSheet("font-weight: bold; font-size: 10pt;")
            caja.addWidget(radio)
            self.insignia = QtWidgets.QLabel(insignia)
            self.textos = [self.insignia]
            for linea in lineas:
                e = QtWidgets.QLabel(linea)
                e.setStyleSheet("color: #55606b;")
                self.textos.append(e)
            for e in self.textos:
                e.setWordWrap(True)
                caja.addWidget(e)
            caja.addStretch(1)
            radio.toggled.connect(self.pintar)
            self.pintar()

        def pintar(self, *_):
            elegida, activa = self.radio.isChecked(), self.isEnabled()
            borde = f"2px solid {AZUL}" if elegida else f"1px solid {GRIS}"
            fondo = "#f2f7fc" if elegida else ("#ffffff" if activa else "#f4f6f8")
            self.setStyleSheet(f"QFrame#tarjeta_fuente {{ background-color: {fondo}; border: {borde}; "
                               "border-radius: 10px; }")
            self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor if activa else QtCore.Qt.CursorShape.ArrowCursor)

        def mousePressEvent(self, evento):
            if self.isEnabled():
                self.radio.pressed.emit()
                self.radio.setChecked(True)

    class BarraCobertura(QtWidgets.QWidget):
        """Parte de la zona del DEM con mapa de IDENA (azul) y la que se completa con SoilGrids (tierra)"""
        def __init__(self):
            super().__init__()
            self.fraccion = 0.0
            self.setFixedHeight(14)

        def paintEvent(self, evento):
            p = QtGui.QPainter(self)
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            forma = QtGui.QPainterPath()
            forma.addRoundedRect(QtCore.QRectF(self.rect()), 7, 7)
            p.setClipPath(forma)
            p.fillRect(self.rect(), QtGui.QColor(TIERRA))
            p.fillRect(0, 0, round(self.width() * self.fraccion), self.height(), QtGui.QColor(AZUL))
            p.end()

    class VentanaDescargaSuelos(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(padre)
            self.tarea = None
            self.tarea_cobertura = None
            self.elegida_a_mano = False
            self.con_idena = False
            self.texto_estado = ""
            self.setWindowTitle("Download soils")
            self.setStyleSheet(estilo)
            self.setMinimumWidth(760)
            gris = "color: #55606b;"
            caja = QtWidgets.QVBoxLayout(self)
            caja.setSpacing(8)

            def etiqueta(texto, estilo_texto=gris):
                e = QtWidgets.QLabel(texto)
                e.setWordWrap(True)
                e.setStyleSheet(estilo_texto)
                caja.addWidget(e)
                return e

            def titulo(texto):
                etiqueta(texto, "font-weight: bold; font-size: 11pt; color: #1f3b5c; margin-top: 6px;")

            etiqueta("Makes the soil map of this tab from public data, downloaded now for the area of the DEM. It is "
                     f"saved in Preprocessing_inputs, added to QGIS and chosen as the soil map (column {CAMPO_ID}).")
            titulo("1. Area")
            try:
                malla = malla_de_dem(ruta_dem)
                xmin, ymin, xmax, ymax = malla["limites"]
                m = malla["metros"]
                texto = (f"The area of the DEM <b>{nombre_dem}</b>: {(xmax - xmin) * m / 1000:.1f} x "
                         f"{(ymax - ymin) * m / 1000:.1f} km.")
                self.valido = True
                self.en_navarra = navarra.caja_navarra(malla) is not None
            except ErrorDescarga as e:
                texto = f"<span style='color:#a83232'>{e}</span>"
                self.valido = self.en_navarra = False
            etiqueta(texto, "")
            titulo("2. Source of the soils")
            self.r_idena, self.r_soilgrids = QtWidgets.QRadioButton(), QtWidgets.QRadioButton()
            #Cada botón está en su tarjeta: el grupo hace que se excluyan
            self.grupo = QtWidgets.QButtonGroup(self)
            self.grupo.addButton(self.r_idena)
            self.grupo.addButton(self.r_soilgrids)
            self.t_idena = TarjetaFuente(
                "Navarra soil map (IDENA)", "",
                ["\u2022 Local soil map, scale 1:25,000: one soil type per soil series.",
                 "\u2022 Topsoil measured in the laboratory: texture, organic matter and pH.",
                 "\u2022 It covers about a third of Navarra; SoilGrids fills the rest.",
                 "\u2022 About 1 minute the first time, less afterwards."], self.r_idena)
            self.t_soilgrids = TarjetaFuente(
                "SoilGrids (ISRIC)", "<span style='color:#55606b'><b>Whole world</b></span>",
                ["\u2022 Global prediction in cells of 250 m.",
                 "\u2022 One soil type per texture class (clay loam, silt loam...).",
                 "\u2022 All the properties are estimated.",
                 "\u2022 About half a minute."], self.r_soilgrids)
            fuentes = QtWidgets.QHBoxLayout()
            fuentes.setSpacing(10)
            fuentes.addWidget(self.t_idena, 1)
            fuentes.addWidget(self.t_soilgrids, 1)
            caja.addLayout(fuentes)
            self.barra_cobertura = BarraCobertura()
            self.barra_cobertura.hide()
            caja.addWidget(self.barra_cobertura)
            self.lbl_cobertura = etiqueta("", "")
            self.lbl_cobertura.hide()
            self.lbl_como = etiqueta("", "")
            self.lbl_como.setTextFormat(QtCore.Qt.TextFormat.RichText)
            self.lbl_como.setOpenExternalLinks(True)
            self.lbl_aviso = etiqueta("", "color: #8a5a00;")
            self.r_soilgrids.setChecked(True)
            self.r_idena.toggled.connect(self.explicar)
            #pressed no salta con setChecked: así se sabe si la fuente la ha elegido el usuario
            self.r_idena.pressed.connect(self.marcar_a_mano)
            self.r_soilgrids.pressed.connect(self.marcar_a_mano)
            if self.en_navarra:
                self.insignia_idena("Checking if the map covers your DEM...", "#55606b")
            else:
                self.desactivar_idena("Only for DEMs in Navarra (Spain)")
            self.explicar()
            titulo("3. Soil files for the Processing tab")
            self.chk_ficheros = QtWidgets.QCheckBox("Create the Soil and Soil layers files of AnnAGNPS")
            caja.addWidget(self.chk_ficheros)
            if ficheros_suelo:
                self.chk_ficheros.setChecked(False)
                etiqueta("The project already has soil files (" + ", ".join(ficheros_suelo) + "). If you tick the "
                         "box, the new files are created and set instead of them; your files are not deleted.",
                         "color: #8a5a00;")
            else:
                self.chk_ficheros.setChecked(True)
                etiqueta("They are saved in Processing_inputs/general and set in the Soils section of Processing.")

            self.barra = QtWidgets.QProgressBar()
            self.barra.setRange(0, 100)
            self.barra.hide()
            caja.addWidget(self.barra)
            self.lbl_estado = etiqueta("")
            caja.addStretch(1)
            fila = QtWidgets.QHBoxLayout()
            fila.addStretch(1)
            self.b_descargar = QtWidgets.QPushButton("Download")
            self.b_cerrar = QtWidgets.QPushButton("Close")
            fila.addWidget(self.b_descargar)
            fila.addWidget(self.b_cerrar)
            caja.addLayout(fila)
            self.b_descargar.setEnabled(self.valido)
            self.b_descargar.clicked.connect(self.descargar_o_cancelar)
            self.b_cerrar.clicked.connect(self.close)

        def marcar_a_mano(self):
            self.elegida_a_mano = True

        def insignia_idena(self, texto, color):
            self.t_idena.insignia.setText(f"<span style='color:{color}'><b>{texto}</b></span>")

        def desactivar_idena(self, texto):
            self.insignia_idena(texto, "#6b7783")
            self.t_idena.setEnabled(False)
            self.r_soilgrids.setChecked(True)
            self.t_idena.pintar()

        def explicar(self, *_):
            """Cómo se hacen los suelos con la fuente elegida: qué dato sale de dónde"""
            idena = self.r_idena.isChecked()
            enlace = "<a style='color:#3f6ea5' href='{}'>{}</a>"
            soilgrids = enlace.format("https://soilgrids.org", "SoilGrids")
            calculo = ("Calculated from the texture and organic matter: Saxton and Rawls (2006), RUSLE K factor and NRCS "
                       "groups")
            if idena:
                filas = [
                    ("Soil types and limits", enlace.format("https://idena.navarra.es", "IDENA") +
                     ", soil map 1:25,000 (Government of Navarra): main soil series of each polygon"),
                    ("Topsoil, 0-30 cm", "Average of the lab analyses of each series, from the " + enlace.format(
                        "https://suelosespana.itacyl.es/descarga", "soil database of ITACyL")),
                    ("Below 30 cm", "Lab texture plus its change with depth in " + soilgrids + "; the other properties, "
                     "directly from SoilGrids"),
                    ("Bulk density", soilgrids),
                    ("Water, Ks, K, group", calculo)]
                aviso = ("Below 30 cm the soils are estimated, and the hydrologic group depends on those layers: check it. "
                         "Water, rock and towns have no soil series and are filled with SoilGrids.")
            else:
                filas = [
                    ("Soil types and limits", soilgrids + ": USDA texture class of the top 30 cm in each cell"),
                    ("4 layers to 100 cm", "Average of the cells of each type: texture, rock fragments, bulk density, "
                     "organic matter and pH"),
                    ("Water, Ks, K, group", calculo)]
                aviso = ("These are estimates at 250 m: they let the model run without a soil map, but a local soil map is "
                         "better when there is one. In cities and water the neighbouring soil is used.")
            self.lbl_como.setText("<table cellspacing='0' cellpadding='3'>" + "".join(
                f"<tr><td style='white-space:nowrap; color:#1f3b5c'><b>{a}</b>&nbsp;&nbsp;</td>"
                f"<td style='color:#55606b'>{b}</td></tr>" for a, b in filas) + "</table>")
            self.lbl_aviso.setText(aviso)
            con_barra = idena and self.lbl_cobertura.text() != ""
            self.barra_cobertura.setVisible(con_barra)
            self.lbl_cobertura.setVisible(con_barra)
            self.ajustar_alturas()

        def buscar_cobertura(self):
            """Pregunta a IDENA, sin bloquear la ventana, qué parte del DEM tiene mapa de suelos"""
            if not self.en_navarra or self.tarea_cobertura is not None:
                return

            def trabajo(tarea):
                #En un diccionario: QgsTask no entrega el resultado si es 0
                return {"fraccion": navarra.cobertura_estimada(ruta_dem, tarea.isCanceled)}
            self.tarea_cobertura = QgsTask.fromFunction("Checking the soil map of Navarra", trabajo,
                                                        on_finished=self.cobertura_lista)
            QgsApplication.taskManager().addTask(self.tarea_cobertura)

        def cobertura_lista(self, excepcion, resultado=None):
            fraccion = resultado["fraccion"] if resultado else None
            if excepcion is not None or fraccion is None:
                self.insignia_idena("IDENA did not answer: coverage unknown", "#8a5a00")
            elif fraccion < 0.005:
                self.desactivar_idena("The map has not been made yet in this area")
            else:
                cuanto = "Covers almost all" if fraccion > 0.985 else f"Covers about {fraccion:.0%}"
                self.insignia_idena(cuanto + " of your DEM" + (
                    " \u2022 Recommended" if fraccion >= 0.5 else ""), "#2e7d4f")
                self.barra_cobertura.fraccion = fraccion
                self.barra_cobertura.update()
                self.lbl_cobertura.setText(
                    f"<span style='color:{AZUL}'>\u25a0</span> Navarra soil map, "
                    f"{'almost all' if fraccion > 0.985 else f'about {fraccion:.0%}'} &nbsp;&nbsp; "
                    f"<span style='color:{TIERRA}'>\u25a0</span> SoilGrids, the rest")
                #Se propone la mejor fuente, sin cambiar lo que ya haya elegido el usuario
                if fraccion >= 0.5 and not self.elegida_a_mano and self.tarea is None:
                    self.r_idena.setChecked(True)
            self.explicar()

        def bloquear(self, si):
            """Durante la descarga no se puede cambiar la fuente ni la casilla"""
            self.chk_ficheros.setEnabled(not si)
            for t in (self.t_idena, self.t_soilgrids):
                t.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, si)
                t.radio.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus if si else QtCore.Qt.FocusPolicy.StrongFocus)

        def ajustar_alturas(self):
            """Altura de las etiquetas de varias líneas para el ancho de la ventana (Qt no la calcula bien)"""
            de_tarjetas = self.t_idena.textos + self.t_soilgrids.textos if hasattr(self, "t_soilgrids") else []
            for e in self.findChildren(QtWidgets.QLabel):
                if e in de_tarjetas:
                    ancho = e.width() if e.isVisible() and e.width() > 50 else (self.width() - 80) // 2
                    e.setMinimumHeight(e.heightForWidth(ancho) if e.text() else 0)
                elif e.wordWrap():
                    ancho = e.width() if e.isVisible() and e.width() > 50 else \
                        self.width() - 2 * self.layout().contentsMargins().left()
                    e.setMinimumHeight(e.heightForWidth(ancho) if e.text() else 0)

        def resizeEvent(self, evento):
            super().resizeEvent(evento)
            self.ajustar_alturas()

        def showEvent(self, evento):
            super().showEvent(evento)
            self.ajustar_alturas()
            self.buscar_cobertura()

        def descargar_o_cancelar(self):
            if self.tarea is not None:
                self.tarea.cancel()
                self.lbl_estado.setText("Cancelling...")
                return
            idena = self.r_idena.isChecked()
            fuente = "IDENA" if idena else "SoilGrids"
            nombre, n = f"soils_{fuente}.gpkg", 2
            while os.path.exists(os.path.join(carpeta_destino, nombre)):
                nombre, n = f"soils_{fuente}_{n}.gpkg", n + 1
            destino = os.path.join(carpeta_destino, nombre)
            self.texto_estado = "Starting..."
            #Fuera del complemento: ni pesa en él ni se borra al actualizarlo
            carpeta_cache = os.path.join(QgsApplication.qgisSettingsDirPath(), "qannagnps_cache")

            def trabajo(tarea, destino):
                def progreso(fraccion, texto):
                    self.texto_estado = texto
                    tarea.setProgress(fraccion * 100)
                if idena:
                    return navarra.descargar_suelos_navarra(ruta_dem, destino, carpeta_cache, progreso,
                                                            tarea.isCanceled)
                return descargar_suelos(ruta_dem, destino, progreso, tarea.isCanceled)

            self.tarea = QgsTask.fromFunction("Downloading soils", trabajo, destino, on_finished=self.terminado)
            self.tarea.progressChanged.connect(self.progreso)
            self.con_idena = idena
            self.bloquear(True)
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
            self.bloquear(False)
            self.b_descargar.setText("Download")
            self.barra.hide()
            if isinstance(excepcion, Cancelado) or (excepcion is None and informe is None):
                self.lbl_estado.setText("Download cancelled.")
                return
            if excepcion is not None:
                mensaje = str(excepcion) if isinstance(excepcion, ErrorDescarga) else \
                    f"Unexpected error while downloading the soils: {excepcion}"
                self.lbl_estado.setText("<span style='color:#a83232'>" + mensaje + "</span>")
                self.ajustar_alturas()
                if not self.con_idena:
                    QtWidgets.QMessageBox.warning(self, "Download soils", mensaje)
                    return
                botones = QtWidgets.QMessageBox.StandardButton
                if QtWidgets.QMessageBox.question(self, "Download soils", mensaje + "\n\nDownload the soils from "
                                                  "SoilGrids instead?", botones.Yes | botones.No) == botones.Yes:
                    self.r_soilgrids.setChecked(True)
                    self.descargar_o_cancelar()
                return
            self.close()
            al_terminar(informe, self.chk_ficheros.isChecked())

        def closeEvent(self, evento):
            if self.tarea_cobertura is not None:
                try:
                    self.tarea_cobertura.cancel()
                except RuntimeError: #ya terminada: QGIS la ha borrado
                    pass
            if self.tarea is not None:
                self.tarea.cancel()
            super().closeEvent(evento)

    return VentanaDescargaSuelos()
