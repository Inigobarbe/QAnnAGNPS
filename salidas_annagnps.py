# -*- coding: utf-8 -*-
"""
Resultados de AnnAGNPS para la ventana de resultados (pestaña AnnAGNPS):

- leer_resumen_aa: el resumen medio anual de AnnAGNPS_AA.csv (lo escribe AnnAGNPS siempre): precipitación,
  escorrentía, erosión y sedimento por origen, N, P y carbono orgánico a la salida, y los valores de cada celda.
- estilo_grafico_moderno: aspecto común de los gráficos de resultados (sin marcos, rejilla suave, colores del
  plugin, leyendas sin caja), aplicado a las figuras que ya dibujaban los métodos output_* de qannagnps.py.
"""
import csv
import os
import re
import textwrap
import threading
from collections import OrderedDict
from datetime import datetime

import numpy as np
import pandas as pd
from matplotlib import colors as mcolors
from qgis.PyQt.QtCore import QObject, pyqtSignal

#Colores del plugin (los de modern_panel_stylesheet)
AZUL = "#3f6ea5"
AZUL_CLARO = "#9cc0e4"
NARANJA = "#e08a3c"
GRIS_TEXTO = "#4a5868"
GRIS_EJE = "#c3ccd4"
GRIS_REJILLA = "#e9edf1"
OSCURO = "#2c3e50"

#Colores antiguos de los gráficos de resultados -> los del plugin
_CAMBIO_COLORES = {
    mcolors.to_hex("tab:blue"): AZUL,
    mcolors.to_hex("tab:red"): AZUL_CLARO,       #lluvia + nieve + riego: azul claro, como en el gráfico del clima
    mcolors.to_hex("green"): NARANJA,            #acumulado
    mcolors.to_hex("tab:green"): NARANJA,
    mcolors.to_hex("tab:orange"): NARANJA,
}


def _numero(texto):
    try:
        return float(str(texto).strip())
    except (TypeError, ValueError):
        return None


def _unidad(cabecera):
    """Unidades entre corchetes de una cabecera: "Subtotals [Mg/ha/yr]" -> "Mg/ha/yr" """
    m = re.search(r"\[([^\]]+)\]", cabecera or "")
    return " ".join(m.group(1).split()) if m else ""


