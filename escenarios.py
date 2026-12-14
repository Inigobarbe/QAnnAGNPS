# -*- coding: utf-8 -*-
"""Ventana del análisis de escenarios, rehecha como un panel (como la de resultados de AnnAGNPS).

Cada proyecto guardado es un escenario: la misma cuenca con otro manejo, otra práctica de conservación, otros
cultivos u otro clima. La ventana sirve para ver qué efecto tiene cada uno en la contaminación difusa:

- A la izquierda, los escenarios (con su color fijo y si les faltan resultados), el escenario de referencia
  (baseline) con el que se calculan los cambios en %, la variable (total o por hectárea), el periodo y el paso de
  tiempo, y los datos observados opcionales.
- A la derecha, una tarjeta por escenario con su media anual y su cambio respecto a la referencia, y varias vistas:
  serie temporal (con la precipitación opcional), acumulada, media anual, por año, estacionalidad (media de cada
  mes), curva de excedencia (picos), todas las variables a la vez (mapa de calor de cambios en %) y una tabla.
  Cada vista se puede guardar como imagen (Print Plot) o exportar a CSV.

Se reutilizan los widgets de scenario_analysis.ui que tienen conexiones en qannagnps.py (fechas, botones de
observados, Execute, Print Plot, información, cárcavas efímeras). Los radio buttons de la variable y del paso de
tiempo siguen existiendo (ocultos): calibration_selected_output y scenario_analysis_time_step los leen, y aquí se
mantienen sincronizados con el desplegable y los botones segmentados.
"""

import csv
import filecmp
import json
import os
import re

import numpy as np
import pandas as pd
import matplotlib.dates as mdates
from matplotlib.colors import TwoSlopeNorm
from matplotlib.figure import Figure

from qgis.PyQt import QtWidgets
from qgis.PyQt.QtCore import Qt, QSize, QTimer
from qgis.PyQt.QtGui import QIcon, QColor, QPixmap, QPainter, QFont, QStandardItem

from . import salidas_annagnps as sa

FICHERO_TBL = "AnnAGNPS_TBL_Gaging_Station_Data_Hyd.csv"
FICHERO_EG = "AnnAGNPS_SIM_Ephemeral_Gully_Summary.csv"
MESES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
VERDE = "#2e8b57"
ROJO = "#c0392b"
GRIS = "#8a96a3"

#Vistas: (clave, texto del botón, explicación que sale debajo del gráfico)
VISTAS = (
    ("serie", "Time series",
     "Value of each scenario at the chosen time step. Move the mouse over the graph to read every scenario on that "
     "date. Tick Precipitation to see the storms that cause each peak."),
    ("acumulada", "Cumulative",
     "Running total over the period: where the lines separate is when the scenarios behave differently (e.g. after "
     "a change of crop or tillage, or in the wet season)."),
    ("media", "Annual average",
     "Average per year of the period, the figure usually reported for diffuse pollution. The % is the change with "
     "respect to the baseline."),
    ("anios", "By year",
     "Total of each year: whether the effect of a scenario holds in wet and dry years or only in some of them."),
    ("meses", "Seasonality",
     "Average of each calendar month: in which season the load leaves the watershed and in which months a "
     "management practice helps most."),
    ("excedencia", "Exceedance",
     "Daily values sorted from the largest: the left part shows the big events, which carry most of the load. "
     "A practice that lowers the left of the curve reduces the peaks."),
    ("huella", "All variables",
     "Change (%) of every output at the outlet with respect to the baseline over the period: green, less than the "
     "baseline; red, more. One look shows whether a scenario reduces sediment but increases e.g. dissolved nitrogen."),
    ("tabla", "Table",
     "Key figures of each scenario over the period. Export CSV saves them."),
)
TEXTO_VISTA = {clave: (texto, ayuda) for clave, texto, ayuda in VISTAS}

#Variables de "All variables": (nombre, columna de AnnAGNPS_TBL_Gaging_Station_Data_Hyd.csv)
HUELLA = (
    ("Streamflow", "Total Streamflow [Mg]"),
    ("Direct runoff", "Direct Runoff [Mg]"),
    ("Sediment", "Sediment: All: Total [Mg]"),
    ("Sediment: sheet & rill", "Sediment: Sheet & Rill: Total [Mg]"),
    ("Nitrogen", "Nitrogen: Total [kg]"),
    ("Nitrogen: dissolved", "Nitrogen: Dissolved [kg]"),
    ("Phosphorus", "Phosphorus: Total [kg]"),
    ("Phosphorus: dissolved", "Phosphorus: Dissolved [kg]"),
    ("Organic carbon", "Organic Carbon: Total [kg]"),
    ("Pesticide", "Pesticide: Total [kg]"),
)

ESTILO = """
QLabel#titulo_escenarios { font-size: 15pt; font-weight: bold; color: #1f3b5c; }
QLabel#subtitulo_escenarios { color: #55606b; }
QLabel#titulo_vista_escenarios { font-size: 12pt; font-weight: bold; color: #1f3b5c; }
QLabel#subtitulo_vista_escenarios { color: #55606b; }
QLabel[ayuda="true"] { color: #6b7785; }
QLabel[badge="falta"] { color: #9a5b0a; background-color: #fdf0dc; border-radius: 8px; padding: 1px 7px; }
QPushButton[pill="true"] { background-color: #ffffff; color: #2c3e50; border: 1px solid #c3ccd4; border-radius: 13px;
                           padding: 4px 11px; }
QPushButton[pill="true"]:hover { background-color: #eef3f9; border-color: #3f6ea5; }
QPushButton[pill="true"]:checked { background-color: #3f6ea5; color: #ffffff; border-color: #3f6ea5; }
QPushButton[seg="true"] { background-color: #ffffff; color: #2c3e50; border: 1px solid #c3ccd4; border-radius: 0px;
                          padding: 4px 10px; }
QPushButton[seg="true"]:hover { background-color: #eef3f9; }
QPushButton[seg="true"]:checked { background-color: #3f6ea5; color: #ffffff; border-color: #3f6ea5; }
QPushButton[segPos="first"] { border-top-left-radius: 6px; border-bottom-left-radius: 6px; }
QPushButton[segPos="last"] { border-top-right-radius: 6px; border-bottom-right-radius: 6px; }
QFrame#fila_escenario { border-radius: 6px; }
QFrame#fila_escenario:hover { background-color: #f2f6fa; }
QLabel#rama_escenario { color: #9aa5b1; }
QLabel#detalle_escenario { color: #6b7785; font-size: 8.5pt; }
QToolButton#color_escenario { border: 1px solid transparent; border-radius: 4px; padding: 1px; background: transparent; }
QToolButton#color_escenario:hover { border-color: #3f6ea5; background-color: #ffffff; }
"""

#Colores que se ofrecen al pulsar la muestra de color de un escenario: los 10 automáticos (SCENARIO_PROJECT_COLORS de
#qannagnps.py) y otros bien distintos entre sí. Para cualquier otro, "More colors…" abre el selector de Qt
PALETA_ESCENARIOS = (
    "#3f6ea5", "#e67e22", "#2ecc71", "#c0392b", "#8e44ad", "#16a085", "#d4ac0d", "#e84393",
    "#607d8b", "#795548", "#1b2a6b", "#5dade2", "#0b6e4f", "#9ccc3a", "#f4d03f", "#ff6f61",
    "#7b241c", "#d7a1f9", "#00bcd4", "#a04000", "#ff00aa", "#212121", "#9e9e9e", "#556b2f",
)

ESTILO_PALETA = """
QToolButton#muestra_color { border: 2px solid transparent; border-radius: 5px; padding: 1px; background: transparent; }
QToolButton#muestra_color:hover { border-color: #8a96a3; }
QToolButton#muestra_color[actual="true"] { border-color: #1f3b5c; }
QLabel#titulo_paleta { color: #1f3b5c; padding: 0px 2px 2px 2px; }
QLabel#ayuda_paleta { color: #6b7785; font-size: 8pt; padding: 2px 2px 0px 2px; }
"""

#Escenario creado con "New scenario…" (qannagnps.nuevo_escenario): de qué proyecto sale y qué cambia
FICHERO_ESCENARIO = "qannagnps_scenario.json"


def leer_info_escenario(carpeta):
    """{"base_project", "description"} del escenario guardado en carpeta; {} si no es un escenario"""
    try:
        with open(os.path.join(carpeta, "Processing_inputs", FICHERO_ESCENARIO), encoding="utf-8") as f:
            datos = json.load(f)
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def ficheros_master(carpeta):
    """{sección: ruta} de los ficheros de annagnps_master.csv del proyecto guardado en carpeta ({} si no lo tiene)"""
    entradas = os.path.join(carpeta, "Processing_inputs")
    try:
        with open(os.path.join(entradas, "annagnps_master.csv"), encoding="utf-8-sig", errors="replace") as f:
            filas = list(csv.reader(f))
    except OSError:
        return {}
    ficheros = {}
    for fila in filas[1:]:
        if len(fila) > 1 and fila[0].strip() and fila[1].strip():
            relativa = fila[1].strip().replace("/", "\\").lstrip(".").lstrip("\\")
            ficheros[fila[0].strip()] = os.path.join(entradas, relativa)
    return ficheros


def entradas_cambiadas(carpeta, carpeta_base):
    """Secciones de AnnAGNPS cuyos ficheros difieren entre el escenario y su proyecto base (None si no se puede
    saber). Las Output Options no cuentan: solo dicen qué resultados se escriben (y Scenario analysis las cambia)"""
    actual, base = ficheros_master(carpeta), ficheros_master(carpeta_base)
    if not actual or not base:
        return None
    cambios = []
    for seccion in list(actual) + [s for s in base if s not in actual]:
        if seccion.lower().startswith("output options"):
            continue
        ruta, ruta_base = actual.get(seccion), base.get(seccion)
        if ruta is None:
            cambios.append(seccion + " (removed)")
        elif ruta_base is None:
            cambios.append(seccion + " (added)")
        else:
            existe, existe_base = os.path.isfile(ruta), os.path.isfile(ruta_base)
            if existe != existe_base or (existe and not filecmp.cmp(ruta, ruta_base, shallow=False)):
                cambios.append(seccion)
    return cambios


def num(valor):
    """Número legible: 1,234 / 12.3 / 0.123 / 1.2e-05"""
    if valor is None or (isinstance(valor, float) and not np.isfinite(valor)):
        return "–"
    a = abs(valor)
    if a == 0:
        return "0"
    if a >= 1000:
        return f"{valor:,.0f}"
    if a >= 10:
        return f"{valor:,.1f}"
    if a >= 0.01:
        return f"{valor:.2f}"
    return f"{valor:.2e}"


