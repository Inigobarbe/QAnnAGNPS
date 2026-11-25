# -*- coding: utf-8 -*-
"""Mapa de manejo y ficheros de manejo de AnnAGNPS a partir de las parcelas declaradas en la PAC (o cualquier otro
mapa de parcelas con el cultivo de cada año: declaraciones IACS/GSAA de otros países de la UE, el Cropland Data Layer
vectorizado, un mapa propio...).

Entrada: una capa de parcelas por año (o la misma capa con una columna por año) con el cultivo de cada parcela.
- Las parcelas de un año de referencia son los polígonos del mapa de manejo: UNA PARCELA = UN POLÍGONO = UN Field_ID
  de AnnAGNPS, aunque dos parcelas tengan la misma rotación (para poder cambiar después el manejo de una sí y de otra
  no). Para los demás años, el cultivo de cada parcela es el del polígono de ese año que más superficie suya cubre
  (si cubre al menos la mitad; si no, el año queda sin dato y toma el cultivo del año con dato más cercano). Si el
  otro año tiene el mismo polígono exacto (el mismo recinto), se toma su cultivo sin calcular intersecciones; si ese
  recinto tiene varias líneas de declaración con cultivos distintos, la del mismo cultivo que el año de referencia.
- Los valores de cultivo de la PAC (texto o código) se traducen a los tipos de la biblioteca de cultivos
  (cultivos.py) o a usos no agrícolas (pastos, olivar, viñedo, frutales, forestal...). La ventana propone una
  traducción por palabras clave y el usuario la corrige.
- Cada parcela agrícola tiene una rotación de tantos años como años de datos, anclada al primer año real con la
  columna Greg_Yr_for_1st_Yr_of_Rotation del Management field: el año de la simulación toca el cultivo de ese año
  (y si la simulación es más larga, la rotación se repite). Las operaciones de cada cultivo son las de su calendario
  típico (cultivos.py); si dos cultivos seguidos se pisan (p. ej. colza sembrada antes de cosechar el maíz), la siembra
  siguiente se retrasa y las labores se recolocan entre la cosecha y la siembra.
- Los años con un uso que no es un cultivo anual (forrajeras, barbecho, pastos...) dentro de una rotación se tratan
  como años sin cultivo, con el número de curva de ese uso. Las parcelas que no tienen ningún cultivo anual en ningún
  año son usos no agrícolas (Non-crop) con un factor C constante (su uso más frecuente).
- Lo que no son parcelas (caminos, pueblos, monte sin declarar...) se rellena con otra capa de manejo (p. ej. la
  cobertura de WorldCover de descarga_usos.py) o con una sola clase.

Sin Qt: la ventana está en ventana_pac (al final); la parte de cálculo trabaja con geometrías de OGR, y usa
geometrías preparadas de QGIS (qgis.core) para las comprobaciones espaciales si está disponible.
"""

import datetime
import math
import os
import re
import unicodedata

from osgeo import ogr, osr

from . import cultivos
from . import descarga_usos

CAPA = "pac_management"
CAMPO_ID = descarga_usos.CAMPO_ID
IGNORAR = "IGNORE"
ANIO = 365

#Usos que no son cultivos anuales: ident -> (nombre, Landuse_Type_ID, Curve_Number_ID, USLE C, cubierta, altura de
#caída de la lluvia [m], color). Los dos primeros son los de cultivos.py; C y cubierta, valores medios habituales
NO_CULTIVOS = {n[1]: (n[0], n[2], n[3], n[4], n[5], n[6], n[7]) for n in cultivos.NO_CULTIVOS}
NO_CULTIVOS.update({
    "PAC_Grassland": ("Permanent grassland and pastures", "Pasture", "Pasture_(Good)", 0.02, 0.9, 0.3, "#a6cf6b"),
    "PAC_Olive": ("Olive groves", "Rangeland", "Row_Crop_(SR_Good)", 0.25, 0.35, 2.5, "#808000"),
    "PAC_Vineyard": ("Vineyards", "Rangeland", "Row_Crop_(SR_Good)", 0.35, 0.3, 1.0, "#8e3a59"),
    "PAC_Orchard": ("Fruit and nut trees", "Rangeland", "Woods-grass_(Fair)", 0.10, 0.5, 2.5, "#e07b39"),
    "PAC_Forest": ("Forest and woody land", "Forest", "Woods_(Fair)", 0.003, 0.9, 10.0, "#1f5c32"),
    "PAC_Other": ("Other (buildings/roads/water/unproductive)", "Urban", "Urban_(72%_imp)", 0.005, 0.2, 0.5,
                  "#a3a3a3"),
})
#Números de curva (A, B, C, D) del NRCS (TR-55) que no están ya en descarga_usos / cultivos
NUMEROS_CURVA = dict(descarga_usos.NUMEROS_CURVA)
NUMEROS_CURVA["Woods-grass_(Fair)"] = (43, 65, 76, 82)

#Palabras clave (sin tildes, en minúsculas) -> tipo. Se mira en orden: la primera que aparece manda (por eso las
#forrajeras van antes que los cereales: "cebada forrajera", "veza forrajera", "maiz forrajero")
PALABRAS = [
    (("forraj", "fodder", "alfalfa", "lucerne", "esparceta", "ray-grass", "raygrass", "raigras", "ryegrass", "trebol", "clover",
      "pradera", "hay", "heno", "silage", "ensilado", "vallico", "zulla"), "CR_Fodder"),
    (("barbecho", "fallow", "retirada", "jachere", "brache", "set-aside", "set aside"), "CR_Fallow"),
    (("pasto", "pastizal", "prado", "pastur", "grassland", "meadow", "prairie", "dehesa", "erial"), "PAC_Grassland"),
    (("olivo", "olivar", "olive", "aceitun"), "PAC_Olive"),
    (("vinedo", "vina", "vine", "uva", "grape", "parral"), "PAC_Vineyard"),
    (("frutal", "almendr", "nogal", "nuez", "avellan", "castan", "cerez", "melocoton", "manzan", "peral", "ciruel",
      "albaricoq", "pistach", "citric", "naranj", "limon", "mandarin", "higuera", "kaki", "orchard", "fruit", "nut ",
      "almond", "walnut", "hazel", "frutos secos", "algarrob"), "PAC_Orchard"),
    (("forest", "chopo", "chopera", "pino", "pinar", "eucalip", "bosque", "monte", "arbolado", "matorral", "wood",
      "shrub", "poplar", "quercus", "encin", "roble"), "PAC_Forest"),
    (("improductiv", "edific", "urban", "vial", "camino", "carretera", "agua", "rio ", "embalse", "construc",
      "zona censurada", "invernadero", "road", "water", "built"), "PAC_Other"),
    (("trigo", "wheat", "escanda", "espelta", "spelt", "triticale", "centeno", "rye", "ble ", "durum", "cereal"),
     "CR_Wheat"),
    (("cebada", "barley", "avena", "oat", "orge"), "CR_Barley"),
    (("maiz", "maize", "corn", "mais"), "CR_Maize"),
    (("arroz", "rice", "riz"), "CR_Rice"),
    (("girasol", "sunflower", "tournesol", "camelina", "lino", "flax", "algodon", "cotton", "canamo", "hemp",
      "tabaco", "tobacco", "cartamo"), "CR_Sunflower"),
    (("colza", "nabina", "rapeseed", "canola", "oilseed rape"), "CR_Rapeseed"),
    (("soja", "soy"), "CR_Soybean"),
    (("guisant", "garbanz", "lentej", "haba", "judia", "alubia", "veza", "yero", "altramuz", "almorta", "legum",
      "pea", "bean", "chickpea", "lentil", "vetch", "lupin", "proteagin"), "CR_Pulses"),
    (("patata", "potato", "pomme de terre"), "CR_Potato"),
    (("remolacha", "beet", "zanahoria", "carrot", "nabo", "turnip"), "CR_Sugarbeet"),
    (("hortaliz", "horticol", "huerta", "tomate", "pimiento", "lechuga", "melon", "sandia", "cebolla", "ajo",
      "brocoli", "coliflor", "alcachofa", "esparrago", "vegetable"), "CR_Potato"),
]


class ErrorPAC(Exception):
    pass


def tipos():
    """[(ident, nombre)] de todos los tipos que se pueden elegir, en el orden de la ventana"""
    salida = [(c["ident"], c["nombre"]) for c in cultivos.CULTIVOS]
    salida += [(ident, v[0]) for ident, v in NO_CULTIVOS.items()]
    salida.append((IGNORAR, "Not a parcel (left to the fill)"))
    return salida


def nombre_tipo(ident):
    if ident in cultivos.CULTIVO:
        return cultivos.CULTIVO[ident]["nombre"]
    if ident in NO_CULTIVOS:
        return NO_CULTIVOS[ident][0]
    return "Not a parcel"


def color_tipo(ident):
    if ident in cultivos.CULTIVO:
        return cultivos.CULTIVO[ident]["color"]
    if ident in NO_CULTIVOS:
        return NO_CULTIVOS[ident][6]
    return "#cccccc"


def _normalizar(texto):
    texto = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode("ascii").lower()
    return " " + re.sub(r"[_/,;()\-\.]+", " ", texto).strip() + " "


def adivinar_tipo(valor):
    """Tipo propuesto para un valor de cultivo de la PAC (texto), o None si no se reconoce (p. ej. un código)"""
    texto = _normalizar(valor)
    for palabras, ident in PALABRAS:
        for p in palabras:
            #Palabras cortas (oat, rye, pea...): solo como palabra entera, para no confundirlas dentro de otras
            if len(p.strip()) <= 4:
                if re.search(r"\b" + re.escape(p.strip()) + r"s?\b", texto):
                    return ident
            elif p in texto:
                return ident
    return None


#GEOMETRÍA

def _valida(g):
    if g is None or g.IsEmpty():
        return None
    if not g.IsValid():
        g = g.Buffer(0)
    if g is None or g.IsEmpty():
        return None
    return g


def _poligonal(g):
    """Solo la parte poligonal (una intersección puede devolver una colección con líneas o puntos), como
    MultiPolygon, o None"""
    if g is None or g.IsEmpty():
        return None
    tipo = ogr.GT_Flatten(g.GetGeometryType())
    if tipo == ogr.wkbPolygon:
        return ogr.ForceToMultiPolygon(g)
    if tipo == ogr.wkbMultiPolygon:
        return g
    if tipo == ogr.wkbGeometryCollection:
        salida = ogr.Geometry(ogr.wkbMultiPolygon)
        for i in range(g.GetGeometryCount()):
            parte = _poligonal(g.GetGeometryRef(i))
            if parte is not None:
                for j in range(parte.GetGeometryCount()):
                    salida.AddGeometry(parte.GetGeometryRef(j))
        return salida if salida.GetGeometryCount() else None
    return None


