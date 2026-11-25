# -*- coding: utf-8 -*-
"""Editor de rotaciones de cultivos: una forma fácil de hacer los calendarios de manejo (Management Schedule) sin
escribir a mano cada evento con su año relativo, mes y día.

- A la izquierda, la biblioteca de cultivos (los de cultivos.py, con su calendario típico precargado) y otros usos
  (barbecho, forraje, pasto, olivar...). Cada cultivo se puede editar (siembra, cosecha, laboreos, abonado,
  rendimiento...) y se pueden crear cultivos nuevos a partir de otro. Lo editado vale para todas las veces que ese
  cultivo aparece en cualquier rotación.
- En el centro, una tabla con una fila por rotación y una columna por año natural (2021, 2022...): se arrastra un
  cultivo a cada año, o se elige en el desplegable de la celda. La rotación dura hasta el último año rellenado y
  luego se repite. Cada rotación se aplica a los Field_ID del mapa de manejo que se elijan.
- Abajo, el esquema de las rotaciones (cuándo está cada cultivo en el campo, laboreos y abonados), que se redibuja
  con cada cambio.

Lo hecho se guarda en el proyecto (Processing_inputs/rotation_editor.json): cada proyecto tiene sus propios
cultivos. "Use as my defaults" guarda la biblioteca en los ajustes de QGIS para los proyectos nuevos.

Al crear los ficheros se usan manejo_pac.eventos_rotacion (encadena los años de la rotación) y
cultivos.filas_cultivos (crop, crop growth, operaciones y abonos), y las filas se unen a las de los ficheros que ya
estén puestos en Processing: las del editor mandan (mismo Field_ID, calendario o cultivo) y el resto se conserva.

La lógica (estado, filas, figura) no usa Qt; la ventana está en crear_ventana.
"""

import copy
import csv
import datetime
import json
import math
import os
import re

from . import cultivos
from . import manejo_pac
from .procesamiento_inputs import (leer_filas_csv, normalizar_id, crop_col, crop_growth_col, manoper_col,
                                   fert_app_col, fert_ref_col, mansched_col, manfield_col, non_crop_col,
                                   run_curve_col, fila_annagnps)

VERSION = 1
FICHERO_ESTADO = "rotation_editor.json"
AJUSTE_BIBLIOTECA = "qannagnps/biblioteca_cultivos"
ANIO = manejo_pac.ANIO
MAX_ANIOS = 15

COLUMNAS = {"manfield": manfield_col, "mansched": mansched_col, "non_crop": non_crop_col,
            "run_curve": run_curve_col, "crop": crop_col, "crop_growth": crop_growth_col, "manoper": manoper_col,
            "fert_app": fert_app_col, "fert_ref": fert_ref_col}
#Columnas que identifican las filas de cada fichero (las mismas que usa manejo_pac para unir)
ID_FICHERO = dict(manejo_pac._CLAVES)
#Ficheros en los que las filas siguientes de un mismo id pueden venir con el id vacío
CONTINUACION = ("mansched", "crop_growth")

#Nombres para el usuario de las operaciones de cultivos.OPERACIONES
NOMBRE_OPERACION = {
    cultivos.CHISEL: "Chisel plow",
    cultivos.GRADA: "Disk harrow",
    cultivos.SEMBRADORA: "Row planter",
    cultivos.SEMBRADORA_CEREAL: "Grain drill",
    cultivos.COSECHA: "Harvest",
}
LABOREOS = (cultivos.CHISEL, cultivos.GRADA)
NOMBRE_ABONO = {cultivos.ABONO_N: "Mineral N", cultivos.ABONO_P: "Mineral P"}
NOMBRE_CURVA_BASE = {"trigo": "Winter cereal (wheat)", "maiz": "Maize", "soja": "Soybean"}
MESES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
         "November", "December"]


class ErrorRotacion(Exception):
    """Algo que el usuario tiene que arreglar antes de crear los ficheros"""


#BIBLIOTECA DE CULTIVOS

def biblioteca_serie():
    """{ident: cultivo} de cultivos.py, con el N de la siembra dentro de cada cultivo"""
    salida = {}
    for c in cultivos.CULTIVOS:
        c = copy.deepcopy(c)
        c["n_siembra"] = cultivos.n_siembra(c)
        salida[c["ident"]] = c
    return salida


def es_de_serie(ident):
    return ident in cultivos.CULTIVO


def _num(v):
    """Número sin decimales si es entero (150, no 150.0, en los ficheros)"""
    v = float(v)
    return int(v) if v.is_integer() else v


def cultivo_a_json(c):
    d = {k: v for k, v in c.items() if k != "eventos"}
    d["eventos"] = [{"mes": m, "dia": dd, "op": op or "", "abono": abono[0] if abono else "",
                     "dosis": abono[1] if abono else 0} for m, dd, op, abono in c["eventos"]]
    return d


def cultivo_de_json(d):
    """Cultivo leído de JSON. Lo que falte (de una versión anterior, o un fichero tocado a mano) se toma del cultivo
    de serie del mismo id o del trigo"""
    base = copy.deepcopy(cultivos.CULTIVO.get(d.get("ident"), cultivos.CULTIVO["CR_Wheat"]))
    base["n_siembra"] = cultivos.n_siembra(base)
    c = dict(base)
    for clave in ("ident", "nombre", "color", "curva", "rendimiento", "residuo_rendimiento", "descomposicion", "cn",
                  "n", "p", "curva_numero", "n_siembra", "op_siembra"):
        if clave in d:
            c[clave] = d[clave]
    for clave in ("siembra", "cosecha", "residuo_cubierta", "kcb", "escala"):
        if clave in d:
            c[clave] = tuple(d[clave])
    if "eventos" in d:
        c["eventos"] = [(int(e["mes"]), int(e["dia"]), e.get("op") or None,
                         (e["abono"], _num(e.get("dosis", 0))) if e.get("abono") else None) for e in d["eventos"]]
    if c["curva"] not in NOMBRE_CURVA_BASE:
        c["curva"] = base["curva"]
    return c


def biblioteca_a_json(biblioteca):
    return {ident: cultivo_a_json(c) for ident, c in biblioteca.items()}


def biblioteca_de_json(datos):
    salida = {}
    for ident, d in (datos or {}).items():
        try:
            d = dict(d, ident=ident)
            salida[ident] = cultivo_de_json(d)
        except (KeyError, TypeError, ValueError):
            continue
    return salida


def otros_usos():
    """[(ident, nombre, color)] de los usos que no son cultivos anuales (manejo_pac.NO_CULTIVOS)"""
    return [(ident, v[0], v[6]) for ident, v in manejo_pac.NO_CULTIVOS.items()]


def ident_libre(nombre, ocupados):
    base = "CR_" + (re.sub(r"[^A-Za-z0-9]+", "_", nombre).strip("_")[:24] or "Crop")
    ident, n = base, 2
    while ident in ocupados:
        ident, n = f"{base}_{n}", n + 1
    return ident


def limpiar_id(texto):
    """Id válido para AnnAGNPS (letras, números, _ y -, hasta 30 caracteres)"""
    return re.sub(r"[^A-Za-z0-9_\-]+", "_", texto.strip()).strip("_")[:30]


def comprobar_cultivo(c):
    """Lista de problemas de un cultivo editado (vacía si vale)"""
    problemas = []
    for clave, texto in (("siembra", "sowing"), ("cosecha", "harvest")):
        mes, dia = c[clave]
        if not _fecha_valida(mes, dia):
            problemas.append(f"The {texto} date {dia}/{mes} does not exist (February has 28 days here).")
    if tuple(c["siembra"]) == tuple(c["cosecha"]):
        problemas.append("Sowing and harvest can't be the same day.")
    if cultivos._dias(tuple(c["siembra"]), tuple(c["cosecha"])) < 30:
        problemas.append("The crop must be at least 30 days in the field (sowing to harvest).")
    ids_abono = {}
    if c.get("n_siembra", 0) > 0:
        ids_abono[("N", c["siembra"][0])] = "the N at sowing"
    for mes, dia, op, abono in c["eventos"]:
        if not _fecha_valida(mes, dia):
            problemas.append(f"The date {dia}/{mes} of an operation does not exist.")
        if not op and not abono:
            problemas.append(f"The event of {dia}/{mes} has no operation and no fertilizer.")
        if abono:
            if abono[1] <= 0:
                problemas.append(f"The fertilization of {dia}/{mes} needs a rate above 0 kg/ha.")
            clave = ("N" if abono[0] == cultivos.ABONO_N else "P", mes)
            if clave in ids_abono:
                problemas.append(f"Two {clave[0]} fertilizations in {MESES[mes - 1]} ({ids_abono[clave]} and "
                                 f"{dia}/{mes}): put them together in one, or in different months.")
            ids_abono[clave] = f"{dia}/{mes}"
    if c["rendimiento"] <= 0:
        problemas.append("The yield must be above 0.")
    return problemas