def leer_resumen_aa(ruta):
    """Resumen medio anual de AnnAGNPS_AA.csv, o None si no se puede leer. dict con (las que haya):
    periodo (inicio, fin como (d, m, a)), anios, eventos_lluvia_anio, eventos_escorrentia, area (ha),
    precipitacion, escorrentia_salida (+ unidad_agua), erosion {origen: valor} (+ unidad_sed), sedimento_arroyo
    {origen: valor}, sedimento_salida, nutrientes {"N"/"P"/"OC": {"arroyo": (adherido, disuelto, total),
    "salida": (adherido, disuelto, total), "unidad": ...}}, celdas {id: {"escorrentia", "erosion", "sedimento",
    "N", "P", "OC", "area"}}"""
    try:
        with open(ruta, "rb") as fichero:
            contenido = fichero.read()
    except OSError:
        return None
    try:
        texto = contenido.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = contenido.decode("ISO-8859-1")
    lineas = texto.splitlines()
    if not any("AVERAGE ANNUAL FILE" in l for l in lineas):
        return None
    r = {"erosion": {}, "sedimento_arroyo": {}, "nutrientes": {}, "celdas": {}}
    #Periodo de simulación (la cabecera se repite en cada sección: basta la primera)
    for i, linea in enumerate(lineas[:-1]):
        if linea.startswith("Simulation Start Month"):
            cab = next(csv.reader([linea]))
            val = next(csv.reader([lineas[i + 1]]))
            d = dict(zip(cab, val))
            try:
                r["periodo"] = ((int(d["Simulation Start Day"]), int(d["Simulation Start Month"]), int(d["Simulation Start Year"])),
                                (int(d["Simulation End Day"]), int(d["Simulation End Month"]), int(d["Simulation End Year"])))
            except (KeyError, ValueError):
                pass
            r["anios"] = _numero(d.get("Simulation Years"))
            r["eventos_lluvia_anio"] = _numero(d.get("Average Rainfall Events per Year"))
            for c, v in d.items():
                if c.startswith("Surface Runoff Events Exceeding") and "Included" in c:
                    r["eventos_escorrentia"] = _numero(v)
            break
    #Secciones
    secciones = []
    for i, linea in enumerate(lineas):
        if linea.startswith("AVERAGE ANNUAL FILE:"):
            secciones.append((linea.split(":", 1)[1].strip().upper(), i))
    secciones.append(("", len(lineas)))
    for (titulo, ini), (_, fin) in zip(secciones[:-1], secciones[1:]):
        bloque = lineas[ini:fin]
        filas = list(csv.reader(bloque))
        #Precipitación y agua a la salida
        for linea in bloque:
            m = re.search(r"Average Annual Precipitation:\s*([-\d.]+)\s*\[([^\]]+)\]", linea)
            if m and "precipitacion" not in r:
                r["precipitacion"] = float(m.group(1))
                r["unidad_agua"] = m.group(2).strip()
            m = re.search(r"Average Annual Loading at Outlet:\s*([-\d.]+)", linea)
            if m and "escorrentia_salida" not in r:
                r["escorrentia_salida"] = float(m.group(1))
        cabecera = next((f for f in filas if f and f[0].strip() == "Cell ID"), None)
        datos = [f for f in filas if f and f[0].strip() and f[0].strip()[0].isdigit()]
        if titulo.startswith("LANDSCAPE & WATERSHED WATER YIELD") and cabecera:
            col = [c.strip() for c in cabecera]
            i_tot = next((k for k, c in enumerate(col) if c.startswith("Total Runoff")), None)
            i_area = next((k for k, c in enumerate(col) if c.startswith("Drainage Area")), None)
            for f in datos:
                celda = r["celdas"].setdefault(f[0].strip(), {})
                if i_tot is not None and i_tot < len(f):
                    celda["escorrentia"] = _numero(f[i_tot])
                if i_area is not None and i_area < len(f):
                    celda["area"] = _numero(f[i_area])
            for f in filas:
                if f and f[0].strip() == "Watershed Totals" and i_area is not None and i_area < len(f):
                    r["area"] = _numero(f[i_area])
        elif titulo.startswith(("LANDSCAPE & WATERSHED SEDIMENT EROSION", "LANDSCAPE & WATERSHED SEDIMENT YIELD")) and cabecera:
            erosion = "EROSION" in titulo
            col = [c.strip() for c in cabecera]
            i_sub = next((k for k, c in enumerate(col) if c.startswith("Subtotal")), len(col) - 1)
            r["unidad_sed"] = _unidad(col[i_sub])
            destino = r["erosion"] if erosion else r["sedimento_arroyo"]
            for f in filas:
                if len(f) > i_sub and f[0].strip() == "Landscape" and f[1].strip() == "Total":
                    valor = _numero(f[i_sub])
                    if valor is not None:
                        destino[f[3].strip()] = valor
            for f in datos:
                if len(f) > i_sub and f[3].strip() == "Subtotal":
                    r["celdas"].setdefault(f[0].strip(), {})["erosion" if erosion else "sedimento"] = _numero(f[i_sub])
        elif titulo.startswith("SEDIMENT LOADING"):
            for f in filas:
                if len(f) > 3 and f[0].strip() == "Reach Totals" and f[2].strip() == "Grand Totals":
                    r["sedimento_salida"] = _numero(f[3])
        else:
            for clave, nombre in (("N", "NITROGEN"), ("P", "PHOSPHORUS"), ("OC", "ORGANIC CARBON")):
                if titulo.startswith(f"{nombre} YIELD TO THE STREAM") and cabecera:
                    col = [c.strip() for c in cabecera]
                    i_ad = next((k for k, c in enumerate(col) if c.startswith("Attached")), None)
                    i_di = next((k for k, c in enumerate(col) if c.startswith("Dissolved")), None)
                    i_su = next((k for k, c in enumerate(col) if c.startswith("Subtotal")), None)
                    if None in (i_ad, i_di, i_su):
                        continue
                    nut = r["nutrientes"].setdefault(clave, {})
                    nut["unidad"] = _unidad(col[i_su])
                    for f in filas:
                        if len(f) > i_su and f[0].strip() == "Watershed" and f[1].strip() == "Totals":
                            nut["arroyo"] = (_numero(f[i_ad]), _numero(f[i_di]), _numero(f[i_su]))
                    for f in datos:
                        if len(f) > i_su:
                            r["celdas"].setdefault(f[0].strip(), {})[clave] = _numero(f[i_su])
                elif titulo.startswith(f"{nombre} LOADING"):
                    nut = r["nutrientes"].setdefault(clave, {})
                    valores = {}
                    for f in filas:
                        if len(f) > 3 and f[0].strip() == "Reach Totals":
                            valores[f[2].strip()] = _numero(f[3])
                    if "Grand Totals" in valores:
                        nut["salida"] = (valores.get("Attached"), valores.get("Dissolved"), valores["Grand Totals"])
    return r


