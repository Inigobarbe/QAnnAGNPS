# -*- coding: utf-8 -*-
"""Descarga automática de los usos del suelo (cobertura) de la zona del DEM para la capa de manejo de Preprocessing,
y ficheros de manejo iniciales para Processing (uno por clase).

Fuente: ESA WorldCover 10 m (2021, v200), todo el mundo, sin clave, licencia CC BY 4.0. Teselas COG de 3 x 3 grados en
AWS Open Data (se leen por internet con /vsicurl/: GDAL solo descarga la parte que hace falta). Las teselas del mar no
existen (404) y se saltan.

Pasos: las teselas se pasan a la malla del DEM (clase más frecuente, celda de al menos 10 m), se quitan las manchas
pequeñas (filtro de criba de GDAL: se unen a la vecina) para que la capa tenga pocos polígonos (TopAGNPS la cruza con
las celdas, y con miles de polígonos diminutos va muy lento), y se convierte en polígonos en un GeoPackage con la
columna Mgmt_ID: el Field_ID de AnnAGNPS de cada clase (Management field de Processing).

Los ficheros de manejo iniciales (manfield, mansched, non_crop, run_curve) tienen una entrada por clase, como usos
no agrícolas (non-crop) con un factor C de la USLE constante y el número de curva de la tabla del NRCS (TR-55) para la
condición hidrológica media. Son valores aproximados para poder ejecutar el modelo, no para resultados finales: los
cultivos sobre todo deberían tener su rotación real (Management schedule con siembras, cosechas, abonados...).

La parte de descarga no usa Qt, para poder probarla sin QGIS; la ventana va al final.
"""

import csv
import math
import os
import shutil
import tempfile

import numpy as np
from osgeo import gdal, ogr, osr

from . import cultivos
from . import red
from .procesamiento_inputs import fila_annagnps

URL_WORLDCOVER = ("https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
                  "ESA_WorldCover_10m_2021_v200_{lat}{lon}_Map.tif")
CAPA = "land_cover"
CAMPO_ID = "Mgmt_ID"
#Si el DEM tiene más celdas que esto, la cobertura se calcula con celdas más grandes (como mucho 30 m)
MAX_CELDAS = 25_000_000

#Clases de WorldCover -> uso de AnnAGNPS. (código, nombre, Field_ID, Landuse_Type_ID, Curve_Number_ID, USLE C,
#Annual_Cover_Ratio, Annual_Rain_Fall_Height [m]). C y cobertura: valores medios habituales de cada tipo de cubierta;
#el número de curva es el de la tabla del NRCS (TR-55) en condición media ("Fair") cuando la hay
CLASES = [
    (10, "Tree cover", "WC_Forest", "Forest", "Woods_(Fair)", 0.003, 0.9, 10.0),
    (20, "Shrubland", "WC_Shrubland", "Rangeland", "Brush_(Fair)", 0.03, 0.6, 1.5),
    (30, "Grassland", "WC_Grassland", "Pasture", "Pasture_(Fair)", 0.04, 0.8, 0.3),
    #AnnAGNPS no admite un campo "Cropland" sin rotación de cultivos (siembra, cultivo, operaciones): el cultivo se
    #aproxima como cubierta permanente (tipo Pasture) con el factor C medio de un cultivo y el número de curva de
    #cultivo en hileras. Probado: con "Cropland" AnnAGNPS termina con error
    (40, "Cropland", "WC_Cropland", "Pasture", "Row_Crop_(SR_Good)", 0.25, 0.5, 0.5),
    (50, "Built-up", "WC_Urban", "Urban", "Urban_(72%_imp)", 0.005, 0.2, 0.5),
    (60, "Bare / sparse vegetation", "WC_Bare", "Rangeland", "Fallow_(Bare)", 0.35, 0.1, 0.2),
    (70, "Snow and ice", "WC_Snow_ice", "Rangeland", "Fallow_(Bare)", 0.0, 0.0, 0.0),
    (80, "Permanent water bodies", "WC_Water", "Urban", "Impervious", 0.0, 0.0, 0.0),
    (90, "Herbaceous wetland", "WC_Wetland", "Pasture", "Meadow", 0.01, 0.9, 0.5),
    (95, "Mangroves", "WC_Mangroves", "Forest", "Woods_(Fair)", 0.003, 0.9, 5.0),
    (100, "Moss and lichen", "WC_Moss_lichen", "Rangeland", "Rangeland_(Herbaceous_Fair)", 0.02, 0.6, 0.05),
]
CLASE = {c[0]: c for c in CLASES}
#Números de curva (grupos hidrológicos A, B, C, D) de la tabla del NRCS que usan las clases (los mismos valores que la
#tabla del ejemplo de AnnAGNPS, Runoff_Curve_Number_Data_Input_Editor_v5.5_Format.csv)
NUMEROS_CURVA = {
    "Woods_(Fair)": (36, 60, 73, 79), "Brush_(Fair)": (35, 56, 70, 77), "Pasture_(Fair)": (49, 69, 79, 84),
    "Row_Crop_(SR_Good)": (67, 78, 85, 89), "Urban_(72%_imp)": (81, 88, 91, 93), "Fallow_(Bare)": (77, 86, 91, 94),
    "Impervious": (98, 98, 98, 98), "Meadow": (30, 58, 71, 78), "Rangeland_(Herbaceous_Fair)": (30, 71, 81, 89),
}
#Tipos de cultivo (cultivos.py): el cultivo de WorldCover se puede dividir con un mapa de cultivos
CLASE.update(cultivos.clases_cobertura())
NUMEROS_CURVA.update(cultivos.NUMEROS_CURVA)


