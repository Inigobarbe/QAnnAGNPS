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


def descargar_suelos(ruta_dem, destino, progreso=None, cancelado=None):
    """Suelos de SoilGrids de la zona del DEM: polígonos en el GeoPackage destino (capa soils, columnas Soil_ID y
    Texture) y las filas de Soil y Soil layers. Devuelve un informe"""
    progreso = progreso or (lambda fraccion, texto: None)
    malla = malla_de_dem(ruta_dem)
    gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    red.configurar_gdal()
    gdal.SetConfigOption("GDAL_HTTP_USERAGENT", AGENTE)
    trabajos = [(p, d) for p in PROPIEDADES for d in PROFUNDIDADES]
    datos, hechos = {}, 0
    progreso(0.02, "Downloading the soil properties from SoilGrids...")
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
                    progreso(0.02 + 0.78 * hechos / len(trabajos),
                             f"Downloading the soil properties from SoilGrids ({hechos} of {len(trabajos)})...")
        except BaseException:
            for f in futuros:
                f.cancel()
            raise
    _comprobar(cancelado)
    progreso(0.82, "Grouping the soils...")
    #Celdas sin datos (zonas urbanas, agua): se toma el suelo vecino
    validas = ~np.isnan(datos[("clay", "0-5cm")])
    if not validas.any():
        raise ErrorDescarga("SoilGrids has no soil data in the area of the DEM (it may be sea or a city).")
    rellenadas = float((~validas).mean())
    for clave in datos:
        datos[clave] = _rellenar(datos[clave])
    #Textura de los primeros 30 cm de cada celda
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
        valores = {p: {d: float(np.mean(datos[(p, d)][mascara])) for d in PROFUNDIDADES} for p in PROPIEDADES}
        suelo, filas = perfil(valores)
        suelos.append({"Soil_ID": ident, "Soil_Name": f"SoilGrids {textura} (estimated)", **suelo})
        for numero, fila in enumerate(filas, start=1):
            capas.append({"Soil_ID": ident, "Layer_Number": numero, **fila})
        porcentajes[ident] = float(mascara.mean())

    _comprobar(cancelado)
    progreso(0.9, "Converting to polygons...")
    xmin, _, _, ymax = malla["limites"]
    memoria = gdal.GetDriverByName("MEM").Create("", ncol, nfil, 1, gdal.GDT_Int16)
    memoria.SetGeoTransform((xmin, malla["celda"], 0, ymax, 0, -malla["celda"]))
    memoria.SetProjection(malla["wkt"])
    banda = memoria.GetRasterBand(1)
    banda.WriteArray(codigo)
    banda.SetNoDataValue(0)
    if os.path.exists(destino):
        ogr.GetDriverByName("GPKG").DeleteDataSource(destino)
    salida = ogr.GetDriverByName("GPKG").CreateDataSource(destino)
    if salida is None:
        raise ErrorDescarga(f"The file {destino} could not be created.")
    #La fuente de datos tiene que seguir referenciada mientras se usa su capa (si no, GDAL la libera y se cierra QGIS)
    #GDAL 3.11 (QGIS 4) da por obsoleto el driver "Memory": los vectores en memoria van con "MEM"
    memoria_vectorial = ogr.GetDriverByName("MEM" if int(gdal.VersionInfo()) >= 3110000 else "Memory").CreateDataSource("")
    capa_tmp = memoria_vectorial.CreateLayer("tmp", srs=_srs(malla["wkt"]), geom_type=ogr.wkbPolygon)
    capa_tmp.CreateField(ogr.FieldDefn("codigo", ogr.OFTInteger))
    gdal.Polygonize(banda, banda, capa_tmp, 0)
    capa = salida.CreateLayer(CAPA, srs=_srs(malla["wkt"]), geom_type=ogr.wkbMultiPolygon)
    for nombre, ancho in ((CAMPO_ID, 30), ("Texture", 30), ("Hydro_group", 2)):
        campo = ogr.FieldDefn(nombre, ogr.OFTString)
        campo.SetWidth(ancho)
        capa.CreateField(campo)
    capa.StartTransaction()
    for f in capa_tmp:
        n = f.GetField("codigo")
        if not n:
            continue
        nuevo = ogr.Feature(capa.GetLayerDefn())
        nuevo.SetField(CAMPO_ID, suelos[n - 1]["Soil_ID"])
        nuevo.SetField("Texture", suelos[n - 1]["Soil_Texture"])
        nuevo.SetField("Hydro_group", suelos[n - 1]["Hydrologic_Soil_Group"])
        nuevo.SetGeometry(ogr.ForceToMultiPolygon(f.GetGeometryRef().Clone()))
        capa.CreateFeature(nuevo)
    capa.CommitTransaction()
    salida = None
    memoria_vectorial = None
    memoria = None
    progreso(1.0, "Done")
    return {"destino": destino, "suelos": suelos, "capas": capas, "porcentajes": porcentajes,
            "rellenadas": rellenadas}


#FICHEROS