#Geometrías preparadas de QGIS (GEOS): con OGR, cada Intersects pasa las dos geometrías a GEOS. Al comparar una
#geometría con decenas de vecinas (un polígono grande de WorldCover con las ~130 parcelas que lo tocan), se pasaba
#130 veces; preparada, se pasa una vez y la comprobación usa su índice interno. Sin QGIS (pruebas), OGR como antes
try:
    from qgis.core import QgsGeometry as _QgsGeometry
except ImportError:   #pragma: no cover
    _QgsGeometry = None


def _a_qgis(g):
    q = _QgsGeometry()
    q.fromWkb(bytes(g.ExportToIsoWkb()))
    return q


class _Preparada:
    """Geometría OGR g preparada para comprobar muchas otras contra ella (intersecta / contiene)"""

    def __init__(self, g):
        self.g = g
        self.motor = None
        if _QgsGeometry is not None:
            self.q = _a_qgis(g)
            if not self.q.isNull():
                self.motor = _QgsGeometry.createGeometryEngine(self.q.constGet())
                self.motor.prepareGeometry()

    def intersecta(self, otra, otra_q):
        if self.motor is not None and otra_q is not None:
            return self.motor.intersects(otra_q.constGet())
        return self.g.Intersects(otra)

    def menos(self, otras_q):
        """g menos la unión de otras_q (geometrías de QGIS), como geometría OGR, o None si no se puede con QGIS"""
        if self.motor is None or any(q is None for q in otras_q):
            return None
        union = _QgsGeometry.unaryUnion(otras_q)
        if union.isNull():
            return None
        resto = self.motor.difference(union.constGet())
        if resto is None:
            return None
        return ogr.CreateGeometryFromWkb(bytes(_QgsGeometry(resto).asWkb()))

    def dentro_con_superficie(self, otra, otra_q, minimo=1.0):
        """¿Tiene otra al menos minimo m² dentro de g? (no basta con tocar el borde). Las que están enteras dentro
        se resuelven con contains (preparado); solo las del borde calculan la intersección"""
        if not self.intersecta(otra, otra_q):
            return False
        if self.contiene(otra, otra_q):
            return True
        if self.motor is not None and otra_q is not None:
            inter = self.motor.intersection(otra_q.constGet())
            return inter is not None and inter.area() >= minimo
        inter = _poligonal(self.g.Intersection(otra))
        return inter is not None and inter.GetArea() >= minimo

    def contiene(self, otra, otra_q):
        if self.motor is not None and otra_q is not None:
            return self.motor.contains(otra_q.constGet())
        return self.g.Contains(otra)


def _solapan(a, b):
    """¿Se solapan los rectángulos envolventes (xmin, xmax, ymin, ymax) a y b?"""
    return a[0] <= b[1] and b[0] <= a[1] and a[2] <= b[3] and b[2] <= a[3]


class _Indice:
    """Índice espacial sencillo por rejilla (las capas de memoria de OGR no tienen índice). candidatos() devuelve
    solo los elementos cuyo rectángulo envolvente se solapa con el de la geometría (antes, todos los de las casillas
    de la rejilla, y cada uno pasaba por un Intersects de OGR)"""

    def __init__(self, elementos, tam):
        self.tam = tam
        self.celdas = {}
        self.elementos = elementos
        self.envolventes = [g.GetEnvelope() for g, _ in elementos]
        self.areas = {}
        self.qgis = {}
        for i, env in enumerate(self.envolventes):
            for clave in self._claves(env):
                self.celdas.setdefault(clave, []).append(i)

    def _claves(self, env):
        xmin, xmax, ymin, ymax = env
        for ix in range(int(math.floor(xmin / self.tam)), int(math.floor(xmax / self.tam)) + 1):
            for iy in range(int(math.floor(ymin / self.tam)), int(math.floor(ymax / self.tam)) + 1):
                yield ix, iy

    def _indices(self, g):
        env = g.GetEnvelope()
        vistos = set()
        for clave in self._claves(env):
            for i in self.celdas.get(clave, ()):
                if i not in vistos:
                    vistos.add(i)
                    if _solapan(env, self.envolventes[i]):
                        yield i

    def candidatos(self, g):
        for i in self._indices(g):
            yield self.elementos[i]

    def iguales(self, g):
        """Datos de los elementos con exactamente la misma geometría que g (mismo WKB)"""
        if not hasattr(self, "por_wkb"):
            self.por_wkb = {}
            for i, (otra, _) in enumerate(self.elementos):
                self.por_wkb.setdefault(bytes(otra.ExportToWkb()), []).append(i)
        return [self.elementos[i][1] for i in self.por_wkb.get(bytes(g.ExportToWkb()), ())]

    def candidatos_q(self, g):
        """(geometría OGR, datos, geometría de QGIS o None, área) de los candidatos; la de QGIS y el área se calculan
        una vez por elemento"""
        for i in self._indices(g):
            if i not in self.areas:
                otra = self.elementos[i][0]
                self.areas[i] = otra.GetArea()
                self.qgis[i] = _a_qgis(otra) if _QgsGeometry is not None else None
            yield self.elementos[i][0], self.elementos[i][1], self.qgis[i], self.areas[i]


def _rectangulo(limites):
    xmin, ymin, xmax, ymax = limites
    anillo = ogr.Geometry(ogr.wkbLinearRing)
    for x, y in ((xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax), (xmin, ymin)):
        anillo.AddPoint_2D(x, y)
    rect = ogr.Geometry(ogr.wkbPolygon)
    rect.AddGeometry(anillo)
    return rect


#CUENCA DELIMITADA POR TOPAGNPS

def cuenca_topagnps(carpeta_salidas, wkt_dem):
    """Cuenca de la última ejecución de TopAGNPS (BOUND.ASC de Preprocessing_outputs, celdas > 0) como polígono OGR en
    el SRC del DEM (wkt_dem): {"geometria", "area_ha", "fecha" (del fichero), "ruta"}, o None si no hay. Sirve para
    usar solo las parcelas de la cuenca: el área del DEM suele ser mucho mayor (y con una cuenca más pequeña sobre el
    mismo DEM, entraban todas las parcelas del DEM)"""
    from osgeo import gdal
    import numpy as np
    ruta = _ruta_bound(carpeta_salidas)
    if ruta is None:
        return None
    ds = gdal.Open(ruta)
    if ds is None:
        return None
    datos = ds.GetRasterBand(1).ReadAsArray()
    if datos is None:
        return None
    mascara = (datos > 0).astype(np.uint8)
    if not mascara.any():
        return None
    gt = ds.GetGeoTransform()
    memoria = gdal.GetDriverByName("MEM").Create("", ds.RasterXSize, ds.RasterYSize, 1, gdal.GDT_Byte)
    memoria.SetGeoTransform(gt)
    banda = memoria.GetRasterBand(1)
    banda.WriteArray(mascara)
    capa_ds = ogr.GetDriverByName("MEM" if int(gdal.VersionInfo()) >= 3110000 else "Memory").CreateDataSource("")
    capa = capa_ds.CreateLayer("cuenca", geom_type=ogr.wkbPolygon)
    capa.CreateField(ogr.FieldDefn("v", ogr.OFTInteger))
    gdal.Polygonize(banda, banda, capa, 0, [])
    union = ogr.Geometry(ogr.wkbMultiPolygon)
    for f in capa:
        partes = _poligonal(f.GetGeometryRef().Clone()) if f.GetGeometryRef() is not None else None
        if partes is not None:
            for j in range(partes.GetGeometryCount()):
                union.AddGeometry(partes.GetGeometryRef(j))
    if union.GetGeometryCount() == 0:
        return None
    geometria = _valida(union.UnionCascaded() if union.GetGeometryCount() > 1 else union)
    if geometria is None:
        return None
    #SRC: el de BOUND.ASC (su .prj) si lo tiene y es otro que el del DEM; si no tiene, el del DEM
    proyeccion = ds.GetProjection()
    if proyeccion and wkt_dem:
        origen, destino = osr.SpatialReference(), osr.SpatialReference()
        origen.ImportFromWkt(proyeccion)
        destino.ImportFromWkt(wkt_dem)
        if not origen.IsSame(destino):
            origen.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            destino.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            geometria.Transform(osr.CoordinateTransformation(origen, destino))
    area_celda = abs(gt[1] * gt[5])
    return {"geometria": _poligonal(geometria), "area_ha": float(mascara.sum()) * area_celda / 10000.0,
            "fecha": datetime.datetime.fromtimestamp(os.path.getmtime(ruta)), "ruta": ruta}


def _ruta_bound(carpeta_salidas):
    for nombre in ("BOUND.ASC", "bound.asc", "Bound.asc"):
        ruta = os.path.join(carpeta_salidas or "", nombre)
        if os.path.isfile(ruta):
            return ruta
    return None


_CACHE_FIRMA = {}


def firma_cuenca(carpeta_salidas):
    """Huella (md5) de BOUND.ASC de Preprocessing_outputs, o None si no hay cuenca. TopAGNPS reescribe el fichero en
    cada ejecución, así que la fecha no sirve: con los mismos parámetros el contenido (y la huella) es el mismo.
    Se guarda por (ruta, fecha, tamaño): las tarjetas de Processing la piden a menudo"""
    import hashlib
    ruta = _ruta_bound(carpeta_salidas)
    if ruta is None:
        return None
    try:
        estado = os.stat(ruta)
    except OSError:
        return None
    clave = (os.path.normcase(os.path.abspath(ruta)), estado.st_mtime_ns, estado.st_size)
    if clave not in _CACHE_FIRMA:
        md5 = hashlib.md5()
        try:
            with open(ruta, "rb") as f:
                for trozo in iter(lambda: f.read(1 << 20), b""):
                    md5.update(trozo)
        except OSError:
            return None
        if len(_CACHE_FIRMA) > 8:
            _CACHE_FIRMA.clear()
        _CACHE_FIRMA[clave] = md5.hexdigest()
    return _CACHE_FIRMA[clave]


def _ruta_marca(ruta_manfield):
    return os.path.splitext(ruta_manfield)[0] + "_watershed.json"


def guardar_marca(ruta_manfield, informe, carpeta_salidas):
    """Junto al manfield creado desde la PAC, para qué cuenca se hizo (huella de BOUND.ASC) o si es de toda el área
    del DEM. La tarjeta Land management de Processing avisa si la cuenca ha cambiado desde entonces"""
    import json
    marca = {"watershed": bool(informe.get("cuenca")),
             "bound_md5": firma_cuenca(carpeta_salidas) if informe.get("cuenca") else None,
             "parcels": informe.get("parcelas"), "parcels_dem": informe.get("en_area_dem"),
             "created": datetime.datetime.now().isoformat(timespec="seconds")}
    try:
        with open(_ruta_marca(ruta_manfield), "w", encoding="utf-8") as f:
            json.dump(marca, f, indent=1)
    except OSError:
        pass


