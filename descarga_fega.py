# -*- coding: utf-8 -*-
"""Descarga de las parcelas declaradas a la PAC en España (capa "Cultivo declarado" del SIGPAC, FEGA) en la zona del
DEM, a un GeoPackage con una capa por año y un nombre distinto para cada parcela.

Fuentes (FEGA, licencia CC BY 4.0, sin registro):
- OGC API Features (https://sigpac-hubcloud.es/ogcapi, colección cultivo_declarado): la campaña en uso. Se pide por
  recuadro (EPSG:4258), 250 elementos por página. No trae el año: se toma el de la carpeta más reciente de
  https://sigpac-hubcloud.es/geopackages/ (la campaña en uso), y el usuario lo puede cambiar en la ventana.
- GeoPackages por provincia (https://sigpac-hubcloud.es/geopackages/{año}/cultivo_declarado/): las campañas
  anteriores que sigue publicando el FEGA (de momento solo 2025). Es un zip de toda la provincia (50-550 MB): se
  descarga a una carpeta temporal, se recorta a la zona y se borra.

Cada elemento es una línea de declaración (un recinto SIGPAC puede tener varias). Nombre de la parcela: la referencia
SIGPAC provincia_municipio_polígono_parcela_recinto (con agregado y zona si no son 0) y _2, _3... si el recinto tiene
varias líneas. Cultivo: código del FEGA (parc_producto) y su nombre (tabla oficial cod_producto, fega_productos.csv).
"""

import csv
import json
import os
import re
import shutil
import tempfile
import time
import urllib.error
import urllib.request

from osgeo import gdal, ogr, osr

from .descarga_usos import Cancelado, ErrorDescarga, _srs
from . import red

API = "https://sigpac-hubcloud.es/ogcapi/collections/cultivo_declarado/items"
GEOPACKAGES = "https://sigpac-hubcloud.es/geopackages/"
AGENTE = "QAnnAGNPS (QGIS plugin)"
POR_PAGINA = 250
MAX_ELEMENTOS = 60000
CAPA_ANIO = "cap_{}"
CAMPO_NOMBRE = "Parcel_name"
CAMPO_CULTIVO = "Crop"
RIEGO = {"S": "Rainfed", "R": "Irrigated"}

_PRODUCTOS = None


def productos():
    """{código: nombre} de la tabla oficial de productos del FEGA"""
    global _PRODUCTOS
    if _PRODUCTOS is None:
        ruta = os.path.join(os.path.dirname(__file__), "fega_productos.csv")
        with open(ruta, encoding="utf-8") as f:
            _PRODUCTOS = {int(r["codigo"]): r["descripcion"].strip() for r in csv.DictReader(f)}
    return _PRODUCTOS


def _comprobar(cancelado):
    if cancelado is not None and cancelado():
        raise Cancelado()


def _abrir(url, timeout=120):
    peticion = urllib.request.Request(url, headers={"User-Agent": AGENTE})
    return red.abrir(peticion, timeout=timeout)


def _texto(url, cancelado=None, intentos=3):
    for intento in range(1, intentos + 1):
        _comprobar(cancelado)
        try:
            with _abrir(url) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code < 500 or intento == intentos:
                raise ErrorDescarga(f"The FEGA server answered with an error ({e.code}) to {url}")
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if intento == intentos:
                raise ErrorDescarga(f"Could not reach the FEGA server ({getattr(e, 'reason', e)}). Check the "
                                    "internet connection (and the proxy, if your network uses one).")
        time.sleep(3 * intento)


#CAMPAÑAS