def _fecha_valida(mes, dia):
    try:
        return 1 <= mes <= 12 and 1 <= dia <= (28 if mes == 2 else 31) and bool(datetime.date(2001, mes, dia))
    except ValueError:
        return False


#ESTADO (lo que se guarda en el proyecto)

def estado_inicial(primer_anio=None, biblioteca_usuario=None):
    biblioteca = biblioteca_serie()
    biblioteca.update(biblioteca_usuario or {})
    return {"version": VERSION, "primer_anio": primer_anio or datetime.date.today().year - 4, "anios": 5,
            "cultivos": biblioteca, "rotaciones": [{"nombre": "ROT_1", "secuencia": [], "campos": []}]}


def cargar_estado(ruta, biblioteca_usuario=None):
    """Estado guardado en ruta, o el inicial si no hay (o no se puede leer)"""
    estado = estado_inicial(biblioteca_usuario=biblioteca_usuario)
    if not ruta or not os.path.isfile(ruta):
        return estado
    try:
        with open(ruta, encoding="utf-8") as f:
            datos = json.load(f)
    except (OSError, ValueError):
        return estado
    estado["primer_anio"] = int(datos.get("primer_anio", estado["primer_anio"]))
    estado["anios"] = max(1, min(MAX_ANIOS, int(datos.get("anios", estado["anios"]))))
    estado["cultivos"].update(biblioteca_de_json(datos.get("cultivos")))
    rotaciones = []
    for r in datos.get("rotaciones", []):
        rotaciones.append({"nombre": str(r.get("nombre", "")), "secuencia": [str(t or "") for t in r.get("secuencia", [])],
                           "campos": [str(x) for x in r.get("campos", [])]})
    if rotaciones:
        estado["rotaciones"] = rotaciones
    return estado


def guardar_estado(ruta, estado):
    datos = {"version": VERSION, "primer_anio": estado["primer_anio"], "anios": estado["anios"],
             "cultivos": biblioteca_a_json(estado["cultivos"]), "rotaciones": estado["rotaciones"]}
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    temporal = ruta + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(datos, f, indent=1, ensure_ascii=False)
    os.replace(temporal, ruta)


def nombre_tipo(ident, biblioteca):
    if ident in biblioteca:
        return biblioteca[ident]["nombre"]
    if ident in manejo_pac.NO_CULTIVOS:
        return manejo_pac.NO_CULTIVOS[ident][0]
    return ident


def nombre_corto(ident, biblioteca):
    """"Wheat and other cereals" -> "Wheat", para el esquema"""
    return nombre_tipo(ident, biblioteca).split(" and ")[0].split(",")[0].split(":")[0]


def color_tipo(ident, biblioteca):
    if ident in biblioteca:
        return biblioteca[ident]["color"]
    if ident in manejo_pac.NO_CULTIVOS:
        return manejo_pac.NO_CULTIVOS[ident][6]
    return "#cccccc"


def secuencia(rotacion):
    """Años de la rotación: las celdas rellenas desde el primer año. ErrorRotacion si hay un año vacío en medio"""
    seq = list(rotacion["secuencia"])
    while seq and not seq[-1]:
        seq.pop()
    if any(not t for t in seq):
        vacio = seq.index("")
        raise ErrorRotacion(f"Rotation {rotacion['nombre']}: year {vacio + 1} is empty but later years are not. Fill "
                            "it (e.g. with Fallow) or remove the later years.")
    return seq


def tipos_desconocidos(seq, biblioteca):
    return [t for t in seq if t not in biblioteca and t not in manejo_pac.NO_CULTIVOS]


#FILAS DE ANNAGNPS

def filas_editor(estado):
    """Filas de AnnAGNPS de las rotaciones: {clave: [filas]}. ErrorRotacion si algo no vale"""
    vacia = cultivos._vacia
    biblioteca = estado["cultivos"]
    filas = {k: [] for k in COLUMNAS}
    nombres, campos_vistos = set(), {}
    usados, no_cultivos, curvas = [], [], []
    for rot in estado["rotaciones"]:
        nombre = rot["nombre"]
        if not nombre:
            raise ErrorRotacion("Every rotation needs a name (it is its Mgmt_Schd_ID).")
        if nombre in nombres:
            raise ErrorRotacion(f"There are two rotations called {nombre}.")
        nombres.add(nombre)
        seq = secuencia(rot)
        if not seq:
            if rot["campos"]:
                raise ErrorRotacion(f"Rotation {nombre} is used by fields but has no crops.")
            continue
        malos = tipos_desconocidos(seq, biblioteca)
        if malos:
            raise ErrorRotacion(f"Rotation {nombre} uses crops that are not in the library: {', '.join(malos)}.")
        for campo in rot["campos"]:
            if campo in campos_vistos:
                raise ErrorRotacion(f"Field {campo} is in two rotations ({campos_vistos[campo]} and {nombre}).")
            campos_vistos[campo] = nombre
        if any(t in biblioteca for t in seq):
            for mes, dia, anio_rot, crop, curva, abono, op in manejo_pac.eventos_rotacion(seq, biblioteca):
                filas["mansched"].append(vacia(mansched_col, **{
                    "Mgmt_Schd_ID": nombre, "Event_Month": mes, "Event_Day": dia, "Event_Year": anio_rot,
                    "New_Crop_ID": crop, "Curve_Number_ID": curva, "Fertilizer_Application_ID": abono,
                    "Mgmt_Operation_ID": op, "Input_Units_Code": 1}))
            for t in seq:
                if t in biblioteca and t not in usados:
                    usados.append(t)
                curva = biblioteca[t]["curva_numero"] if t in biblioteca else manejo_pac.NO_CULTIVOS[t][2]
                if curva not in curvas:
                    curvas.append(curva)
            for campo in rot["campos"]:
                filas["manfield"].append(vacia(manfield_col, Field_ID=campo, Landuse_Type_ID="Cropland",
                                               Mgmt_Schd_ID=nombre,
                                               Greg_Yr_for_1st_Yr_of_Rotation=estado["primer_anio"],
                                               Input_Units_Code=1))
        else:
            #Sin cultivos: el uso más frecuente de los años, todo el tiempo
            tipo = max(set(seq), key=lambda t: (seq.count(t), -seq.index(t)))
            if tipo not in no_cultivos:
                no_cultivos.append(tipo)
            filas["mansched"].append(vacia(mansched_col, **{
                "Mgmt_Schd_ID": nombre, "New_Non-Crop_ID": tipo, "Curve_Number_ID": manejo_pac.NO_CULTIVOS[tipo][2],
                "Input_Units_Code": 1}))
            for campo in rot["campos"]:
                filas["manfield"].append(vacia(manfield_col, Field_ID=campo,
                                               Landuse_Type_ID=manejo_pac.NO_CULTIVOS[tipo][1], Mgmt_Schd_ID=nombre,
                                               Input_Units_Code=1))
    for tipo in no_cultivos:
        nombre, _, curva, c_usle, cubierta, altura, _ = manejo_pac.NO_CULTIVOS[tipo]
        filas["non_crop"].append(vacia(non_crop_col, **{
            "Non-Crop_ID": tipo, "Non-Crop_Description": f"Rotation editor: {nombre}",
            "Annual_Cover_Ratio": f"{cubierta:g}", "Annual_Rain_Fall_Height": f"{altura:g}",
            "USLE_C-Fctr": f"{c_usle:g}", "Input_Units_Code": 1}))
        if curva not in curvas:
            curvas.append(curva)
    numeros = dict(manejo_pac.NUMEROS_CURVA)
    numeros.update(cultivos.NUMEROS_CURVA)
    for curva in curvas:
        fila = dict.fromkeys(run_curve_col, "")
        fila.update(dict(zip(run_curve_col, [curva] + [str(v) for v in numeros[curva]])))
        filas["run_curve"].append(fila)
    if usados:
        extra = cultivos.filas_cultivos(usados, biblioteca)
        for clave in ("crop", "crop_growth", "manoper", "fert_app", "fert_ref"):
            filas[clave] = extra[clave]
    return filas


def leer_base(ruta, clave):
    """Filas (dict) de un fichero de manejo que ya está puesto en Processing, con el id relleno en las filas que lo
    dejan vacío por ser continuación del anterior. [] si no hay o no se puede leer"""
    if not ruta or not os.path.isfile(ruta):
        return []
    leido = leer_filas_csv(ruta)
    if not leido or not leido[0]:
        return []
    cabecera, datos = leido
    id_col = ID_FICHERO.get(clave)
    filas, actual = [], ""
    for d in datos:
        fila = {c: (d[i].strip() if i < len(d) else "") for i, c in enumerate(cabecera) if c}
        if clave in CONTINUACION and id_col in fila:
            if normalizar_id(fila[id_col]):
                actual = fila[id_col]
            else:
                fila[id_col] = actual
        filas.append(fila)
    return filas