class ErrorDescarga(Exception):
    """Algo que impide la descarga, con un mensaje para el usuario"""


class Cancelado(Exception):
    """El usuario ha cancelado la descarga"""


def _comprobar(cancelado):
    if cancelado is not None and cancelado():
        raise Cancelado()


def _srs(wkt_o_epsg):
    srs = osr.SpatialReference()
    if isinstance(wkt_o_epsg, int):
        srs.ImportFromEPSG(wkt_o_epsg)
    else:
        srs.ImportFromWkt(wkt_o_epsg)
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return srs


def malla_de_dem(ruta_dem):
    """Malla (wkt del CRS, límites, tamaño de celda) en la que se calcula la cobertura: la del DEM, con celdas de al
    menos 10 m (WorldCover no tiene más detalle) y más grandes si el DEM es muy grande"""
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
    limites = (x0, y1 + nfil * dy, x0 + ncol * dx, y1)
    celda = max(abs(dx) * srs.GetLinearUnits(), 10.0) / srs.GetLinearUnits()
    while (limites[2] - limites[0]) / celda * (limites[3] - limites[1]) / celda > MAX_CELDAS and celda < 30:
        celda *= 1.5
    return {"wkt": wkt, "limites": limites, "celda": celda, "metros": srs.GetLinearUnits()}


def teselas(malla):
    """Rutas /vsicurl/ de las teselas de WorldCover (3 x 3 grados) que tocan la malla"""
    transformacion = osr.CoordinateTransformation(_srs(malla["wkt"]), _srs(4326))
    oeste, sur, este, norte = transformacion.TransformBounds(*malla["limites"], 21)
    rutas = []
    for la in range(math.floor(sur / 3) * 3, math.floor(norte / 3) * 3 + 1, 3):
        for lo in range(math.floor(oeste / 3) * 3, math.floor(este / 3) * 3 + 1, 3):
            nombre_lat = f"{'N' if la >= 0 else 'S'}{abs(la):02d}"
            nombre_lon = f"{'E' if lo >= 0 else 'W'}{abs(lo):03d}"
            rutas.append("/vsicurl/" + URL_WORLDCOVER.format(lat=nombre_lat, lon=nombre_lon))
    return rutas