def celdas_criticas(resumen, clave="sedimento", n=10):
    """Las n celdas con más clave (por unidad de superficie): [(id, valor)] de mayor a menor"""
    valores = [(c, d[clave]) for c, d in (resumen or {}).get("celdas", {}).items() if d.get(clave) is not None]
    valores.sort(key=lambda x: -x[1])
    return valores[:n]


def estilo_grafico_moderno(figura):
    """Aspecto moderno de una figura de resultados ya dibujada: fondo blanco, sin marco de arriba ni (salvo en los ejes
    secundarios) de la derecha, rejilla horizontal suave, letra normal en gris, colores del plugin, leyendas sin caja y
    etiquetas de valor pequeñas (y ninguna si hay tantas barras que se pisarían)"""
    figura.set_facecolor("white")
    for eje in figura.axes:
        eje.set_facecolor("none")
        derecha = eje.yaxis.get_ticks_position() == "right" or eje.yaxis.get_label_position() == "right"
        principal = not derecha
        for lado, espina in eje.spines.items():
            espina.set_color(GRIS_EJE)
            espina.set_linewidth(0.8)
            if lado == "top" or (lado == "right" and not derecha) or (lado == "left" and derecha):
                espina.set_visible(False)
        eje.tick_params(colors=GRIS_TEXTO, labelsize=9, length=3)
        eje.tick_params(axis="y", length=0)
        #Etiquetas largas (p. ej. "Rainfall + Snowfall + Snowmelt + Irrigation (mm)") en dos líneas: no caben a lo alto
        texto = eje.get_ylabel()
        if len(texto) > 28 and "\n" not in texto:
            eje.set_ylabel(textwrap.fill(texto, 24))
        for etiqueta in (eje.xaxis.label, eje.yaxis.label):
            etiqueta.set_fontsize(10)
            etiqueta.set_fontweight("normal")
            etiqueta.set_color(GRIS_TEXTO)
            etiqueta.set_family("sans-serif")
        if principal and eje.has_data() and not eje.tables:
            eje.grid(axis="y", color=GRIS_REJILLA, linewidth=0.8)
            eje.set_axisbelow(True)
        #Colores
        barras = 0
        for parche in eje.patches:
            try:
                actual = mcolors.to_hex(parche.get_facecolor(), keep_alpha=False)
            except ValueError:
                continue
            if actual in _CAMBIO_COLORES:
                alfa = parche.get_alpha()
                parche.set_facecolor(_CAMBIO_COLORES[actual])
                parche.set_alpha(alfa if alfa is not None and alfa < 1 else None)
            parche.set_edgecolor("none")
            barras += 1
        for linea in eje.lines:
            actual = mcolors.to_hex(linea.get_color(), keep_alpha=False)
            if actual in _CAMBIO_COLORES:
                linea.set_color(_CAMBIO_COLORES[actual])
            linea.set_linewidth(max(linea.get_linewidth(), 1.6))
        #Etiquetas de valor encima de las barras
        for texto in eje.texts:
            texto.set_fontsize(7.5)
            texto.set_fontweight("normal")
            texto.set_color(GRIS_TEXTO)
            if barras > 16:
                texto.set_visible(False)
        #Títulos
        for titulo in (eje.title, getattr(eje, "_left_title", None)):
            if titulo is not None and titulo.get_text():
                titulo.set_fontsize(12)
                titulo.set_fontweight("bold")
                titulo.set_color(OSCURO)
        leyenda = eje.get_legend()
        if leyenda is not None:
            _leyenda_sin_caja(leyenda)
        #Tablas (diez días más altos): cabecera gris claro, líneas suaves
        for tabla in eje.tables:
            tabla.auto_set_font_size(False)
            tabla.set_fontsize(9)
            for (fila, _), celda in tabla.get_celld().items():
                celda.set_edgecolor(GRIS_REJILLA)
                celda.set_linewidth(0.8)
                celda.get_text().set_color(OSCURO)
                if fila == 0:
                    celda.set_facecolor("#eef1f4")
                    celda.get_text().set_fontweight("bold")
                else:
                    celda.set_facecolor("white" if fila % 2 else "#f7f9fb")
            for espina in eje.spines.values():
                espina.set_visible(False)
    #Leyendas de figura (colocadas con bbox en coordenadas de la figura: con la figura dentro de la ventana, de otro
    #tamaño, caían encima de los ejes o fuera): una sola leyenda dentro del primer eje, arriba a la izquierda
    if figura.legends and figura.axes:
        manejadores, nombres = [], []
        for eje in figura.axes:
            h, l = eje.get_legend_handles_labels()
            manejadores += h
            nombres += l
        for leyenda in list(figura.legends):
            leyenda.remove()
        if manejadores:
            eje = figura.axes[-1]
            _leyenda_sin_caja(eje.legend(manejadores, nombres, loc="upper left", fontsize=9))
    suptitulo = getattr(figura, "_suptitle", None)
    if suptitulo is not None and suptitulo.get_text():
        suptitulo.set_fontsize(13)
        suptitulo.set_fontweight("bold")
        suptitulo.set_color(OSCURO)
    return figura