def campanas(cancelado=None):
    """{"api": año de la campaña en uso, "anteriores": {año: {provincia: (url del zip, bytes)}}}"""
    anios = sorted({int(a) for a in re.findall(r'HREF="/geopackages/(\d{4})/"', _texto(GEOPACKAGES, cancelado),
                                                re.I)})
    if not anios:
        raise ErrorDescarga("The list of FEGA campaigns could not be read.")
    anteriores = {}
    for anio in anios:
        carpeta = f"{GEOPACKAGES}{anio}/"
        if not re.search(r'HREF="/geopackages/%d/cultivo_declarado/"' % anio, _texto(carpeta, cancelado), re.I):
            continue
        listado = _texto(f"{carpeta}cultivo_declarado/", cancelado)
        zips = {}
        for tam, ruta in re.findall(r'(\d+)\s*<A HREF="(/geopackages/\d{4}/cultivo_declarado/[^"]+_gpkg\.zip)"',
                                    listado, re.I):
            m = re.match(r"(\d{2})_", os.path.basename(ruta))
            if m:
                zips[int(m.group(1))] = ("https://sigpac-hubcloud.es" + ruta.replace(" ", "%20"), int(tam))
        if zips:
            anteriores[anio] = zips
    api = anios[-1]
    anteriores.pop(api, None)
    return {"api": api, "anteriores": anteriores}


#ZONA

def recuadro(malla):
    """Recuadro (lon mín, lat mín, lon máx, lat máx) en EPSG:4258 que cubre la zona del DEM"""
    xmin, ymin, xmax, ymax = malla["limites"]
    ct = osr.CoordinateTransformation(_srs(malla["wkt"]), _srs(4258))
    puntos = []
    for i in range(11):
        for x, y in ((xmin + (xmax - xmin) * i / 10, ymin), (xmin + (xmax - xmin) * i / 10, ymax),
                     (xmin, ymin + (ymax - ymin) * i / 10), (xmax, ymin + (ymax - ymin) * i / 10)):
            puntos.append(ct.TransformPoint(x, y)[:2])
    lon, lat = [p[0] for p in puntos], [p[1] for p in puntos]
    return min(lon) - 0.001, min(lat) - 0.001, max(lon) + 0.001, max(lat) + 0.001


def _rect_dem(malla):
    xmin, ymin, xmax, ymax = malla["limites"]
    anillo = ogr.Geometry(ogr.wkbLinearRing)
    for x, y in ((xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax), (xmin, ymin)):
        anillo.AddPoint_2D(x, y)
    rect = ogr.Geometry(ogr.wkbPolygon)
    rect.AddGeometry(anillo)
    return rect


#DESCARGAS

def descargar_api(caja, progreso=None, cancelado=None):
    """Líneas de declaración de la campaña en uso en el recuadro: [(geometría OGR en EPSG:4258, propiedades)]"""
    progreso = progreso or (lambda fraccion, texto: None)
    bbox = ",".join(f"{v:.6f}" for v in caja)
    salida, desplazamiento, total = [], 0, None
    while True:
        _comprobar(cancelado)
        url = f"{API}?f=json&bbox={bbox}&limit={POR_PAGINA}&offset={desplazamiento}"
        try:
            datos = json.loads(_texto(url, cancelado))
        except ValueError:
            raise ErrorDescarga("The FEGA service did not return valid data. Try again later.")
        total = datos.get("numberMatched", total)
        if total is not None and total > MAX_ELEMENTOS:
            raise ErrorDescarga(f"The area of the DEM has {total:,} declared parcels; the limit is "
                                f"{MAX_ELEMENTOS:,}. Use a smaller DEM (the watershed area).")
        for f in datos.get("features") or []:
            g = ogr.CreateGeometryFromJson(json.dumps(f["geometry"])) if f.get("geometry") else None
            if g is not None:
                salida.append((g, f.get("properties") or {}))
        recibidos = len(datos.get("features") or [])
        desplazamiento += POR_PAGINA
        if total:
            progreso(min(1.0, desplazamiento / total), f"Downloading the parcels of the current campaign "
                                                       f"({min(desplazamiento, total):,} of {total:,})...")
        if recibidos < POR_PAGINA or (total is not None and desplazamiento >= total):
            break
    return salida