def unir(editor, base):
    """Filas del editor más las de base cuyos ids no están en el editor (lo del editor manda)"""
    salida = {}
    #Management field: de un campo que ya estaba solo cambian el uso, el calendario y el año de inicio; lo demás
    #(pedregosidad, rugosidad, terrazas, dren enterrado...) se conserva, con sus unidades (Input_Units_Code)
    previas = {normalizar_id(f.get("Field_ID", "")): f for f in base.get("manfield", [])}
    for clave in COLUMNAS:
        id_col = ID_FICHERO[clave]
        nuevas = list(editor.get(clave, []))
        if clave == "manfield":
            nuevas = [dict(previas[normalizar_id(f["Field_ID"])],
                           **{c: f[c] for c in ("Field_ID", "Landuse_Type_ID", "Mgmt_Schd_ID",
                                                "Greg_Yr_for_1st_Yr_of_Rotation")})
                      if normalizar_id(f["Field_ID"]) in previas else f for f in nuevas]
        ids = {normalizar_id(f.get(id_col, "")) for f in nuevas}
        nuevas += [f for f in base.get(clave, []) if normalizar_id(f.get(id_col, "")) not in ids]
        salida[clave] = nuevas
    return salida


def escribir(carpeta, filas):
    """Escribe <clave>_rotations.csv en carpeta. {clave: ruta} (solo los que tienen filas)"""
    os.makedirs(carpeta, exist_ok=True)
    rutas = {}
    for clave, lista in filas.items():
        if not lista:
            continue
        columnas = list(COLUMNAS[clave])
        for f in lista:
            columnas += [c for c in f if c not in columnas]
        ruta = os.path.join(carpeta, f"{clave}_rotations.csv")
        temporal = ruta + ".tmp"
        with open(temporal, "w", newline="", encoding="utf8") as f:
            escritor = csv.DictWriter(f, fieldnames=columnas, extrasaction="ignore", restval="")
            escritor.writeheader()
            #Sin comas dentro de los valores (p. ej. en el nombre de una rotación): AnnAGNPS no entiende las comillas
            escritor.writerows(fila_annagnps(fila) for fila in lista)
        os.replace(temporal, ruta)
        rutas[clave] = ruta
    return rutas


#ESQUEMA

def periodos(seq, biblioteca):
    """Eventos y periodos de una rotación, en días desde el 1 de enero de su primer año: ([(inicio, fin, tipo,
    es_cultivo)], [(día, clase)]) con clase sow, harv, till u fert"""
    n = len(seq)
    total = n * ANIO
    tramos, marcas = [], []
    for k, t in enumerate(seq):
        if t not in biblioteca:
            tramos.append((k * ANIO, (k + 1) * ANIO, t, False))
    if not any(t in biblioteca for t in seq):
        return tramos, marcas
    eventos = []
    for mes, dia, anio_rot, crop, _, abono, op in manejo_pac.eventos_rotacion(seq, biblioteca):
        eventos.append(((anio_rot - 1) * ANIO + manejo_pac._doy(mes, dia), crop, abono, op))
    eventos.sort(key=lambda e: e[0])
    cosechas = [e[0] for e in eventos if e[3] == cultivos.COSECHA]
    for dia, crop, abono, op in eventos:
        if crop:
            despues = [c for c in cosechas if c > dia]
            fin = despues[0] if despues else (cosechas[0] + total if cosechas else dia + 120)
            tramos.append((dia, fin, crop, True))
            marcas.append((dia, "sow"))
        if op == cultivos.COSECHA:
            marcas.append((dia, "harv"))
        elif op in LABOREOS:
            marcas.append((dia, "till"))
        if abono:
            marcas.append((dia, "fert"))
    return tramos, marcas


MARCAS_ESQUEMA = {"sow": ("^", "#2b8a3e", "Sowing"), "harv": ("X", "#7a4b12", "Harvest"),
                  "till": ("v", "#4a4f55", "Tillage"), "fert": ("o", "#2f6db5", "Fertilizer")}


def dibujar(figura, estado, seleccionada=None):
    """Dibuja en figura (matplotlib) las rotaciones a lo largo de los años mostrados, repitiéndose. Devuelve el
    número de filas dibujadas"""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    figura.clear()
    biblioteca = estado["cultivos"]
    G = estado["anios"]
    total = G * ANIO
    eje = figura.add_subplot(111)
    rotaciones = estado["rotaciones"]
    usados = []
    #Márgenes en pulgadas según el texto (rótulos de las rotaciones a la izquierda, leyenda a la derecha): con
    #fracciones fijas los nombres largos se cortaban y, en una ventana estrecha, la leyenda tapaba los años
    ancho_in = max(figura.get_size_inches()[0], 3.0)
    largo_rotulo = max([len(r["nombre"]) for r in rotaciones] + [len("2-year · 40 fields")])
    tipos = {t for r in rotaciones for t in r["secuencia"] if t}
    largo_leyenda = max([len(nombre_corto(t, biblioteca)) for t in tipos] + [len("Fertilizer")])
    izquierda = min(0.4, (largo_rotulo * 0.062 + 0.2) / ancho_in)
    derecha = max(izquierda + 0.25, 1 - (largo_leyenda * 0.058 + 0.5) / ancho_in)
    dias_por_letra = total / (ancho_in * (derecha - izquierda)) * 0.058
    puntos = {k: ([], []) for k in MARCAS_ESQUEMA}
    etiquetas = []
    for i, rot in enumerate(rotaciones):
        y = len(rotaciones) - 1 - i
        if i == seleccionada:
            eje.axhspan(y - 0.45, y + 0.45, color="#e7f0fb", zorder=0)
        eje.plot([0, total], [y, y], color="#d5dbe1", linewidth=1, zorder=1)
        try:
            seq = secuencia(rot)
        except ErrorRotacion:
            etiquetas.append(f"{rot['nombre']}\n(empty year in between)")
            continue
        if tipos_desconocidos(seq, biblioteca):
            etiquetas.append(f"{rot['nombre']}\n(unknown crop)")
            continue
        if not seq:
            etiquetas.append(f"{rot['nombre']}\n(no crops yet)")
            continue
        n = len(seq)
        campos = len(rot["campos"])
        etiquetas.append(f"{rot['nombre']}\n{n}-year · {campos} field{'s' if campos != 1 else ''}")
        tramos, marcas = periodos(seq, biblioteca)
        ciclo = n * ANIO
        for rep in range(-1, math.ceil(G / n) + 1):
            desfase = rep * ciclo
            for inicio, fin, tipo, es_cultivo in tramos:
                a, b = max(inicio + desfase, 0), min(fin + desfase, total)
                if b - a < 1:
                    continue
                if tipo not in usados:
                    usados.append(tipo)
                eje.barh(y, b - a, left=a, height=0.42 if es_cultivo else 0.3, color=color_tipo(tipo, biblioteca),
                         alpha=0.9 if es_cultivo else 0.5, hatch=None if es_cultivo else "//", edgecolor="white",
                         linewidth=0.8, zorder=3 if es_cultivo else 2)
                #Nombre dentro de la barra: entero si cabe, recortado si caben al menos 3 letras
                nombre = nombre_corto(tipo, biblioteca)
                caben = int((b - a) / dias_por_letra) - 1
                if caben < len(nombre):
                    nombre = nombre[:caben - 1] + "…" if caben >= 4 else ""
                if nombre:
                    eje.text((a + b) / 2, y, nombre, ha="center", va="center", fontsize=7.5, color="#1f2a33",
                             zorder=6, clip_on=True)
            for dia, clase in marcas:
                x = dia + desfase
                if 0 <= x <= total:
                    puntos[clase][0].append(x)
                    puntos[clase][1].append(y + (0.32 if clase in ("till", "fert") else -0.32))
            #Dónde vuelve a empezar (en las de un año sería cada año: no aporta)
            if n > 1 and 0 < desfase < total:
                eje.plot([desfase, desfase], [y - 0.42, y + 0.42], color="#495057", linewidth=1.1, linestyle=":",
                         zorder=5)
                eje.text(desfase + 4, y - 0.47, "repeats", fontsize=6.5, color="#495057", va="top", zorder=6)
    for clase, (marcador, color, _) in MARCAS_ESQUEMA.items():
        if puntos[clase][0]:
            eje.scatter(puntos[clase][0], puntos[clase][1], marker=marcador, s=26, color=color, zorder=7,
                        edgecolors="white", linewidths=0.5)
    eje.set_yticks(range(len(rotaciones)))
    eje.set_yticklabels(list(reversed(etiquetas)), fontsize=8)
    for k, etiqueta in enumerate(reversed(eje.get_yticklabels())):
        if k == seleccionada:
            etiqueta.set_fontweight("bold")
    eje.set_ylim(-0.75, len(rotaciones) - 0.35)
    eje.set_xlim(0, total)
    eje.set_xticks([a * ANIO + ANIO / 2 for a in range(G)])
    eje.set_xticklabels([str(estado["primer_anio"] + a) for a in range(G)], fontsize=8.5)
    eje.tick_params(axis="x", length=0)
    inicio_mes = [(datetime.date(2001, m, 1) - datetime.date(2001, 1, 1)).days for m in range(1, 13)]
    eje.set_xticks([a * ANIO + d for a in range(G) for d in inicio_mes], minor=True)
    eje.tick_params(axis="x", which="minor", length=3, color="#adb5bd")
    for a in range(G + 1):
        eje.axvline(a * ANIO, color="#8a96a3", linewidth=0.8, zorder=0)
    for lado in ("top", "right", "left"):
        eje.spines[lado].set_visible(False)
    eje.tick_params(axis="y", length=0)
    leyenda = [Patch(facecolor=color_tipo(t, biblioteca), label=nombre_corto(t, biblioteca),
                     hatch=None if t in biblioteca else "//", alpha=0.9 if t in biblioteca else 0.5) for t in usados]
    leyenda += [Line2D([], [], marker=m, color="white", markerfacecolor=c, markeredgecolor=c, markersize=6, label=t)
                for m, c, t in MARCAS_ESQUEMA.values()]
    eje.legend(handles=leyenda, loc="upper left", bbox_to_anchor=(1.005, 1.0), fontsize=7.5, frameon=False)
    alto_in = max(figura.get_size_inches()[1], 1.5)
    figura.subplots_adjust(left=izquierda, right=derecha, top=1 - 0.12 / alto_in, bottom=0.42 / alto_in)
    return len(rotaciones)