def _leyenda_sin_caja(leyenda):
    marco = leyenda.get_frame()
    marco.set_facecolor("white")
    marco.set_alpha(0.85)
    marco.set_linewidth(0)
    for texto in leyenda.get_texts():
        texto.set_fontsize(9)
        texto.set_color(GRIS_TEXTO)


# ---------------------------------------------------------------------------------------------------------------------
#Ficheros diarios / por evento (escorrentía, sedimento, N, P, carbono): se leen una vez y se guardan en memoria.
#Antes cada clic leía el fichero entero tres veces como texto (en un proyecto real, 46 MB: ~2 s y ~500 MB cada vez)

_CACHE_SALIDAS = OrderedDict()          #ruta -> ((mtime, tamaño), DataFrame)
_MAX_CACHE = 6
_CERROJO_CACHE = threading.Lock()
_CERROJOS_RUTA = {}                     #uno por fichero: si ya se está leyendo (p. ej. en la precarga), se espera

COLUMNAS_ESCORRENTIA = ("Year", "Month", "Day", "ID", "Depth", "Drainage", "Rainfall", "Snowfall", "Snowmelt",
                        "Irrigation")
TIPOS_SEDIMENTO = ("Subtotal", "Gully", "Pond", "Sheet & Rill")
COLUMNA_NUTRIENTE = {"Nitrogen": "Subtotal N", "Carbon": "Subtotal C", "Phosphorus": "Subtotal P"}


def _clave(ruta):
    return os.path.normcase(os.path.abspath(ruta))


def _firma(ruta):
    st = os.stat(ruta)
    return (st.st_mtime_ns, st.st_size)


def en_cache(ruta):
    """True si el fichero ya está leído (y no ha cambiado desde entonces)"""
    try:
        firma = _firma(ruta)
    except OSError:
        return False
    with _CERROJO_CACHE:
        dato = _CACHE_SALIDAS.get(_clave(ruta))
    return dato is not None and dato[0] == firma