def descargar_usos(ruta_dem, destino, min_ha=1.0, progreso=None, cancelado=None, tipos_cultivo=False):
    """Cobertura de WorldCover de la zona del DEM, como polígonos en el GeoPackage destino (capa land_cover, columnas
    Mgmt_ID, Class y WC_code). Las manchas de menos de min_ha hectáreas se unen a la vecina. Con tipos_cultivo, el
    cultivo se divide en tipos con el mapa de cultivos de la zona (cultivos.py), si lo hay. Devuelve un informe con
    el porcentaje de cada clase"""
    progreso = progreso or (lambda fraccion, texto: None)
    malla = malla_de_dem(ruta_dem)
    gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    red.configurar_gdal()
    gdal.SetConfigOption("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif")
    progreso(0.03, "Looking for the WorldCover tiles...")
    disponibles = []
    gdal.PushErrorHandler("CPLQuietErrorHandler")
    try:
        candidatas = teselas(malla)
        if len(candidatas) > 16:
            raise ErrorDescarga("The DEM covers too large an area for the land cover download.")
        for ruta in candidatas:
            _comprobar(cancelado)
            if gdal.Open(ruta) is not None:
                disponibles.append(ruta)
    finally:
        gdal.PopErrorHandler()
    if not disponibles:
        raise ErrorDescarga("WorldCover has no data for the area of the DEM (it may be sea), or the server could not "
                            "be reached. Check the internet connection.")
    carpeta = tempfile.mkdtemp(prefix="qannagnps_usos_")
    try:
        _comprobar(cancelado)
        progreso(0.1, "Downloading the land cover (ESA WorldCover 10 m)...")
        vrt = os.path.join(carpeta, "worldcover.vrt")
        mosaico = gdal.BuildVRT(vrt, disponibles)
        if mosaico is None:
            raise ErrorDescarga(f"The WorldCover tiles could not be joined: {gdal.GetLastErrorMsg()}")
        mosaico = None

        def avance(fraccion, *_):
            progreso(0.1 + 0.6 * fraccion, "Downloading the land cover (ESA WorldCover 10 m)...")
            return 0 if cancelado is not None and cancelado() else 1

        raster = os.path.join(carpeta, "cobertura.tif")
        ds = gdal.Warp(raster, vrt, dstSRS=malla["wkt"], outputBounds=malla["limites"], xRes=malla["celda"],
                       yRes=malla["celda"], resampleAlg="mode", srcNodata=0, dstNodata=0, outputType=gdal.GDT_Byte,
                       creationOptions=["COMPRESS=DEFLATE"], callback=avance)
        _comprobar(cancelado)
        if ds is None:
            raise ErrorDescarga(f"The land cover could not be downloaded: {gdal.GetLastErrorMsg()}")
        banda = ds.GetRasterBand(1)
        #Copia del raster tal cual (sin quitar manchas pequeñas: las franjas de vegetación de las orillas son
        #estrechas) junto al GeoPackage: de ella salen los rasters de vegetación de los riparian buffers
        #(vegetacion_buffers.py), sin descargar otra vez
        raster_destino = os.path.splitext(destino)[0] + ".tif"
        copia = gdal.Translate(raster_destino, ds, creationOptions=["COMPRESS=DEFLATE"])
        if copia is None:
            raster_destino = None
        copia = None
        fuente_cultivos, motivo_cultivos = None, None
        if tipos_cultivo:
            progreso(0.72, "Downloading the crop type map...")
            tipos, texto = cultivos.mapa_cultivos(malla, cancelado)
            _comprobar(cancelado)
            if tipos is None:
                motivo_cultivos = texto
            else:
                matriz = banda.ReadAsArray()
                cambiar = np.isin(matriz, cultivos.CLASES_SUSTITUIBLES) & (tipos > 0)
                matriz[cambiar] = tipos[cambiar]
                banda.WriteArray(matriz)
                fuente_cultivos = texto
                if not cambiar.any():
                    motivo_cultivos = "the crop type map has no crops in the area"
        #Quitar manchas pequeñas: se unen a la clase vecina
        progreso(0.75, "Removing small patches...")
        area_celda = (malla["celda"] * malla["metros"]) ** 2
        umbral = int(round(min_ha * 10000 / area_celda))
        if umbral > 1:
            gdal.SieveFilter(banda, None, banda, umbral, 8)
        matriz = banda.ReadAsArray()
        total = int((matriz > 0).sum())
        if total == 0:
            raise ErrorDescarga("WorldCover has no land in the area of the DEM.")
        clases = {int(c): int(n) for c, n in zip(*np.unique(matriz[matriz > 0], return_counts=True))}
        desconocidas = [c for c in clases if c not in CLASE]
        if desconocidas:
            raise ErrorDescarga(f"Unknown WorldCover classes: {desconocidas}")

        _comprobar(cancelado)
        progreso(0.82, "Converting to polygons...")
        #GDAL 3.11 (QGIS 4) da por obsoleto el driver "Memory": los vectores en memoria van con "MEM"
        memoria = ogr.GetDriverByName("MEM" if int(gdal.VersionInfo()) >= 3110000 else "Memory").CreateDataSource("")
        capa_tmp = memoria.CreateLayer("tmp", srs=_srs(malla["wkt"]), geom_type=ogr.wkbPolygon)
        capa_tmp.CreateField(ogr.FieldDefn("WC_code", ogr.OFTInteger))
        gdal.Polygonize(banda, banda, capa_tmp, 0)
        ds = None

        progreso(0.92, "Writing the GeoPackage...")
        if os.path.exists(destino):
            ogr.GetDriverByName("GPKG").DeleteDataSource(destino)
        salida = ogr.GetDriverByName("GPKG").CreateDataSource(destino)
        if salida is None:
            raise ErrorDescarga(f"The file {destino} could not be created.")
        capa = salida.CreateLayer(CAPA, srs=_srs(malla["wkt"]), geom_type=ogr.wkbMultiPolygon)
        for nombre, tipo, ancho in ((CAMPO_ID, ogr.OFTString, 30), ("Class", ogr.OFTString, 40),
                                    ("WC_code", ogr.OFTInteger, 0)):
            campo = ogr.FieldDefn(nombre, tipo)
            if ancho:
                campo.SetWidth(ancho)
            capa.CreateField(campo)
        capa.StartTransaction()
        n_poligonos = 0
        for f in capa_tmp:
            codigo = f.GetField("WC_code")
            if codigo not in CLASE:
                continue
            nuevo = ogr.Feature(capa.GetLayerDefn())
            nuevo.SetField(CAMPO_ID, CLASE[codigo][2])
            nuevo.SetField("Class", CLASE[codigo][1])
            nuevo.SetField("WC_code", codigo)
            nuevo.SetGeometry(ogr.ForceToMultiPolygon(f.GetGeometryRef().Clone()))
            capa.CreateFeature(nuevo)
            n_poligonos += 1
        capa.CommitTransaction()
        salida = None
        memoria = None
        progreso(1.0, "Done")
        return {"destino": destino, "raster": raster_destino, "celda": malla["celda"] * malla["metros"],
                "poligonos": n_poligonos,
                "clases": {c: n / total for c, n in sorted(clases.items(), key=lambda x: -x[1])},
                "hectareas": total * area_celda / 10000, "fuente_cultivos": fuente_cultivos,
                "motivo_cultivos": motivo_cultivos}
    finally:
        gdal.SetConfigOption("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", None)
        shutil.rmtree(carpeta, ignore_errors=True)