def describir(rot, estado):
    """Texto de una rotación para la línea de ayuda bajo la tabla"""
    biblioteca = estado["cultivos"]
    try:
        seq = secuencia(rot)
    except ErrorRotacion as e:
        return str(e)
    if not seq:
        return (f"<b>{rot['nombre']}</b>: drag a crop from the library to the first year, or double-click a cell to "
                "choose it.")
    anio = estado["primer_anio"]
    pasos = " → ".join(f"{nombre_tipo(t, biblioteca)} ({anio + k})" for k, t in enumerate(seq))
    texto = f"<b>{rot['nombre']}</b>: {pasos}, then it repeats from {anio + len(seq)}."
    campos = rot["campos"]
    if campos:
        lista = ", ".join(campos[:6]) + (f" and {len(campos) - 6} more" if len(campos) > 6 else "")
        texto += f" Used by {len(campos)} field{'s' if len(campos) != 1 else ''}: {lista}."
    else:
        texto += " Not used by any field yet (double-click the Fields cell)."
    invierno = [t for t in seq if t in biblioteca and
                manejo_pac._doy(*biblioteca[t]["siembra"]) > manejo_pac._doy(*biblioteca[t]["cosecha"])]
    if invierno:
        texto += (f" {nombre_tipo(invierno[0], biblioteca)} is a winter crop: it is sown in the autumn of the year "
                  "before its harvest.")
    return texto


#VENTANA