def leer_salida(ruta, escorrentia):
    """DataFrame numérico de un fichero de resultados, leído una sola vez mientras no cambie. Se puede llamar desde
    otro hilo. El DataFrame es compartido: quien lo use no debe cambiarlo (sí filtrarlo o hacer copias).
    - escorrentia (AnnAGNPS_SIM_Insitu_Soil_Moisture_Daily_Cell_Data.csv): Fecha + COLUMNAS_ESCORRENTIA
    - si no (AnnAGNPS_EV_*_yield_(mass).csv): Fecha, Month, Day, Year, Cell ID (texto), Source (si la hay) y las
      columnas Subtotal..., con la última columna del fichero al final (de ella se sacan las unidades)"""
    clave = _clave(ruta)
    with _CERROJO_CACHE:
        cerrojo = _CERROJOS_RUTA.setdefault(clave, threading.Lock())
    with cerrojo:
        firma = _firma(ruta)
        with _CERROJO_CACHE:
            dato = _CACHE_SALIDAS.get(clave)
            if dato is not None and dato[0] == firma:
                _CACHE_SALIDAS.move_to_end(clave)
                return dato[1]
        df = _leer_fichero_salida(ruta, escorrentia)
        with _CERROJO_CACHE:
            _CACHE_SALIDAS[clave] = (firma, df)
            while len(_CACHE_SALIDAS) > _MAX_CACHE:
                _CACHE_SALIDAS.popitem(last=False)
        return df


def _leer_fichero_salida(ruta, escorrentia):
    primera = "Gregorian" if escorrentia else "Month"
    with open(ruta, encoding="ISO-8859-1", newline="") as fichero:
        lector = csv.reader(fichero)
        cabecera = None
        for fila in lector:
            if fila and fila[0] == primera:
                cabecera = fila
                break
        if cabecera is None:
            raise ValueError(f"{os.path.basename(ruta)} does not have the \"{primera}\" header row")
        if escorrentia:
            nombres = list(COLUMNAS_ESCORRENTIA)
        else:
            nombres = [c for c in cabecera
                       if c in ("Month", "Day", "Year", "Cell ID", "Source") or c.startswith("Subtotal")]
            if cabecera[-1] not in nombres:
                nombres.append(cabecera[-1])
        faltan = [n for n in nombres if n not in cabecera]
        if faltan:
            raise ValueError(f"{os.path.basename(ruta)} does not have the column(s) {', '.join(faltan)}")
        indices = [cabecera.index(n) for n in nombres]
        i_anio = cabecera.index("Year")
        ultimo = max(indices)
        columnas = [[] for _ in nombres]
        for fila in lector:
            #Filas de datos: las que tienen un año (no las de unidades ni las líneas en blanco)
            if len(fila) <= ultimo or not fila[i_anio].strip().isdigit():
                continue
            for lista, i in zip(columnas, indices):
                lista.append(fila[i])
    datos = {}
    for nombre, valores in zip(nombres, columnas):
        serie = pd.Series(valores, dtype=object).str.strip()
        if nombre in ("Cell ID", "Source"):
            datos[nombre] = serie.values
        elif nombre in ("Year", "Month", "Day", "ID"):
            datos[nombre] = pd.to_numeric(serie, errors="coerce").fillna(0).astype(int).values
        else:
            datos[nombre] = pd.to_numeric(serie, errors="coerce").fillna(0.0).values
    df = pd.DataFrame(datos)
    df.insert(0, "Fecha", pd.to_datetime(pd.DataFrame({"year": df["Year"], "month": df["Month"], "day": df["Day"]}),
                                         errors="coerce"))
    return df


def unidades_salida(df):
    """Unidades como las sacaba el código antiguo (últimos 4 caracteres de la última columna, p. ej. "[Mg]")"""
    return df.columns[-1][-4:]


def cifras_periodo(df, tipo, celda, inicio, fin):
    """Total del periodo, media anual y años más alto y más bajo (lo mismo que calculaba import_df_spatial, sin
    rehacer las tablas por celda). Escorrentía: media de las celdas (mm); el resto: suma de las celdas.
    None si no hay datos en el periodo"""
    d = df[(df["Fecha"] >= inicio) & (df["Fecha"] <= fin)]
    if tipo == "Runoff":
        if celda != "All cells":
            d = d[d["ID"] == int(celda)]
        n = d["ID"].nunique()
        if n == 0:
            return None
        por_anio = d.groupby("Year")["Depth"].sum() / n
        total = d["Depth"].sum() / n
        unidad = "mm"
    else:
        celdas = pd.to_numeric(pd.Series(d["Cell ID"].values, index=d.index), errors="coerce")
        d = d[celdas.notna()]
        celdas = celdas[celdas.notna()].astype(int)
        if celda != "All cells":
            d = d[celdas == int(celda)]
        if tipo in TIPOS_SEDIMENTO:
            d = d[d["Source"] == tipo]
            columna = next(c for c in df.columns if c.startswith("Subtotals"))
        else:
            columna = next(c for c in df.columns if c.startswith(COLUMNA_NUTRIENTE[tipo]))
        #Los años sin ningún evento cuentan como cero (como en el código antiguo, que rellenaba los días sin datos)
        por_anio = d.groupby("Year")[columna].sum().reindex(range(inicio.year, fin.year + 1), fill_value=0.0)
        total = d[columna].sum()
        unidad = unidades_salida(df).strip("() []")
    if len(por_anio) == 0:
        return None
    anios = (fin - inicio).total_seconds() / (365.25 * 24 * 60 * 60)
    return {"total": float(total), "media": float(total / anios) if anios > 0 else float(total),
            "max": (int(por_anio.idxmax()), float(por_anio.max())),
            "min": (int(por_anio.idxmin()), float(por_anio.min())), "unidad": unidad}