#FICHEROS DE MANEJO INICIALES

def filas_manejo(codigos):
    """Filas de manfield, mansched, non_crop y run_curve (listas de dict) para las clases codigos"""
    from .procesamiento_inputs import manfield_col, mansched_col, non_crop_col, run_curve_col
    campo, programa, no_cultivo, curvas = [], [], [], []
    tipos_cultivo = [CLASE[c][2] for c in codigos if CLASE[c][3] == "Cropland"]
    extra = cultivos.filas_cultivos(tipos_cultivo) if tipos_cultivo else {}
    for codigo in codigos:
        _, nombre, ident, uso, curva, c_usle, cobertura, altura = CLASE[codigo]
        if curva not in [f["Curve_Number_ID"] for f in curvas]:
            fila = dict.fromkeys(run_curve_col, "")
            fila.update(dict(zip(run_curve_col, [curva] + [str(v) for v in NUMEROS_CURVA[curva]])))
            curvas.append(fila)
        if uso == "Cropland":
            continue
        fila = dict.fromkeys(manfield_col, "")
        fila.update({"Field_ID": ident, "Landuse_Type_ID": uso, "Mgmt_Schd_ID": ident, "Input_Units_Code": "1"})
        campo.append(fila)
        fila = dict.fromkeys(mansched_col, "")
        fila.update({"Mgmt_Schd_ID": ident, "New_Non-Crop_ID": ident, "Curve_Number_ID": curva,
                     "Input_Units_Code": "1"})
        programa.append(fila)
        fila = dict.fromkeys(non_crop_col, "")
        descripcion = f"ESA WorldCover: {nombre} (starting values)"
        if codigo >= cultivos.CODIGO_BASE:
            descripcion = f"Crop type map: {nombre} (starting values)"
        if codigo == 40:
            descripcion = ("ESA WorldCover: Cropland as permanent cover with an average crop C factor (starting values; "
                           "replace with the real crop rotation)")
        fila.update({"Non-Crop_ID": ident, "Non-Crop_Description": descripcion,
                     "Annual_Cover_Ratio": f"{cobertura:g}", "Annual_Rain_Fall_Height": f"{altura:g}",
                     "USLE_C-Fctr": f"{c_usle:g}", "Input_Units_Code": "1"})
        no_cultivo.append(fila)
    salida = {"manfield": campo + extra.get("manfield", []), "mansched": programa + extra.get("mansched", []),
              "non_crop": no_cultivo, "run_curve": curvas}
    for clave in ("crop", "crop_growth", "manoper", "fert_app", "fert_ref"):
        if extra.get(clave):
            salida[clave] = extra[clave]
    return salida