def leer_marca(ruta_manfield):
    """La marca de guardar_marca, o None si el manfield no la tiene (no viene de la PAC, o es anterior)"""
    import json
    ruta = _ruta_marca(ruta_manfield)
    if not os.path.isfile(ruta):
        return None
    try:
        with open(ruta, encoding="utf-8") as f:
            marca = json.load(f)
    except (OSError, ValueError):
        return None
    return marca if isinstance(marca, dict) else None


def limites_zona(zona, limites_dem, margen=0.0):
    """Rectángulo (xmin, ymin, xmax, ymax) de la zona (con margen) dentro del del DEM, o None si no se solapan"""
    xmin, xmax, ymin, ymax = zona.GetEnvelope()
    salida = (max(limites_dem[0], xmin - margen), max(limites_dem[1], ymin - margen),
              min(limites_dem[2], xmax + margen), min(limites_dem[3], ymax + margen))
    return salida if salida[0] < salida[2] and salida[1] < salida[3] else None


#CALENDARIO DE LA ROTACIÓN

def _doy(mes, dia):
    return (datetime.date(2001, mes, dia) - datetime.date(2001, 1, 1)).days


def _fecha(dia_abs):
    """(mes, día, año de la rotación, empezando en 1) de un día de la rotación (0 = 1 de enero del año 1)"""
    anio, doy = divmod(int(dia_abs), ANIO)
    f = datetime.date(2001, 1, 1) + datetime.timedelta(days=doy)
    return f.month, f.day, anio + 1


def _id_abono(ident, abono, mes):
    """Mismo identificador que cultivos.filas_cultivos, para que valgan sus filas de Fertilizer application"""
    return f"{ident}_{'N' if abono[0] == cultivos.ABONO_N else 'P'}_{mes:02d}"


def _ciclo(k, ident, biblioteca=None):
    """Eventos de un año de la rotación (k desde 0) en días absolutos: [dia, clase, operación, id de abono, cultivo
    nuevo]. Clase: pre (antes de la siembra), sow, in (entre siembra y cosecha), harv, post (tras la cosecha), cn
    (cambio de número de curva de un año sin cultivo). biblioteca: {ident: cultivo} (por defecto cultivos.CULTIVO)"""
    biblioteca = biblioteca or cultivos.CULTIVO
    if ident not in biblioteca:
        return {"ident": ident, "cultivo": False, "curva": NO_CULTIVOS[ident][2], "ev": [[k * ANIO, "cn", "", "", ""]]}
    c = biblioteca[ident]
    ds, dh = _doy(*c["siembra"]), _doy(*c["cosecha"])
    cosecha = k * ANIO + dh
    siembra = (k - 1) * ANIO + ds if ds > dh else k * ANIO + ds   #cultivo de invierno: sembrado el otoño anterior
    ev = []
    for mes, dia, op, abono in c["eventos"]:
        #La vez del evento (año anterior, este o el siguiente) más cercana al periodo siembra-cosecha
        candidatos = [kk * ANIO + _doy(mes, dia) for kk in (k - 1, k, k + 1)]
        x = min(candidatos, key=lambda v: siembra - v if v < siembra else (v - cosecha if v > cosecha else 0))
        clase = "pre" if x < siembra else ("post" if x > cosecha else "in")
        ev.append([x, clase, op or "", _id_abono(ident, abono, mes) if abono else "", ""])
    op_siembra = cultivos.op_siembra(c)
    abono_siembra = _id_abono(ident, (cultivos.ABONO_N, 0), c["siembra"][0]) if cultivos.n_siembra(c) > 0 else ""
    ev.append([siembra, "sow", op_siembra, abono_siembra, ident])
    ev.append([cosecha, "harv", cultivos.COSECHA, "", ""])
    return {"ident": ident, "cultivo": True, "curva": c["curva_numero"], "siembra": siembra, "cosecha": cosecha,
            "ev": ev}


def _encajar(a, b, desfase):
    """Arregla el paso del ciclo a al ciclo b (b desplazado desfase días: el primer año de la rotación tras el
    último). Si b se siembra antes de cosechar a (o casi), la siembra de b y sus labores previas se retrasan; las
    labores previas de b que caen antes de la cosecha de a van justo después de ella; y las labores de a tras la
    cosecha que caen ya en la preparación de b se quitan"""
    if not a["cultivo"] or not b["cultivo"]:
        return
    retraso = max(0, a["cosecha"] + 7 - (b["siembra"] + desfase))
    if retraso:
        b["siembra"] += retraso
        for e in b["ev"]:
            if e[1] in ("pre", "sow"):
                e[0] += retraso
        for e in b["ev"]:
            if e[1] == "in" and e[0] <= b["siembra"]:
                e[0] = b["siembra"] + 1
    previas = sorted((e for e in b["ev"] if e[1] == "pre"), key=lambda e: e[0])
    hueco = a["cosecha"] + 1
    for e in previas:
        if e[0] + desfase <= a["cosecha"]:
            e[0] = hueco - desfase
            hueco += 1
    inicio_b = min(e[0] for e in b["ev"] if e[1] in ("pre", "sow")) + desfase
    a["ev"] = [e for e in a["ev"] if not (e[1] == "post" and e[0] >= inicio_b)]


def eventos_rotacion(secuencia, biblioteca=None):
    """Eventos de una rotación (lista de tipos, uno por año): [(mes, día, año, cultivo nuevo, número de curva,
    id de abono, operación)] ordenados. Los ciclos se encadenan (el último año va seguido del primero).
    biblioteca: {ident: cultivo} (por defecto cultivos.CULTIVO)"""
    n = len(secuencia)
    ciclos = [_ciclo(k, ident, biblioteca) for k, ident in enumerate(secuencia)]
    for i in range(n):
        if i < n - 1:
            _encajar(ciclos[i], ciclos[i + 1], 0)
        else:
            _encajar(ciclos[i], ciclos[0], n * ANIO)
    filas = []
    for ciclo in ciclos:
        primero = min(ciclo["ev"], key=lambda e: e[0])
        for e in ciclo["ev"]:
            filas.append([e[0] % (n * ANIO), e[4], ciclo["curva"] if e is primero else "", e[3], e[2]])
    filas.sort(key=lambda f: f[0])
    #Dos eventos el mismo día: el segundo pasa al día siguiente
    for i in range(1, len(filas)):
        if filas[i][0] <= filas[i - 1][0]:
            filas[i][0] = filas[i - 1][0] + 1
    for f in filas:
        f[0] %= n * ANIO
    filas.sort(key=lambda f: f[0])
    #El primer evento lleva el número de curva vigente al empezar (el último que se fija en la rotación)
    if filas and not filas[0][2]:
        con_curva = [f[2] for f in filas if f[2]]
        if con_curva:
            filas[0][2] = con_curva[-1]
    return [(*_fecha(f[0]), f[1], f[2], f[3], f[4]) for f in filas]


#CONSTRUCCIÓN DEL MAPA DE MANEJO