def crear_ventana(padre, estilo, ruta_estado, campos_mapa, rutas_base, carpeta_salida, al_terminar, aviso_mapa=""):
    """Ventana del editor de rotaciones. campos_mapa: Field_ID del mapa de manejo. rutas_base: {clave: ruta} de los
    ficheros de manejo puestos en Processing (se unen a lo del editor). al_terminar(rutas, texto)"""
    from qgis.PyQt import QtWidgets, QtGui
    from qgis.PyQt.QtCore import Qt, QSettings, QMimeData, QSize, QTimer
    try:
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as Lienzo
    except ImportError:
        from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as Lienzo
    from matplotlib.figure import Figure

    ROL = Qt.ItemDataRole.UserRole
    MIME = "application/x-qannagnps-crop"
    gris = "color: #55606b;"

    def leer_biblioteca_usuario():
        try:
            texto = QSettings().value(AJUSTE_BIBLIOTECA, "")
            return biblioteca_de_json(json.loads(texto)) if texto else {}
        except (TypeError, ValueError):
            return {}

    def color_texto(color):
        c = QtGui.QColor(color)
        return "#ffffff" if (0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()) < 140 else "#1f2a33"

    def icono(color):
        mapa = QtGui.QPixmap(14, 14)
        mapa.fill(QtGui.QColor(color))
        return QtGui.QIcon(mapa)

    def posicion_evento(evento):
        return evento.position().toPoint() if hasattr(evento, "position") else evento.pos()

    class LienzoEsquema(Lienzo):
        """Lienzo del esquema que se redibuja al cambiar de tamaño (los márgenes dependen del ancho)"""
        def __init__(self, figura, al_cambiar):
            super().__init__(figura)
            self.al_cambiar = al_cambiar
            self.temporizador = QTimer()
            self.temporizador.setSingleShot(True)
            self.temporizador.setInterval(120)
            self.temporizador.timeout.connect(self.al_cambiar)

        def resizeEvent(self, evento):
            super().resizeEvent(evento)
            self.temporizador.start()

    class ListaCultivos(QtWidgets.QListWidget):
        """Biblioteca: se arrastran los elementos (su ident) a la tabla"""
        def mimeTypes(self):
            return [MIME]

        def mimeData(self, elementos):
            datos = QMimeData()
            if elementos and elementos[0].data(ROL):
                datos.setData(MIME, elementos[0].data(ROL).encode("utf-8"))
            return datos

    class TablaRotaciones(QtWidgets.QTableWidget):
        """Acepta cultivos soltados en las celdas de los años; Supr vacía las celdas elegidas"""
        def __init__(self, ventana):
            super().__init__()
            self.ventana = ventana
            self.setAcceptDrops(True)
            self.viewport().setAcceptDrops(True)
            self.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.DropOnly)

        def _celda(self, evento):
            if not evento.mimeData().hasFormat(MIME):
                return None
            indice = self.indexAt(posicion_evento(evento))
            if not indice.isValid() or not self.ventana.es_columna_anio(indice.column()):
                return None
            return indice

        def dragEnterEvent(self, evento):
            if evento.mimeData().hasFormat(MIME):
                evento.acceptProposedAction()
            else:
                evento.ignore()

        def dragMoveEvent(self, evento):
            indice = self._celda(evento)
            if indice is None:
                evento.ignore()
                return
            self.setCurrentCell(indice.row(), indice.column())
            evento.acceptProposedAction()

        def dropEvent(self, evento):
            indice = self._celda(evento)
            if indice is None:
                evento.ignore()
                return
            ident = bytes(evento.mimeData().data(MIME)).decode("utf-8")
            evento.acceptProposedAction()
            fila, k = indice.row(), indice.column() - 1
            QTimer.singleShot(0, lambda: self.ventana.poner_tipo(fila, k, ident))

        def keyPressEvent(self, evento):
            if evento.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and \
                    self.state() != QtWidgets.QAbstractItemView.State.EditingState:
                celdas = [(i.row(), i.column()) for i in self.selectedIndexes() if self.ventana.es_columna_anio(i.column())]
                if celdas:
                    self.ventana.vaciar(celdas)
                    return
            super().keyPressEvent(evento)

    class DelegadoAnio(QtWidgets.QStyledItemDelegate):
        """Desplegable de cultivos al editar una celda de año"""
        def __init__(self, ventana):
            super().__init__(ventana)
            self.ventana = ventana

        def paint(self, pintor, opcion, indice):
            #La celda elegida conserva el color de su cultivo (el azul de la selección lo tapaba) y lleva un borde
            elegida = bool(opcion.state & QtWidgets.QStyle.StateFlag.State_Selected)
            opcion = QtWidgets.QStyleOptionViewItem(opcion)
            opcion.state &= ~QtWidgets.QStyle.StateFlag.State_Selected
            super().paint(pintor, opcion, indice)
            if elegida:
                pintor.save()
                pintor.setPen(QtGui.QPen(QtGui.QColor("#1c5fa8"), 2))
                pintor.drawRect(opcion.rect.adjusted(1, 1, -1, -1))
                pintor.restore()

        def createEditor(self, padre_editor, opcion, indice):
            combo = QtWidgets.QComboBox(padre_editor)
            combo.addItem("(empty)", "")
            for ident, nombre, color in self.ventana.tipos_lista():
                combo.addItem(icono(color), nombre, ident)
            combo.activated.connect(lambda _=None, c=combo: (self.commitData.emit(c), self.closeEditor.emit(c)))
            return combo

        def setEditorData(self, combo, indice):
            i = combo.findData(indice.data(ROL) or "")
            combo.setCurrentIndex(max(i, 0))
            combo.showPopup()

        def setModelData(self, combo, modelo, indice):
            #Después de cerrar el editor: poner_tipo rehace la tabla
            fila, k, ident = indice.row(), indice.column() - 1, combo.currentData() or ""
            QTimer.singleShot(0, lambda: self.ventana.poner_tipo(fila, k, ident))

    class EditorCultivo(QtWidgets.QDialog):
        """Propiedades de un cultivo: fechas, laboreos y abonado, rendimiento..."""
        def __init__(self, ventana, cultivo, nuevo=False):
            super().__init__(ventana)
            self.setWindowTitle("New crop" if nuevo else f"Crop: {cultivo['nombre']}")
            self.setStyleSheet(estilo)
            self.setMinimumWidth(640)
            self.c = copy.deepcopy(cultivo)
            self.nuevo = nuevo
            self.ventana = ventana
            caja = QtWidgets.QVBoxLayout(self)
            ayuda = QtWidgets.QLabel(
                "These values are used every time this crop is in a rotation. Sowing and harvest are added by "
                "themselves; below go the other operations of its year. If the sowing date is later than the harvest "
                "date, it is a winter crop, sown in the autumn before.")
            ayuda.setWordWrap(True)
            ayuda.setStyleSheet(gris)
            caja.addWidget(ayuda)
            formulario = QtWidgets.QFormLayout()
            caja.addLayout(formulario)
            fila = QtWidgets.QHBoxLayout()
            self.nombre = QtWidgets.QLineEdit(self.c["nombre"])
            self.boton_color = QtWidgets.QPushButton()
            self.boton_color.setFixedWidth(46)
            self.boton_color.clicked.connect(self.elegir_color)
            self.pintar_color()
            fila.addWidget(self.nombre, 1)
            fila.addWidget(self.boton_color)
            formulario.addRow("Name", fila)
            self.ident = QtWidgets.QLabel(self.c["ident"] if not nuevo else "(set from the name)")
            self.ident.setStyleSheet(gris)
            formulario.addRow("Crop_ID", self.ident)
            if nuevo:
                self.nombre.textChanged.connect(lambda t: self.ident.setText(
                    ident_libre(t, set(ventana.estado["cultivos"]) | set(manejo_pac.NO_CULTIVOS))))
                self.nombre.selectAll()
            self.siembra = self.fecha(self.c["siembra"])
            self.cosecha = self.fecha(self.c["cosecha"])
            formulario.addRow("Sowing", self.siembra[0])
            formulario.addRow("Harvest", self.cosecha[0])
            self.op_siembra = QtWidgets.QComboBox()
            for op in (cultivos.SEMBRADORA_CEREAL, cultivos.SEMBRADORA):
                self.op_siembra.addItem(NOMBRE_OPERACION[op], op)
            self.op_siembra.setCurrentIndex(max(0, self.op_siembra.findData(cultivos.op_siembra(self.c))))
            formulario.addRow("Sown with", self.op_siembra)
            self.n_siembra = self.numero(cultivos.n_siembra(self.c), 0, 1000, 0, " kg N/ha")
            formulario.addRow("N at sowing", self.n_siembra)
            self.rendimiento = self.numero(self.c["rendimiento"], 1, 200000, 0, " kg/ha")
            formulario.addRow("Yield", self.rendimiento)
            self.residuo = self.numero(self.c["residuo_rendimiento"], 0, 10, 2, "")
            self.residuo.setToolTip("Residue mass / harvested mass")
            formulario.addRow("Residue / yield ratio", self.residuo)
            self.n = self.numero(self.c["n"], 0, 1, 4, " kg N per kg harvested")
            self.p = self.numero(self.c["p"], 0, 1, 4, " kg P per kg harvested")
            formulario.addRow("N uptake", self.n)
            formulario.addRow("P uptake", self.p)
            self.curva = QtWidgets.QComboBox()
            for clave, texto in NOMBRE_CURVA_BASE.items():
                self.curva.addItem(texto, clave)
            self.curva.setCurrentIndex(max(0, self.curva.findData(self.c["curva"])))
            self.curva.setToolTip("Shape of the root mass, canopy cover and height curves, stretched to the days from "
                                  "sowing to harvest")
            formulario.addRow("Growth like", self.curva)
            self.cn = QtWidgets.QComboBox()
            for clave in cultivos.NUMEROS_CURVA:
                self.cn.addItem(f"{clave.replace('_', ' ')}  {cultivos.NUMEROS_CURVA[clave]}", clave)
            self.cn.setCurrentIndex(max(0, self.cn.findData(self.c["curva_numero"])))
            formulario.addRow("Curve number (A, B, C, D)", self.cn)
            titulo = QtWidgets.QLabel("<b>Other operations and fertilizations of the year</b>")
            caja.addWidget(titulo)
            self.tabla = QtWidgets.QTableWidget(0, 6)
            self.tabla.setHorizontalHeaderLabels(["Month", "Day", "Operation", "Fertilizer", "Rate (kg/ha)", ""])
            self.tabla.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
            self.tabla.horizontalHeader().setSectionResizeMode(5, QtWidgets.QHeaderView.ResizeMode.Fixed)
            self.tabla.setColumnWidth(5, 34)
            self.tabla.verticalHeader().setVisible(False)
            self.tabla.setMinimumHeight(170)
            caja.addWidget(self.tabla, 1)
            for evento in sorted(self.c["eventos"], key=lambda e: (e[0], e[1])):
                self.anadir_evento(evento)
            botones_ev = QtWidgets.QHBoxLayout()
            anadir = QtWidgets.QPushButton("+ Add an operation or fertilization")
            anadir.clicked.connect(lambda: self.anadir_evento((4, 1, cultivos.GRADA, None)))
            botones_ev.addWidget(anadir)
            botones_ev.addStretch(1)
            caja.addLayout(botones_ev)
            self.error = QtWidgets.QLabel()
            self.error.setWordWrap(True)
            self.error.setStyleSheet("color: #a83232;")
            self.error.hide()
            caja.addWidget(self.error)
            botones = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok |
                                                 QtWidgets.QDialogButtonBox.StandardButton.Cancel)
            if not nuevo and es_de_serie(self.c["ident"]):
                restaurar = botones.addButton("Restore default", QtWidgets.QDialogButtonBox.ButtonRole.ResetRole)
                restaurar.clicked.connect(self.restaurar)
            botones.accepted.connect(self.aceptar)
            botones.rejected.connect(self.reject)
            caja.addWidget(botones)

        def numero(self, valor, minimo, maximo, decimales, sufijo):
            caja = QtWidgets.QDoubleSpinBox()
            caja.setRange(minimo, maximo)
            caja.setDecimals(decimales)
            caja.setSuffix(sufijo)
            caja.setValue(float(valor))
            return caja

        def fecha(self, valor):
            contenedor = QtWidgets.QWidget()
            fila = QtWidgets.QHBoxLayout(contenedor)
            fila.setContentsMargins(0, 0, 0, 0)
            mes = QtWidgets.QComboBox()
            mes.addItems(MESES)
            mes.setCurrentIndex(int(valor[0]) - 1)
            dia = QtWidgets.QSpinBox()
            dia.setRange(1, 31)
            dia.setValue(int(valor[1]))
            mes.currentIndexChanged.connect(lambda i, d=dia: d.setMaximum(28 if i == 1 else
                                                                          (30 if i in (3, 5, 8, 10) else 31)))
            dia.setMaximum(28 if mes.currentIndex() == 1 else (30 if mes.currentIndex() in (3, 5, 8, 10) else 31))
            fila.addWidget(dia)
            fila.addWidget(mes)
            fila.addStretch(1)
            return contenedor, mes, dia

        def pintar_color(self):
            self.boton_color.setStyleSheet(f"background: {self.c['color']}; border: 1px solid #8a96a3; "
                                           "border-radius: 4px; min-height: 20px;")

        def elegir_color(self):
            color = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.c["color"]), self, "Crop color")
            if color.isValid():
                self.c["color"] = color.name()
                self.pintar_color()

        def anadir_evento(self, evento):
            mes, dia, op, abono = evento
            fila = self.tabla.rowCount()
            self.tabla.insertRow(fila)
            c_mes = QtWidgets.QComboBox()
            c_mes.addItems([m[:3] for m in MESES])
            c_mes.setCurrentIndex(int(mes) - 1)
            c_dia = QtWidgets.QSpinBox()
            c_dia.setRange(1, 31)
            c_dia.setValue(int(dia))
            c_op = QtWidgets.QComboBox()
            c_op.addItem("(none)", "")
            for clave in LABOREOS:
                c_op.addItem(NOMBRE_OPERACION[clave], clave)
            c_op.setCurrentIndex(max(0, c_op.findData(op or "")))
            c_abono = QtWidgets.QComboBox()
            c_abono.addItem("(none)", "")
            for clave, texto in NOMBRE_ABONO.items():
                c_abono.addItem(texto, clave)
            c_abono.setCurrentIndex(max(0, c_abono.findData(abono[0] if abono else "")))
            c_dosis = QtWidgets.QDoubleSpinBox()
            c_dosis.setRange(0, 2000)
            c_dosis.setDecimals(0)
            c_dosis.setValue(float(abono[1]) if abono else 0)
            c_dosis.setEnabled(bool(abono))
            c_abono.currentIndexChanged.connect(lambda _=None, a=c_abono, d=c_dosis: d.setEnabled(bool(a.currentData())))
            quitar = QtWidgets.QToolButton()
            quitar.setText("✕")
            quitar.setToolTip("Remove this row")
            quitar.setAutoRaise(True)
            quitar.clicked.connect(lambda _=None, b=quitar: self.quitar_evento(b))
            for col, w in enumerate((c_mes, c_dia, c_op, c_abono, c_dosis, quitar)):
                self.tabla.setCellWidget(fila, col, w)

        def quitar_evento(self, boton):
            for fila in range(self.tabla.rowCount()):
                if self.tabla.cellWidget(fila, 5) is boton:
                    self.tabla.removeRow(fila)
                    return

        def leer(self):
            c = self.c
            c["nombre"] = self.nombre.text().strip() or c["nombre"]
            if self.nuevo:
                c["ident"] = ident_libre(c["nombre"], set(self.ventana.estado["cultivos"]) | set(manejo_pac.NO_CULTIVOS))
            c["siembra"] = (self.siembra[1].currentIndex() + 1, self.siembra[2].value())
            c["cosecha"] = (self.cosecha[1].currentIndex() + 1, self.cosecha[2].value())
            c["op_siembra"] = self.op_siembra.currentData()
            c["n_siembra"] = _num(self.n_siembra.value())
            c["rendimiento"] = _num(self.rendimiento.value())
            c["residuo_rendimiento"] = _num(self.residuo.value())
            c["n"] = _num(self.n.value())
            c["p"] = _num(self.p.value())
            c["curva"] = self.curva.currentData()
            c["curva_numero"] = self.cn.currentData()
            eventos = []
            for fila in range(self.tabla.rowCount()):
                w = [self.tabla.cellWidget(fila, col) for col in range(5)]
                abono = (w[3].currentData(), _num(w[4].value())) if w[3].currentData() else None
                eventos.append((w[0].currentIndex() + 1, w[1].value(), w[2].currentData() or None, abono))
            c["eventos"] = eventos
            return c

        def restaurar(self):
            serie = biblioteca_serie()[self.c["ident"]]
            self.c = copy.deepcopy(serie)
            self.ventana.cambiar_cultivo(self.c)
            self.accept()

        def aceptar(self):
            c = self.leer()
            problemas = comprobar_cultivo(c)
            if problemas:
                self.error.setText("\n".join(problemas))
                self.error.show()
                return
            self.ventana.cambiar_cultivo(c)
            self.accept()

    class DialogoCampos(QtWidgets.QDialog):
        """Field_ID del mapa de manejo a los que se aplica una rotación"""
        def __init__(self, ventana, fila):
            super().__init__(ventana)
            rot = ventana.estado["rotaciones"][fila]
            self.setWindowTitle(f"Fields of {rot['nombre']}")
            self.setStyleSheet(estilo)
            self.resize(440, 520)
            caja = QtWidgets.QVBoxLayout(self)
            texto = QtWidgets.QLabel(f"Fields (Field_ID of the management map) that follow the rotation "
                                     f"<b>{rot['nombre']}</b>. A field can follow only one rotation: choosing it here "
                                     "takes it out of the other.")
            texto.setWordWrap(True)
            texto.setStyleSheet(gris)
            caja.addWidget(texto)
            filtro = QtWidgets.QLineEdit()
            filtro.setPlaceholderText("Filter")
            filtro.setClearButtonEnabled(True)
            caja.addWidget(filtro)
            self.lista = QtWidgets.QListWidget()
            caja.addWidget(self.lista, 1)
            de_otra = {c: r["nombre"] for k, r in enumerate(ventana.estado["rotaciones"]) if k != fila
                       for c in r["campos"]}
            todos = list(ventana.campos_mapa) + [c for c in rot["campos"] if c not in ventana.campos_mapa]
            for campo in todos:
                etiqueta = campo
                if campo in de_otra:
                    etiqueta += f"   (now in {de_otra[campo]})"
                if campo not in ventana.campos_mapa:
                    etiqueta += "   (not in the map)"
                elemento = QtWidgets.QListWidgetItem(etiqueta)
                elemento.setData(ROL, campo)
                elemento.setFlags(elemento.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                elemento.setCheckState(Qt.CheckState.Checked if campo in rot["campos"] else Qt.CheckState.Unchecked)
                if campo in de_otra:
                    elemento.setForeground(QtGui.QColor("#8a96a3"))
                self.lista.addItem(elemento)
            if not todos:
                vacio = QtWidgets.QListWidgetItem("No management map chosen in Preprocessing (or it has no Field_ID "
                                                  "column): choose it there first.")
                vacio.setFlags(Qt.ItemFlag.NoItemFlags)
                self.lista.addItem(vacio)
            filtro.textChanged.connect(lambda t: [self.lista.item(i).setHidden(
                bool(t.strip()) and t.strip().lower() not in self.lista.item(i).text().lower())
                for i in range(self.lista.count())])
            fila_botones = QtWidgets.QHBoxLayout()
            libres = QtWidgets.QPushButton("All without a rotation")
            ninguno = QtWidgets.QPushButton("None")
            libres.clicked.connect(lambda: self.marcar(lambda c: c not in de_otra))
            ninguno.clicked.connect(lambda: self.marcar(lambda c: False))
            fila_botones.addWidget(libres)
            fila_botones.addWidget(ninguno)
            fila_botones.addStretch(1)
            caja.addLayout(fila_botones)
            botones = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok |
                                                 QtWidgets.QDialogButtonBox.StandardButton.Cancel)
            botones.accepted.connect(self.accept)
            botones.rejected.connect(self.reject)
            caja.addWidget(botones)

        def marcar(self, condicion):
            for i in range(self.lista.count()):
                e = self.lista.item(i)
                if e.data(ROL) is not None and not e.isHidden():
                    e.setCheckState(Qt.CheckState.Checked if condicion(e.data(ROL)) else Qt.CheckState.Unchecked)

        def elegidos(self):
            return [self.lista.item(i).data(ROL) for i in range(self.lista.count())
                    if self.lista.item(i).data(ROL) is not None and
                    self.lista.item(i).checkState() == Qt.CheckState.Checked]

    class VentanaRotaciones(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(padre)
            self.setWindowTitle("Crop rotation editor")
            self.setStyleSheet(estilo)
            self.resize(1180, 800)
            self.campos_mapa = list(campos_mapa)
            self.estado = cargar_estado(ruta_estado, leer_biblioteca_usuario())
            self.cargando = False
            caja = QtWidgets.QVBoxLayout(self)
            ayuda = QtWidgets.QLabel(
                "Build each rotation by putting a crop in each year: drag it from the library, or double-click a cell "
                "and choose it. The rotation lasts until its last filled year and then repeats. Each crop brings its "
                "typical calendar (tillage, sowing, fertilization, harvest); edit it once in the library and it "
                "changes in every rotation.")
            ayuda.setWordWrap(True)
            ayuda.setStyleSheet(gris)
            caja.addWidget(ayuda)
            if aviso_mapa:
                aviso = QtWidgets.QLabel(aviso_mapa)
                aviso.setWordWrap(True)
                aviso.setStyleSheet("color: #8a5a00;")
                caja.addWidget(aviso)
            fila = QtWidgets.QHBoxLayout()
            fila.addWidget(QtWidgets.QLabel("First year"))
            self.primer = QtWidgets.QSpinBox()
            self.primer.setRange(1900, 2100)
            self.primer.setValue(self.estado["primer_anio"])
            self.primer.setToolTip("Calendar year of the first year of every rotation (Greg_Yr_for_1st_Yr_of_Rotation)")
            fila.addWidget(self.primer)
            fila.addSpacing(16)
            fila.addWidget(QtWidgets.QLabel("Years shown"))
            self.n_anios = QtWidgets.QSpinBox()
            self.n_anios.setRange(1, MAX_ANIOS)
            self.n_anios.setValue(self.estado["anios"])
            fila.addWidget(self.n_anios)
            fila.addStretch(1)
            caja.addLayout(fila)

            divisor = QtWidgets.QSplitter(Qt.Orientation.Horizontal)
            caja.addWidget(divisor, 1)
            #Biblioteca
            izquierda = QtWidgets.QWidget()
            izquierda.setMinimumWidth(230)
            izquierda.setMaximumWidth(380)
            c_izq = QtWidgets.QVBoxLayout(izquierda)
            c_izq.setContentsMargins(0, 0, 6, 0)
            c_izq.addWidget(QtWidgets.QLabel("<b>Crops and other covers</b>"))
            self.lista = ListaCultivos()
            self.lista.setDragEnabled(True)
            self.lista.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.DragOnly)
            self.lista.setIconSize(QSize(14, 14))
            self.lista.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.lista.setWordWrap(True)
            self.lista.itemDoubleClicked.connect(lambda e: self.editar_cultivo())
            c_izq.addWidget(self.lista, 1)
            rejilla = QtWidgets.QGridLayout()
            self.b_editar = QtWidgets.QPushButton("Edit...")
            self.b_nuevo = QtWidgets.QPushButton("New from...")
            self.b_borrar = QtWidgets.QPushButton("Delete")
            self.b_defecto = QtWidgets.QPushButton("Use as my defaults")
            self.b_editar.setToolTip("Sowing and harvest dates, tillage, fertilization, yield... of the chosen crop")
            self.b_nuevo.setToolTip("New crop starting from a copy of the chosen one")
            self.b_borrar.setToolTip("Delete the chosen crop (only the ones you made)")
            self.b_defecto.setToolTip("Save this crop library in QGIS for your new projects")
            rejilla.addWidget(self.b_editar, 0, 0)
            rejilla.addWidget(self.b_nuevo, 0, 1)
            rejilla.addWidget(self.b_borrar, 1, 0)
            rejilla.addWidget(self.b_defecto, 1, 1)
            c_izq.addLayout(rejilla)
            self.b_editar.clicked.connect(self.editar_cultivo)
            self.b_nuevo.clicked.connect(self.nuevo_cultivo)
            self.b_borrar.clicked.connect(self.borrar_cultivo)
            self.b_defecto.clicked.connect(self.guardar_por_defecto)
            self.lista.currentItemChanged.connect(lambda *_: self.botones_biblioteca())
            divisor.addWidget(izquierda)
            #Tabla y esquema
            derecha = QtWidgets.QSplitter(Qt.Orientation.Vertical)
            arriba = QtWidgets.QWidget()
            c_arr = QtWidgets.QVBoxLayout(arriba)
            c_arr.setContentsMargins(6, 0, 0, 0)
            self.tabla = TablaRotaciones(self)
            self.tabla.verticalHeader().setVisible(False)
            self.delegado = DelegadoAnio(self)
            self.tabla.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.DoubleClicked |
                                       QtWidgets.QAbstractItemView.EditTrigger.EditKeyPressed)
            self.tabla.itemChanged.connect(self.celda_cambiada)
            self.tabla.cellDoubleClicked.connect(self.doble_clic)
            self.tabla.currentCellChanged.connect(lambda *_: None if self.cargando else self.refrescar(tabla=False))
            c_arr.addWidget(self.tabla, 1)
            fila = QtWidgets.QHBoxLayout()
            self.b_anadir = QtWidgets.QPushButton("+ Rotation")
            self.b_duplicar = QtWidgets.QPushButton("Duplicate")
            self.b_quitar = QtWidgets.QPushButton("Remove")
            self.b_anadir.clicked.connect(self.anadir_rotacion)
            self.b_duplicar.clicked.connect(self.duplicar_rotacion)
            self.b_quitar.clicked.connect(self.quitar_rotacion)
            for b in (self.b_anadir, self.b_duplicar, self.b_quitar):
                fila.addWidget(b)
            fila.addStretch(1)
            c_arr.addLayout(fila)
            self.descripcion = QtWidgets.QLabel()
            self.descripcion.setWordWrap(True)
            self.descripcion.setTextFormat(Qt.TextFormat.RichText)
            c_arr.addWidget(self.descripcion)
            derecha.addWidget(arriba)
            self.figura = Figure(figsize=(8, 3))
            self.figura.patch.set_facecolor("white")
            self.lienzo = LienzoEsquema(self.figura, self.redibujar)
            self.desplazable = QtWidgets.QScrollArea()
            self.desplazable.setWidgetResizable(True)
            self.desplazable.setWidget(self.lienzo)
            self.desplazable.setMinimumHeight(170)
            derecha.addWidget(self.desplazable)
            derecha.setStretchFactor(0, 3)
            derecha.setStretchFactor(1, 2)
            divisor.addWidget(derecha)
            divisor.setStretchFactor(0, 0)
            divisor.setStretchFactor(1, 1)
            divisor.setSizes([250, 930])
            #Abajo
            self.estado_texto = QtWidgets.QLabel()
            self.estado_texto.setWordWrap(True)
            caja.addWidget(self.estado_texto)
            botones = QtWidgets.QHBoxLayout()
            botones.addStretch(1)
            self.b_cerrar = QtWidgets.QPushButton("Close")
            self.b_crear = QtWidgets.QPushButton("Create the management files")
            self.b_crear.setDefault(True)
            self.b_crear.setToolTip("Write the schedules, fields, crops, operations and fertilizers of the rotations "
                                    "and set them in Processing (joined to the management files already set there)")
            self.b_cerrar.clicked.connect(self.close)
            self.b_crear.clicked.connect(self.crear)
            botones.addWidget(self.b_cerrar)
            botones.addWidget(self.b_crear)
            caja.addLayout(botones)
            self.primer.valueChanged.connect(self.cambiar_anios)
            self.n_anios.valueChanged.connect(self.cambiar_anios)
            self.rellenar_lista()
            self.refrescar()
            self.tabla.setCurrentCell(0, 1)

        #Biblioteca
        def tipos_lista(self):
            biblioteca = self.estado["cultivos"]
            salida = [(i, c["nombre"], c["color"]) for i, c in sorted(biblioteca.items(),
                                                                      key=lambda x: x[1]["nombre"].lower())]
            return salida + otros_usos()

        def rellenar_lista(self, elegido=None):
            elegido = elegido or (self.lista.currentItem().data(ROL) if self.lista.currentItem() else None)
            self.lista.clear()
            biblioteca = self.estado["cultivos"]
            for titulo, tipos in (("CROPS", [t for t in self.tipos_lista() if t[0] in biblioteca]),
                                  ("OTHER COVERS (whole year)", otros_usos())):
                cabecera = QtWidgets.QListWidgetItem(titulo)
                cabecera.setFlags(Qt.ItemFlag.NoItemFlags)
                cabecera.setForeground(QtGui.QColor("#6c757d"))
                fuente = cabecera.font()
                fuente.setPointSizeF(fuente.pointSizeF() * 0.85)
                fuente.setBold(True)
                cabecera.setFont(fuente)
                self.lista.addItem(cabecera)
                for ident, nombre, color in tipos:
                    texto = nombre
                    if ident in biblioteca:
                        c = biblioteca[ident]
                        texto += f"\n   sow {c['siembra'][1]} {MESES[c['siembra'][0] - 1][:3]} · harvest " \
                                 f"{c['cosecha'][1]} {MESES[c['cosecha'][0] - 1][:3]}"
                        if not es_de_serie(ident):
                            texto += " · yours"
                        elif cultivo_a_json(c) != cultivo_a_json(biblioteca_serie()[ident]):
                            texto += " · edited"
                    e = QtWidgets.QListWidgetItem(icono(color), texto)
                    e.setData(ROL, ident)
                    e.setToolTip(f"{ident}: drag it to a year of a rotation")
                    self.lista.addItem(e)
                    if ident == elegido:
                        self.lista.setCurrentItem(e)
            self.botones_biblioteca()

        def elegido(self):
            e = self.lista.currentItem()
            return e.data(ROL) if e is not None else None

        def botones_biblioteca(self):
            ident = self.elegido()
            es_cultivo = ident in self.estado["cultivos"]
            self.b_editar.setEnabled(es_cultivo)
            self.b_nuevo.setEnabled(es_cultivo)
            self.b_borrar.setEnabled(es_cultivo and not es_de_serie(ident))

        def editar_cultivo(self):
            ident = self.elegido()
            if ident in self.estado["cultivos"]:
                EditorCultivo(self, self.estado["cultivos"][ident]).exec()

        def nuevo_cultivo(self):
            ident = self.elegido()
            if ident not in self.estado["cultivos"]:
                return
            base = copy.deepcopy(self.estado["cultivos"][ident])
            base["nombre"] = f"{base['nombre']} (copy)"
            EditorCultivo(self, base, nuevo=True).exec()

        def cambiar_cultivo(self, c):
            self.estado["cultivos"][c["ident"]] = c
            self.rellenar_lista(c["ident"])
            self.refrescar()

        def borrar_cultivo(self):
            ident = self.elegido()
            if ident not in self.estado["cultivos"] or es_de_serie(ident):
                return
            usan = [r["nombre"] for r in self.estado["rotaciones"] if ident in r["secuencia"]]
            if usan:
                QtWidgets.QMessageBox.information(self, "Delete crop", f"{self.estado['cultivos'][ident]['nombre']} "
                                                  f"is used by {', '.join(usan)}. Take it out of those rotations first.")
                return
            del self.estado["cultivos"][ident]
            self.rellenar_lista()
            self.refrescar()

        def guardar_por_defecto(self):
            QSettings().setValue(AJUSTE_BIBLIOTECA, json.dumps(biblioteca_a_json(self.estado["cultivos"])))
            QtWidgets.QMessageBox.information(self, "Crop library", "This crop library (with your edits and your own "
                                              "crops) will be the starting one of your new projects in this computer.")

        #Tabla
        def es_columna_anio(self, columna):
            return 1 <= columna <= self.estado["anios"]

        def refrescar(self, tabla=True):
            fila_actual = max(0, self.tabla.currentRow())
            if tabla:
                self.cargando = True
                anios = self.estado["anios"]
                rotaciones = self.estado["rotaciones"]
                biblioteca = self.estado["cultivos"]
                self.tabla.setColumnCount(anios + 2)
                self.tabla.setRowCount(len(rotaciones))
                self.tabla.setHorizontalHeaderLabels(["Rotation (schedule ID)"] +
                                                     [str(self.estado["primer_anio"] + k) for k in range(anios)] +
                                                     ["Fields"])
                for col in range(anios + 2):
                    self.tabla.setItemDelegateForColumn(col, self.delegado if 1 <= col <= anios else None)
                for fila, rot in enumerate(rotaciones):
                    nombre = QtWidgets.QTableWidgetItem(rot["nombre"])
                    nombre.setToolTip("Name of the rotation: its Mgmt_Schd_ID. Double-click to change it")
                    self.tabla.setItem(fila, 0, nombre)
                    try:
                        largo = len(secuencia(rot))
                    except ErrorRotacion:
                        largo = None
                    for k in range(anios):
                        ident = rot["secuencia"][k] if k < len(rot["secuencia"]) else ""
                        celda = QtWidgets.QTableWidgetItem()
                        celda.setData(ROL, ident)
                        if ident:
                            color = color_tipo(ident, biblioteca)
                            celda.setText(nombre_tipo(ident, biblioteca))
                            celda.setBackground(QtGui.QColor(color))
                            celda.setForeground(QtGui.QColor(color_texto(color)))
                            celda.setToolTip(f"{nombre_tipo(ident, biblioteca)} ({ident}). Delete key to empty it")
                        elif largo and k >= largo:
                            #Años tras el final de la rotación: lo que toca al repetirse, en gris
                            repetido = rot["secuencia"][k % largo]
                            celda.setText(f"↻ {nombre_tipo(repetido, biblioteca)}")
                            celda.setForeground(QtGui.QColor("#9aa5b1"))
                            celda.setToolTip("Empty: the rotation repeats here. Put a crop to make the rotation longer")
                        else:
                            celda.setToolTip("Drop a crop here, or double-click to choose it")
                        self.tabla.setItem(fila, k + 1, celda)
                    n = len(rot["campos"])
                    campos = QtWidgets.QTableWidgetItem(f"{n} field{'s' if n != 1 else ''}" if n else "(none)")
                    campos.setFlags(campos.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    campos.setToolTip(", ".join(rot["campos"]) or "Double-click to choose the fields")
                    if not n:
                        campos.setForeground(QtGui.QColor("#a83232"))
                    self.tabla.setItem(fila, anios + 1, campos)
                cabecera = self.tabla.horizontalHeader()
                cabecera.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
                for col in range(1, anios + 1):
                    cabecera.setSectionResizeMode(col, QtWidgets.QHeaderView.ResizeMode.Stretch)
                cabecera.setSectionResizeMode(anios + 1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
                self.tabla.resizeRowsToContents()
                self.cargando = False
                if rotaciones:
                    self.tabla.setCurrentCell(min(fila_actual, len(rotaciones) - 1),
                                              max(0, self.tabla.currentColumn()))
            fila_actual = self.tabla.currentRow()
            rotaciones = self.estado["rotaciones"]
            self.b_quitar.setEnabled(len(rotaciones) > 1)
            self.descripcion.setText(describir(rotaciones[fila_actual], self.estado)
                                     if 0 <= fila_actual < len(rotaciones) else "")
            self.redibujar()
            self.comprobar()
            self.guardar()

        def redibujar(self):
            fila_actual = self.tabla.currentRow()
            filas = dibujar(self.figura, self.estado, fila_actual if fila_actual >= 0 else None)
            self.lienzo.setMinimumHeight(int(max(160, 70 + 52 * filas)))
            self.lienzo.draw_idle()

        def comprobar(self):
            """Línea de estado: lo que falta para poder crear los ficheros"""
            avisos = []
            try:
                filas_editor(self.estado)
            except ErrorRotacion as e:
                avisos.append(f"<span style='color:#a83232'>{e}</span>")
            asignados = {c for r in self.estado["rotaciones"] for c in r["campos"]}
            sin = [c for c in self.campos_mapa if c not in asignados]
            if self.campos_mapa and sin:
                avisos.append(f"{len(sin)} of the {len(self.campos_mapa)} fields of the management map have no rotation "
                              "here: they keep the management of the files already set in Processing (if they have "
                              f"one). {', '.join(sin[:8])}{' ...' if len(sin) > 8 else ''}")
            self.estado_texto.setText("<br>".join(avisos))
            self.b_crear.setEnabled(not any("a83232" in a for a in avisos))

        def guardar(self):
            try:
                guardar_estado(ruta_estado, self.estado)
            except OSError:
                pass

        def poner_tipo(self, fila, k, ident):
            rot = self.estado["rotaciones"][fila]
            seq = rot["secuencia"]
            while len(seq) <= k:
                seq.append("")
            seq[k] = ident
            while seq and not seq[-1]:
                seq.pop()
            self.refrescar()
            self.tabla.setCurrentCell(fila, k + 1)

        def vaciar(self, celdas):
            for fila, col in celdas:
                seq = self.estado["rotaciones"][fila]["secuencia"]
                if col - 1 < len(seq):
                    seq[col - 1] = ""
                while seq and not seq[-1]:
                    seq.pop()
            self.refrescar()

        def celda_cambiada(self, celda):
            if self.cargando or celda.column() != 0:
                return
            rot = self.estado["rotaciones"][celda.row()]
            nuevo = limpiar_id(celda.text())
            otros = {r["nombre"] for r in self.estado["rotaciones"] if r is not rot}
            if not nuevo or nuevo in otros or nuevo in self.estado["cultivos"] or nuevo in manejo_pac.NO_CULTIVOS:
                nuevo = rot["nombre"]
            rot["nombre"] = nuevo
            QTimer.singleShot(0, self.refrescar)

        def doble_clic(self, fila, col):
            if col == self.estado["anios"] + 1:
                dialogo = DialogoCampos(self, fila)
                if dialogo.exec():
                    elegidos = dialogo.elegidos()
                    for k, r in enumerate(self.estado["rotaciones"]):
                        if k != fila:
                            r["campos"] = [c for c in r["campos"] if c not in elegidos]
                    self.estado["rotaciones"][fila]["campos"] = elegidos
                    self.refrescar()

        def nombre_libre(self):
            usados = {r["nombre"] for r in self.estado["rotaciones"]}
            n = len(usados) + 1
            while f"ROT_{n}" in usados:
                n += 1
            return f"ROT_{n}"

        def anadir_rotacion(self):
            self.estado["rotaciones"].append({"nombre": self.nombre_libre(), "secuencia": [], "campos": []})
            self.refrescar()
            self.tabla.setCurrentCell(len(self.estado["rotaciones"]) - 1, 1)

        def duplicar_rotacion(self):
            fila = self.tabla.currentRow()
            if fila < 0:
                return
            rot = self.estado["rotaciones"][fila]
            self.estado["rotaciones"].insert(fila + 1, {"nombre": self.nombre_libre(),
                                                        "secuencia": list(rot["secuencia"]), "campos": []})
            self.refrescar()
            self.tabla.setCurrentCell(fila + 1, 1)

        def quitar_rotacion(self):
            fila = self.tabla.currentRow()
            if fila < 0 or len(self.estado["rotaciones"]) <= 1:
                return
            del self.estado["rotaciones"][fila]
            self.refrescar()

        def cambiar_anios(self):
            self.estado["primer_anio"] = self.primer.value()
            self.estado["anios"] = self.n_anios.value()
            self.refrescar()

        def crear(self):
            try:
                filas = filas_editor(self.estado)
            except ErrorRotacion as e:
                QtWidgets.QMessageBox.warning(self, "Crop rotation editor", str(e))
                return
            base = {clave: leer_base(ruta, clave) for clave, ruta in rutas_base.items()}
            unidas = unir(filas, base)
            try:
                rutas = escribir(carpeta_salida, unidas)
            except OSError as e:
                QtWidgets.QMessageBox.warning(self, "Crop rotation editor",
                                              f"The management files could not be written in {carpeta_salida}: {e}")
                return
            usadas = [r for r in self.estado["rotaciones"] if r["secuencia"]]
            campos = sum(len(r["campos"]) for r in usadas)
            conservadas = sum(len(unidas[c]) - len(filas[c]) for c in ("manfield",))
            texto = (f"{len(usadas)} rotation{'s' if len(usadas) != 1 else ''} written for {campos} field"
                     f"{'s' if campos != 1 else ''}, starting in {self.estado['primer_anio']}. Files (in "
                     f"{carpeta_salida}): " + ", ".join(os.path.basename(r) for r in rutas.values()) + ".")
            if conservadas:
                texto += (f"\n\n{conservadas} other field{'s' if conservadas != 1 else ''} of the files that were set "
                          "keep their management.")
            al_terminar(rutas, texto)
            self.close()

    return VentanaRotaciones()