def escribir_csv(ruta, filas):
    #Sin comas dentro de los valores (texto_annagnps): AnnAGNPS no entiende las comillas
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", newline="", encoding="utf8") as f:
        escritor = csv.DictWriter(f, fieldnames=list(filas[0]))
        escritor.writeheader()
        escritor.writerows(fila_annagnps(fila) for fila in filas)


def nombre_libre(carpeta, base, extension):
    nombre, n = base + extension, 2
    while os.path.exists(os.path.join(carpeta, nombre)):
        nombre, n = f"{base}_{n}{extension}", n + 1
    return os.path.join(carpeta, nombre)


def escribir_manejo(carpeta, codigos):
    """Escribe los cuatro ficheros de manejo iniciales en carpeta (Processing_inputs/general). {clave: ruta}"""
    rutas = {}
    for clave, filas in filas_manejo(codigos).items():
        if not filas:
            continue
        rutas[clave] = nombre_libre(carpeta, f"{clave}_WorldCover", ".csv")
        escribir_csv(rutas[clave], filas)
    return rutas


def texto_clases(informe):
    return ", ".join(f"{CLASE[c][1]} {p:.0%}" if p >= 0.005 else f"{CLASE[c][1]} <1%"
                     for c, p in informe["clases"].items())


#VENTANA (QGIS)

