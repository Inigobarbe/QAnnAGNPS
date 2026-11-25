# -*- coding: utf-8 -*-
"""Rasters de AgBuf (riparian buffers) a partir de la cobertura de WorldCover (descarga_usos.py).

AgBuf (manual en Documentation/AGBUF_User_Manual.pdf y ejemplo de Ohio, example_data) necesita dos rasters ASCII
(.asc) en la misma malla que el DEM:
- buffer: los píxeles que son buffer valen 2; el resto, NODATA (-9999).
- vegetation: en esos píxeles, un valor para el bosque y otro para la hierba (FOREST y GRASS de AGBUF.csv); el resto,
  NODATA. En el ejemplo de Ohio son los mismos píxeles que el buffer.

Aquí:
- Vegetación: WorldCover. Bosque (VALOR_BOSQUE = 1): Tree cover (10), Shrubland (20) y Mangroves (95). Hierba
  (VALOR_HIERBA = 2): Grassland (30), Herbaceous wetland (90) y Moss and lichen (100). Lo demás (cultivo, urbano,
  suelo desnudo, agua) no es vegetación de buffer. AgBuf solo distingue bosque y hierba, por eso el matorral va
  con el bosque.
- Buffer: los píxeles con esa vegetación a menos de "ancho" metros de un cauce. Los cauces son los de TopAGNPS
  (AnnAGNPS_Reach_IDs.asc de Preprocessing_outputs): hace falta haber ejecutado TopAGNPS una vez. Los propios píxeles
  del cauce no son buffer.
"""

import os

import numpy as np
from osgeo import gdal

NODATA = -9999
VALOR_BUFFER = 2
VALOR_BOSQUE = 1
VALOR_HIERBA = 2
BOSQUE = (10, 20, 95)
HIERBA = (30, 90, 100)
FICHERO_TRAMOS = "AnnAGNPS_Reach_IDs.asc"


class ErrorVegetacion(Exception):
    pass


def malla_dem(ruta_dem):
    ds = gdal.Open(ruta_dem)
    if ds is None:
        raise ErrorVegetacion(f"The DEM could not be opened: {ruta_dem}")
    malla = {"gt": ds.GetGeoTransform(), "ncol": ds.RasterXSize, "nfil": ds.RasterYSize, "wkt": ds.GetProjection()}
    ds = None
    if not malla["wkt"]:
        raise ErrorVegetacion("The DEM has no coordinate reference system.")
    return malla


def _a_malla(ruta, malla, remuestreo, wkt_origen=None):
    """Matriz de ruta en la malla del DEM (tipo Int32, NODATA donde no hay dato)"""
    x0, dx, _, y1, _, dy = malla["gt"]
    limites = (x0, y1 + malla["nfil"] * dy, x0 + malla["ncol"] * dx, y1)
    opciones = dict(format="MEM", dstSRS=malla["wkt"], outputBounds=limites, width=malla["ncol"],
                    height=malla["nfil"], resampleAlg=remuestreo, dstNodata=NODATA, outputType=gdal.GDT_Int32)
    if wkt_origen:
        opciones["srcSRS"] = wkt_origen
    ds = gdal.Warp("", ruta, **opciones)
    if ds is None:
        raise ErrorVegetacion(f"{os.path.basename(ruta)} could not be read: {gdal.GetLastErrorMsg()}")
    matriz = ds.GetRasterBand(1).ReadAsArray()
    ds = None
    return matriz


def _escribir_asc(ruta, matriz, malla):
    mem = gdal.GetDriverByName("MEM").Create("", malla["ncol"], malla["nfil"], 1, gdal.GDT_Int16)
    mem.SetGeoTransform(malla["gt"])
    mem.SetProjection(malla["wkt"])
    banda = mem.GetRasterBand(1)
    banda.SetNoDataValue(NODATA)
    banda.WriteArray(matriz.astype(np.int16))
    salida = gdal.Translate(ruta, mem, format="AAIGrid")
    if salida is None:
        raise ErrorVegetacion(f"{ruta} could not be written: {gdal.GetLastErrorMsg()}")
    salida = None
    mem = None


def crear_rasters(ruta_dem, ruta_cobertura, ruta_tramos, ancho, ruta_buffer, ruta_vegetacion):
    """Escribe buffer.asc y vegetation.asc (en la malla del DEM). ancho: distancia máxima al cauce [m].
    Devuelve un informe con el número de píxeles de bosque y de hierba en los buffers"""
    malla = malla_dem(ruta_dem)
    dx = abs(malla["gt"][1])
    #La cobertura (10 m o más) en la malla del DEM: si el DEM tiene celdas más grandes, la clase más frecuente
    remuestreo = "mode" if dx > 10.5 else "near"
    cobertura = _a_malla(ruta_cobertura, malla, remuestreo)
    vegetacion = np.full(cobertura.shape, NODATA, dtype=np.int32)
    vegetacion[np.isin(cobertura, BOSQUE)] = VALOR_BOSQUE
    vegetacion[np.isin(cobertura, HIERBA)] = VALOR_HIERBA

    #Cauces de TopAGNPS (el .asc no trae SRC: es el del DEM) y distancia a ellos
    tramos = _a_malla(ruta_tramos, malla, "near", malla["wkt"])
    cauce = (tramos != NODATA) & (tramos > 0)
    if not cauce.any():
        raise ErrorVegetacion(f"{os.path.basename(ruta_tramos)} has no reaches in the area of the DEM.")
    mem = gdal.GetDriverByName("MEM").Create("", malla["ncol"], malla["nfil"], 1, gdal.GDT_Byte)
    mem.SetGeoTransform(malla["gt"])
    mem.SetProjection(malla["wkt"])
    mem.GetRasterBand(1).WriteArray(cauce.astype(np.uint8))
    distancias = gdal.GetDriverByName("MEM").Create("", malla["ncol"], malla["nfil"], 1, gdal.GDT_Float32)
    distancias.SetGeoTransform(malla["gt"])
    distancias.SetProjection(malla["wkt"])
    gdal.ComputeProximity(mem.GetRasterBand(1), distancias.GetRasterBand(1),
                          ["VALUES=1", "DISTUNITS=GEO", f"MAXDIST={ancho}", "NODATA=-1"])
    distancia = distancias.GetRasterBand(1).ReadAsArray()
    mem = distancias = None

    es_buffer = (distancia >= 0) & (distancia <= ancho) & ~cauce & (vegetacion != NODATA)
    buffer = np.where(es_buffer, VALOR_BUFFER, NODATA)
    vegetacion = np.where(es_buffer, vegetacion, NODATA)
    if not es_buffer.any():
        raise ErrorVegetacion(f"There is no forest or grassland within {ancho:g} m of the channels: no riparian "
                              "buffers (untick \"Simulate riparian buffers\", or try a larger width).")
    _escribir_asc(ruta_buffer, buffer, malla)
    _escribir_asc(ruta_vegetacion, vegetacion, malla)
    area = dx * abs(malla["gt"][5]) / 10000
    return {"buffer": ruta_buffer, "vegetacion": ruta_vegetacion,
            "bosque_ha": int((vegetacion == VALOR_BOSQUE).sum()) * area,
            "hierba_ha": int((vegetacion == VALOR_HIERBA).sum()) * area,
            "cauce_pixeles": int(cauce.sum()), "ancho": ancho}