def construir(anios, referencia, traduccion, limites, wkt, destino, relleno=None, clase_relleno="PAC_Other",
              por_parcela=False, solape_minimo=0.5, progreso=None, cancelado=None, zona=None):
    """anios: {año: [(geometría OGR en el SRC del DEM, valor de cultivo, referencia de la parcela)]}. referencia: año
    cuyas parcelas son los polígonos. traduccion: {str(valor): tipo}. limites: (xmin, ymin, xmax, ymax) de la zona.
    zona: polígono OGR (p. ej. la cuenca de TopAGNPS, cuenca_topagnps) o None: solo se usan las parcelas que tienen
    superficie dentro, y el relleno solo donde la toca (limites debería ser su rectángulo, limites_zona).
    relleno: [(geometría, Mgmt_ID, código WorldCover o None)] para lo que no son parcelas, o None para una sola clase
    (clase_relleno). por_parcela: un Management schedule para cada parcela (si no, las parcelas con la misma rotación
    comparten el suyo; cada parcela tiene su Field_ID igualmente). Escribe el GeoPackage destino y devuelve un
    informe con las filas de los ficheros de manejo"""
    progreso = progreso or (lambda fraccion, texto: None)

    def comprobar():
        if cancelado is not None and cancelado():
            raise descarga_usos.Cancelado()

    if referencia not in anios:
        raise ErrorPAC("The reference year has no parcels.")
    lista_anios = list(range(min(anios), max(anios) + 1))
    rect = _rectangulo(limites)
    zona_preparada = _Preparada(zona) if zona is not None else None
    #Relleno (lo que no son parcelas): con cuenca, solo en su rectángulo (con 100 m de margen), no en todo el DEM
    limites_relleno = (limites_zona(zona, limites, 100.0) or limites) if zona is not None else limites
    rect_relleno = _rectangulo(limites_relleno)
    en_area_dem = 0
    #Geometrías de cada año: válidas, recortadas a la zona y con su tipo
    por_anio = {}
    for anio, elementos in anios.items():
        comprobar()
        lista = []
        for g, valor, ref in elementos:
            tipo = traduccion.get("" if valor is None else str(valor), IGNORAR)
            if tipo == IGNORAR:
                continue
            g = _valida(g)
            if g is None:
                continue
            #Solo se recortan las del borde de la zona (antes, todas: decenas de miles de intersecciones inútiles)
            exmin, exmax, eymin, eymax = g.GetEnvelope()
            if exmax < limites[0] or exmin > limites[2] or eymax < limites[1] or eymin > limites[3]:
                continue
            if exmin >= limites[0] and exmax <= limites[2] and eymin >= limites[1] and eymax <= limites[3]:
                g = _poligonal(g)
            elif g.Intersects(rect):
                g = _poligonal(g.Intersection(rect))
            else:
                continue
            if g is None or g.GetArea() < 1:
                continue
            lista.append((g, (tipo, ref)))
        if zona_preparada is not None:
            #Solo las parcelas que tocan la cuenca (con superficie en ella, no solo el borde)
            en_zona = []
            for k, (g, datos) in enumerate(lista):
                if k % 500 == 0:
                    comprobar()
                    progreso(0.05 * k / max(1, len(lista)), f"Keeping the parcels of {anio} inside the watershed...")
                q = _a_qgis(g) if _QgsGeometry is not None else None
                if zona_preparada.dentro_con_superficie(g, q):
                    en_zona.append((g, datos))
            if anio == referencia:
                en_area_dem = len(lista)
            lista = en_zona
        elif anio == referencia:
            en_area_dem = len(lista)
        por_anio[anio] = lista
    parcelas = por_anio[referencia]
    if not parcelas:
        if zona is not None:
            raise ErrorPAC("No parcels of the reference year are inside the watershed delineated by TopAGNPS (or all "
                           "their crops are set to \"Not a parcel\"). Check that the parcel layers cover the "
                           "watershed, or untick \"Only the parcels inside the watershed\" to use the whole DEM.")
        raise ErrorPAC("No parcels of the reference year are inside the area of the DEM (or all their crops are "
                       "set to \"Not a parcel\"). Check that the layers cover the DEM.")
    tam = max(50.0, math.sqrt(sum(g.GetArea() for g, _ in parcelas) / len(parcelas)) * 2)
    indices = {a: _Indice(por_anio[a], tam) for a in lista_anios if a in por_anio and a != referencia}

    #Cultivo de cada parcela cada año
    secuencias, sin_dato = [], 0
    for i, (g, (tipo_ref, ref)) in enumerate(parcelas):
        if i % 200 == 0:
            comprobar()
            progreso(0.05 + 0.5 * i / len(parcelas), "Reading the crop of each parcel every year...")
        area = g.GetArea()
        seq = []
        preparada = None
        for anio in lista_anios:
            if anio == referencia:
                seq.append(tipo_ref)
                continue
            if anio not in indices:
                seq.append(None)
                continue
            #Atajo: el mismo recinto el otro año (geometría idéntica) con un solo cultivo cubre toda la parcela, así
            #que es el suyo, sin calcular intersecciones con las vecinas (era lo más lento de este paso)
            iguales = indices[anio].iguales(g)
            tipos_iguales = {tipo for tipo, _ in iguales}
            if len(tipos_iguales) == 1:
                seq.append(tipos_iguales.pop())
                continue
            #Recinto declarado con varias líneas (mismo polígono, cultivos distintos, p. ej. AVENA y NOT DECLARED): todas
            #cubren el 100 % y empatan. Gana el cultivo que la línea tiene el año de referencia si está entre ellas (las
            #líneas cambian de número entre años: la _2 de un año es la _1 del otro); si no, la línea con la misma
            #referencia. Antes decidía el redondeo de la intersección, que cambia con la versión de GEOS
            if len(tipos_iguales) > 1:
                if tipo_ref in tipos_iguales:
                    seq.append(tipo_ref)
                    continue
                mismas = {tipo for tipo, otra_ref in iguales if otra_ref == ref} if ref not in (None, "") else set()
                if len(mismas) == 1:
                    seq.append(mismas.pop())
                    continue
            areas = {}
            if preparada is None:
                preparada = _Preparada(g)
            for otra, (tipo, _), otra_q, area_otra in indices[anio].candidatos_q(g):
                if not preparada.intersecta(otra, otra_q):
                    continue
                if preparada.contiene(otra, otra_q):
                    #Dentro de la parcela (p. ej. el mismo recinto el otro año): su área, sin calcular la intersección
                    areas[tipo] = areas.get(tipo, 0) + area_otra
                    continue
                inter = _poligonal(otra.Intersection(g))   #si solo se tocan, una línea o un punto: nada
                if inter is not None:
                    areas[tipo] = areas.get(tipo, 0) + inter.GetArea()
            mejor = max(areas.items(), key=lambda x: x[1]) if areas else (None, 0)
            seq.append(mejor[0] if mejor[1] >= solape_minimo * area else None)
        #Años sin dato: el cultivo del año con dato más cercano
        if any(t is None for t in seq):
            sin_dato += 1
            con_dato = [j for j, t in enumerate(seq) if t is not None]
            seq = [t if t is not None else seq[min(con_dato, key=lambda j: (abs(j - k), j))]
                   for k, t in enumerate(seq)]
        secuencias.append(seq)

    #Filas de AnnAGNPS
    from .procesamiento_inputs import manfield_col, mansched_col, non_crop_col, run_curve_col
    vacia = cultivos._vacia
    filas = {k: [] for k in ("manfield", "mansched", "non_crop", "run_curve")}
    curvas, no_cultivos_usados, cultivos_usados = [], [], set()
    rotaciones = {}   #secuencia -> id del calendario compartido
    ids, calendarios, textos = [], [], []
    #Nombre del Management field: el de la parcela (columna Parcel ID, p. ej. la referencia SIGPAC) si lo tiene y no
    #se repite; si no, PAC_00001...
    limpios = [re.sub(r"[^A-Za-z0-9_]+", "_", str(ref)).strip("_")[:30] if ref not in (None, "") else ""
               for _, (_, ref) in parcelas]
    veces = {}
    for n in limpios:
        veces[n] = veces.get(n, 0) + 1
    repetidos = {n for n, v in veces.items() if v > 1}
    for i, seq in enumerate(secuencias):
        if i % 200 == 0:
            comprobar()
            progreso(0.55 + 0.25 * i / len(secuencias), "Writing the management schedules...")
        field_id = limpios[i] if limpios[i] and limpios[i] not in repetidos and limpios[i] not in NO_CULTIVOS \
            else f"PAC_{i + 1:05d}"
        ids.append(field_id)
        textos.append("; ".join(f"{a} {nombre_tipo(t)}" for a, t in zip(lista_anios, seq)))
        agricola = any(t in cultivos.CULTIVO for t in seq)
        if agricola:
            clave = tuple(seq)
            nuevo = por_parcela or clave not in rotaciones
            if por_parcela:
                schd = field_id
            else:
                schd = rotaciones.setdefault(clave, f"ROT_{len(rotaciones) + 1:04d}")
            if nuevo:
                for mes, dia, anio_rot, crop, curva, abono, op in eventos_rotacion(list(seq)):
                    filas["mansched"].append(vacia(mansched_col, **{
                        "Mgmt_Schd_ID": schd, "Event_Month": mes, "Event_Day": dia, "Event_Year": anio_rot,
                        "New_Crop_ID": crop, "Curve_Number_ID": curva, "Fertilizer_Application_ID": abono,
                        "Mgmt_Operation_ID": op, "Input_Units_Code": 1}))
                cultivos_usados.update(t for t in seq if t in cultivos.CULTIVO)
                for t in seq:
                    curva = cultivos.CULTIVO[t]["curva_numero"] if t in cultivos.CULTIVO else NO_CULTIVOS[t][2]
                    if curva not in curvas:
                        curvas.append(curva)
            filas["manfield"].append(vacia(manfield_col, Field_ID=field_id, Landuse_Type_ID="Cropland",
                                           Mgmt_Schd_ID=schd, Greg_Yr_for_1st_Yr_of_Rotation=lista_anios[0],
                                           Input_Units_Code=1))
        else:
            #Uso no agrícola: el más frecuente de los años
            tipo = max(set(seq), key=lambda t: (seq.count(t), -seq.index(t)))
            if tipo not in no_cultivos_usados:
                no_cultivos_usados.append(tipo)
            schd = field_id if por_parcela else tipo
            if por_parcela or not any(f["Mgmt_Schd_ID"] == tipo for f in filas["mansched"]):
                filas["mansched"].append(vacia(mansched_col, **{
                    "Mgmt_Schd_ID": schd, "New_Non-Crop_ID": tipo, "Curve_Number_ID": NO_CULTIVOS[tipo][2],
                    "Input_Units_Code": 1}))
            filas["manfield"].append(vacia(manfield_col, Field_ID=field_id, Landuse_Type_ID=NO_CULTIVOS[tipo][1],
                                           Mgmt_Schd_ID=schd, Input_Units_Code=1))
        calendarios.append(schd)

    #Relleno de lo que no son parcelas
    comprobar()
    progreso(0.82, "Filling the area outside the parcels...")
    def unir(geometrias):
        u = ogr.Geometry(ogr.wkbMultiPolygon)
        for g in geometrias:
            for j in range(g.GetGeometryCount()):
                u.AddGeometry(g.GetGeometryRef(j))
        return u.UnionCascaded() if u.GetGeometryCount() > 1 else u

    huecos = []   #(geometría, Mgmt_ID, código WorldCover)
    codigos_wc, ids_relleno = set(), set()
    if relleno:
        #Cada polígono de relleno se recorta solo con las parcelas que lo tocan (índice), no con la unión de todas:
        #con miles de parcelas y de polígonos de WorldCover, la unión entera hace cada resta lentísima
        indice_parcelas = _Indice(parcelas, tam)
        xmin_r, ymin_r, xmax_r, ymax_r = limites_relleno
        for k, (g, mgmt, codigo) in enumerate(relleno):
            if k % 100 == 0:
                comprobar()
                progreso(0.82 + 0.08 * k / len(relleno), f"Filling the area outside the parcels ({k:,} of "
                                                         f"{len(relleno):,})...")
            g = _valida(g)
            if g is None:
                continue
            exmin, exmax, eymin, eymax = g.GetEnvelope()
            if exmax < xmin_r or exmin > xmax_r or eymax < ymin_r or eymin > ymax_r:
                continue
            if not (exmin >= xmin_r and exmax <= xmax_r and eymin >= ymin_r and eymax <= ymax_r):
                g = _poligonal(g.Intersection(rect_relleno))
                if g is None:
                    continue
            #Con cuenca: solo el relleno que la toca
            if zona_preparada is not None and not zona_preparada.intersecta(g, _a_qgis(g) if _QgsGeometry else None):
                continue
            candidatas = list(indice_parcelas.candidatos_q(g))
            preparada = _Preparada(g) if len(candidatas) > 1 else None
            #Sin quitar las que solo tocan el borde: touches contra un polígono grande de WorldCover no usa la
            #preparación y era mucho más lento que unirlas
            tocan = [(p, q) for p, _, q, _ in candidatas
                     if (preparada.intersecta(p, q) if preparada is not None else p.Intersects(g))]
            if tocan:
                #Unión y resta con QGIS (GEOS moderno, sobre las geometrías ya convertidas); si no, con OGR
                resto = preparada.menos([q for _, q in tocan]) if preparada is not None else None
                g = _poligonal(resto if resto is not None else g.Difference(unir(p for p, _ in tocan)))
            if g is None or g.GetArea() < 1:
                continue
            huecos.append((g, str(mgmt), codigo))
            ids_relleno.add(str(mgmt))
            if codigo is not None and codigo in descarga_usos.CLASE:
                codigos_wc.add(codigo)
    else:
        g = _poligonal(rect_relleno.Difference(unir(g for g, _ in parcelas)))
        if g is not None and g.GetArea() >= 1:
            huecos.append((g, clase_relleno, None))
            if clase_relleno not in no_cultivos_usados:
                no_cultivos_usados.append(clase_relleno)
            filas["manfield"].append(vacia(manfield_col, Field_ID=clase_relleno,
                                           Landuse_Type_ID=NO_CULTIVOS[clase_relleno][1], Mgmt_Schd_ID=clase_relleno,
                                           Input_Units_Code=1))
            if not any(f["Mgmt_Schd_ID"] == clase_relleno for f in filas["mansched"]):
                filas["mansched"].append(vacia(mansched_col, **{
                    "Mgmt_Schd_ID": clase_relleno, "New_Non-Crop_ID": clase_relleno,
                    "Curve_Number_ID": NO_CULTIVOS[clase_relleno][2], "Input_Units_Code": 1}))

    for tipo in no_cultivos_usados:
        nombre, _, curva, c_usle, cubierta, altura, _ = NO_CULTIVOS[tipo]
        filas["non_crop"].append(vacia(non_crop_col, **{
            "Non-Crop_ID": tipo, "Non-Crop_Description": f"CAP parcels: {nombre} (starting values)",
            "Annual_Cover_Ratio": f"{cubierta:g}", "Annual_Rain_Fall_Height": f"{altura:g}",
            "USLE_C-Fctr": f"{c_usle:g}", "Input_Units_Code": 1}))
        if curva not in curvas:
            curvas.append(curva)
    for curva in curvas:
        fila = dict.fromkeys(run_curve_col, "")
        fila.update(dict(zip(run_curve_col, [curva] + [str(v) for v in NUMEROS_CURVA[curva]])))
        filas["run_curve"].append(fila)
    if cultivos_usados:
        extra = cultivos.filas_cultivos(sorted(cultivos_usados))
        for clave in ("crop", "crop_growth", "manoper", "fert_app", "fert_ref"):
            filas[clave] = extra[clave]
        #El abono de N en la siembra: cultivos.filas_cultivos lo pone en la fila de la siembra con el id del mes
        #de siembra, igual que aquí (_id_abono)
    if codigos_wc:
        filas = _unir_filas(filas, descarga_usos.filas_manejo(sorted(codigos_wc)))
    ids_sin_filas = sorted(m for m in ids_relleno if m not in {f["Field_ID"] for f in filas["manfield"]})

    #GeoPackage
    comprobar()
    progreso(0.9, "Writing the GeoPackage...")
    srs = osr.SpatialReference()
    srs.ImportFromWkt(wkt)
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    if os.path.exists(destino):
        ogr.GetDriverByName("GPKG").DeleteDataSource(destino)
    salida = ogr.GetDriverByName("GPKG").CreateDataSource(destino)
    if salida is None:
        raise ErrorPAC(f"The file {destino} could not be created.")
    capa = salida.CreateLayer(CAPA, srs=srs, geom_type=ogr.wkbMultiPolygon)
    for nombre, tipo, ancho in ((CAMPO_ID, ogr.OFTString, 30), ("Parcel_ref", ogr.OFTString, 80),
                                ("Crop_type", ogr.OFTString, 30), ("Crops", ogr.OFTString, 0),
                                ("Schedule", ogr.OFTString, 30), ("Source", ogr.OFTString, 10)):
        campo = ogr.FieldDefn(nombre, tipo)
        if ancho:
            campo.SetWidth(ancho)
        capa.CreateField(campo)
    capa.StartTransaction()
    tipos_ref = {}
    for (g, (tipo_ref, ref)), fid, schd, texto in zip(parcelas, ids, calendarios, textos):
        f = ogr.Feature(capa.GetLayerDefn())
        f.SetField(CAMPO_ID, fid)
        f.SetField("Parcel_ref", "" if ref is None else str(ref))
        f.SetField("Crop_type", tipo_ref)
        f.SetField("Crops", texto)
        f.SetField("Schedule", schd)
        f.SetField("Source", "CAP")
        f.SetGeometry(g)
        capa.CreateFeature(f)
        tipos_ref[tipo_ref] = tipos_ref.get(tipo_ref, 0) + 1
    for g, mgmt, codigo in huecos:
        f = ogr.Feature(capa.GetLayerDefn())
        f.SetField(CAMPO_ID, mgmt)
        f.SetField("Crop_type", mgmt)
        f.SetField("Schedule", mgmt)
        f.SetField("Source", "fill")
        f.SetGeometry(g)
        capa.CreateFeature(f)
    capa.CommitTransaction()
    salida = None
    progreso(1.0, "Done")
    agricolas = sum(1 for s in secuencias if any(t in cultivos.CULTIVO for t in s))
    return {"destino": destino, "parcelas": len(parcelas), "agricolas": agricolas, "anios": lista_anios,
            "referencia": referencia, "rotaciones": len(rotaciones) if not por_parcela else agricolas,
            "sin_dato": sin_dato, "huecos": len(huecos), "tipos_ref": tipos_ref, "filas": filas,
            "ids_relleno_sin_filas": ids_sin_filas, "relleno_capa": bool(relleno), "clase_relleno": clase_relleno,
            "cuenca": zona is not None, "en_area_dem": en_area_dem}