def escribir_suelos(carpeta, informe):
    """Escribe soil y soil_layer (SI) en carpeta (Processing_inputs/general). Devuelve (ruta de soil, de soil_layer)"""
    from .procesamiento_inputs import soil_col, soil_layer_col, fila_annagnps
    os.makedirs(carpeta, exist_ok=True)
    rutas = []
    for base, columnas, filas in (("soil_SoilGrids", soil_col, informe["suelos"]),
                                  ("soil_layer_SoilGrids", soil_layer_col, informe["capas"])):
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


def texto_suelos(informe):
    return "; ".join(f"{s['Soil_ID']} {informe['porcentajes'][s['Soil_ID']]:.0%} (group {s['Hydrologic_Soil_Group']}, "
                     f"K {s['K_Factor']:.3f})" for s in informe["suelos"])


#VENTANA (QGIS)

def crear_ventana(padre, estilo, ruta_dem, nombre_dem, carpeta_destino, ficheros_suelo, al_terminar):
    """Ventana de descarga de los suelos. ficheros_suelo: nombres de los ficheros de suelo que ya tiene Processing.
    al_terminar(informe, crear_ficheros)"""
    from qgis.PyQt import QtWidgets
    from qgis.core import QgsApplication, QgsTask

    class VentanaDescargaSuelos(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(padre)
            self.tarea = None
            self.texto_estado = ""
            self.setWindowTitle("Download soils")
            self.setStyleSheet(estilo)
            self.setMinimumWidth(620)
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

            etiqueta("Downloads the soils of the area of the DEM from SoilGrids (ISRIC, cells of 250 m, the whole "
                     "world, free) and makes the soil map of this tab: one polygon layer with the column "
                     f"{CAMPO_ID}, saved in Preprocessing_inputs, added to QGIS and chosen as the soil map.")
            titulo("1. Area")
            try:
                malla = malla_de_dem(ruta_dem)
                xmin, ymin, xmax, ymax = malla["limites"]
                m = malla["metros"]
                texto = (f"The area of the DEM <b>{nombre_dem}</b>: {(xmax - xmin) * m / 1000:.1f} x "
                         f"{(ymax - ymin) * m / 1000:.1f} km. It takes about half a minute.")
                self.valido = True
            except ErrorDescarga as e:
                texto = f"<span style='color:#a83232'>{e}</span>"
                self.valido = False
            etiqueta(texto, "")
            titulo("2. How the soils are made")
            etiqueta("Each soil type is a USDA texture class of the top 30 cm (SG_Loam, SG_Clay_loam...), with the "
                     "average profile of its cells in 4 layers (0-15, 15-30, 30-60 and 60-100 cm): texture, rock "
                     "fragments, bulk density, organic matter and pH from SoilGrids. Field capacity, wilting point and "
                     "saturated conductivity are estimated with Saxton and Rawls (2006), the K factor with the "
                     "RUSLE equation of the mean particle size and the hydrologic group from the conductivity (NRCS). SoilGrids has no data in cities "
                     "and water: there the neighbouring soil is used.")
            etiqueta("These are estimates at 250 m: they let the model run without a soil map, but a local soil map "
                     "is better when there is one.", "color: #8a5a00;")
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

        def ajustar_alturas(self):
            """Altura de las etiquetas de varias líneas para el ancho de la ventana (Qt no la calcula bien)"""
            for e in self.findChildren(QtWidgets.QLabel):
                if e.wordWrap():
                    ancho = e.width() if e.isVisible() and e.width() > 50 else \
                        self.width() - 2 * self.layout().contentsMargins().left()
                    e.setMinimumHeight(e.heightForWidth(ancho) if e.text() else 0)

        def resizeEvent(self, evento):
            super().resizeEvent(evento)
            self.ajustar_alturas()

        def showEvent(self, evento):
            super().showEvent(evento)
            self.ajustar_alturas()

        def descargar_o_cancelar(self):
            if self.tarea is not None:
                self.tarea.cancel()
                self.lbl_estado.setText("Cancelling...")
                return
            nombre, n = "soils_SoilGrids.gpkg", 2
            while os.path.exists(os.path.join(carpeta_destino, nombre)):
                nombre, n = f"soils_SoilGrids_{n}.gpkg", n + 1
            destino = os.path.join(carpeta_destino, nombre)
            self.texto_estado = "Starting..."

            def trabajo(tarea, destino):
                def progreso(fraccion, texto):
                    self.texto_estado = texto
                    tarea.setProgress(fraccion * 100)
                return descargar_suelos(ruta_dem, destino, progreso, tarea.isCanceled)

            self.tarea = QgsTask.fromFunction("Downloading soils", trabajo, destino, on_finished=self.terminado)
            self.tarea.progressChanged.connect(self.progreso)
            self.chk_ficheros.setEnabled(False)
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
            self.chk_ficheros.setEnabled(True)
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
                QtWidgets.QMessageBox.warning(self, "Download soils", mensaje)
                return
            self.close()
            al_terminar(informe, self.chk_ficheros.isChecked())

        def closeEvent(self, evento):
            if self.tarea is not None:
                self.tarea.cancel()
            super().closeEvent(evento)

    return VentanaDescargaSuelos()