def crear_ventana(padre, estilo, ruta_dem, nombre_dem, carpeta_destino, ficheros_manejo, al_terminar):
    """Ventana de descarga de la cobertura. ruta_dem: fichero del DEM de Preprocessing. ficheros_manejo: nombres de los
    ficheros de manejo que ya tiene Processing ({} si ninguno). al_terminar(informe, crear_manejo)"""
    from qgis.PyQt import QtWidgets
    from qgis.core import QgsApplication, QgsTask

    class VentanaDescargaUsos(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(padre)
            self.tarea = None
            self.texto_estado = ""
            self.setWindowTitle("Download land cover")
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

            etiqueta("Downloads the land cover of the area of the DEM from ESA WorldCover (10 m, year 2021, the whole "
                     "world, free) and makes the management map of this tab: one polygon layer with the column "
                     f"{CAMPO_ID}, saved in Preprocessing_inputs, added to QGIS and chosen as the management map.")
            titulo("1. Area")
            try:
                malla = malla_de_dem(ruta_dem)
                xmin, ymin, xmax, ymax = malla["limites"]
                m = malla["metros"]
                texto = (f"The area of the DEM <b>{nombre_dem}</b>: {(xmax - xmin) * m / 1000:.1f} x "
                         f"{(ymax - ymin) * m / 1000:.1f} km, land cover in cells of {malla['celda'] * m:g} m.")
                self.valido = True
            except ErrorDescarga as e:
                texto = f"<span style='color:#a83232'>{e}</span>"
                self.valido = False
            etiqueta(texto, "")
            titulo("2. Small patches")
            fila = QtWidgets.QHBoxLayout()
            fila.addWidget(QtWidgets.QLabel("Join to their neighbour the patches smaller than"))
            self.spin_ha = QtWidgets.QDoubleSpinBox()
            self.spin_ha.setRange(0, 100)
            self.spin_ha.setDecimals(1)
            self.spin_ha.setValue(1.0)
            self.spin_ha.setSuffix(" ha")
            fila.addWidget(self.spin_ha)
            fila.addStretch(1)
            caja.addLayout(fila)
            etiqueta("Fewer, larger polygons make TopAGNPS much faster, and patches much smaller than the cells do not "
                     "change the result (each cell takes the most common land use in it).")

            titulo("3. Crop types")
            self.chk_cultivos = QtWidgets.QCheckBox("Split cropland into crop types (wheat, barley, maize, "
                                                    "sunflower...)")
            self.chk_cultivos.setChecked(True)
            caja.addWidget(self.chk_cultivos)
            etiqueta("With the crop type map of one year: EUCROPMAP 2022 of the JRC in the European Union (10 m) and "
                     "the Cropland Data Layer of the USDA in the USA (30 m). Elsewhere there is no free crop type map "
                     "and cropland stays as one class. Each crop type gets a typical yearly calendar (tillage, "
                     "sowing, fertilizer, harvest) for temperate climates; review the dates for your area.")

            titulo("4. Management files for the Processing tab")
            self.chk_manejo = QtWidgets.QCheckBox("Create starting management files (one land use for each class)")
            caja.addWidget(self.chk_manejo)
            etiqueta("Each class becomes a field of AnnAGNPS (Management field, Management schedule, Non-crop and "
                     "Runoff curve number files, in Processing_inputs/general) with approximate values: a constant "
                     "USLE C factor and the NRCS curve number for fair condition. Crop types are real cropland fields "
                     "of AnnAGNPS, with the Crop, Crop growth, Management operation and Fertilizer files too: one crop "
                     "every year (the map is of one year, so there is no rotation). Cropland without a type is "
                     "entered as a permanent cover with an average crop C factor. They let the model run, but review "
                     "them.")
            if ficheros_manejo:
                self.chk_manejo.setChecked(False)
                etiqueta("The project already has management files (" + ", ".join(ficheros_manejo) + "). If you tick "
                         "the box, the new files are created and set instead of them; your files are not deleted.",
                         "color: #8a5a00;")
            else:
                self.chk_manejo.setChecked(True)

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
            destino = nombre_libre(carpeta_destino, "land_cover_WorldCover", ".gpkg")
            self.texto_estado = "Starting..."

            def trabajo(tarea, destino, min_ha, tipos_cultivo):
                def progreso(fraccion, texto):
                    self.texto_estado = texto
                    tarea.setProgress(fraccion * 100)
                return descargar_usos(ruta_dem, destino, min_ha, progreso, tarea.isCanceled, tipos_cultivo)

            self.tarea = QgsTask.fromFunction("Downloading land cover", trabajo, destino, self.spin_ha.value(),
                                              self.chk_cultivos.isChecked(), on_finished=self.terminado)
            self.tarea.progressChanged.connect(self.progreso)
            self.spin_ha.setEnabled(False)
            self.chk_cultivos.setEnabled(False)
            self.chk_manejo.setEnabled(False)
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
            self.spin_ha.setEnabled(True)
            self.chk_cultivos.setEnabled(True)
            self.chk_manejo.setEnabled(True)
            self.b_descargar.setText("Download")
            self.barra.hide()
            if isinstance(excepcion, Cancelado) or (excepcion is None and informe is None):
                self.lbl_estado.setText("Download cancelled.")
                return
            if excepcion is not None:
                mensaje = str(excepcion) if isinstance(excepcion, ErrorDescarga) else \
                    f"Unexpected error while downloading the land cover: {excepcion}"
                self.lbl_estado.setText("<span style='color:#a83232'>" + mensaje + "</span>")
                self.ajustar_alturas()
                QtWidgets.QMessageBox.warning(self, "Download land cover", mensaje)
                return
            self.close()
            al_terminar(informe, self.chk_manejo.isChecked())

        def closeEvent(self, evento):
            if self.tarea is not None:
                self.tarea.cancel()
            super().closeEvent(evento)

    return VentanaDescargaUsos()