_CLAVES = {"manfield": "Field_ID", "mansched": "Mgmt_Schd_ID", "non_crop": "Non-Crop_ID",
           "run_curve": "Curve_Number_ID", "crop": "Crop_ID", "crop_growth": "Crop_Growth_ID",
           "manoper": "Mgmt_Operation_ID", "fert_app": "Application_ID", "fert_ref": "Reference_ID"}


def _unir_filas(a, b):
    """Filas de a más las de b cuyo identificador no está ya en a (de b se toman todas las filas de cada id nuevo)"""
    salida = {k: list(v) for k, v in a.items()}
    for clave, filas_b in b.items():
        id_col = _CLAVES.get(clave)
        ya = {f.get(id_col) for f in salida.get(clave, [])}
        salida.setdefault(clave, []).extend(f for f in filas_b if f.get(id_col) not in ya)
    return salida


def escribir_manejo(carpeta, filas):
    """Escribe los ficheros de manejo en carpeta (Processing_inputs/general). {clave: ruta}"""
    rutas = {}
    for clave, lista in filas.items():
        if not lista:
            continue
        rutas[clave] = descarga_usos.nombre_libre(carpeta, f"{clave}_CAP", ".csv")
        descarga_usos.escribir_csv(rutas[clave], lista)
    return rutas


def texto_informe(informe):
    anios = informe["anios"]
    texto = (f"{informe['parcelas']:,} parcels (those of {informe['referencia']}), one polygon and one Management "
             f"field each; {informe['agricolas']:,} with crops, with a rotation of {len(anios)} year"
             f"{'s' if len(anios) > 1 else ''} ({anios[0]}-{anios[-1]}) anchored to the real years "
             f"({informe['rotaciones']:,} different management schedule{'s' if informe['rotaciones'] != 1 else ''}).")
    if informe.get("cuenca"):
        texto += (f"\nOnly the parcels inside the watershed delineated by TopAGNPS: {informe['parcelas']:,} of the "
                  f"{informe.get('en_area_dem', 0):,} in the area of the DEM.")
    else:
        texto += "\nAll the parcels in the area of the DEM (no watershed delineated by TopAGNPS was used)."
    if informe["sin_dato"]:
        texto += (f"\n{informe['sin_dato']:,} parcels lack the crop of some year (no polygon of that year covers half "
                  "of the parcel): they take the crop of the nearest year with data.")
    return texto


#VENTANA (QGIS)