def descargar_gpkg(url, caja, progreso=None, cancelado=None):
    """Líneas de declaración de un GeoPackage provincial del FEGA en el recuadro (EPSG:4258):
    [(geometría OGR en EPSG:4258, propiedades)]. El zip se descarga a una carpeta temporal y se borra"""
    progreso = progreso or (lambda fraccion, texto: None)
    carpeta = tempfile.mkdtemp(prefix="qannagnps_fega_")
    zip_local = os.path.join(carpeta, "cd.zip")
    ds = capa = None
    try:
        try:
            with _abrir(url, timeout=180) as r, open(zip_local, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                leidos = 0
                while True:
                    _comprobar(cancelado)
                    trozo = r.read(1 << 20)
                    if not trozo:
                        break
                    f.write(trozo)
                    leidos += len(trozo)
                    if total:
                        progreso(0.9 * leidos / total, f"Downloading the province file ({leidos / 1e6:,.0f} of "
                                                       f"{total / 1e6:,.0f} MB, deleted afterwards)...")
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            raise ErrorDescarga(f"The province file could not be downloaded ({getattr(e, 'reason', e)}).")
        progreso(0.92, "Cutting the parcels of the area...")
        raiz = "/vsizip/" + zip_local.replace("\\", "/")
        nombres = [n for n in (gdal.ReadDirRecursive(raiz) or []) if n.lower().endswith(".gpkg")]
        if not nombres:
            raise ErrorDescarga("The province file has no GeoPackage.")
        ds = gdal.OpenEx(f"{raiz}/{nombres[0]}", gdal.OF_VECTOR)
        if ds is None:
            raise ErrorDescarga("The province file could not be opened.")
        capa = ds.GetLayerByName("cultivo_declarado") or ds.GetLayer(0)
        srs_capa = capa.GetSpatialRef().Clone()
        srs_capa.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        a_capa = osr.CoordinateTransformation(_srs(4258), srs_capa)
        a_4258 = osr.CoordinateTransformation(srs_capa, _srs(4258))
        esquinas = [a_capa.TransformPoint(x, y)[:2] for x in (caja[0], caja[2]) for y in (caja[1], caja[3])]
        capa.SetSpatialFilterRect(min(p[0] for p in esquinas), min(p[1] for p in esquinas),
                                  max(p[0] for p in esquinas), max(p[1] for p in esquinas))
        defn = capa.GetLayerDefn()
        campos = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
        salida = []
        for n, f in enumerate(capa):
            if n % 500 == 0:
                _comprobar(cancelado)
            g = f.GetGeometryRef()
            if g is None:
                continue
            g = g.Clone()
            g.Transform(a_4258)
            salida.append((g, {c.lower(): f.GetField(c) for c in campos}))
        capa = None
        ds = None
        return salida
    finally:
        capa = ds = None
        shutil.rmtree(carpeta, ignore_errors=True)


#ESCRITURA

def _entero(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _referencia(p):
    partes = [_entero(p.get(c)) for c in ("provincia", "municipio", "agregado", "zona", "poligono", "parcela",
                                          "recinto")]
    if any(v is None for v in (partes[0], partes[1], partes[4], partes[5], partes[6])):
        return None
    prov, mun, agr, zona, pol, par, rec = partes
    if agr or zona:
        return f"{prov}_{mun}_{agr or 0}_{zona or 0}_{pol}_{par}_{rec}"
    return f"{prov}_{mun}_{pol}_{par}_{rec}"


def escribir(destino, anios, malla, progreso=None, cancelado=None):
    """Escribe el GeoPackage destino con una capa cap_{año} por año, en el SRC del DEM y recortada a su zona.
    anios: {año: [(geometría en EPSG:4258, propiedades)]}. Devuelve {año: número de parcelas}"""
    progreso = progreso or (lambda fraccion, texto: None)
    tabla = productos()
    srs = _srs(malla["wkt"])
    a_dem = osr.CoordinateTransformation(_srs(4258), srs)
    rect = _rect_dem(malla)
    if os.path.exists(destino):
        ogr.GetDriverByName("GPKG").DeleteDataSource(destino)
    salida = ogr.GetDriverByName("GPKG").CreateDataSource(destino)
    if salida is None:
        raise ErrorDescarga(f"The file {destino} could not be created.")
    cuentas = {}
    for anio in sorted(anios):
        _comprobar(cancelado)
        progreso(None, f"Writing the parcels of {anio}...")
        capa = salida.CreateLayer(CAPA_ANIO.format(anio), srs=srs, geom_type=ogr.wkbMultiPolygon)
        for nombre, tipo, ancho in ((CAMPO_NOMBRE, ogr.OFTString, 32), ("SIGPAC_ref", ogr.OFTString, 40),
                                    ("Year", ogr.OFTInteger, 0), ("Crop_code", ogr.OFTInteger, 0),
                                    (CAMPO_CULTIVO, ogr.OFTString, 120), ("Second_code", ogr.OFTInteger, 0),
                                    ("Second_crop", ogr.OFTString, 120), ("Irrigation", ogr.OFTString, 10),
                                    ("Area_ha", ogr.OFTReal, 0)):
            campo = ogr.FieldDefn(nombre, tipo)
            if ancho:
                campo.SetWidth(ancho)
            capa.CreateField(campo)
        #Las líneas de un mismo recinto, ordenadas de mayor a menor, para numerarlas
        elementos = []
        for g, p in anios[anio]:
            g = g.Clone()
            g.Transform(a_dem)
            if not g.IsValid():
                g = g.Buffer(0)
            if g is None or g.IsEmpty() or not g.Intersects(rect):
                continue
            g = g.Intersection(rect)
            if g is None or g.IsEmpty():
                continue
            g = ogr.ForceToMultiPolygon(g)
            if ogr.GT_Flatten(g.GetGeometryType()) != ogr.wkbMultiPolygon or g.GetArea() < 1:
                continue
            elementos.append((_referencia(p), g, p))
        vistos = {}
        elementos.sort(key=lambda e: (e[0] or "", -e[1].GetArea()))
        capa.StartTransaction()
        for n, (ref, g, p) in enumerate(elementos, 1):
            if ref is None:
                nombre = f"CAP{anio}_{n:05d}"
            else:
                vistos[ref] = vistos.get(ref, 0) + 1
                nombre = ref if vistos[ref] == 1 else f"{ref}_{vistos[ref]}"
            codigo = _entero(p.get("parc_producto"))
            secundario = _entero(p.get("cultsecun_producto"))
            f = ogr.Feature(capa.GetLayerDefn())
            f.SetField(CAMPO_NOMBRE, nombre[:32])
            if ref is not None:
                f.SetField("SIGPAC_ref", ref.replace("_", ":"))
            f.SetField("Year", anio)
            if codigo is not None:
                f.SetField("Crop_code", codigo)
                f.SetField(CAMPO_CULTIVO, tabla.get(codigo, f"FEGA code {codigo}"))
            else:
                f.SetField(CAMPO_CULTIVO, "NOT DECLARED")
            if secundario:
                f.SetField("Second_code", secundario)
                f.SetField("Second_crop", tabla.get(secundario, f"FEGA code {secundario}"))
            riego = str(p.get("parc_sistexp") or "").strip().upper()
            if riego:
                f.SetField("Irrigation", RIEGO.get(riego, riego))
            f.SetField("Area_ha", round(g.GetArea() * srs.GetLinearUnits() ** 2 / 10000, 4))
            f.SetGeometry(g)
            capa.CreateFeature(f)
        capa.CommitTransaction()
        cuentas[anio] = len(elementos)
    salida = None
    return cuentas