def cambio(valor, base):
    """Cambio en % respecto a la referencia, o None si no se puede calcular"""
    if base is None or valor is None or not np.isfinite(base) or base == 0:
        return None
    return (valor - base) / abs(base) * 100


def texto_cambio(c):
    if c is None:
        return "–"
    flecha = "▲" if c > 0.05 else ("▼" if c < -0.05 else "=")
    return f"{flecha} {abs(c):,.0f} %" if abs(c) >= 100 else f"{flecha} {abs(c):.1f} %"


def color_cambio(c, neutro=False):
    """Verde si baja y rojo si sube (contaminantes); azul/naranja si la variable no es buena ni mala (caudal)"""
    if c is None or abs(c) < 0.05:
        return GRIS
    if neutro:
        return sa.AZUL if c < 0 else sa.NARANJA
    return VERDE if c < 0 else ROJO


def icono_color(color, lado=14, marca=False, circulo=False):
    """Cuadrado redondeado (o círculo) del color; con marca, un punto blanco en el centro (color que ya usa otro
    escenario)"""
    pixmap = QPixmap(lado, lado)
    pixmap.fill(Qt.GlobalColor.transparent)
    pintor = QPainter(pixmap)
    pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
    pintor.setBrush(QColor(color))
    if circulo:
        pintor.setPen(QColor(QColor(color).darker(130)))
        pintor.drawEllipse(1, 1, lado - 3, lado - 3)
    else:
        pintor.setPen(Qt.PenStyle.NoPen)
        pintor.drawRoundedRect(1, 1, lado - 2, lado - 2, 3, 3)
    if marca:
        radio = max(2, lado // 6)
        pintor.setBrush(QColor("#ffffff"))
        pintor.setPen(QColor(0, 0, 0, 90))
        pintor.drawEllipse(lado // 2 - radio, lado // 2 - radio, 2 * radio, 2 * radio)
    pintor.end()
    return QIcon(pixmap)


def leer_area(ruta):
    """(área de drenaje, unidad) del pie de AnnAGNPS_TBL_Gaging_Station_Data_Hyd.csv ("Drainage Area = ,1.76, [ha],")"""
    try:
        with open(ruta, encoding="ISO-8859-1") as f:
            lineas = f.readlines()[-40:]
    except OSError:
        return None, None
    for linea in lineas:
        if linea.strip().lower().startswith("drainage area"):
            partes = [x.strip() for x in linea.split(",")]
            try:
                area = float(partes[1])
            except (IndexError, ValueError):
                return None, None
            unidad = partes[2].strip("[] ") if len(partes) > 2 and partes[2] else "ha"
            return (area if area > 0 else None), unidad
    return None, None


class PanelEscenarios:
    """Panel de la ventana de análisis de escenarios (p: el plugin)"""

    def __init__(self, p):
        from .qannagnps import FigureCanvas, BarraGrafico, CALIBRATION_OUTPUTS
        self.p = p
        self.d = p.dlg_scenario_analysis
        self.FigureCanvas, self.BarraGrafico, self.salidas = FigureCanvas, BarraGrafico, CALIBRATION_OUTPUTS
        self.cache = {}
        self.vista = "serie"
        self.manual = False
        self.pendiente = False
        self.marcados = None
        self.filas = {}
        self.base_de = {}
        self.info_escenarios = {}
        self.datos_export = None
        self.construir()

    #--------------------------------------------------------------------------------------------------- interfaz
    def icono(self, nombre):
        return QIcon(os.path.join(self.p.plugin_dir, "images", nombre))

    def tarjeta(self, nombre, titulo, imagen):
        """Tarjeta con su título (con nombre, para el botón de la visita guiada de esa sección)"""
        marco = QtWidgets.QFrame()
        marco.setObjectName(nombre)
        setattr(self.d, nombre, marco)
        capa = QtWidgets.QVBoxLayout(marco)
        capa.setContentsMargins(12, 10, 12, 12)
        capa.setSpacing(7)
        fila = QtWidgets.QHBoxLayout()
        fila.setSpacing(6)
        dibujo = QtWidgets.QLabel()
        dibujo.setPixmap(self.icono(imagen).pixmap(18, 18))
        etiqueta = QtWidgets.QLabel(titulo)
        etiqueta.setObjectName("titulo_" + nombre)
        setattr(self.d, "titulo_" + nombre, etiqueta)
        fuente = etiqueta.font()
        fuente.setBold(True)
        etiqueta.setFont(fuente)
        fila.addWidget(dibujo)
        fila.addWidget(etiqueta)
        fila.addStretch(1)
        capa.addLayout(fila)
        return marco, capa

    def ayuda(self, texto):
        etiqueta = QtWidgets.QLabel(texto)
        etiqueta.setWordWrap(True)
        etiqueta.setProperty("ayuda", True)
        return etiqueta

    def segmentado(self, opciones, al_elegir):
        """Botones unidos de los que solo uno está marcado: opciones = [(clave, texto, ayuda)]"""
        caja = QtWidgets.QWidget()
        fila = QtWidgets.QHBoxLayout(caja)
        fila.setContentsMargins(0, 0, 0, 0)
        fila.setSpacing(0)
        grupo = QtWidgets.QButtonGroup(caja)
        grupo.setExclusive(True)
        botones = {}
        for i, (clave, texto, ayuda) in enumerate(opciones):
            boton = QtWidgets.QPushButton(texto)
            boton.setCheckable(True)
            boton.setProperty("seg", True)
            boton.setProperty("segPos", "first" if i == 0 else ("last" if i == len(opciones) - 1 else "mid"))
            boton.setToolTip(ayuda)
            boton.setCursor(Qt.CursorShape.PointingHandCursor)
            boton.clicked.connect(lambda _=False, c=clave: al_elegir(c))
            grupo.addButton(boton)
            fila.addWidget(boton)
            botones[clave] = boton
        fila.addStretch(1)
        return caja, botones

    def construir(self):
        d, p = self.d, self.p
        raiz = QtWidgets.QWidget()
        raiz.setObjectName("panel_escenarios")
        raiz.setStyleSheet(ESTILO)
        principal = QtWidgets.QVBoxLayout(raiz)
        principal.setContentsMargins(12, 10, 12, 10)
        principal.setSpacing(10)

        #Cabecera
        cabecera = QtWidgets.QHBoxLayout()
        cabecera.setSpacing(10)
        logo = QtWidgets.QLabel()
        logo.setPixmap(self.icono("analysis_scenario.svg").pixmap(34, 34))
        textos = QtWidgets.QVBoxLayout()
        textos.setSpacing(0)
        titulo = QtWidgets.QLabel("Scenario analysis")
        titulo.setObjectName("titulo_escenarios")
        subtitulo = QtWidgets.QLabel("Compare saved projects of the same watershed (different management, conservation "
                                     "practices, crops or climate) and see how each one changes runoff, erosion and "
                                     "nutrient losses.")
        subtitulo.setObjectName("subtitulo_escenarios")
        subtitulo.setWordWrap(True)
        textos.addWidget(titulo)
        textos.addWidget(subtitulo)
        cabecera.addWidget(logo, 0, Qt.AlignmentFlag.AlignTop)
        cabecera.addLayout(textos, 1)
        d.button_ephemeral_gully.setText(" Ephemeral gully analysis")
        d.button_ephemeral_gully.setMaximumSize(16777215, 16777215)
        d.button_info.setText(" How to use it")
        d.button_info.setMaximumSize(16777215, 16777215)
        for boton in (d.button_info, d.button_ephemeral_gully):
            boton.setMinimumHeight(30)
            cabecera.addWidget(boton, 0, Qt.AlignmentFlag.AlignVCenter)
        principal.addLayout(cabecera)

        cuerpo = QtWidgets.QHBoxLayout()
        cuerpo.setSpacing(12)
        principal.addLayout(cuerpo, 1)

        #Columna de la izquierda (con barra de desplazamiento si no cabe)
        area = QtWidgets.QScrollArea()
        area.setWidgetResizable(True)
        area.setFixedWidth(345)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lateral = QtWidgets.QWidget()
        columna = QtWidgets.QVBoxLayout(lateral)
        columna.setContentsMargins(2, 2, 8, 2)
        columna.setSpacing(10)
        area.setWidget(lateral)
        cuerpo.addWidget(area)

        #Escenarios
        marco, capa = self.tarjeta("tarjeta_esc_escenarios", "Scenarios", "analysis_scenario.svg")
        capa.addWidget(self.ayuda("Each saved project is a scenario. Tick the ones to compare; each keeps its color "
                                  "(click its color dot to change it). Those made with 'New scenario…' appear under their base project."))
        self.lista = QtWidgets.QVBoxLayout()
        self.lista.setSpacing(1)
        capa.addLayout(self.lista)
        fila = QtWidgets.QHBoxLayout()
        self.b_todos = QtWidgets.QPushButton("All")
        self.b_ninguno = QtWidgets.QPushButton("None")
        self.b_todos.setToolTip("Tick every scenario that has results")
        self.b_ninguno.setToolTip("Untick every scenario")
        self.b_todos.clicked.connect(lambda: self.marcar_todos(True))
        self.b_ninguno.clicked.connect(lambda: self.marcar_todos(False))
        p.apply_flat_icon_style([self.b_todos, self.b_ninguno])
        fila.addWidget(self.b_todos)
        fila.addWidget(self.b_ninguno)
        fila.addStretch(1)
        #Llevar escenarios a otro ordenador (intercambio_proyectos.py): los proyectos guardados están en la carpeta de
        #proyectos guardados de cada ordenador
        self.b_exportar_proyectos = QtWidgets.QPushButton(" Export…")
        self.b_exportar_proyectos.setObjectName("exportar_proyectos_escenarios")
        self.b_exportar_proyectos.setIcon(self.icono("save.svg"))
        self.b_exportar_proyectos.setToolTip("Save the ticked scenarios (with their inputs and results) in one .zip "
                                             "file, to take them to another computer")
        self.b_exportar_proyectos.clicked.connect(lambda: p.exportar_proyectos(d, self.marcados_actuales()))
        self.b_importar_proyectos = QtWidgets.QPushButton(" Import…")
        self.b_importar_proyectos.setObjectName("importar_proyectos_escenarios")
        self.b_importar_proyectos.setIcon(self.icono("folder.svg"))
        self.b_importar_proyectos.setToolTip("Add the scenarios of a .zip file made with Export… (e.g. on another "
                                             "computer) to the saved projects of this computer")
        self.b_importar_proyectos.clicked.connect(lambda: p.importar_proyectos(d))
        p.apply_flat_icon_style([self.b_exportar_proyectos, self.b_importar_proyectos])
        fila.addWidget(self.b_exportar_proyectos)
        fila.addWidget(self.b_importar_proyectos)
        capa.addLayout(fila)
        linea = QtWidgets.QFrame()
        linea.setFrameShape(QtWidgets.QFrame.Shape.HLine)
        linea.setStyleSheet("color: #e3e7eb;")
        capa.addWidget(linea)
        fila = QtWidgets.QHBoxLayout()
        etiqueta = QtWidgets.QLabel("Baseline")
        etiqueta.setStyleSheet("font-weight: bold;")
        self.combo_base = QtWidgets.QComboBox()
        self.combo_base.setObjectName("combo_base_escenarios")
        self.combo_base.setToolTip("Reference scenario (usually the current management): the changes in % of the "
                                   "other scenarios are relative to it")
        self.combo_base.currentIndexChanged.connect(lambda _: self.actualizar())
        fila.addWidget(etiqueta)
        fila.addWidget(self.combo_base, 1)
        capa.addLayout(fila)
        capa.addWidget(self.ayuda("The % changes are relative to the baseline, usually the current management."))
        d.execute_scenario.setIcon(self.icono("run_model.svg"))
        d.execute_scenario.setMinimumHeight(30)
        capa.addWidget(d.execute_scenario)
        columna.addWidget(marco)

        #Variable
        marco, capa = self.tarjeta("tarjeta_esc_variable", "Variable", "chart_line.svg")
        self.combo_variable = QtWidgets.QComboBox()
        self.combo_variable.setObjectName("combo_variable_escenarios")
        self.combo_variable.setMaxVisibleItems(25)
        modelo = self.combo_variable.model()
        categoria = None
        for cat, clave, texto, _, _ in self.salidas:
            if cat != categoria:
                categoria = cat
                cabecera_cat = QStandardItem(cat.upper())
                cabecera_cat.setFlags(Qt.ItemFlag.NoItemFlags)
                fuente = QFont()
                fuente.setBold(True)
                cabecera_cat.setFont(fuente)
                cabecera_cat.setForeground(QColor(sa.AZUL))
                modelo.appendRow(cabecera_cat)
            self.combo_variable.addItem("    " + texto, clave)
        self.combo_variable.currentIndexChanged.connect(self.variable_elegida)
        capa.addWidget(self.combo_variable)
        caja, self.botones_unidad = self.segmentado(
            [("total", "Total", "Mass leaving the watershed outlet (Mg or kg)"),
             ("ha", "Per hectare", "Divided by the drainage area of each project (Mg/ha or kg/ha): to compare "
                                   "watersheds of different size, and the usual way of reporting diffuse pollution")],
            self.unidad_elegida)
        self.botones_unidad["total"].setChecked(True)
        capa.addWidget(caja)
        columna.addWidget(marco)

        #Periodo y paso de tiempo
        marco, capa = self.tarjeta("tarjeta_esc_periodo", "Period and time step", "calendar.svg")
        rejilla = QtWidgets.QGridLayout()
        rejilla.setHorizontalSpacing(8)
        rejilla.setVerticalSpacing(6)
        for i, (texto, campo) in enumerate((("From", d.start_date), ("To", d.end_date))):
            campo.setMinimumSize(0, 0)
            campo.setPlaceholderText("yyyy-mm-dd")
            campo.setToolTip("Type a date (yyyy-mm-dd) and press Enter to zoom into a shorter period")
            rejilla.addWidget(QtWidgets.QLabel(texto), 0, 2 * i)
            rejilla.addWidget(campo, 0, 2 * i + 1)
        rejilla.setColumnStretch(1, 1)
        rejilla.setColumnStretch(3, 1)
        capa.addLayout(rejilla)
        fila = QtWidgets.QHBoxLayout()
        caja, self.botones_paso = self.segmentado(
            [("Daily", "Daily", "One value per day"), ("Monthly", "Monthly", "Sum of each month"),
             ("Annual", "Annual", "Sum of each year")], self.paso_elegido)
        self.botones_paso["Daily"].setChecked(True)
        self.b_periodo = QtWidgets.QPushButton(" Whole period")
        self.b_periodo.setIcon(self.icono("refresh.svg"))
        self.b_periodo.setToolTip("Show the whole simulated period again")
        self.b_periodo.clicked.connect(self.periodo_completo)
        p.apply_flat_icon_style([self.b_periodo])
        fila.addWidget(caja, 1)
        fila.addWidget(self.b_periodo)
        capa.addLayout(fila)
        columna.addWidget(marco)

        #Datos observados
        marco, capa = self.tarjeta("tarjeta_esc_observados", "Observed data (optional)", "filter.svg")
        capa.addWidget(self.ayuda("A CSV file (date dd/mm/yyyy, value) with measurements at the outlet, drawn as dots "
                                  "in the time series (in Total units)."))
        fila = QtWidgets.QHBoxLayout()
        fila.setSpacing(6)
        d.observed_path.setPlaceholderText("No file")
        fila.addWidget(d.observed_path, 1)
        fila.addWidget(d.browse_observed)
        fila.addWidget(d.clear_observed)
        capa.addLayout(fila)
        columna.addWidget(marco)
        columna.addStretch(1)

        #Derecha: tarjetas de cifras y gráfico
        derecha = QtWidgets.QVBoxLayout()
        derecha.setSpacing(10)
        cuerpo.addLayout(derecha, 1)
        self.area_kpi = QtWidgets.QScrollArea()
        self.area_kpi.setObjectName("area_kpi_escenarios")
        d.area_kpi_escenarios = self.area_kpi
        self.area_kpi.setWidgetResizable(True)
        self.area_kpi.setFixedHeight(112)
        self.area_kpi.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        contenedor = QtWidgets.QWidget()
        self.fila_kpi = QtWidgets.QHBoxLayout(contenedor)
        self.fila_kpi.setContentsMargins(0, 0, 0, 6)
        self.fila_kpi.setSpacing(10)
        self.area_kpi.setWidget(contenedor)
        derecha.addWidget(self.area_kpi)

        marco, capa = self.tarjeta("tarjeta_esc_grafico", "Views", "bar_graph.svg")
        #Sin la fila de título: la fila de vistas hace de título (el QLabel queda, oculto, para la visita guiada)
        fila_titulo = capa.itemAt(0).layout()
        for i in range(fila_titulo.count()):
            if fila_titulo.itemAt(i).widget() is not None:
                fila_titulo.itemAt(i).widget().hide()
        capa.removeItem(fila_titulo)
        barra_vistas = QtWidgets.QWidget()
        barra_vistas.setObjectName("barra_vistas_escenarios")
        d.barra_vistas_escenarios = barra_vistas
        fila = QtWidgets.QHBoxLayout(barra_vistas)
        fila.setContentsMargins(0, 0, 0, 0)
        fila.setSpacing(5)
        self.grupo_vistas = QtWidgets.QButtonGroup(barra_vistas)
        self.botones_vista = {}
        for clave, texto, ayuda in VISTAS:
            boton = QtWidgets.QPushButton(texto)
            boton.setCheckable(True)
            boton.setProperty("pill", True)
            boton.setToolTip(ayuda)
            boton.setCursor(Qt.CursorShape.PointingHandCursor)
            boton.clicked.connect(lambda _=False, c=clave: self.vista_elegida(c))
            self.grupo_vistas.addButton(boton)
            fila.addWidget(boton)
            self.botones_vista[clave] = boton
        fila.addStretch(1)
        self.botones_vista[self.vista].setChecked(True)
        capa.addWidget(barra_vistas)

        fila = QtWidgets.QHBoxLayout()
        textos = QtWidgets.QVBoxLayout()
        textos.setSpacing(0)
        self.lbl_vista = QtWidgets.QLabel()
        self.lbl_vista.setObjectName("titulo_vista_escenarios")
        self.lbl_detalle = QtWidgets.QLabel()
        self.lbl_detalle.setObjectName("subtitulo_vista_escenarios")
        self.lbl_detalle.setWordWrap(True)
        textos.addWidget(self.lbl_vista)
        textos.addWidget(self.lbl_detalle)
        fila.addLayout(textos, 1)
        self.chk_lluvia = QtWidgets.QCheckBox("Precipitation")
        self.chk_lluvia.setToolTip("Rainfall and snowfall of the baseline (or the first scenario), as bars hanging "
                                   "from the top of the graph")
        self.chk_lluvia.toggled.connect(lambda _: self.actualizar())
        fila.addWidget(self.chk_lluvia, 0, Qt.AlignmentFlag.AlignBottom)
        capa.addLayout(fila)

        self.paginas = QtWidgets.QStackedWidget()
        pagina = QtWidgets.QWidget()
        capa_grafico = QtWidgets.QVBoxLayout(pagina)
        capa_grafico.setContentsMargins(0, 0, 0, 0)
        self.lienzo = self.FigureCanvas(Figure(figsize=(9, 5)))
        self.lienzo.setMinimumHeight(260)
        p.canvas_scenario = self.lienzo
        capa_grafico.addWidget(self.lienzo, 1)
        self.paginas.addWidget(pagina)
        self.tabla = QtWidgets.QTableWidget()
        self.tabla.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabla.verticalHeader().hide()
        self.tabla.setAlternatingRowColors(True)
        self.tabla.setStyleSheet("alternate-background-color: #f6f8fa;")
        self.paginas.addWidget(self.tabla)
        capa.addWidget(self.paginas, 1)

        self.lbl_ayuda_vista = self.ayuda("")
        capa.addWidget(self.lbl_ayuda_vista)
        fila = QtWidgets.QHBoxLayout()
        self.barra_grafico = self.BarraGrafico(self.lienzo, d, coordinates=False)
        self.barra_grafico.setIconSize(QSize(18, 18))
        self.barra_grafico.setStyleSheet("QToolBar { background: transparent; border: none; }")
        fila.addWidget(self.barra_grafico)
        fila.addStretch(1)
        self.b_exportar = QtWidgets.QPushButton(" Export CSV")
        self.b_exportar.setIcon(self.icono("save.svg"))
        self.b_exportar.setToolTip("Save the data of this view as a CSV file")
        self.b_exportar.clicked.connect(self.exportar)
        p.apply_flat_icon_style([self.b_exportar])
        fila.addWidget(self.b_exportar)
        d.print_graph.setToolTip("Save the graph as an image (PNG, JPG or PDF), choosing its resolution")
        d.print_graph.clicked.connect(self.imprimir)
        fila.addWidget(d.print_graph)
        capa.addLayout(fila)
        derecha.addWidget(marco, 1)

        #El diseño antiguo se oculta (sus radio buttons siguen existiendo, ocultos)
        rejilla = d.layout()
        for viejo in (d.frame, d.frame_2, d.frame_4, d.frame_3):
            rejilla.removeWidget(viejo)
            viejo.hide()
        for i in reversed(range(rejilla.count())):
            elemento = rejilla.itemAt(i)
            if elemento.layout() is d.horizontalLayout_header:
                rejilla.takeAt(i)
        for r in range(rejilla.rowCount()):
            rejilla.setRowStretch(r, 0)
        for c in range(rejilla.columnCount()):
            rejilla.setColumnStretch(c, 0)
        rejilla.setContentsMargins(0, 0, 0, 0)
        rejilla.addWidget(raiz, 0, 0, 1, max(1, rejilla.columnCount()))
        rejilla.setRowStretch(0, 1)
        rejilla.setColumnStretch(0, 1)
        d.setWindowFlags(d.windowFlags() | Qt.WindowType.WindowMaximizeButtonHint | Qt.WindowType.WindowMinimizeButtonHint)
        d.setSizeGripEnabled(True)
        pantalla = QtWidgets.QApplication.primaryScreen().availableGeometry()
        d.resize(min(1340, int(pantalla.width() * 0.94)), min(860, int(pantalla.height() * 0.92)))
        d.setMinimumSize(0, 0)
        self.sincronizar_desde_radios()

    #--------------------------------------------------------------------------------------------- escenarios
    def carpeta(self, proyecto):
        return os.path.join(self.p.carpeta_guardar_proyectos, proyecto)

    def fuente(self):
        return self.p.calibration_selected_output(self.d)[3]

    def fichero_necesario(self):
        return FICHERO_EG if self.fuente() == "ephemeral_gully" else FICHERO_TBL

    def tiene_resultados(self, proyecto):
        return os.path.isfile(os.path.join(self.carpeta(proyecto), "Processing_outputs", self.fichero_necesario()))

    def marcados_actuales(self):
        return [n for n, cb in getattr(self.p, "checkboxes_project_scenario", {}).items() if cb.isChecked()]

    def recargar_proyectos(self):
        """Lista de escenarios (proyectos guardados), conservando los marcados. La primera vez se marca el proyecto
        abierto en la ventana principal, si tiene resultados"""
        if getattr(self.p, "checkboxes_project_scenario", None):
            self.marcados = set(self.marcados_actuales())
        while self.lista.count():
            elemento = self.lista.takeAt(0)
            if elemento.widget() is not None:
                elemento.widget().blockSignals(True)
                #Oculta ya: deleteLater espera al bucle de eventos y mientras tanto la fila vieja se pintaba encima
                elemento.widget().hide()
                elemento.widget().deleteLater()
        nombres = self.p.proyectos_guardados()
        self.leer_escenarios(nombres)
        if self.marcados is None:
            #El proyecto abierto y, si es un escenario, su proyecto base
            abierto = self.p.dlg.name_of_project.text().strip().lower()
            self.marcados = {n for n in nombres if n.lower() == abierto and self.tiene_resultados(n)}
            for n in list(self.marcados):
                base = self.base_de.get(n)
                if base and self.tiene_resultados(base):
                    self.marcados.add(base)
        self.p.checkboxes_project_scenario = {}
        self.filas = {}
        self.botones_color = {}
        for nombre, nivel in self.orden_arbol(nombres):
            fila = QtWidgets.QFrame()
            fila.setObjectName("fila_escenario")
            vertical = QtWidgets.QVBoxLayout(fila)
            vertical.setContentsMargins(4 + 16 * max(nivel - 1, 0), 2, 4, 2)
            vertical.setSpacing(0)
            capa = QtWidgets.QHBoxLayout()
            capa.setSpacing(6)
            if nivel:
                rama = QtWidgets.QLabel("└")
                rama.setObjectName("rama_escenario")
                capa.addWidget(rama)
            #Muestra del color del escenario: al pulsarla se elige otro
            boton_color = QtWidgets.QToolButton()
            boton_color.setObjectName("color_escenario")
            boton_color.setIconSize(QSize(16, 16))
            boton_color.setIcon(icono_color(self.p.scenario_project_color(nombre), 16, circulo=True))
            boton_color.setToolTip("Change the color of this scenario in the graphs")
            boton_color.setCursor(Qt.CursorShape.PointingHandCursor)
            boton_color.clicked.connect(lambda _=False, n=nombre, b=boton_color: self.elegir_color(n, b))
            capa.addWidget(boton_color)
            self.botones_color[nombre] = boton_color
            casilla = QtWidgets.QCheckBox(nombre)
            casilla.setChecked(nombre in self.marcados)
            casilla.toggled.connect(lambda marcado, n=nombre: self.al_marcar(n, marcado))
            estado = QtWidgets.QLabel("no results")
            estado.setProperty("badge", "falta")
            capa.addWidget(casilla, 1)
            capa.addWidget(estado)
            vertical.addLayout(capa)
            detalle = self.detalle_escenario(nombre)
            if detalle:
                etiqueta = QtWidgets.QLabel(detalle)
                etiqueta.setObjectName("detalle_escenario")
                etiqueta.setWordWrap(True)
                etiqueta.setContentsMargins(62 + (14 if nivel else 0), 0, 0, 2)
                vertical.addWidget(etiqueta)
            self.lista.addWidget(fila)
            self.p.checkboxes_project_scenario[nombre] = casilla
            self.filas[nombre] = (casilla, estado)
        if not nombres:
            self.lista.addWidget(self.ayuda("There are no saved projects yet. Run AnnAGNPS in a project and save it: "
                                            "each saved project is a scenario."))
        self.actualizar_estado_proyectos()

    def leer_escenarios(self, nombres):
        """De cada proyecto guardado: su proyecto base si es un escenario (self.base_de, solo si el base también está
        guardado), su descripción y las entradas que cambian respecto al base (self.info_escenarios)"""
        por_minusculas = {n.lower(): n for n in nombres}
        self.base_de, self.info_escenarios = {}, {}
        for nombre in nombres:
            info = leer_info_escenario(self.carpeta(nombre))
            base_escrito = str(info.get("base_project") or "").strip()
            base = por_minusculas.get(base_escrito.lower())
            cambios = None
            if base and base != nombre:
                self.base_de[nombre] = base
                cambios = entradas_cambiadas(self.carpeta(nombre), self.carpeta(base))
            self.info_escenarios[nombre] = {"base": base_escrito, "base_guardado": bool(base) and base != nombre,
                                            "descripcion": str(info.get("description") or "").strip(),
                                            "cambios": cambios}
        #Un ciclo (p. ej. carpetas copiadas a mano) dejaría proyectos sin raíz: se corta
        for nombre in list(self.base_de):
            visto, actual = {nombre}, self.base_de.get(nombre)
            while actual is not None:
                if actual in visto:
                    self.base_de.pop(nombre, None)
                    break
                visto.add(actual)
                actual = self.base_de.get(actual)

    def orden_arbol(self, nombres):
        """[(nombre, nivel)]: cada proyecto seguido de sus escenarios (nivel 1, 2... si son escenarios de escenarios)"""
        hijos = {}
        for nombre in nombres:
            hijos.setdefault(self.base_de.get(nombre), []).append(nombre)
        orden = []
        def anadir(nombre, nivel):
            orden.append((nombre, nivel))
            for hijo in sorted(hijos.get(nombre, []), key=str.lower):
                anadir(hijo, nivel + 1)
        for raiz in hijos.get(None, []):
            anadir(raiz, 0)
        return orden

    def detalle_escenario(self, nombre):
        """Línea bajo el nombre de un escenario: su descripción y las entradas que cambian respecto a su base"""
        info = self.info_escenarios.get(nombre) or {}
        if not info.get("base"):
            return ""
        partes = []
        if info["descripcion"]:
            partes.append(info["descripcion"])
        if not info["base_guardado"]:
            partes.append(f"from {info['base']} (not saved)")
        elif info["cambios"] == []:
            partes.append("same inputs as " + info["base"])
        elif info["cambios"]:
            partes.append("changes: " + ", ".join(c.replace(" Data", "") for c in info["cambios"]))
        return " · ".join(partes)

    def al_marcar(self, nombre, marcado):
        """Al marcar un escenario se marca también su proyecto base (si tiene resultados), que es con el que se suele
        comparar; se puede desmarcar después"""
        base = self.base_de.get(nombre)
        if marcado and base in self.filas and self.tiene_resultados(base):
            casilla_base = self.filas[base][0]
            if not casilla_base.isChecked():
                casilla_base.blockSignals(True)
                casilla_base.setChecked(True)
                casilla_base.blockSignals(False)
        self.actualizar()

    def elegir_color(self, nombre, boton):
        """Menú para cambiar el color de un escenario: paleta de colores bien distintos (los que ya usa otro escenario
        marcado llevan un punto blanco), "More colors…" con el selector de Qt y "Automatic color" para volver al de
        siempre. El color elegido se guarda (qannagnps.set_scenario_color) y se usa en todos los gráficos"""
        actual = QColor(self.p.scenario_project_color(nombre)).name()
        usados = {}
        for otro in self.marcados_actuales():
            if otro != nombre:
                usados.setdefault(QColor(self.p.scenario_project_color(otro)).name(), []).append(otro)

        menu = QtWidgets.QMenu(boton)
        caja = QtWidgets.QWidget()
        caja.setStyleSheet(ESTILO_PALETA)
        vertical = QtWidgets.QVBoxLayout(caja)
        vertical.setContentsMargins(8, 6, 8, 4)
        vertical.setSpacing(4)
        titulo = QtWidgets.QLabel(f"Color of <b>{nombre}</b>")
        titulo.setObjectName("titulo_paleta")
        vertical.addWidget(titulo)
        rejilla = QtWidgets.QGridLayout()
        rejilla.setSpacing(2)
        for i, color in enumerate(PALETA_ESCENARIOS):
            muestra = QtWidgets.QToolButton()
            muestra.setObjectName("muestra_color")
            muestra.setProperty("actual", color == actual)
            muestra.setIconSize(QSize(20, 20))
            muestra.setIcon(icono_color(color, 20, marca=color in usados))
            muestra.setCursor(Qt.CursorShape.PointingHandCursor)
            muestra.setToolTip(("Current color" if color == actual else "")
                               + (("\n" if color == actual else "") + "Already used by: " + ", ".join(usados[color])
                                  if color in usados else ""))
            muestra.clicked.connect(lambda _=False, c=color: (menu.close(), self.cambiar_color(nombre, c)))
            rejilla.addWidget(muestra, i // 8, i % 8)
        vertical.addLayout(rejilla)
        if usados:
            nota = QtWidgets.QLabel("A white dot marks colors already used by another ticked scenario.")
            nota.setObjectName("ayuda_paleta")
            nota.setWordWrap(True)
            vertical.addWidget(nota)
        accion_paleta = QtWidgets.QWidgetAction(menu)
        accion_paleta.setDefaultWidget(caja)
        menu.addAction(accion_paleta)
        menu.addSeparator()
        mas = menu.addAction("More colors…")
        personalizado = nombre in self.p.scenario_custom_colors()
        automatico = menu.addAction(icono_color(self.p.scenario_automatic_color(nombre)), "Automatic color")
        automatico.setEnabled(personalizado)
        automatico.setToolTip("Go back to the color the plugin gives this scenario by default")

        elegida = menu.exec(boton.mapToGlobal(boton.rect().bottomLeft()))
        if elegida is mas:
            color = QtWidgets.QColorDialog.getColor(QColor(actual), self.d, f"Color of {nombre}")
            if color.isValid():
                self.cambiar_color(nombre, color.name())
        elif elegida is automatico:
            self.cambiar_color(nombre, None)

    def cambiar_color(self, nombre, color):
        """Guarda el color (None: el automático) y lo aplica a la lista, la referencia, las tarjetas y los gráficos"""
        if not self.p.set_scenario_color(nombre, color):
            return
        boton = self.botones_color.get(nombre)
        if boton is not None:
            boton.setIcon(icono_color(self.p.scenario_project_color(nombre), 16, circulo=True))
        self.actualizar()
        #La ventana de cárcavas efímeras usa los mismos colores
        gully = getattr(self.p, "dlg_ephemeral_gully_analysis", None)
        if gully is not None and gully.isVisible():
            try:
                self.p.update_ephemeral_gully_graph()
            except Exception:
                pass

    def base_por_defecto(self, con_resultados):
        """Referencia si el usuario no ha elegido otra: el proyecto marcado del que salen otros escenarios marcados
        (el más alto del árbol); si no hay ninguno, el primero"""
        marcados = set(con_resultados)
        candidatos = [n for n in con_resultados if any(self.base_de.get(m) == n for m in marcados)]
        for candidato in candidatos:
            if self.base_de.get(candidato) not in marcados:
                return candidato
        return candidatos[0] if candidatos else (con_resultados[0] if con_resultados else None)

    def actualizar_estado_proyectos(self):
        """Marca de los escenarios sin los resultados de la variable elegida, botón de ejecutar y referencia"""
        fichero = self.fichero_necesario()
        for nombre, (casilla, estado) in self.filas.items():
            ruta = os.path.join(self.carpeta(nombre), "Processing_outputs", fichero)
            tiene = os.path.isfile(ruta)
            estado.setVisible(not tiene)
            estado.setToolTip("" if tiene else f"{fichero} is missing: tick it and press the Run button below to run "
                                               "AnnAGNPS with this output")
            info = getattr(self, "info_escenarios", {}).get(nombre) or {}
            origen = ""
            if info.get("base"):
                origen = f"\nScenario of {info['base']}" + (f": {info['descripcion']}" if info["descripcion"] else "")
                if info.get("cambios"):
                    origen += "\nInputs that differ from it: " + ", ".join(info["cambios"])
            if os.path.isfile(os.path.join(self.carpeta(nombre), "qannagnps_scenario_only.json")):
                origen += "\nImported with only its scenario data: it can be compared, not opened or run"
            casilla.setToolTip(self.carpeta(nombre) + origen + (f"\nResults of {pd.Timestamp(os.path.getmtime(ruta), unit='s'):%d/%m/%Y %H:%M}"
                                                                if tiene else "\nWithout the results of this variable"))
        faltan = [n for n in self.marcados_actuales() if not self.tiene_resultados(n)]
        boton = self.d.execute_scenario
        if faltan:
            boton.setText(f" Run AnnAGNPS for {len(faltan)} scenario{'s' if len(faltan) > 1 else ''} without results")
            boton.setEnabled(True)
        else:
            boton.setText(" Run missing results")
            boton.setEnabled(False)
        boton.setToolTip("Runs AnnAGNPS again for the ticked scenarios that don't have the output of this variable, "
                         "after enabling it in their Output Options.\nNew runs already write it by default "
                         "('Scenario analysis' box of Processing).")
        #Referencia: entre los marcados con resultados
        con_resultados = [n for n in self.marcados_actuales() if self.tiene_resultados(n)]
        actual = self.combo_base.currentData()
        self.combo_base.blockSignals(True)
        self.combo_base.clear()
        self.combo_base.addItem("No baseline", None)
        for nombre in con_resultados:
            self.combo_base.addItem(icono_color(self.p.scenario_project_color(nombre)), nombre, nombre)
        indice = self.combo_base.findData(actual) if actual else -1
        if indice < 0 and con_resultados:
            indice = self.combo_base.findData(self.base_por_defecto(con_resultados))
        self.combo_base.setCurrentIndex(max(indice, 0))
        self.combo_base.blockSignals(False)

    def marcar_todos(self, valor):
        for nombre, (casilla, _) in self.filas.items():
            casilla.blockSignals(True)
            casilla.setChecked(valor and self.tiene_resultados(nombre))
            casilla.blockSignals(False)
        self.actualizar()

    def mostrar(self):
        self.recargar_proyectos()
        self.actualizar()
        self.d.show()
        self.d.raise_()
        self.d.activateWindow()

    #------------------------------------------------------------------------------------------ controles
    def sincronizar_desde_radios(self):
        """Desplegable de la variable y botones del paso de tiempo según los radio buttons (ocultos)"""
        clave = self.p.calibration_selected_output(self.d)[1]
        self.combo_variable.blockSignals(True)
        self.combo_variable.setCurrentIndex(max(self.combo_variable.findData(clave), 0))
        self.combo_variable.blockSignals(False)
        self.botones_paso[self.p.scenario_analysis_time_step()].setChecked(True)

    def variable_elegida(self, _=None):
        clave = self.combo_variable.currentData()
        radio = self.d.output_radios.get(clave)
        if radio is not None:
            radio.blockSignals(True)
            for otro in self.d.output_radios.values():
                otro.blockSignals(True)
                otro.setChecked(otro is radio)
                otro.blockSignals(False)
        self.actualizar_estado_proyectos()
        self.actualizar()

    def paso_elegido(self, clave):
        radios = {"Daily": self.d.daily, "Monthly": self.d.monthly, "Annual": self.d.annual}
        for nombre, radio in radios.items():
            radio.blockSignals(True)
            radio.setChecked(nombre == clave)
            radio.blockSignals(False)
        self.actualizar()

    def unidad_elegida(self, _clave):
        self.actualizar()

    def por_ha(self):
        return self.botones_unidad["ha"].isChecked()

    def vista_elegida(self, clave):
        self.vista = clave
        self.actualizar()

    def periodo_completo(self):
        self.manual = False
        self.actualizar()

    #-------------------------------------------------------------------------------------------------- datos
    def _cacheado(self, ruta, leer):
        try:
            momento = os.path.getmtime(ruta)
        except OSError:
            return None
        guardado = self.cache.get(ruta)
        if guardado and guardado[0] == momento:
            return guardado[1]
        try:
            valor = leer()
        except Exception:
            valor = None
        self.cache[ruta] = (momento, valor)
        return valor

    def tabla_salida(self, proyecto):
        """(tabla diaria del outlet con las columnas numéricas, área de drenaje, unidad del área) o None"""
        carpeta = self.carpeta(proyecto)
        ruta = os.path.join(carpeta, "Processing_outputs", FICHERO_TBL)

        def leer():
            df = self.p.read_gaging_station_table(carpeta)
            columnas = [c for c in df.columns if "[" in c]
            salida = pd.DataFrame({"date": df["date"].values})
            for c in columnas:
                salida[c] = pd.to_numeric(df[c].astype(str).str.strip(), errors="coerce").fillna(0).values
            area, unidad = leer_area(ruta)
            return salida.sort_values("date").reset_index(drop=True), area, unidad
        return self._cacheado(ruta, leer)

    def serie_diaria(self, proyecto, fuente, columna):
        """DataFrame (date, value) diario de la variable elegida, o None"""
        if fuente == "gaging_station":
            datos = self.tabla_salida(proyecto)
            if datos is None or columna not in datos[0].columns:
                return None
            serie = datos[0][["date", columna]].rename(columns={columna: "value"})
        else:
            carpeta = self.carpeta(proyecto)
            ruta = os.path.join(carpeta, "Processing_outputs", FICHERO_EG)
            serie = self._cacheado(ruta, lambda: self.p.read_ephemeral_gully_summary(carpeta, columna))
            if serie is None:
                return None
            serie = serie.copy()
            serie["value"] = pd.to_numeric(serie["value"], errors="coerce").fillna(0)
        if self.por_ha():
            datos = self.tabla_salida(proyecto)
            area = datos[1] if datos else None
            if not area:
                return None
            serie = serie.assign(value=serie["value"] / area)
        return serie

    def unidades(self, etiqueta):
        """(nombre de la variable sin unidades, unidades) según Total / Per hectare"""
        encontrado = re.search(r"\(([^)]+)\)\s*$", etiqueta)
        unidad = encontrado.group(1) if encontrado else ""
        nombre = re.sub(r"\s*\([^)]*\)\s*$", "", etiqueta)
        if self.por_ha():
            unidad = f"{unidad}/ha" if unidad else "per ha"
        return nombre, unidad

    def anios_simulados(self, nombre, serie, inicio, fin):
        """Años que simula el escenario dentro del periodo: de la tabla diaria del outlet (un día por fila) o, si no la
        tiene, de la propia serie"""
        tabla = self.tabla_salida(nombre)
        fechas = tabla[0]["date"] if tabla is not None else serie["date"]
        fechas = fechas[(fechas >= inicio) & (fechas <= fin)]
        if not len(fechas):
            return None
        return ((fechas.max() - fechas.min()).days + 1) / 365.25

    @staticmethod
    def agregar(serie, paso):
        if paso == "Daily" or serie.empty:
            return serie
        return serie.set_index("date")["value"].resample("MS" if paso == "Monthly" else "YS").sum().reset_index()

    def fecha_campo(self, campo):
        try:
            return pd.Timestamp(campo.text().strip())
        except Exception:
            return None

    def calcular(self):
        d, p = self.d, self.p
        _, clave, etiqueta, fuente, columna = p.calibration_selected_output(d)
        nombre_var, unidad = self.unidades(etiqueta)
        marcados = self.marcados_actuales()
        diarios = {}
        sin_area = []
        for proyecto in marcados:
            if not self.tiene_resultados(proyecto):
                continue
            serie = self.serie_diaria(proyecto, fuente, columna)
            if serie is None:
                if self.por_ha():
                    sin_area.append(proyecto)
                continue
            diarios[proyecto] = serie
        inicio = fin = None
        if diarios:
            inicio = min(s["date"].min() for s in diarios.values())
            fin = max(s["date"].max() for s in diarios.values())
            #Las fechas escritas por el usuario se mantienen hasta "Whole period"; si no, todo el periodo simulado
            if self.manual:
                inicio = self.fecha_campo(d.start_date) or inicio
                fin = self.fecha_campo(d.end_date) or fin
                if fin < inicio:
                    inicio, fin = fin, inicio
            for campo, fecha in ((d.start_date, inicio), (d.end_date, fin)):
                campo.blockSignals(True)
                campo.setText(fecha.strftime("%Y-%m-%d"))
                campo.blockSignals(False)
        filtrados = {n: s[(s["date"] >= inicio) & (s["date"] <= fin)].reset_index(drop=True) for n, s in diarios.items()}
        anios = ((fin - inicio).days + 1) / 365.25 if inicio is not None else None
        paso = p.scenario_analysis_time_step()
        totales = {n: float(s["value"].sum()) for n, s in filtrados.items()}
        #Media anual de cada escenario sobre los años que él simula dentro del periodo (los proyectos pueden cubrir
        #periodos distintos: dividir por el periodo de todos juntos daba medias demasiado bajas). Los cambios en % se
        #calculan sobre estas medias, que sí son comparables
        anios_p = {n: self.anios_simulados(n, s, inicio, fin) for n, s in filtrados.items()}
        medias = {n: totales[n] / anios_p[n] if anios_p[n] else None for n in totales}
        base = self.combo_base.currentData()
        base = base if base in filtrados else None
        cambios = {n: cambio(m, medias[base]) if base else None for n, m in medias.items()}
        periodos = {(round(a, 2) if a else None) for a in anios_p.values()}
        #Los observados van en las unidades del fichero del usuario: solo con Total
        observados = None
        if not self.por_ha() and inicio is not None:
            try:
                observados = p.obtain_observed_data_scenario_analysis(True)
            except Exception:
                observados = None
        return {
            "clave": clave, "etiqueta": etiqueta, "nombre_var": nombre_var, "unidad": unidad, "fuente": fuente,
            "marcados": marcados, "diarios": filtrados, "agregados": {n: self.agregar(s, paso) for n, s in filtrados.items()},
            "paso": paso, "inicio": inicio, "fin": fin, "anios": anios, "totales": totales, "base": base,
            "anios_p": anios_p, "medias": medias, "periodos_distintos": len(periodos) > 1,
            "cambios": cambios, "observados": observados, "sin_area": sin_area,
            "neutro": clave == "streamflow",
        }

    #--------------------------------------------------------------------------------------------- dibujo
    def actualizar(self, manual=False):
        """Vuelve a dibujar (una sola vez aunque se pida varias seguidas)"""
        if manual:
            self.manual = True
        if self.pendiente:
            return
        self.pendiente = True
        QTimer.singleShot(0, self.dibujar)

    def dibujar(self):
        self.pendiente = False
        if not self.d.isVisible() and not getattr(self, "forzar", False):
            return
        QtWidgets.QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.actualizar_estado_proyectos()
            datos = self.calcular()
            self.pintar_kpis(datos)
            self.pintar_vista(datos)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

    def pintar_kpis(self, datos):
        while self.fila_kpi.count():
            elemento = self.fila_kpi.takeAt(0)
            if elemento.widget() is not None:
                elemento.widget().deleteLater()
        anios = datos["anios"]
        for nombre, total in datos["totales"].items():
            color = self.p.scenario_project_color(nombre)
            tarjeta = QtWidgets.QFrame()
            tarjeta.setObjectName("kpi_escenario")
            tarjeta.setStyleSheet(f"QFrame#kpi_escenario {{ background-color: #ffffff; border: 1px solid #d8dee4; "
                                  f"border-left: 5px solid {color}; border-radius: 8px; }}"
                                  "QFrame#kpi_escenario QLabel { border: none; background: transparent; }")
            tarjeta.setMinimumWidth(200)
            tarjeta.setMaximumWidth(290)
            capa = QtWidgets.QVBoxLayout(tarjeta)
            capa.setContentsMargins(10, 6, 10, 6)
            capa.setSpacing(1)
            titulo = QtWidgets.QLabel()
            titulo.setStyleSheet("color: #55606b; font-weight: bold;")
            titulo.setText(titulo.fontMetrics().elidedText(nombre, Qt.TextElideMode.ElideRight, 250))
            titulo.setToolTip(nombre)
            media = datos["medias"][nombre]
            valor = QtWidgets.QLabel(f"{num(media)} <span style='font-size:9pt; color:#6b7785;'>{datos['unidad']}/yr</span>")
            valor.setStyleSheet("font-size: 15pt; font-weight: bold; color: #1f3b5c;")
            anios_p = datos["anios_p"][nombre]
            valor.setToolTip(f"Average annual {datos['nombre_var'].lower()}: {num(total)} {datos['unidad']} in "
                             f"{anios_p or 0:.1f} simulated years of the period")
            if nombre == datos["base"]:
                pie = QtWidgets.QLabel("BASELINE")
                pie.setStyleSheet("color: #ffffff; background-color: #6b7785; border-radius: 7px; padding: 1px 8px; "
                                  "font-size: 8pt; font-weight: bold;")
            elif datos["base"]:
                c = datos["cambios"][nombre]
                pie = QtWidgets.QLabel(f"{texto_cambio(c)} vs baseline")
                pie.setStyleSheet(f"color: {color_cambio(c, datos['neutro'])}; font-weight: bold;")
            else:
                pie = QtWidgets.QLabel(f"Σ {num(total)} {datos['unidad']} in the period")
                pie.setStyleSheet("color: #6b7785;")
            fila_pie = QtWidgets.QHBoxLayout()
            fila_pie.addWidget(pie)
            fila_pie.addStretch(1)
            capa.addWidget(titulo)
            capa.addWidget(valor)
            capa.addLayout(fila_pie)
            self.fila_kpi.addWidget(tarjeta)
        if not datos["totales"]:
            vacio = self.ayuda("The average annual value of each ticked scenario, and its change with respect to the "
                               "baseline, will appear here.")
            self.fila_kpi.addWidget(vacio, 1)
        self.fila_kpi.addStretch(1)

    def preparar_figura(self):
        figura = self.lienzo.figure
        figura.clear()
        figura.set_facecolor("white")
        #Sin datos del ratón de la vista anterior (setup_graph_hover lo vuelve a poner en la serie temporal)
        self.lienzo._hover_series = {}
        self.lienzo._hover_ax = None
        self.lienzo._hover_annotation = None
        self.lienzo._hover_vline = None
        return figura

    def mensaje(self, figura, texto):
        eje = figura.add_subplot(111)
        eje.axis("off")
        eje.text(0.5, 0.55, texto, ha="center", va="center", color=GRIS, fontsize=11, wrap=True,
                 transform=eje.transAxes)

    def pintar_vista(self, datos):
        texto, ayuda = TEXTO_VISTA[self.vista]
        self.lbl_vista.setText(f"{texto} · {datos['nombre_var']}" if self.vista != "huella" else texto)
        periodo = (f"{datos['inicio']:%d/%m/%Y} – {datos['fin']:%d/%m/%Y} ({datos['anios']:.1f} years)"
                   if datos["inicio"] is not None else "No data")
        paso = {"Daily": "daily", "Monthly": "monthly sums", "Annual": "annual sums"}[datos["paso"]]
        detalle = [periodo]
        if self.vista in ("serie",):
            detalle.append(paso)
        if datos["base"]:
            detalle.append(f"baseline: {datos['base']}")
        if datos["unidad"] and self.vista != "huella":
            detalle.append(datos["unidad"])
        texto_detalle = "  ·  ".join(detalle)
        if datos["periodos_distintos"]:
            texto_detalle += ("  ·  <span style='color:#9a5b0a;'>the scenarios simulate different periods: averages "
                              "and % use the years of each one</span>")
        self.lbl_detalle.setText(texto_detalle)
        self.lbl_ayuda_vista.setText(ayuda)
        self.chk_lluvia.setVisible(self.vista == "serie" and datos["fuente"] == "gaging_station")
        self.datos_export = None

        if self.vista == "tabla":
            self.paginas.setCurrentIndex(1)
            self.llenar_tabla(datos)
            self.barra_grafico.setVisible(False)
            self.d.print_graph.setEnabled(False)
            return
        self.paginas.setCurrentIndex(0)
        self.barra_grafico.setVisible(True)
        self.d.print_graph.setEnabled(True)
        figura = self.preparar_figura()
        if not datos["marcados"]:
            self.mensaje(figura, "Tick the scenarios (saved projects) to compare on the left.")
        elif not datos["diarios"]:
            if datos["sin_area"]:
                self.mensaje(figura, "The drainage area of the ticked scenarios couldn't be read from their results "
                                     f"({FICHERO_TBL}), so they can't be shown per hectare.")
            else:
                self.mensaje(figura, "None of the ticked scenarios has the results of this variable yet.\nPress "
                                     "'Run AnnAGNPS ... without results' on the left to run them.")
        else:
            getattr(self, "vista_" + self.vista)(figura, datos)
        try:
            figura.tight_layout(pad=1.2)
        except Exception:
            pass
        if self.vista == "serie" and getattr(self, "_ejes_raton", None) is not None:
            eje_raton, series = self._ejes_raton
            limites = [(e, e.get_xlim(), e.get_ylim()) for e in figura.axes]
            self.p.setup_graph_hover(self.lienzo, eje_raton, series)
            for e, xl, yl in limites:
                e.set_xlim(xl)
                e.set_ylim(yl)
        self._ejes_raton = None
        self.lienzo.draw_idle()

    def estilo(self, figura):
        """Aspecto de los gráficos del plugin (como salidas_annagnps.estilo_grafico_moderno, pero sin tocar los textos
        ni los colores: aquí las etiquetas y las barras ya llevan los suyos)"""
        for eje in figura.axes:
            if eje.get_label() == "<colorbar>":
                continue
            derecha = eje.yaxis.get_label_position() == "right"
            eje.set_facecolor("none")
            for lado, espina in eje.spines.items():
                espina.set_color(sa.GRIS_EJE)
                espina.set_linewidth(0.8)
                if lado == "top" or (lado == "right" and not derecha) or (lado == "left" and derecha):
                    espina.set_visible(False)
            eje.tick_params(colors=sa.GRIS_TEXTO, labelsize=9, length=3)
            eje.tick_params(axis="y", length=0)
            for etiqueta in (eje.xaxis.label, eje.yaxis.label):
                etiqueta.set_fontsize(10)
                etiqueta.set_color(sa.GRIS_TEXTO)
            if not derecha:
                eje.grid(axis="y", color=sa.GRIS_REJILLA, linewidth=0.8)
                eje.set_axisbelow(True)
            leyenda = eje.get_legend()
            if leyenda is not None:
                leyenda.get_frame().set_visible(False)
                for texto in leyenda.get_texts():
                    texto.set_color(sa.GRIS_TEXTO)

    def leyenda(self, eje, n):
        #Encima del gráfico, fuera de los ejes: no tapa líneas ni las barras de precipitación
        if n:
            eje.legend(loc="lower left", bbox_to_anchor=(0, 1.01), fontsize=9, frameon=False, ncol=min(5, max(1, n)),
                       borderaxespad=0, handlelength=1.6)

    def nombre_leyenda(self, nombre, datos):
        return nombre + ("  (baseline)" if nombre == datos["base"] else "")

    def ejes_fecha(self, eje):
        localizador = mdates.AutoDateLocator(minticks=4, maxticks=10)
        eje.xaxis.set_major_locator(localizador)
        eje.xaxis.set_major_formatter(mdates.ConciseDateFormatter(localizador))

    def vista_serie(self, figura, datos):
        eje = figura.add_subplot(111)
        series_raton = {}
        exportar = {}
        for nombre, serie in datos["agregados"].items():
            grueso = 2.4 if nombre == datos["base"] else 1.6
            eje.plot(serie["date"].to_numpy(), serie["value"].to_numpy(), color=self.p.scenario_project_color(nombre),
                     linewidth=grueso, label=self.nombre_leyenda(nombre, datos), solid_capstyle="round", zorder=3)
            series_raton[nombre] = (mdates.date2num(serie["date"].to_numpy()), serie["value"].to_numpy())
            exportar[nombre] = serie.set_index("date")["value"]
        obs = datos["observados"]
        if obs is not None:
            fechas, valores, _ = obs
            eje.scatter(fechas.to_numpy(), valores.to_numpy(), color="#000000", edgecolors="#ffffff", linewidths=0.8,
                        s=26, zorder=4, label="Observed")
            series_raton["Observed"] = (mdates.date2num(fechas.to_numpy()), valores.to_numpy())
            exportar["Observed"] = pd.Series(valores.to_numpy(), index=fechas)
        eje.set_ylabel(f"{datos['nombre_var']} ({datos['unidad']})")
        eje.set_ylim(bottom=0)
        self.ejes_fecha(eje)
        eje_raton = eje
        if self.chk_lluvia.isChecked() and self.chk_lluvia.isVisible():
            lluvia = self.precipitacion(datos)
            if lluvia is not None and len(lluvia) and lluvia["value"].max() > 0:
                eje2 = eje.twinx()
                ancho = {"Daily": 1, "Monthly": 26, "Annual": 300}[datos["paso"]]
                #Fechas como números de matplotlib (días): con datetime64 el ancho se tomaba en nanosegundos y las
                #barras no se veían
                eje2.bar(mdates.date2num(lluvia["date"].to_numpy()), lluvia["value"].to_numpy(), width=ancho,
                         color=sa.AZUL_CLARO, alpha=0.6, zorder=1, align="edge" if datos["paso"] != "Daily" else "center")
                eje2.set_ylim(lluvia["value"].max() * 3.2, 0)
                eje2.set_ylabel("Precipitation (mm)")
                eje2.yaxis.set_label_position("right")
                eje2.yaxis.tick_right()
                limite = eje.get_ylim()[1]
                eje.set_ylim(0, limite * 1.25)
                exportar["Precipitation (mm)"] = lluvia.set_index("date")["value"]
                eje_raton = eje2
        self.leyenda(eje, len(datos["agregados"]) + (obs is not None))
        self.estilo(figura)
        self._ejes_raton = (eje_raton, series_raton)
        self.datos_export = pd.DataFrame(exportar).rename_axis("date").reset_index()

    def precipitacion(self, datos):
        nombre = datos["base"] or next(iter(datos["agregados"]), None)
        tabla = self.tabla_salida(nombre) if nombre else None
        if tabla is None:
            return None
        df = tabla[0]
        columnas = [c for c in ("Rainfall [mm]", "Snow Fall [mm]") if c in df.columns]
        if not columnas:
            return None
        serie = pd.DataFrame({"date": df["date"], "value": df[columnas].sum(axis=1)})
        serie = serie[(serie["date"] >= datos["inicio"]) & (serie["date"] <= datos["fin"])]
        return self.agregar(serie, datos["paso"])

    def vista_acumulada(self, figura, datos):
        eje = figura.add_subplot(111)
        exportar = {}
        for nombre, serie in datos["diarios"].items():
            acumulada = serie["value"].cumsum()
            color = self.p.scenario_project_color(nombre)
            eje.plot(serie["date"].to_numpy(), acumulada.to_numpy(), color=color,
                     linewidth=2.6 if nombre == datos["base"] else 1.8, label=self.nombre_leyenda(nombre, datos))
            if len(serie):
                c = datos["cambios"][nombre]
                texto = num(acumulada.iloc[-1]) + ("" if c is None or nombre == datos["base"] else f"  ({c:+.1f} %)")
                eje.annotate(texto, (mdates.date2num(serie["date"].iloc[-1]), acumulada.iloc[-1]), xytext=(6, 0),
                             textcoords="offset points", va="center", fontsize=8.5, color=color, fontweight="bold")
            exportar[nombre] = pd.Series(acumulada.to_numpy(), index=serie["date"])
        eje.set_ylabel(f"Cumulative {datos['nombre_var'].lower()} ({datos['unidad']})")
        eje.set_ylim(bottom=0)
        eje.margins(x=0.12)
        self.ejes_fecha(eje)
        self.leyenda(eje, len(datos["diarios"]))
        self.estilo(figura)
        self.datos_export = pd.DataFrame(exportar).rename_axis("date").reset_index()

    def orden(self, datos):
        nombres = list(datos["totales"])
        if datos["base"] in nombres:
            nombres.remove(datos["base"])
            nombres.insert(0, datos["base"])
        return nombres

    def vista_media(self, figura, datos):
        eje = figura.add_subplot(111)
        nombres = self.orden(datos)
        medias = [datos["medias"][n] or 0 for n in nombres]
        colores = [self.p.scenario_project_color(n) for n in nombres]
        posiciones = np.arange(len(nombres))
        barras = eje.barh(posiciones, medias, color=colores, height=0.62, zorder=2)
        for barra, nombre in zip(barras, nombres):
            if nombre == datos["base"]:
                barra.set_hatch("///")
                barra.set_edgecolor("#ffffff")
        maximo = max(medias) if medias and max(medias) > 0 else 1
        for y, (nombre, valor) in enumerate(zip(nombres, medias)):
            c = datos["cambios"][nombre]
            texto = num(valor)
            if nombre == datos["base"]:
                texto += "   baseline"
            elif c is not None:
                texto += f"   {texto_cambio(c)}"
            eje.text(valor + maximo * 0.015, y, texto, va="center", fontsize=9.5, fontweight="bold",
                     color=color_cambio(c, datos["neutro"]) if nombre != datos["base"] and c is not None else sa.OSCURO)
        if datos["base"] and datos["medias"][datos["base"]]:
            eje.axvline(datos["medias"][datos["base"]], color=GRIS, linestyle="--", linewidth=1, zorder=1)
        eje.set_yticks(posiciones)
        eje.set_yticklabels([self.nombre_leyenda(n, datos).replace("  (baseline)", "") for n in nombres])
        eje.invert_yaxis()
        eje.set_xlim(0, maximo * 1.32)
        eje.set_xlabel(f"Average annual {datos['nombre_var'].lower()} ({datos['unidad']}/yr)")
        self.estilo(figura)
        eje.grid(axis="x", color=sa.GRIS_REJILLA, linewidth=0.8)
        eje.grid(axis="y", visible=False)
        self.datos_export = pd.DataFrame({"Scenario": nombres, f"Average annual ({datos['unidad']}/yr)": medias,
                                          "Change vs baseline (%)": [datos["cambios"][n] for n in nombres]})

    def vista_anios(self, figura, datos):
        eje = figura.add_subplot(111)
        nombres = self.orden(datos)
        tabla = pd.DataFrame({n: datos["diarios"][n].groupby(datos["diarios"][n]["date"].dt.year)["value"].sum()
                              for n in nombres}).fillna(0)
        anios = tabla.index.to_numpy()
        ancho = 0.8 / max(1, len(nombres))
        for i, nombre in enumerate(nombres):
            barras = eje.bar(np.arange(len(anios)) + (i - (len(nombres) - 1) / 2) * ancho, tabla[nombre].to_numpy(),
                             width=ancho * 0.92, color=self.p.scenario_project_color(nombre),
                             label=self.nombre_leyenda(nombre, datos), zorder=2)
            if nombre == datos["base"]:
                for barra in barras:
                    barra.set_hatch("///")
                    barra.set_edgecolor("#ffffff")
        eje.set_xticks(np.arange(len(anios)))
        eje.set_xticklabels([str(a) for a in anios])
        eje.set_ylabel(f"{datos['nombre_var']} ({datos['unidad']}/yr)")
        self.leyenda(eje, len(nombres))
        eje.set_ylim(0, (tabla.to_numpy().max() if tabla.size else 1) * 1.22 or 1)
        self.estilo(figura)
        self.datos_export = tabla.rename_axis("Year").reset_index()

    def vista_meses(self, figura, datos):
        eje = figura.add_subplot(111)
        exportar = {}
        for nombre in self.orden(datos):
            serie = datos["diarios"][nombre]
            mensual = serie.set_index("date")["value"].resample("MS").sum()
            medias = mensual.groupby(mensual.index.month).mean().reindex(range(1, 13))
            color = self.p.scenario_project_color(nombre)
            eje.plot(range(1, 13), medias.to_numpy(), color=color, marker="o", markersize=5,
                     linewidth=2.6 if nombre == datos["base"] else 1.8, label=self.nombre_leyenda(nombre, datos))
            exportar[nombre] = medias.to_numpy()
        eje.set_xticks(range(1, 13))
        eje.set_xticklabels(MESES)
        eje.set_xlim(0.6, 12.4)
        eje.set_ylim(bottom=0)
        eje.set_ylabel(f"Average monthly {datos['nombre_var'].lower()} ({datos['unidad']})")
        self.leyenda(eje, len(exportar))
        self.estilo(figura)
        self.datos_export = pd.DataFrame(exportar, index=MESES).rename_axis("Month").reset_index()

    def vista_excedencia(self, figura, datos):
        eje = figura.add_subplot(111)
        exportar = []
        hay = False
        for nombre in self.orden(datos):
            valores = np.sort(datos["diarios"][nombre]["value"].to_numpy())[::-1]
            if not len(valores):
                continue
            probabilidad = np.arange(1, len(valores) + 1) / (len(valores) + 1) * 100
            positivos = valores > 0
            if not positivos.any():
                continue
            hay = True
            eje.plot(probabilidad[positivos], valores[positivos], color=self.p.scenario_project_color(nombre),
                     linewidth=2.6 if nombre == datos["base"] else 1.8, label=self.nombre_leyenda(nombre, datos))
            exportar.append(pd.DataFrame({"Scenario": nombre, "Exceedance (% of days)": probabilidad[positivos],
                                          f"Daily value ({datos['unidad']})": valores[positivos]}))
        if not hay:
            eje.axis("off")
            eje.text(0.5, 0.5, "All the daily values are zero in the period.", ha="center", color=GRIS,
                     transform=eje.transAxes)
            return
        eje.set_yscale("log")
        eje.set_xlabel("Days on which the value is exceeded (% of the days of the period)")
        eje.set_ylabel(f"Daily {datos['nombre_var'].lower()} ({datos['unidad']})")
        eje.set_xlim(left=0)
        self.leyenda(eje, len(exportar))
        self.estilo(figura)
        eje.grid(axis="x", color=sa.GRIS_REJILLA, linewidth=0.8)
        self.datos_export = pd.concat(exportar, ignore_index=True)

    def vista_huella(self, figura, datos):
        base = datos["base"]
        otros = [n for n in self.orden(datos) if n != base and self.tabla_salida(n) is not None]
        if not base or self.tabla_salida(base) is None:
            self.mensaje(figura, "Choose a baseline on the left (a ticked scenario with results) to compare every "
                                 "output against it.")
            return
        if not otros:
            self.mensaje(figura, "Tick at least one more scenario besides the baseline.")
            return

        def totales(nombre):
            #Medias anuales (cada escenario sobre sus años simulados del periodo), comparables entre sí
            tabla = self.tabla_salida(nombre)[0]
            tabla = tabla[(tabla["date"] >= datos["inicio"]) & (tabla["date"] <= datos["fin"])]
            anios = ((tabla["date"].max() - tabla["date"].min()).days + 1) / 365.25 if len(tabla) else np.nan
            return {col: float(tabla[col].sum()) / anios if col in tabla.columns else np.nan for _, col in HUELLA}
        t_base = totales(base)
        t_otros = {n: totales(n) for n in otros}
        filas = [(nombre, col) for nombre, col in HUELLA
                 if t_base.get(col, 0) > 0 or any(t.get(col, 0) > 0 for t in t_otros.values())]
        if not filas:
            self.mensaje(figura, "All the outputs are zero in the period.")
            return
        matriz = np.array([[cambio(t_otros[n][col], t_base[col]) if t_base[col] > 0 else np.nan for n in otros]
                           for _, col in filas], dtype=float)
        limite = np.nanmax(np.abs(matriz)) if np.isfinite(matriz).any() else 10
        limite = float(min(100, max(5, limite)))
        eje = figura.add_subplot(111)
        imagen = eje.imshow(np.clip(matriz, -limite, limite), cmap="RdYlGn_r", aspect="auto",
                            norm=TwoSlopeNorm(vmin=-limite, vcenter=0, vmax=limite))
        for i in range(matriz.shape[0]):
            for j in range(matriz.shape[1]):
                valor = matriz[i, j]
                texto = "–" if not np.isfinite(valor) else f"{valor:+.1f} %"
                oscuro = np.isfinite(valor) and abs(valor) > limite * 0.6
                eje.text(j, i, texto, ha="center", va="center", fontsize=9.5, fontweight="bold",
                         color="#ffffff" if oscuro else sa.OSCURO)
        unidad_col = lambda col: re.search(r"\[([^\]]+)\]", col).group(1)
        eje.set_yticks(range(len(filas)))
        eje.set_yticklabels([f"{nombre}\nbaseline: {num(t_base[col])} {unidad_col(col)}/yr"
                             for nombre, col in filas], fontsize=8.5)
        eje.set_xticks(range(len(otros)))
        eje.set_xticklabels(otros, rotation=15 if len(otros) > 3 else 0, ha="right" if len(otros) > 3 else "center")
        eje.xaxis.tick_top()
        for espina in eje.spines.values():
            espina.set_visible(False)
        eje.tick_params(length=0, colors=sa.GRIS_TEXTO)
        eje.set_xticks(np.arange(-0.5, len(otros)), minor=True)
        eje.set_yticks(np.arange(-0.5, len(filas)), minor=True)
        eje.grid(which="minor", color="#ffffff", linewidth=2)
        eje.tick_params(which="minor", length=0)
        barra = figura.colorbar(imagen, ax=eje, fraction=0.035, pad=0.02)
        barra.set_label("Change vs baseline (%)", color=sa.GRIS_TEXTO)
        barra.outline.set_visible(False)
        barra.ax.tick_params(colors=sa.GRIS_TEXTO, labelsize=8)
        self.datos_export = pd.DataFrame(matriz, columns=otros, index=[n for n, _ in filas]).rename_axis(
            "Output (change vs baseline, %)").reset_index()

    def llenar_tabla(self, datos):
        unidad = datos["unidad"]
        paso = {"Daily": "day", "Monthly": "month", "Annual": "year"}[datos["paso"]]
        cabeceras = ["Scenario", f"Total ({unidad})", f"Average annual ({unidad}/yr)", "Change vs baseline",
                     f"Highest {paso} ({unidad})", "Date of the highest", "Days with value > 0"]
        filas = []
        for nombre in self.orden(datos):
            serie = datos["diarios"][nombre]
            agregado = datos["agregados"][nombre]
            maximo = agregado.loc[agregado["value"].idxmax()] if len(agregado) else None
            filas.append([nombre, datos["totales"][nombre], datos["medias"][nombre],
                          "baseline" if nombre == datos["base"] else datos["cambios"][nombre],
                          float(maximo["value"]) if maximo is not None else None,
                          f"{maximo['date']:%d/%m/%Y}" if maximo is not None else "",
                          int((serie["value"] > 0).sum())])
        obs = datos["observados"]
        if obs is not None:
            fechas, valores, total = obs
            filas.append(["Observed", float(total), None, None, float(valores.max()) if len(valores) else None,
                          f"{fechas.iloc[int(np.argmax(valores.to_numpy()))]:%d/%m/%Y}" if len(valores) else "",
                          int((valores > 0).sum())])
        tabla = self.tabla
        tabla.clear()
        tabla.setColumnCount(len(cabeceras))
        tabla.setRowCount(len(filas))
        tabla.setHorizontalHeaderLabels(cabeceras)
        for i, fila in enumerate(filas):
            for j, valor in enumerate(fila):
                if j == 3 and not isinstance(valor, str):
                    texto = texto_cambio(valor)
                elif isinstance(valor, (int, float)) and not isinstance(valor, bool) and j != 6:
                    texto = num(valor)
                else:
                    texto = "" if valor is None else str(valor)
                item = QtWidgets.QTableWidgetItem(texto)
                if j == 0:
                    if fila[0] != "Observed":
                        item.setIcon(icono_color(self.p.scenario_project_color(fila[0])))
                    fuente = item.font()
                    fuente.setBold(True)
                    item.setFont(fuente)
                else:
                    item.setTextAlignment(int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
                if j == 3 and not isinstance(valor, str) and valor is not None:
                    item.setForeground(QColor(color_cambio(valor, datos["neutro"])))
                    fuente = item.font()
                    fuente.setBold(True)
                    item.setFont(fuente)
                tabla.setItem(i, j, item)
        tabla.resizeColumnsToContents()
        tabla.horizontalHeader().setStretchLastSection(True)
        self.datos_export = pd.DataFrame(filas, columns=cabeceras)

    #----------------------------------------------------------------------------------------- guardar
    def carpeta_inicial(self):
        carpeta = self.p.carpeta_guardar_proyectos
        return carpeta if os.path.isdir(carpeta) else os.path.expanduser("~")

    def imprimir(self):
        ruta = os.path.join(self.carpeta_inicial(), f"scenarios_{self.vista}.png")
        self.p.figure_settings([self.d, self.lienzo, ruta])

    def exportar(self):
        if self.datos_export is None or len(self.datos_export) == 0:
            self.p.warning_message("There is nothing to export in this view yet: tick some scenarios with results.",
                                   tipo="info")
            return
        nombre = os.path.join(self.carpeta_inicial(), f"scenarios_{self.vista}.csv")
        ruta, _ = QtWidgets.QFileDialog.getSaveFileName(self.d, "Export the data of this view", nombre,
                                                        "CSV files (*.csv)")
        if not ruta:
            return
        try:
            self.datos_export.to_csv(ruta, index=False, encoding="utf-8-sig")
        except OSError as e:
            self.p.warning_message(f"The file couldn't be saved:\n{ruta}\n\n{e}", tipo="error")
            return
        self.p.warning_message(f"Data saved in\n{ruta}", tipo="success")