def crear_ventana(padre, estilo, ruta_dem, nombre_dem, carpeta_destino, ficheros_manejo, al_terminar,
                  anadir_usos=None):
    """Ventana para crear el mapa de manejo desde las parcelas de la PAC. al_terminar(informe, crear_manejo).
    anadir_usos(informe de descarga_usos.descargar_usos): añade a QGIS la cobertura descargada (con su estilo) y
    devuelve la capa"""
    from qgis.PyQt import QtWidgets
    from qgis.PyQt.QtCore import Qt
    from qgis.core import (Qgis, QgsApplication, QgsProject, QgsTask, QgsVectorLayer, QgsWkbTypes,
                           QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeatureRequest, QgsRectangle)

    POLIGONO = Qgis.GeometryType.Polygon if hasattr(Qgis, "GeometryType") else QgsWkbTypes.PolygonGeometry

    def capas_poligonos():
        return [c for c in QgsProject.instance().mapLayers().values()
                if isinstance(c, QgsVectorLayer) and c.isValid() and c.geometryType() == POLIGONO]

    class VentanaPAC(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(padre)
            self.setWindowTitle("Management from CAP parcels")
            self.setStyleSheet(estilo)
            self.setMinimumWidth(760)
            self.cancelar = False
            self.tarea_usos = None
            self.trabajando = False
            gris = "color: #55606b;"
            exterior = QtWidgets.QVBoxLayout(self)
            desplazable = QtWidgets.QScrollArea()
            desplazable.setWidgetResizable(True)
            desplazable.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
            interior = QtWidgets.QWidget()
            interior.setObjectName("interior_pac")
            interior.setStyleSheet("#interior_pac { background: transparent; }")
            desplazable.setWidget(interior)
            desplazable.viewport().setAutoFillBackground(False)
            exterior.addWidget(desplazable, 1)
            caja = QtWidgets.QVBoxLayout(interior)
            caja.setContentsMargins(0, 0, 6, 0)
            caja.setSpacing(8)
            self.caja = caja

            def etiqueta(texto, estilo_texto=gris):
                e = QtWidgets.QLabel(texto)
                e.setWordWrap(True)
                e.setStyleSheet(estilo_texto)
                caja.addWidget(e)
                return e

            def titulo(texto):
                etiqueta(texto, "font-weight: bold; font-size: 11pt; color: #1f3b5c; margin-top: 6px;")

            etiqueta("Makes the management map of this tab from the parcels declared each year to the CAP (Common "
                     "Agricultural Policy, the farmers' yearly aid declarations): one polygon and one AnnAGNPS field "
                     "for each parcel, with its real crop rotation, and the management and crop files for the "
                     "Processing tab.")
            try:
                self.malla = descarga_usos.malla_de_dem(ruta_dem)
                xmin, ymin, xmax, ymax = self.malla["limites"]
                m = self.malla["metros"]
                etiqueta(f"Area: the DEM <b>{nombre_dem}</b> ({(xmax - xmin) * m / 1000:.1f} x "
                         f"{(ymax - ymin) * m / 1000:.1f} km).", "")
                self.valido = True
            except descarga_usos.ErrorDescarga as e:
                etiqueta(f"<span style='color:#a83232'>{e}</span>", "")
                self.malla = None
                self.valido = False
            #Cuenca de la última ejecución de TopAGNPS: por defecto solo sus parcelas (el DEM suele ser mucho mayor, y
            #con una cuenca más pequeña sobre el mismo DEM entraban todas las del DEM: miles de calendarios de más)
            self.cuenca = None
            if self.valido:
                try:
                    self.cuenca = cuenca_topagnps(os.path.join(os.path.dirname(os.path.normpath(carpeta_destino)),
                                                               "Preprocessing_outputs"), self.malla["wkt"])
                    if self.cuenca is not None and limites_zona(self.cuenca["geometria"], self.malla["limites"]) is None:
                        self.cuenca = None
                except Exception:
                    self.cuenca = None
            self.chk_cuenca = QtWidgets.QCheckBox()
            if self.cuenca is not None:
                area = self.cuenca["area_ha"]
                texto_area = f"{area / 100:,.2f} km²" if area >= 100 else f"{area:,.1f} ha"
                self.chk_cuenca.setText(f"Only the parcels inside the watershed delineated by TopAGNPS ({texto_area}, "
                                        f"{self.cuenca['fecha']:%d/%m/%Y %H:%M})")
                self.chk_cuenca.setChecked(True)
                self.chk_cuenca.setToolTip("Uses the watershed of the last TopAGNPS run (BOUND.ASC in "
                                           "Preprocessing_outputs): only the parcels with surface inside it get a "
                                           "Management field and schedule, so the files are much smaller. Untick it "
                                           "to use every parcel in the area of the DEM. If you change the outlet, run "
                                           "TopAGNPS first and then create the management again.")
                caja.addWidget(self.chk_cuenca)
            else:
                self.chk_cuenca.setChecked(False)
                self.chk_cuenca.hide()
                etiqueta("Every parcel in the area of the DEM is used. Run TopAGNPS first (Preprocessing) to use only "
                         "the parcels inside the watershed: the management files are then much smaller.")

            titulo("1. CAP parcels")
            fila = QtWidgets.QHBoxLayout()
            self.b_fega = QtWidgets.QPushButton("Download the CAP parcels (Spain, FEGA)")
            self.b_fega.setToolTip("Downloads from the Spanish Agricultural Guarantee Fund (FEGA, SIGPAC) the parcels "
                                   "declared to the CAP in the area of the DEM, one layer per year, each parcel with "
                                   "its own name (its SIGPAC reference)")
            self.b_fega.setEnabled(self.valido)
            self.b_fega.clicked.connect(self.descargar_fega)
            fila.addWidget(self.b_fega)
            fila.addStretch(1)
            caja.addLayout(fila)
            etiqueta("Downloads the parcels declared in the area of the DEM to a vector file (one layer per year, "
                     "each parcel named by its SIGPAC reference, e.g. 31_191_11_20_1). The FEGA publishes only the "
                     "last campaigns (now 2025 and 2026).")
            self.lbl_parcelas = etiqueta("<b>Not downloaded yet.</b>", "")
            #Tabla de años (año, capa, columna de cultivo, columna de nombre): la rellena la descarga; no se muestra
            self.tabla_anios = QtWidgets.QTableWidget(0, 4, interior)
            self.tabla_anios.setHorizontalHeaderLabels(["Year", "Layer", "Crop column", "Parcel ID (optional)"])
            for col_, ayuda_ in enumerate(("Year of the parcel map of this row",
                                           "Polygon layer with the parcels declared that year",
                                           "Column with the crop of each parcel that year (name or code)",
                                           "Column that names each parcel; used as the name of its AnnAGNPS field")):
                self.tabla_anios.horizontalHeaderItem(col_).setToolTip(ayuda_)
            cabecera = self.tabla_anios.horizontalHeader()
            cabecera.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
            for col_, ancho_ in ((0, 80), (2, 170), (3, 170)):
                self.tabla_anios.setColumnWidth(col_, ancho_)
            self.tabla_anios.verticalHeader().hide()
            self.tabla_anios.hide()
            #Año cuyas parcelas son los polígonos: el último descargado
            self.combo_ref = QtWidgets.QComboBox(interior)
            self.combo_ref.hide()

            titulo("2. Crops")
            etiqueta("Each crop value is translated to a crop of the plugin's crop library (with its typical "
                     "calendar: tillage, sowing, fertilizer, harvest) or to a land use that is not an annual crop "
                     "(constant USLE C factor). The translation is guessed from the name; check it, above all for "
                     "numeric codes.")
            self.tabla_cultivos = QtWidgets.QTableWidget(0, 3)
            self.tabla_cultivos.setHorizontalHeaderLabels(["Crop value", "Parcels", "AnnAGNPS type"])
            self.tabla_cultivos.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
            self.tabla_cultivos.setColumnWidth(1, 70)
            self.tabla_cultivos.setColumnWidth(2, 300)
            self.tabla_cultivos.verticalHeader().hide()
            self.tabla_cultivos.setMinimumHeight(170)
            caja.addWidget(self.tabla_cultivos)

            titulo("3. Land cover")
            fila = QtWidgets.QHBoxLayout()
            self.b_usos = QtWidgets.QPushButton("Download the land cover (WorldCover)")
            self.b_usos.setToolTip("Downloads the ESA WorldCover 10 m land cover (2021) of the area of the DEM as "
                                   "polygons (forest, grassland, built-up, water...)")
            self.b_usos.setEnabled(self.valido)
            self.b_usos.clicked.connect(self.descargar_usos)
            fila.addWidget(self.b_usos)
            fila.addStretch(1)
            caja.addLayout(fila)
            etiqueta("The parcels do not cover everything: roads, villages, forest, rivers and undeclared land also "
                     "need a land use. This downloads the land cover of the area of the DEM (ESA WorldCover 10 m), "
                     "to use it in step 4.")
            self.lbl_usos = etiqueta("<b>Not downloaded yet.</b>", "")

            titulo("4. Area outside the parcels")
            fila = QtWidgets.QHBoxLayout()
            fila.addWidget(QtWidgets.QLabel("Fill roads, villages, undeclared land... with"))
            self.combo_relleno = QtWidgets.QComboBox()
            fila.addWidget(self.combo_relleno, 1)
            self.combo_col_relleno = QtWidgets.QComboBox()
            fila.addWidget(self.combo_col_relleno)
            caja.addLayout(fila)
            self.combo_relleno.currentIndexChanged.connect(self.columnas_relleno)
            etiqueta("Best: the land cover of step 3, so forests and towns keep their own use (its management rows "
                     "are added too). With one class, all the area outside the parcels gets that use.")

            titulo("5. Management schedules")
            self.chk_por_parcela = QtWidgets.QCheckBox("A separate management schedule for each parcel")
            caja.addWidget(self.chk_por_parcela)
            etiqueta("Every parcel always has its own polygon and its own Management field, so a change can be made "
                     "for one parcel only. Unticked, parcels with the same rotation share one Management schedule "
                     "(smaller files; to change one parcel, point its field to a new schedule). Ticked, each parcel "
                     "has its own schedule and can be edited directly.")
            self.chk_manejo = QtWidgets.QCheckBox("Create the management files for the Processing tab")
            caja.addWidget(self.chk_manejo)
            if ficheros_manejo:
                self.chk_manejo.setChecked(False)
                etiqueta("The project already has management files (" + ", ".join(ficheros_manejo) + "). If you tick "
                         "the box, the new files are created and set instead of them; your files are not deleted.",
                         "color: #8a5a00;")
            else:
                self.chk_manejo.setChecked(True)
            caja.addStretch(1)

            #Progreso, estado y botones, siempre visibles debajo de la zona desplazable
            caja = exterior
            self.barra = QtWidgets.QProgressBar()
            self.barra.setRange(0, 100)
            self.barra.hide()
            caja.addWidget(self.barra)
            self.lbl_estado = etiqueta("")
            fila = QtWidgets.QHBoxLayout()
            fila.addStretch(1)
            self.b_crear = QtWidgets.QPushButton("Create")
            self.b_cerrar = QtWidgets.QPushButton("Close")
            fila.addWidget(self.b_crear)
            fila.addWidget(self.b_cerrar)
            caja.addLayout(fila)
            self.b_crear.setEnabled(self.valido)
            self.b_crear.clicked.connect(self.crear_o_cancelar)
            self.b_cerrar.clicked.connect(self.close)
            self.rellenar_combo_relleno()
            self.cargar_existentes()
            self.usos_existentes()

        #--- tabla de años
        def anadir_anio(self):
            r = self.tabla_anios.rowCount()
            self.tabla_anios.insertRow(r)
            spin = QtWidgets.QSpinBox()
            spin.setRange(1950, 2100)
            anterior = self.tabla_anios.cellWidget(r - 1, 0) if r else None
            spin.setValue(anterior.value() + 1 if anterior else datetime.date.today().year - 1)
            spin.valueChanged.connect(self.actualizar_referencia)
            self.tabla_anios.setCellWidget(r, 0, spin)
            combo = QtWidgets.QComboBox()
            for c in capas_poligonos():
                combo.addItem(c.name(), c.id())
            anterior_capa = self.tabla_anios.cellWidget(r - 1, 1) if r else None
            if anterior_capa is not None and anterior_capa.currentIndex() >= 0:
                combo.setCurrentIndex(anterior_capa.currentIndex())
            self.tabla_anios.setCellWidget(r, 1, combo)
            col, col_ref = QtWidgets.QComboBox(), QtWidgets.QComboBox()
            self.tabla_anios.setCellWidget(r, 2, col)
            self.tabla_anios.setCellWidget(r, 3, col_ref)
            combo.currentIndexChanged.connect(lambda _=None, fila=r: self.columnas_anio(fila))
            self.columnas_anio(r)
            self.actualizar_referencia()

        def quitar_anio(self):
            r = self.tabla_anios.currentRow()
            if r < 0:
                r = self.tabla_anios.rowCount() - 1
            if r >= 0 and self.tabla_anios.rowCount() > 1:
                self.tabla_anios.removeRow(r)
                #Las señales de los combos guardan el número de fila: se vuelven a conectar
                for fila in range(self.tabla_anios.rowCount()):
                    combo = self.tabla_anios.cellWidget(fila, 1)
                    try:
                        combo.currentIndexChanged.disconnect()
                    except TypeError:
                        pass
                    combo.currentIndexChanged.connect(lambda _=None, f=fila: self.columnas_anio(f))
                self.actualizar_referencia()

        def anadir_fichero(self):
            rutas, _ = QtWidgets.QFileDialog.getOpenFileNames(
                self, "Parcel layers", "", "Vector files (*.shp *.gpkg *.geojson *.json *.kml *.gml *.sqlite);;"
                                           "All files (*)")
            for ruta in rutas:
                capa = QgsVectorLayer(ruta, os.path.splitext(os.path.basename(ruta))[0], "ogr")
                if not capa.isValid() or capa.geometryType() != POLIGONO:
                    QtWidgets.QMessageBox.warning(self, "Management from CAP parcels",
                                                  f"{ruta} is not a polygon layer that QGIS can open.")
                    continue
                from . import orden_capas
                orden_capas.anadir_capa(capa, "management")
            if rutas:
                for fila in range(self.tabla_anios.rowCount()):
                    combo = self.tabla_anios.cellWidget(fila, 1)
                    actual = combo.currentData()
                    combo.blockSignals(True)
                    combo.clear()
                    for c in capas_poligonos():
                        combo.addItem(c.name(), c.id())
                    indice = combo.findData(actual)
                    combo.setCurrentIndex(indice if indice >= 0 else combo.count() - 1)
                    combo.blockSignals(False)
                    self.columnas_anio(fila)
                self.rellenar_combo_relleno()

        def descargar_fega(self):
            """Descarga las parcelas del FEGA en la zona del DEM, las añade a QGIS y rellena la tabla de años"""
            from . import descarga_fega
            if self.trabajando or not self.valido:
                return
            self.trabajando, self.cancelar = True, False
            self.b_crear.setText("Cancel")
            self.b_fega.setEnabled(False)
            self.barra.setValue(0)
            self.barra.show()

            def avance(inicio, tramo):
                def funcion(fraccion, texto):
                    valor = self.barra.value() / 100 if fraccion is None else inicio + tramo * fraccion
                    self.progreso(valor, texto)
                return funcion

            cancelado = lambda: self.cancelar
            try:
                avance(0, 0)(0.0, "Looking for the campaigns of the FEGA...")
                campanas = descarga_fega.campanas(cancelado)
                caja_4258 = descarga_fega.recuadro(self.malla)
                anios = {campanas["api"]: descarga_fega.descargar_api(caja_4258, avance(0.02, 0.28), cancelado)}
                if not anios[campanas["api"]]:
                    raise descarga_usos.ErrorDescarga(
                        "The FEGA has no declared parcels in the area of the DEM (its data cover Spain only).")
                provincias = sorted({int(p["provincia"]) for _, p in anios[campanas["api"]]
                                     if p.get("provincia") is not None})
                anteriores = []
                for anio in sorted(campanas["anteriores"], reverse=True):
                    zips = [campanas["anteriores"][anio][p] for p in provincias if p in campanas["anteriores"][anio]]
                    if zips:
                        anteriores.append((anio, zips))
                elegidos = []
                if anteriores:
                    lista = "\n".join(f"  • {a}: {sum(t for _, t in z) / 1e6:,.0f} MB" for a, z in anteriores)
                    respuesta = QtWidgets.QMessageBox.question(
                        self, "Download the CAP parcels",
                        f"The parcels of {campanas['api']} (the current campaign) are downloaded.\n\nThe FEGA "
                        "publishes the previous campaigns only as a file of the whole province:\n" + lista +
                        "\n\nDownload them too? Each file is saved in a temporary folder and deleted after taking "
                        "the parcels of the area of the DEM.")
                    if respuesta == QtWidgets.QMessageBox.StandardButton.Yes:
                        elegidos = anteriores
                for n, (anio, zips) in enumerate(elegidos):
                    lineas = []
                    for m, (url, _) in enumerate(zips):
                        inicio = 0.3 + 0.6 * (n + m / len(zips)) / len(elegidos)
                        lineas += descarga_fega.descargar_gpkg(url, caja_4258,
                                                               avance(inicio, 0.6 / len(elegidos) / len(zips)),
                                                               cancelado)
                    anios[anio] = lineas
                destino = descarga_usos.nombre_libre(carpeta_destino, "CAP_parcels_FEGA", ".gpkg")
                cuentas = descarga_fega.escribir(destino, anios, self.malla, avance(0.9, 0.1), cancelado)
            except descarga_usos.Cancelado:
                self.lbl_estado.setText("Cancelled.")
                return
            except descarga_usos.ErrorDescarga as e:
                self.lbl_estado.setText(f"<span style='color:#a83232'>{e}</span>")
                QtWidgets.QMessageBox.warning(self, "Download the CAP parcels", str(e))
                return
            finally:
                self.trabajando = False
                self.b_crear.setText("Create")
                self.b_fega.setEnabled(True)
                self.barra.hide()
            ids = {}
            for anio in sorted(cuentas):
                capa = QgsVectorLayer(f"{destino}|layername={descarga_fega.CAPA_ANIO.format(anio)}",
                                      f"CAP parcels {anio} (FEGA)", "ogr")
                if capa.isValid():
                    from . import orden_capas
                    orden_capas.anadir_capa(capa, "management")
                    ids[anio] = capa.id()
            self.usar_capas(ids, os.path.basename(destino))

        def cargar_existentes(self):
            """Si el proyecto ya tiene parcelas descargadas del FEGA (de la última descarga), se usan"""
            from . import descarga_fega
            por_fichero = {}
            for capa in capas_poligonos():
                fuente = capa.source()
                m = re.search(r"layername=" + descarga_fega.CAPA_ANIO.format(r"(\d{4})") + r"$", fuente)
                if m and "CAP_parcels_FEGA" in fuente:
                    por_fichero.setdefault(fuente.split("|")[0], {})[int(m.group(1))] = capa.id()
            if por_fichero:
                fichero = max(por_fichero, key=lambda f: os.path.getmtime(f) if os.path.exists(f) else 0)
                self.usar_capas(por_fichero[fichero], os.path.basename(fichero))

        def usar_capas(self, ids, nombre_fichero):
            """Rellena la tabla (oculta) de años con las capas descargadas {año: id de la capa} y lee sus cultivos"""
            from . import descarga_fega
            if not ids:
                return
            self.tabla_anios.setRowCount(0)
            for anio in sorted(ids):
                self.anadir_anio()
                r = self.tabla_anios.rowCount() - 1
                self.tabla_anios.cellWidget(r, 0).setValue(anio)
                combo = self.tabla_anios.cellWidget(r, 1)
                combo.setCurrentIndex(combo.findData(ids[anio]))
                self.columnas_anio(r)
                self.tabla_anios.cellWidget(r, 2).setCurrentText(descarga_fega.CAMPO_CULTIVO)
                self.tabla_anios.cellWidget(r, 3).setCurrentText(descarga_fega.CAMPO_NOMBRE)
            self.actualizar_referencia()
            self.combo_ref.setCurrentText(str(max(ids)))
            self.rellenar_combo_relleno()
            cuentas = {a: QgsProject.instance().mapLayer(i).featureCount() for a, i in ids.items()}
            texto = "<b>Parcels: " + ", ".join(f"{a} ({cuentas[a]:,})" for a in sorted(cuentas)) + \
                f"</b> &mdash; {nombre_fichero}"
            if len(cuentas) == 1:
                texto += "<br><span style='color:#8a5a00'>Only one campaign: the rotation will have one year.</span>"
            self.lbl_parcelas.setText(texto)
            self.lbl_estado.setText("")
            self.leer_cultivos()
            self.lbl_estado.setText(f"{self.lbl_estado.text()} Check the crop types in section 2 and press Create.")

        def capa_fila(self, fila):
            combo = self.tabla_anios.cellWidget(fila, 1)
            return QgsProject.instance().mapLayer(combo.currentData()) if combo.currentData() else None

        def columnas_anio(self, fila):
            capa = self.capa_fila(fila)
            col, col_ref = self.tabla_anios.cellWidget(fila, 2), self.tabla_anios.cellWidget(fila, 3)
            anio = self.tabla_anios.cellWidget(fila, 0).value()
            col.clear()
            col_ref.clear()
            col_ref.addItem("(none)")
            if capa is None:
                return
            nombres = [f.name() for f in capa.fields()]
            col.addItems(nombres)
            col_ref.addItems(nombres)
            #Propuesta: una columna con el año (p. ej. CDL_19, cultivo_2019), o una que parezca de cultivo
            corto = str(anio)[2:]
            elegida = next((n for n in nombres if str(anio) in n), None) or \
                next((n for n in nombres if re.search(r"(^|_)" + corto + r"$", n)), None) or \
                next((n for n in nombres if re.search(r"cultiv|crop|product|uso|culture|gewas", n, re.I)), None)
            if elegida:
                col.setCurrentText(elegida)
            ref = next((n for n in nombres if re.search(r"recinto|parcel|sigpac|ref|id_par|^rec|^id$|_id$", n, re.I)), None)
            if ref:
                col_ref.setCurrentText(ref)

        def filas_anios(self):
            """[(año, capa, columna de cultivo, columna de referencia o None)]"""
            salida = []
            for fila in range(self.tabla_anios.rowCount()):
                capa = self.capa_fila(fila)
                col = self.tabla_anios.cellWidget(fila, 2).currentText()
                ref = self.tabla_anios.cellWidget(fila, 3).currentText()
                if capa is None or not col:
                    continue
                salida.append((self.tabla_anios.cellWidget(fila, 0).value(), capa, col,
                               None if ref == "(none)" else ref))
            return salida

        def actualizar_referencia(self):
            actual = self.combo_ref.currentText()
            anios = sorted({self.tabla_anios.cellWidget(f, 0).value() for f in range(self.tabla_anios.rowCount())})
            self.combo_ref.clear()
            self.combo_ref.addItems([str(a) for a in anios])
            self.combo_ref.setCurrentText(actual if actual in [str(a) for a in anios] else
                                          (str(anios[-1]) if anios else ""))

        #--- relleno
        def rellenar_combo_relleno(self):
            actual = self.combo_relleno.currentData()
            self.combo_relleno.blockSignals(True)
            self.combo_relleno.clear()
            for ident, v in NO_CULTIVOS.items():
                self.combo_relleno.addItem(f"One class: {v[0]}", ("clase", ident))
            elegida = None
            for c in capas_poligonos():
                self.combo_relleno.addItem(f"Layer: {c.name()}", ("capa", c.id()))
                if elegida is None and c.fields().indexOf("WC_code") >= 0:
                    elegida = self.combo_relleno.count() - 1
            datos_ = [self.combo_relleno.itemData(i) for i in range(self.combo_relleno.count())]
            buscar = lambda d: next((i for i, x in enumerate(datos_) if x is not None and tuple(x) == tuple(d)), -1)
            indice = buscar(actual) if actual else -1
            if indice < 0:
                indice = elegida if elegida is not None else buscar(("clase", "PAC_Other"))
            self.combo_relleno.setCurrentIndex(indice)
            self.combo_relleno.blockSignals(False)
            self.columnas_relleno()

        def columnas_relleno(self):
            self.combo_col_relleno.clear()
            datos = self.combo_relleno.currentData()
            if not datos or datos[0] != "capa":
                self.combo_col_relleno.hide()
                return
            capa = QgsProject.instance().mapLayer(datos[1])
            if capa is None:
                return
            self.combo_col_relleno.show()
            nombres = [f.name() for f in capa.fields()]
            self.combo_col_relleno.addItems(nombres)
            if CAMPO_ID in nombres:
                self.combo_col_relleno.setCurrentText(CAMPO_ID)

        #--- lectura de capas
        def transformaciones(self, capa):
            destino = QgsCoordinateReferenceSystem.fromWkt(self.malla["wkt"])
            a_dem = QgsCoordinateTransform(capa.crs(), destino, QgsProject.instance())
            xmin, ymin, xmax, ymax = self.malla["limites"]
            inversa = Qgis.TransformDirection.Reverse if hasattr(Qgis, "TransformDirection") else \
                QgsCoordinateTransform.ReverseTransform
            rect = a_dem.transformBoundingBox(QgsRectangle(xmin, ymin, xmax, ymax), inversa)
            return a_dem, rect

        def leer_capa(self, capa, columnas, con_geometria=True):
            """Elementos de capa en la zona: [(geometría OGR en el SRC del DEM o None, [valores de columnas])]"""
            a_dem, rect = self.transformaciones(capa)
            peticion = QgsFeatureRequest().setFilterRect(rect)
            salida = []

            def valor(f, c):
                if not c:
                    return None
                v = f[c]
                if v is None or (hasattr(v, "isNull") and v.isNull()):
                    return None
                if isinstance(v, float) and v.is_integer():
                    v = int(v)
                return v

            for n, f in enumerate(capa.getFeatures(peticion)):
                if n % 500 == 0:
                    QtWidgets.QApplication.processEvents()
                    if self.cancelar:
                        raise descarga_usos.Cancelado()
                valores = [valor(f, c) for c in columnas]
                if not con_geometria:
                    salida.append((None, valores))
                    continue
                g = f.geometry()
                if g is None or g.isEmpty():
                    continue
                g = g.__class__(g)
                g.transform(a_dem)
                og = ogr.CreateGeometryFromWkb(bytes(g.asWkb()))
                if og is not None:
                    salida.append((og, valores))
            return salida

        def leer_cultivos(self):
            filas = self.filas_anios()
            if not filas:
                QtWidgets.QMessageBox.warning(self, "Management from CAP parcels",
                                              "Download the CAP parcels first (section 1).")
                return
            previa = self.traduccion()
            cuentas = {}
            QtWidgets.QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                for anio, capa, col, _ in filas:
                    for _, (valor,) in self.leer_capa(capa, [col], con_geometria=False):
                        clave = "" if valor is None else str(valor)
                        cuentas[clave] = cuentas.get(clave, 0) + 1
            except descarga_usos.Cancelado:
                return
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()
            if not cuentas:
                QtWidgets.QMessageBox.warning(self, "Management from CAP parcels",
                                              "The layers have no parcels in the area of the DEM. Check that they "
                                              "cover the DEM (and their coordinate reference system).")
                return
            self.tabla_cultivos.setRowCount(0)
            sin_reconocer = 0
            for valor, n in sorted(cuentas.items(), key=lambda x: -x[1]):
                r = self.tabla_cultivos.rowCount()
                self.tabla_cultivos.insertRow(r)
                item = QtWidgets.QTableWidgetItem(valor if valor else "(empty)")
                item.setData(Qt.ItemDataRole.UserRole, valor)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.tabla_cultivos.setItem(r, 0, item)
                item = QtWidgets.QTableWidgetItem(f"{n:,}")
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.tabla_cultivos.setItem(r, 1, item)
                combo = QtWidgets.QComboBox()
                for ident, nombre in tipos():
                    combo.addItem(nombre, ident)
                propuesta = previa.get(valor) or (adivinar_tipo(valor) if valor else IGNORAR)
                if propuesta is None:
                    propuesta = "PAC_Other"
                    sin_reconocer += 1
                    item0 = self.tabla_cultivos.item(r, 0)
                    item0.setForeground(Qt.GlobalColor.darkRed)
                    item0.setToolTip("Not recognised: choose its type")
                combo.setCurrentIndex(max(0, combo.findData(propuesta)))
                self.tabla_cultivos.setCellWidget(r, 2, combo)
            texto = f"{len(cuentas)} different crop values."
            if sin_reconocer:
                texto += (f" <span style='color:#a83232'>{sin_reconocer} not recognised (in red): choose their "
                          "type.</span>")
            self.lbl_estado.setText(texto)

        def traduccion(self):
            salida = {}
            for r in range(self.tabla_cultivos.rowCount()):
                salida[self.tabla_cultivos.item(r, 0).data(Qt.ItemDataRole.UserRole)] = \
                    self.tabla_cultivos.cellWidget(r, 2).currentData()
            return salida

        #--- crear
        def progreso(self, fraccion, texto):
            self.barra.setValue(int(fraccion * 100))
            self.lbl_estado.setText(texto)
            QtWidgets.QApplication.processEvents()

        def crear_o_cancelar(self):
            if self.trabajando:
                self.cancelar = True
                self.lbl_estado.setText("Cancelling...")
                return
            filas = self.filas_anios()
            if not filas:
                QtWidgets.QMessageBox.warning(self, "Management from CAP parcels",
                                              "Download the CAP parcels first (section 1).")
                return
            anios_vistos = [a for a, *_ in filas]
            if len(set(anios_vistos)) != len(anios_vistos):
                QtWidgets.QMessageBox.warning(self, "Management from CAP parcels", "Each year must appear only once.")
                return
            if self.tabla_cultivos.rowCount() == 0:
                self.leer_cultivos()
                if self.tabla_cultivos.rowCount() == 0:
                    return
                QtWidgets.QMessageBox.information(
                    self, "Management from CAP parcels", "Check the translation of the crops in section 2 and press "
                                                         "Create again.")
                return
            traduccion = self.traduccion()
            referencia = int(self.combo_ref.currentText())
            destino = descarga_usos.nombre_libre(carpeta_destino, "management_CAP", ".gpkg")
            self.trabajando, self.cancelar = True, False
            self.b_crear.setText("Cancel")
            self.barra.setValue(0)
            self.barra.show()
            try:
                anios = {}
                for i, (anio, capa, col, ref) in enumerate(filas):
                    self.progreso(0.05 * i / len(filas), f"Reading the parcels of {anio}...")
                    anios[anio] = [(g, v[0], v[1]) for g, v in self.leer_capa(capa, [col, ref])]
                relleno = None
                datos = self.combo_relleno.currentData()
                clase_relleno = "PAC_Other"
                if datos[0] == "capa":
                    capa = QgsProject.instance().mapLayer(datos[1])
                    col = self.combo_col_relleno.currentText()
                    tiene_wc = capa.fields().indexOf("WC_code") >= 0
                    self.progreso(0.05, "Reading the fill layer...")
                    relleno = [(g, v[0], v[1] if tiene_wc else None)
                               for g, v in self.leer_capa(capa, [col, "WC_code" if tiene_wc else None])]
                else:
                    clase_relleno = datos[1]
                informe = construir(anios, referencia, traduccion, self.malla["limites"], self.malla["wkt"], destino,
                                    relleno, clase_relleno, self.chk_por_parcela.isChecked(), progreso=self.progreso,
                                    cancelado=lambda: self.cancelar,
                                    zona=self.cuenca["geometria"] if self.cuenca is not None and
                                    self.chk_cuenca.isChecked() else None)
            except descarga_usos.Cancelado:
                self.lbl_estado.setText("Cancelled.")
                return
            except ErrorPAC as e:
                self.lbl_estado.setText(f"<span style='color:#a83232'>{e}</span>")
                QtWidgets.QMessageBox.warning(self, "Management from CAP parcels", str(e))
                return
            finally:
                self.trabajando = False
                self.b_crear.setText("Create")
                self.barra.hide()
            self.close()
            al_terminar(informe, self.chk_manejo.isChecked())

        #--- cobertura (WorldCover), en segundo plano para no congelar QGIS
        def descargar_usos(self):
            if self.tarea_usos is not None:
                self.tarea_usos.cancel()
                self.lbl_usos.setText("<b>Cancelling...</b>")
                return
            destino = descarga_usos.nombre_libre(carpeta_destino, "land_cover_WorldCover", ".gpkg")
            self.texto_usos = "Starting..."

            def trabajo(tarea, destino):
                def progreso(fraccion, texto):
                    self.texto_usos = texto
                    tarea.setProgress(fraccion * 100)
                return descarga_usos.descargar_usos(ruta_dem, destino, 1.0, progreso, tarea.isCanceled)

            self.tarea_usos = QgsTask.fromFunction("Downloading land cover", trabajo, destino,
                                                   on_finished=self.usos_terminado)
            self.tarea_usos.progressChanged.connect(
                lambda v: self.lbl_usos.setText(f"<b>{self.texto_usos}</b> ({v:.0f} %)"))
            self.b_usos.setText("Cancel the download")
            self.b_crear.setEnabled(False)
            self.lbl_usos.setText(f"<b>{self.texto_usos}</b>")
            QgsApplication.taskManager().addTask(self.tarea_usos)

        def usos_terminado(self, excepcion, informe=None):
            self.tarea_usos = None
            self.b_usos.setText("Download the land cover (WorldCover)")
            self.b_crear.setEnabled(self.valido)
            if isinstance(excepcion, descarga_usos.Cancelado) or (excepcion is None and informe is None):
                self.lbl_usos.setText("<b>Download cancelled.</b>")
                return
            if excepcion is not None:
                mensaje = str(excepcion) if isinstance(excepcion, descarga_usos.ErrorDescarga) else \
                    f"Unexpected error while downloading the land cover: {excepcion}"
                self.lbl_usos.setText(f"<span style='color:#a83232'>{mensaje}</span>")
                return
            capa = anadir_usos(informe) if anadir_usos else None
            if capa is None:
                capa = QgsVectorLayer(f"{informe['destino']}|layername={descarga_usos.CAPA}",
                                      "Land cover (WorldCover)", "ogr")
                if not capa.isValid():
                    self.lbl_usos.setText("<span style='color:#a83232'>QGIS could not open the downloaded land "
                                          "cover.</span>")
                    return
                from . import orden_capas
                orden_capas.anadir_capa(capa, "management")
            self.rellenar_combo_relleno()
            indice = self.combo_relleno.findText(f"Layer: {capa.name()}")
            for i in range(self.combo_relleno.count()):
                datos = self.combo_relleno.itemData(i)
                if datos is not None and tuple(datos) == ("capa", capa.id()):
                    indice = i
            if indice >= 0:
                self.combo_relleno.setCurrentIndex(indice)
            self.lbl_usos.setText(f"<b>Land cover: {os.path.basename(informe['destino'])}</b> &mdash; "
                                  f"{descarga_usos.texto_clases(informe)}")

        def usos_existentes(self):
            """Si el proyecto ya tiene una cobertura descargada (columna WC_code), se dice en el paso 3"""
            for capa in capas_poligonos():
                if capa.fields().indexOf("WC_code") >= 0:
                    self.lbl_usos.setText(f"<b>Land cover: {capa.name()}</b> (already in the project; download "
                                          "again only if the DEM has changed)")
                    return

        def closeEvent(self, evento):
            self.cancelar = True
            if self.tarea_usos is not None:
                self.tarea_usos.cancel()
            super().closeEvent(evento)

    return VentanaPAC()