def celdas_y_fechas(df, escorrentia):
    """Celdas (texto, sin Landscape/Watershed/Bed & Bank) y primera y última fecha del fichero (dd/mm/aaaa)"""
    if escorrentia:
        celdas = [str(x) for x in np.unique(df["ID"])]
    else:
        celdas = [c for c in np.unique(df["Cell ID"]) if c not in ("Bed & Bank", "Landscape", "Watershed")]
        try:
            celdas = [str(x) for x in sorted(int(c) for c in celdas)]
        except ValueError:
            celdas = [str(c) for c in celdas]
    if len(df) == 0:
        return celdas, "", ""
    f0, f1 = df.iloc[0], df.iloc[-1]
    return celdas, f"{f0.Day:02d}/{f0.Month:02d}/{f0.Year}", f"{f1.Day:02d}/{f1.Month:02d}/{f1.Year}"


def barras_diarias(eje, x, y, color, etiqueta, alfa=1, ancho=6):
    """Barras de valores diarios. Con muchos días (años de simulación) se dibujan como líneas verticales: se ven igual
    y tardan una fracción (miles de barras = miles de rectángulos: más de 10 s en un proyecto real)"""
    x = np.asarray(x)
    y = np.asarray(y, dtype=float)
    if len(x) <= 400:
        return eje.bar(x, y, width=ancho, color=color, alpha=alfa, label=etiqueta)
    color = _CAMBIO_COLORES.get(mcolors.to_hex(color), color)
    return eje.vlines(x, 0, y, colors=color, alpha=alfa, linewidth=1.0, label=etiqueta)


def eje_x_anios(eje, fechas):
    """Eje de fechas con una etiqueta por año (o cada 2 o 5 años si el periodo es largo) y marcas por mes/año"""
    import matplotlib.dates as mdates
    fechas = pd.DatetimeIndex(fechas)
    anios = (fechas.max().year - fechas.min().year + 1) if len(fechas) else 1
    paso = 1 if anios <= 8 else (2 if anios <= 16 else 5)
    eje.xaxis.set_major_locator(mdates.YearLocator(base=paso, month=1, day=1))
    eje.xaxis.set_major_formatter(mdates.DateFormatter('%Y'))
    eje.xaxis.set_minor_locator(mdates.MonthLocator() if anios <= 8 else mdates.YearLocator())


class TareaFondo(QObject):
    """Ejecuta funcion() en otro hilo y llama a al_terminar(resultado, error) en el hilo de la interfaz (la señal
    cruza de hilo en cola): la ventana no se congela mientras se leen los ficheros"""
    terminado = pyqtSignal(object, object)
    _vivas = set()

    def __init__(self, funcion, al_terminar):
        super().__init__()
        self.funcion = funcion
        self.al_terminar = al_terminar
        self.terminado.connect(self._fin)

    def lanzar(self):
        TareaFondo._vivas.add(self)
        threading.Thread(target=self._correr, daemon=True).start()
        return self

    def _correr(self):
        try:
            resultado, error = self.funcion(), None
        except Exception as e:
            resultado, error = None, e
        self.terminado.emit(resultado, error)

    def _fin(self, resultado, error):
        TareaFondo._vivas.discard(self)
        self.al_terminar(resultado, error)
