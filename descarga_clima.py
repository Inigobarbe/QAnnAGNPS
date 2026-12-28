# -*- coding: utf-8 -*-
"""Descarga automática del clima diario de un punto para AnnAGNPS: crea climate_daily (DAILY CLIMATE INFORMATION) y
climate_station (CLIMATE DATA - STATION) en SI, en la carpeta Processing_inputs/climate del proyecto.

Fuentes (las dos sin clave, en todo el mundo; probadas):
- NASA POWER (API daily/point, comunidad AG): MERRA-2 y CERES, celdas de unos 50 km, desde 1981. Dominio público.
- Open-Meteo (API archive): reanálisis ERA5 / ERA5-Land de Copernicus, celdas de 9-25 km, desde 1940. Gratis para
  uso no comercial (licencia CC BY 4.0 de los datos).

- Meteo Navarra (descarga_clima_navarra.py): lo medido en la estación del Gobierno de Navarra más cercana. Es la
  propuesta si el punto está en Navarra. En "Advanced options" se puede elegir otra o interpolar varias.

Las dos primeras son datos de reanálisis (modelo + observaciones), no de una estación: la lluvia diaria de un punto suele quedar
suavizada (menos días secos y picos más bajos que en un pluviómetro). Se dice en la ventana.

La conversión y las comprobaciones (rangos, huecos, días que faltan) son las del importador de estaciones
(importar_clima.convertir). La parte de descarga no usa Qt, para poder probarla sin QGIS; la ventana va al final.
"""

import csv
import datetime
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import numpy as np
import pandas as pd

from . import importar_clima
from . import red
from .procesamiento_inputs import fila_annagnps

AGENTE = "QAnnAGNPS (QGIS plugin)"
URL_POWER = "https://power.larc.nasa.gov/api/temporal/daily/point"
URL_OPENMETEO = "https://archive-api.open-meteo.com/v1/archive"
#Viento a 10 m -> a 2 m (perfil logarítmico de FAO-56: 4.87 / ln(67.8 z - 5.42) con z = 10 m)
VIENTO_10_A_2 = 4.87 / np.log(67.8 * 10 - 5.42)
#Peticiones de como mucho estos años (más cortas: menos fallos por tiempo de espera y la barra de progreso avanza)
ANOS_POR_PETICION = 10

#La primera es la de por defecto: ERA5 tiene más resolución y, en las pruebas (Pamplona 1995-2024), su lluvia anual
#(749 mm) se parece más a la de la estación (unos 700 mm) que la de POWER (974 mm)
FUENTES = {
    "openmeteo": {"nombre": "ERA5 reanalysis via Open-Meteo (9-25 km)", "corto": "ERA5", "inicio": datetime.date(1940, 1, 1),
                  "retraso": 7,
                  "descripcion": "ECMWF/Copernicus ERA5 and ERA5-Land reanalysis through the Open-Meteo service, "
                                 "cells of 9 to 25 km (more detail than POWER), from 1940. Free for non-commercial use."},
    "power": {"nombre": "NASA POWER (MERRA-2, about 50 km)", "corto": "NASA_POWER", "inicio": datetime.date(1981, 1, 1),
              "retraso": 7,
              "descripcion": "NASA reanalysis and satellite data, cells of about 50 km, from 1981. Public domain."},
    "navarra": {"nombre": "Meteo Navarra weather stations (measured data, only Navarre)", "corto": "Meteo Navarra",
                "inicio": datetime.date(1900, 1, 1), "retraso": 0,
                "descripcion": "Daily data measured by the stations of the Government of Navarre (meteo.navarra.es), up to "
                               "the last complete year. Automatic stations measure everything but the sky cover; manual ones, only "
                               "temperature and rain. What a station doesn't measure, and its gaps, are completed with ERA5."}
}


class ErrorDescarga(Exception):
    """Algo que impide la descarga, con un mensaje para el usuario"""


class Cancelado(Exception):
    """El usuario ha cancelado la descarga"""


def _comprobar(cancelado):
    if cancelado is not None and cancelado():
        raise Cancelado()


def ultimo_dia(clave):
    """Último día que la fuente suele tener ya (los últimos días tardan en publicarse)"""
    return datetime.date.today() - datetime.timedelta(days=FUENTES[clave]["retraso"])


def periodo_por_defecto(clave="openmeteo", anos=20):
    """Los últimos años completos"""
    fin = datetime.date(ultimo_dia(clave).year - 1, 12, 31)
    return datetime.date(fin.year - anos + 1, 1, 1), fin


def _esperar(segundos, cancelado, progreso, texto):
    """Espera (se puede cancelar), diciendo cuánto falta"""
    fin = time.time() + segundos
    while time.time() < fin:
        _comprobar(cancelado)
        progreso(None, f"{texto} ({int(fin - time.time()) + 1} s)...")
        time.sleep(0.5)


def _pedir_json(url, cancelado, progreso=None, intentos=3):
    progreso = progreso or (lambda fraccion, texto: None)
    peticion = urllib.request.Request(url, headers={"User-Agent": AGENTE})
    esperas = 0
    intento = 0
    while True:
        _comprobar(cancelado)
        try:
            with red.abrir(peticion, timeout=180) as respuesta:
                return json.loads(respuesta.read().decode("utf8"))
        except urllib.error.HTTPError as e:
            cuerpo = e.read()[:800].decode("utf8", "ignore")
            try:
                datos = json.loads(cuerpo)
                cuerpo = datos.get("reason") or "; ".join(map(str, datos.get("messages") or [])) or \
                    datos.get("message") or cuerpo
            except ValueError:
                pass
            #Límite de uso del servicio gratuito (Open-Meteo cuenta una petición de varios años como muchas):
            #el de cada minuto se pasa esperando; el de la hora o el día, no
            if e.code == 429:
                motivo = str(cuerpo).lower()
                if ("hour" not in motivo and "daily" not in motivo and "day" not in motivo) and esperas < 3:
                    esperas += 1
                    _esperar(65, cancelado, progreso, "Waiting for the limit per minute of the free service")
                    continue
                periodo = "hour" if "hour" in motivo else "day"
                raise ErrorDescarga(f"The free service has reached its limit of data per {periodo} for this computer "
                                    f"({str(cuerpo).strip()}). Try again later, choose fewer years, or use the "
                                    "other source (NASA POWER).")
            intento += 1
            if e.code >= 500 and intento < intentos:
                time.sleep(3 * intento)
                continue
            raise ErrorDescarga(f"The server answered with an error ({e.code}): {str(cuerpo).strip()}")
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, ValueError) as e:
            intento += 1
            if intento >= intentos:
                raise ErrorDescarga(f"Could not get the data ({getattr(e, 'reason', e)}). Check the internet "
                                    "connection (and the proxy, if your network uses one).")
            time.sleep(3 * intento)


def _tramos(inicio, fin):
    tramos, a = [], inicio
    while a <= fin:
        b = min(datetime.date(a.year + ANOS_POR_PETICION - 1, 12, 31), fin)
        tramos.append((a, b))
        a = b + datetime.timedelta(days=1)
    return tramos


def _power(lat, lon, inicio, fin, progreso, cancelado):
    """DataFrame (fecha + variables en SI de importar_clima) y elevación de la celda de POWER"""
    partes, elevacion = [], None
    tramos = _tramos(inicio, fin)
    for i, (a, b) in enumerate(tramos):
        progreso(0.05 + 0.8 * i / len(tramos), f"Downloading from NASA POWER ({a.year}-{b.year})...")
        parametros = {"parameters": "T2M_MAX,T2M_MIN,PRECTOTCORR,T2MDEW,WS2M,WD2M,ALLSKY_SFC_SW_DWN,CLOUD_AMT",
                      "community": "AG", "longitude": f"{lon:.4f}", "latitude": f"{lat:.4f}",
                      "start": a.strftime("%Y%m%d"), "end": b.strftime("%Y%m%d"), "format": "JSON"}
        datos = _pedir_json(URL_POWER + "?" + urllib.parse.urlencode(parametros), cancelado, progreso)
        try:
            valores = datos["properties"]["parameter"]
            coordenadas = datos["geometry"]["coordinates"]
        except (KeyError, TypeError):
            raise ErrorDescarga("NASA POWER did not return data: " + str(datos.get("messages") or datos)[:400])
        if len(coordenadas) > 2:
            elevacion = coordenadas[2]
        relleno = datos.get("header", {}).get("fill_value", -999)
        df = pd.DataFrame(valores)
        df = df.replace(relleno, np.nan)
        df.index = pd.to_datetime(df.index, format="%Y%m%d")
        partes.append(df)
    df = pd.concat(partes)
    salida = pd.DataFrame({
        "fecha": df.index.strftime("%Y-%m-%d"),
        "tmax": df["T2M_MAX"].values, "tmin": df["T2M_MIN"].values, "precip": df["PRECTOTCORR"].values,
        "dew": df["T2MDEW"].values, "sky": df["CLOUD_AMT"].values, "wind": df["WS2M"].values,
        "wind_dir": df["WD2M"].values,
        #MJ/m² al día -> W/m² de media diaria (las unidades de AnnAGNPS en SI)
        "solar": df["ALLSKY_SFC_SW_DWN"].values * 1e6 / 86400})
    return salida, elevacion


def _openmeteo(lat, lon, inicio, fin, progreso, cancelado):
    partes, elevacion = [], None
    tramos = _tramos(inicio, fin)
    variables = ["temperature_2m_max", "temperature_2m_min", "precipitation_sum", "dew_point_2m_mean",
                 "wind_speed_10m_mean", "wind_direction_10m_dominant", "shortwave_radiation_sum", "cloud_cover_mean"]
    for i, (a, b) in enumerate(tramos):
        progreso(0.05 + 0.8 * i / len(tramos), f"Downloading from Open-Meteo / ERA5 ({a.year}-{b.year})...")
        parametros = {"latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}", "start_date": a.isoformat(),
                      "end_date": b.isoformat(), "daily": ",".join(variables), "wind_speed_unit": "ms",
                      "timezone": "auto"}
        datos = _pedir_json(URL_OPENMETEO + "?" + urllib.parse.urlencode(parametros), cancelado, progreso)
        if not isinstance(datos, dict) or "daily" not in datos:
            raise ErrorDescarga("Open-Meteo did not return data: " + str(datos)[:400])
        elevacion = datos.get("elevation", elevacion)
        partes.append(pd.DataFrame(datos["daily"]))
    df = pd.concat(partes, ignore_index=True)
    df = df.apply(lambda c: pd.to_numeric(c, errors="coerce") if c.name != "time" else c)
    salida = pd.DataFrame({
        "fecha": df["time"].values,
        "tmax": df["temperature_2m_max"].values, "tmin": df["temperature_2m_min"].values,
        "precip": df["precipitation_sum"].values, "dew": df["dew_point_2m_mean"].values,
        "sky": df["cloud_cover_mean"].values, "wind": df["wind_speed_10m_mean"].values * VIENTO_10_A_2,
        "wind_dir": df["wind_direction_10m_dominant"].values,
        "solar": df["shortwave_radiation_sum"].values * 1e6 / 86400})
    return salida, elevacion


def limites(clave, estacion=None):
    """Primer y último día con datos de la fuente (en Meteo Navarra, los de los ficheros de la estación, desde que hay
    ERA5 para completarlos)"""
    if estacion:
        return max(datetime.date(estacion["desde"], 1, 1), FUENTES["openmeteo"]["inicio"]), datetime.date(estacion["hasta"], 12, 31)
    return FUENTES[clave]["inicio"], ultimo_dia(clave)


def descargar_clima(clave, lat, lon, inicio, fin, progreso=None, cancelado=None, estacion=None):
    """Clima diario de un punto (lat, lon en grados WGS84) entre las fechas inicio y fin (datetime.date).
    estacion: la de descarga_clima_navarra.estaciones_cercanas, si clave es "navarra" (el punto no se usa). Entonces
    salida.attrs["lluvia_medida"] es la fracción de días con lluvia medida.
    Devuelve (DataFrame con las columnas de climate_daily de AnnAGNPS, informe de importar_clima, elevación)"""
    progreso = progreso or (lambda fraccion, texto: None)
    fuente = FUENTES[clave]
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ErrorDescarga("The latitude must be between -90 and 90 and the longitude between -180 and 180.")
    primero, ultimo = limites(clave, estacion)
    inicio, fin = max(inicio, primero), min(fin, ultimo)
    if fin < inicio:
        raise ErrorDescarga(f"{estacion['nombre'] if estacion else fuente['nombre']} has data from {primero:%d/%m/%Y} to "
                            f"about {ultimo:%d/%m/%Y}: choose dates in that period.")
    progreso(0.02, f"Connecting to {fuente['nombre']}...")
    informe_estacion, lluvia_medida = [], None
    if clave == "navarra":
        from . import descarga_clima_navarra
        datos, elevacion, informe_estacion, lluvia_medida = descarga_clima_navarra.descargar(estacion, inicio, fin, progreso,
                                                                                            cancelado)
    else:
        descarga = _power if clave == "power" else _openmeteo
        datos, elevacion = descarga(lat, lon, inicio, fin, progreso, cancelado)
    _comprobar(cancelado)
    progreso(0.9, "Checking the data...")
    asignacion = {"date": "fecha", **{c: c for c in ("tmax", "tmin", "precip", "dew", "sky", "wind", "wind_dir",
                                                     "solar")}}
    #importar_clima lee los números como texto (CSV): se le pasan con punto decimal
    texto = datos.copy()
    for columna in asignacion.values():
        if columna != "fecha":
            texto[columna] = texto[columna].map(lambda v: "" if pd.isna(v) else repr(float(v)))
    salida, informe = importar_clima.convertir(texto, asignacion, unidad_viento="m/s",
                                               unidad_solar="W/m² (daily mean)", rellenar=True)
    if salida is None:
        mensaje = "; ".join(t for nivel, t in informe if nivel == "error")
        raise ErrorDescarga("The downloaded data could not be converted: " + mensaje)
    #El importador dice "dates read as ..." (útil con ficheros de estación, no aquí)
    informe = [(nivel, t.split(" (dates read as")[0] + ("." if " (dates read as" in t else "")) for nivel, t in informe]
    if lluvia_medida is not None:
        salida.attrs["lluvia_medida"] = lluvia_medida
    return salida, informe[:1] + informe_estacion + informe[1:], elevacion


def _nombre_simple(texto):
    """Nombre sin tildes, espacios ni signos (AnnAGNPS y los nombres de fichero)"""
    return re.sub(r"\W+", "_", unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()).strip("_")


def fila_estacion(clave, lat, lon, elevacion, salida, estacion=None):
    """Fila de climate_station (CLIMATE DATA - STATION) para los datos descargados"""
    from .procesamiento_inputs import climate_station_col
    fila = {c: "" for c in climate_station_col}
    primero, ultimo = salida.iloc[0], salida.iloc[-1]
    fila.update({
        "Version": "5.51", "Input_Units_Code": "1",
        "Climate_Station_Name": _nombre_simple(estacion["nombre"]) if estacion else
                                f"{FUENTES[clave]['corto']}_{abs(lat):.3f}{'N' if lat >= 0 else 'S'}_"
                                f"{abs(lon):.3f}{'E' if lon >= 0 else 'W'}",
        "Beginning_Climate_Date": f"{int(primero['Month']):02d}/{int(primero['Day']):02d}/{int(primero['Year'])}",
        "Ending_Climate_Date": f"{int(ultimo['Month']):02d}/{int(ultimo['Day']):02d}/{int(ultimo['Year'])}",
        "Latitude": f"{lat:.4f}", "Longitude": f"{lon:.4f}",
        "Elevation": f"{float(elevacion):.0f}" if elevacion is not None else ""})
    return fila


def guardar(salida, fila, ruta_diario, ruta_estacion):
    """Escribe climate_daily (y climate_station si ruta_estacion)"""
    os.makedirs(os.path.dirname(ruta_diario), exist_ok=True)
    importar_clima.guardar(salida, ruta_diario)
    if ruta_estacion:
        with open(ruta_estacion, "w", newline="", encoding="utf8") as f:
            escritor = csv.DictWriter(f, fieldnames=list(fila))
            escritor.writeheader()
            escritor.writerow(fila_annagnps(fila)) #sin comas en el nombre de la estación: AnnAGNPS no entiende las comillas


def resumen(salida):
    """Texto corto con las medias del clima descargado, para que el usuario vea si tiene sentido"""
    anos = len(salida) / 365.25
    lluvia = pd.to_numeric(salida["Precip"]).sum() / anos
    dias = (pd.to_numeric(salida["Precip"]) >= 1).sum() / anos
    tmax = pd.to_numeric(salida["Max_Air_Temperature"]).mean()
    tmin = pd.to_numeric(salida["Min_Air_Temperature"]).mean()
    return (f"Mean annual precipitation {lluvia:,.0f} mm ({dias:.0f} days a year with 1 mm or more); mean maximum "
            f"temperature {tmax:.1f} °C and mean minimum {tmin:.1f} °C.")


def nombre_libre(carpeta, base):
    """base.csv, o base_2.csv... si ya existe (nunca climate_daily_<n>.csv: son los de las estaciones secundarias)"""
    nombre, n = base + ".csv", 2
    while os.path.exists(os.path.join(carpeta, nombre)):
        nombre, n = f"{base}_{n}.csv", n + 1
    return os.path.join(carpeta, nombre)


#VENTANA (QGIS)

def crear_ventana(iface, padre, estilo, carpeta_destino, punto_inicial, periodo_inicial, hay_estacion, al_terminar,
                  ventanas_ocultar=()):
    """Ventana de descarga del clima. punto_inicial: (lat, lon, texto de dónde sale) o None. periodo_inicial: (inicio,
    fin, texto) o None. hay_estacion: nombre del fichero de estación que ya tiene el proyecto ("" si ninguno).
    al_terminar(ruta_diario, ruta_estacion o None, texto del informe): al acabar bien"""
    from qgis.PyQt import QtWidgets
    from qgis.PyQt.QtCore import Qt, QDate, QTimer
    from qgis.PyQt.QtGui import QColor
    from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY,
                           QgsProject, QgsTask)
    from qgis.gui import QgsMapToolEmitPoint, QgsVertexMarker

    from . import descarga_clima_navarra

    WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")

    class VentanaDescargaClima(QtWidgets.QDialog):
        def __init__(self):
            super().__init__(padre)
            self.lienzo = iface.mapCanvas()
            self.tarea = None
            self.cerrada = False
            self.herramienta = None
            self.herramienta_anterior = None
            self.ocultas = []
            self.mensaje_mapa = None
            self.texto_estado = ""
            self.resultado = None
            self.setWindowTitle("Download daily climate")
            self.setStyleSheet(estilo)
            self.setMinimumWidth(620)
            gris = "color: #55606b;"
            caja = QtWidgets.QVBoxLayout(self)
            caja.setSpacing(8)

            intro = QtWidgets.QLabel(
                "Downloads the daily climate of a point from a free worldwide service, or the data of a weather station of "
                "Navarre (Spain), and creates the two climate "
                "files of AnnAGNPS (daily data and station), in the climate folder of Processing_inputs. They are "
                "set in the Climate section.")
            intro.setWordWrap(True)
            intro.setStyleSheet(gris)
            caja.addWidget(intro)

            def titulo(texto):
                etiqueta = QtWidgets.QLabel(texto)
                etiqueta.setStyleSheet("font-weight: bold; font-size: 11pt; color: #1f3b5c; margin-top: 6px;")
                caja.addWidget(etiqueta)

            #1. Punto
            titulo("1. Location")
            fila = QtWidgets.QHBoxLayout()
            fila.addWidget(QtWidgets.QLabel("Latitude:"))
            self.spin_lat = QtWidgets.QDoubleSpinBox()
            self.spin_lat.setRange(-90, 90)
            self.spin_lat.setDecimals(4)
            self.spin_lat.setSuffix(" °")
            fila.addWidget(self.spin_lat)
            fila.addSpacing(10)
            fila.addWidget(QtWidgets.QLabel("Longitude:"))
            self.spin_lon = QtWidgets.QDoubleSpinBox()
            self.spin_lon.setRange(-180, 180)
            self.spin_lon.setDecimals(4)
            self.spin_lon.setSuffix(" °")
            fila.addWidget(self.spin_lon)
            fila.addSpacing(10)
            self.b_mapa = QtWidgets.QPushButton("Click on the map")
            self.b_mapa.setToolTip("Click the point on the QGIS map (Esc cancels).")
            fila.addWidget(self.b_mapa)
            fila.addStretch(1)
            caja.addLayout(fila)
            self.lbl_punto = QtWidgets.QLabel()
            self.lbl_punto.setWordWrap(True)
            self.lbl_punto.setStyleSheet(gris)
            caja.addWidget(self.lbl_punto)

            #2. Periodo
            titulo("2. Period")
            fila = QtWidgets.QHBoxLayout()
            fila.addWidget(QtWidgets.QLabel("From:"))
            self.fecha_inicio = QtWidgets.QDateEdit()
            self.fecha_fin = QtWidgets.QDateEdit()
            for fecha in (self.fecha_inicio, self.fecha_fin):
                fecha.setCalendarPopup(True)
                fecha.setDisplayFormat("dd/MM/yyyy")
                fecha.setMinimumDate(QDate(1940, 1, 1))
                fecha.setMaximumDate(QDate.currentDate())
                fecha.setMinimumWidth(130)
            fila.addWidget(self.fecha_inicio)
            fila.addSpacing(10)
            fila.addWidget(QtWidgets.QLabel("To:"))
            fila.addWidget(self.fecha_fin)
            fila.addStretch(1)
            caja.addLayout(fila)
            self.lbl_periodo = QtWidgets.QLabel()
            self.lbl_periodo.setWordWrap(True)
            self.lbl_periodo.setStyleSheet(gris)
            caja.addWidget(self.lbl_periodo)

            #3. Fuente
            titulo("3. Source")
            self.combo_fuente = QtWidgets.QComboBox()
            for clave, fuente in FUENTES.items():
                self.combo_fuente.addItem(fuente["nombre"], clave)
            caja.addWidget(self.combo_fuente)
            self.lbl_fuente = QtWidgets.QLabel()
            self.lbl_fuente.setWordWrap(True)
            self.lbl_fuente.setStyleSheet(gris)
            caja.addWidget(self.lbl_fuente)
            #Estaciones de Meteo Navarra más cercanas al punto (solo con esa fuente)
            self.tabla = QtWidgets.QTableWidget(0, 5)
            self.tabla.setObjectName("tabla_estaciones")
            self.tabla.setHorizontalHeaderLabels(["Station", "Type", "Distance", "Elevation", "Years"])
            self.tabla.verticalHeader().hide()
            self.tabla.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
            self.tabla.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
            self.tabla.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
            self.tabla.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
            self.tabla.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
            self.tabla.verticalHeader().setDefaultSectionSize(24)
            self.tabla.setFixedHeight(130)
            #Lo normal, a la vista: la estación más cercana, ya elegida. Elegir otra o interpolar, plegado
            self.lbl_estacion = QtWidgets.QLabel()
            self.lbl_estacion.setObjectName("lbl_estacion")
            self.lbl_estacion.setWordWrap(True)
            self.lbl_estacion.setStyleSheet("background-color: #e8f1fa; border: 1px solid #b9d0e6; border-radius: 6px; "
                                            "padding: 6px 10px; color: #1f3b5c;")
            caja.addWidget(self.lbl_estacion)
            self.b_avanzado = QtWidgets.QToolButton()
            self.b_avanzado.setObjectName("b_avanzado")
            self.b_avanzado.setText(" Advanced options: another station or interpolation")
            self.b_avanzado.setCheckable(True)
            self.b_avanzado.setAutoRaise(True)
            self.b_avanzado.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            self.b_avanzado.setArrowType(Qt.ArrowType.RightArrow)
            self.b_avanzado.setStyleSheet("QToolButton { border: none; background: transparent; color: #1f5f99; }")
            caja.addWidget(self.b_avanzado)
            self.avanzado = QtWidgets.QWidget()
            caja_av = QtWidgets.QVBoxLayout(self.avanzado)
            caja_av.setContentsMargins(16, 0, 0, 0)
            self.r_una = QtWidgets.QRadioButton("Use one station (click it in the table)")
            self.r_varias = QtWidgets.QRadioButton("Interpolate the ticked stations at the point")
            self.r_una.setChecked(True)
            caja_av.addWidget(self.r_una)
            caja_av.addWidget(self.r_varias)
            caja_av.addWidget(self.tabla)
            self.lbl_estaciones = QtWidgets.QLabel()
            self.lbl_estaciones.setWordWrap(True)
            self.lbl_estaciones.setStyleSheet(gris)
            caja_av.addWidget(self.lbl_estaciones)
            caja.addWidget(self.avanzado)
            nota = self.nota_reanalisis = QtWidgets.QLabel(
                "These are reanalysis data (a weather model combined with observations), not measurements of a "
                "station: the daily rain of a cell is smoother than a rain gauge (more days with light rain, lower "
                "peaks), so storm runoff and erosion tend to be underestimated. If there is a weather station near "
                "the watershed, its data are better (\"Import from weather station data...\").")
            nota.setWordWrap(True)
            nota.setStyleSheet("color: #8a5a00;")
            caja.addWidget(nota)

            #4. Resultado
            titulo("4. Result")
            self.chk_estacion = QtWidgets.QCheckBox("Also create the climate station file (name, dates, latitude, "
                                                    "longitude, elevation)")
            self.chk_estacion.setChecked(not hay_estacion)
            if hay_estacion:
                self.chk_estacion.setToolTip(f"The project already has a climate station file ({hay_estacion}). "
                                             "Tick to replace it in the Climate section by a new one for this point.")
            caja.addWidget(self.chk_estacion)
            if hay_estacion:
                aviso = QtWidgets.QLabel(f"The project already has a climate station file ({hay_estacion}); tick the "
                                         "box to use a new one for this point and these dates.")
                aviso.setWordWrap(True)
                aviso.setStyleSheet(gris)
                caja.addWidget(aviso)
            self.barra = QtWidgets.QProgressBar()
            self.barra.setRange(0, 100)
            self.barra.hide()
            caja.addWidget(self.barra)
            self.lbl_estado = QtWidgets.QLabel()
            self.lbl_estado.setWordWrap(True)
            self.lbl_estado.setStyleSheet(gris)
            caja.addWidget(self.lbl_estado)
            caja.addStretch(1)
            fila = QtWidgets.QHBoxLayout()
            fila.addStretch(1)
            self.b_descargar = QtWidgets.QPushButton("Download")
            self.b_cerrar = QtWidgets.QPushButton("Close")
            fila.addWidget(self.b_descargar)
            fila.addWidget(self.b_cerrar)
            caja.addLayout(fila)

            self.estaciones, self.punto_estaciones, self.tarea_estaciones = [], None, None
            self.error_estaciones = ""
            self.estacion_elegida = False #True cuando el usuario elige otra en la tabla: ya no se cambia sola
            self.marcadas = set() #códigos de las estaciones que se interpolan
            self.fuente_elegida = False #True cuando el usuario elige la fuente: ya no se propone otra
            self.espera_estaciones = QTimer(self) #para no pedirlas a cada paso al escribir las coordenadas
            self.espera_estaciones.setSingleShot(True)
            self.espera_estaciones.setInterval(500)
            self.espera_estaciones.timeout.connect(self.buscar_estaciones)

            self.marcador = QgsVertexMarker(self.lienzo)
            self.marcador.setIconType(QgsVertexMarker.ICON_CROSS)
            self.marcador.setColor(QColor("#0066ff"))
            self.marcador.setIconSize(16)
            self.marcador.setPenWidth(3)
            self.marcador.hide()

            if punto_inicial:
                self.spin_lat.setValue(punto_inicial[0])
                self.spin_lon.setValue(punto_inicial[1])
                self.origen_punto = punto_inicial[2]
            else:
                self.origen_punto = ""
            if periodo_inicial:
                inicio, fin, self.origen_periodo = periodo_inicial
            else:
                inicio, fin = periodo_por_defecto()
                self.origen_periodo = "the last 20 complete years"
            self.fecha_inicio.setDate(QDate(inicio.year, inicio.month, inicio.day))
            self.fecha_fin.setDate(QDate(fin.year, fin.month, fin.day))

            self.spin_lat.valueChanged.connect(self.punto_editado)
            self.spin_lon.valueChanged.connect(self.punto_editado)
            self.b_mapa.clicked.connect(self.elegir_en_mapa)
            self.fecha_inicio.dateChanged.connect(self.actualizar)
            self.fecha_fin.dateChanged.connect(self.actualizar)
            self.combo_fuente.currentIndexChanged.connect(self.actualizar)
            self.combo_fuente.activated.connect(lambda _: setattr(self, "fuente_elegida", True))
            self.tabla.itemSelectionChanged.connect(self.estacion_en_tabla)
            self.tabla.itemChanged.connect(self.marca_en_tabla)
            self.r_varias.toggled.connect(self.cambiar_modo)
            self.b_avanzado.toggled.connect(self.plegar_avanzado)
            self.b_descargar.clicked.connect(self.descargar_o_cancelar)
            self.b_cerrar.clicked.connect(self.close)
            self.actualizar()

        #------------------------------------------------------------------------------------------------- punto
        def punto_editado(self, *_):
            self.origen_punto = ""
            self.actualizar()

        def elegir_en_mapa(self):
            self.herramienta_anterior = self.lienzo.mapTool()
            self.herramienta = QgsMapToolEmitPoint(self.lienzo)
            self.herramienta.canvasClicked.connect(self.punto_en_mapa)
            self.herramienta.keyPressEvent = lambda evento: self.terminar_en_mapa() \
                if evento.key() == Qt.Key.Key_Escape else None
            self.ocultas = [v for v in list(ventanas_ocultar) + [self] if v is not None and v.isVisible()]
            for ventana in self.ocultas:
                ventana.hide()
            self.lienzo.setMapTool(self.herramienta)
            self.lienzo.setFocus()
            self.mensaje_mapa = iface.messageBar().createMessage(
                "Download climate", "Click the point of the climate on the map, for example the centre of the "
                                    "watershed (Esc cancels).")
            iface.messageBar().pushWidget(self.mensaje_mapa, Qgis.Info)

        def punto_en_mapa(self, punto, _boton=None):
            crs = self.lienzo.mapSettings().destinationCrs()
            try:
                p = QgsCoordinateTransform(crs, WGS84, QgsProject.instance()).transform(QgsPointXY(punto))
            except Exception:
                self.terminar_en_mapa()
                self.lbl_estado.setText("The point could not be converted to longitude/latitude.")
                return
            self.terminar_en_mapa()
            for spin, valor in ((self.spin_lat, p.y()), (self.spin_lon, p.x())):
                spin.blockSignals(True)
                spin.setValue(valor)
                spin.blockSignals(False)
            self.origen_punto = "the point clicked on the map"
            self.actualizar()

        def terminar_en_mapa(self):
            if self.herramienta is not None and self.lienzo.mapTool() is self.herramienta:
                try:
                    if self.herramienta_anterior is not None:
                        self.lienzo.setMapTool(self.herramienta_anterior)
                    else:
                        self.lienzo.unsetMapTool(self.herramienta)
                except RuntimeError:
                    self.lienzo.unsetMapTool(self.herramienta)
            self.herramienta = None
            if self.mensaje_mapa is not None:
                try:
                    iface.messageBar().popWidget(self.mensaje_mapa)
                except RuntimeError:
                    pass
                self.mensaje_mapa = None
            for ventana in self.ocultas:
                ventana.show()
            self.ocultas = []
            self.raise_()
            self.activateWindow()

        def dibujar_punto(self):
            try:
                a_lienzo = QgsCoordinateTransform(WGS84, self.lienzo.mapSettings().destinationCrs(),
                                                  QgsProject.instance())
                self.marcador.setCenter(a_lienzo.transform(QgsPointXY(self.spin_lon.value(), self.spin_lat.value())))
                self.marcador.show()
            except Exception:
                self.marcador.hide()

        #------------------------------------------------------------------------------------------------- textos
        def periodo(self):
            a, b = self.fecha_inicio.date(), self.fecha_fin.date()
            return datetime.date(a.year(), a.month(), a.day()), datetime.date(b.year(), b.month(), b.day())

        def estacion(self):
            """La estación elegida en la tabla (o la interpolación de las marcadas), o None (también con las otras
            fuentes)"""
            if self.combo_fuente.currentData() != "navarra":
                return None
            if self.r_varias.isChecked():
                partes = [e for e in self.estaciones if e["codigo"] in self.marcadas]
                return descarga_clima_navarra.combinar(partes, *self.punto_estaciones) if len(partes) > 1 else None
            fila = self.tabla.currentRow()
            return self.estaciones[fila] if 0 <= fila < len(self.estaciones) else None

        def estacion_en_tabla(self):
            if self.r_una.isChecked():
                self.estacion_elegida = True
                self.actualizar()

        def marca_en_tabla(self, celda):
            if self.r_varias.isChecked() and celda.column() == 0:
                codigo = self.estaciones[celda.row()]["codigo"]
                (self.marcadas.add if celda.checkState() == Qt.CheckState.Checked else self.marcadas.discard)(codigo)
                self.actualizar()

        def cambiar_modo(self, *_):
            self.llenar_tabla()
            self.actualizar()

        def plegar_avanzado(self, abierto):
            self.b_avanzado.setArrowType(Qt.ArrowType.DownArrow if abierto else Qt.ArrowType.RightArrow)
            if abierto:
                self.alto_plegada = self.height()
            self.actualizar()
            self.layout().activate()
            #Al plegar, el alto de antes: el que sugiere Qt cuenta de más las etiquetas de varias líneas
            self.resize(self.width(), self.sizeHint().height() if abierto else self.alto_plegada)

        def proponer_estacion(self):
            """Selecciona la más cercana con datos del periodo, si el usuario no ha elegido otra"""
            mejor = descarga_clima_navarra.mejor_estacion(self.estaciones, *self.periodo())
            if mejor is not None and self.r_una.isChecked() and not self.estacion_elegida and self.tabla.currentRow() != mejor:
                self.tabla.blockSignals(True)
                self.tabla.selectRow(mejor)
                self.tabla.blockSignals(False)

        def buscar_estaciones(self):
            """Pide en segundo plano las estaciones cercanas al punto"""
            if self.tarea_estaciones is not None:
                return #al terminar se ve que el punto ha cambiado y se vuelve a pedir
            punto = (self.spin_lat.value(), self.spin_lon.value())

            def trabajo(tarea):
                return {"estaciones": descarga_clima_navarra.estaciones_cercanas(*punto, tarea.isCanceled)}

            def terminado(excepcion, resultado=None):
                self.tarea_estaciones = None
                if self.cerrada:
                    return
                self.punto_estaciones = punto
                self.error_estaciones = str(excepcion) if excepcion is not None else ""
                self.estaciones = (resultado or {}).get("estaciones", [])
                #Otro punto: otra vez la más cercana y, para interpolar, las tres más cercanas con datos del periodo
                self.estacion_elegida = False
                inicio, fin = self.periodo()
                completas = [e for e in self.estaciones if e["desde"] <= inicio.year
                             and e["hasta"] >= min(fin.year, max(x["hasta"] for x in self.estaciones))]
                self.marcadas = {e["codigo"] for e in (completas if len(completas) > 1 else self.estaciones)[:3]}
                self.llenar_tabla()
                self.actualizar()

            self.tarea_estaciones = QgsTask.fromFunction("Finding weather stations", trabajo, on_finished=terminado)
            QgsApplication.taskManager().addTask(self.tarea_estaciones)

        def llenar_tabla(self):
            varias, fila = self.r_varias.isChecked(), self.tabla.currentRow()
            seleccion = QtWidgets.QAbstractItemView.SelectionMode
            self.tabla.blockSignals(True)
            self.tabla.clearSelection()
            self.tabla.setSelectionMode(seleccion.NoSelection if varias else seleccion.SingleSelection)
            self.tabla.setRowCount(len(self.estaciones))
            for i, e in enumerate(self.estaciones):
                altitud = f"{float(e['altitud']):.0f} m" if e["altitud"] is not None else ""
                for j, texto in enumerate((e["nombre"], e["tipo"], f"{e['km']:.1f} km", altitud,
                                           f"{e['desde']}-{e['hasta']}")):
                    celda = QtWidgets.QTableWidgetItem(texto)
                    celda.setToolTip("Measures temperature, humidity, rain, and usually wind and solar radiation"
                                     if e["tipo"] == "Automatic" else "Measures maximum and minimum temperature and rain")
                    if varias and j == 0:
                        celda.setFlags(celda.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        celda.setCheckState(Qt.CheckState.Checked if e["codigo"] in self.marcadas else
                                            Qt.CheckState.Unchecked)
                    self.tabla.setItem(i, j, celda)
            if not varias:
                self.tabla.setCurrentCell(-1, -1)
                if self.estacion_elegida and 0 <= fila < len(self.estaciones):
                    self.tabla.selectRow(fila)
            self.tabla.blockSignals(False)

        def actualizar_estaciones(self):
            """Tabla y texto de las estaciones; True si hay una elegida para el punto actual"""
            es_navarra = self.combo_fuente.currentData() == "navarra"
            for widget in (self.lbl_estacion, self.b_avanzado):
                widget.setVisible(es_navarra)
            self.avanzado.setVisible(es_navarra and self.b_avanzado.isChecked())
            #Con lo avanzado abierto, sin la descripción de la fuente: la ventana no cabía en un portátil
            self.lbl_fuente.setVisible(not (es_navarra and self.b_avanzado.isChecked()))
            self.nota_reanalisis.setVisible(not es_navarra)
            if not es_navarra:
                return True
            punto = (self.spin_lat.value(), self.spin_lon.value())
            if punto != self.punto_estaciones:
                self.avanzado.setEnabled(False)
                self.lbl_estacion.setText("Looking for the nearest station...")
                self.espera_estaciones.start()
                return False
            self.avanzado.setEnabled(self.tarea is None and bool(self.estaciones))
            self.proponer_estacion()
            estacion = self.estacion()
            if self.error_estaciones:
                self.lbl_estacion.setText(f"<span style='color:#a83232'>{self.error_estaciones}</span>")
            elif not self.estaciones:
                self.lbl_estacion.setText(
                    f"<span style='color:#a83232'>There are no stations of Meteo Navarra within "
                    f"{descarga_clima_navarra.DISTANCIA_MAXIMA_KM} km of the point: choose another source.</span>")
            elif self.r_varias.isChecked():
                partes = (estacion or {}).get("partes", [])
                self.lbl_estacion.setText("Interpolation of " + ", ".join(
                    f"<b>{e['nombre']}</b> ({p * 100:.0f}%)" for e, p in
                    zip(partes, descarga_clima_navarra.pesos(partes))) if partes else
                    "<span style='color:#a83232'>Tick at least two stations.</span>")
            elif estacion is not None:
                primera = self.estaciones[0]
                titulo = "Chosen station" if self.estacion_elegida and estacion is not primera else "Nearest station"
                altitud = f", {float(estacion['altitud']):.0f} m" if estacion["altitud"] is not None else ""
                texto = (f"{titulo}: <b>{estacion['nombre']}</b> ({estacion['tipo'].lower()}), at {estacion['km']:.1f} km"
                         f"{altitud}, data {estacion['desde']}-{estacion['hasta']}.")
                if estacion is not primera and not self.estacion_elegida:
                    texto = texto.replace(titulo, "Nearest station with data of your period", 1) + (
                        f" {primera['nombre']} is closer ({primera['km']:.1f} km), but it only has "
                        f"{primera['desde']}-{primera['hasta']}.")
                self.lbl_estacion.setText(texto)
            self.lbl_estaciones.setText(
                "Each day is the average of the ticked stations, weighted by the inverse of the squared distance; "
                "temperatures are corrected for the elevation. It suits a watershed between stations, but averaging can lower "
                "the peaks of the storms: with a station close to the watershed, use only that one."
                if self.r_varias.isChecked() else
                "Rain and temperature change with the elevation: a station a bit farther but at the elevation of the "
                "watershed can be better.")
            return estacion is not None

        def actualizar(self, *_):
            if not self.fuente_elegida and self.tarea is None:
                #Si el punto está en Navarra se proponen las estaciones: miden, y ERA5 y POWER son modelos
                dentro = descarga_clima_navarra.en_navarra(self.spin_lat.value(), self.spin_lon.value())
                self.combo_fuente.blockSignals(True)
                self.combo_fuente.setCurrentIndex(self.combo_fuente.findData("navarra" if dentro else "openmeteo"))
                self.combo_fuente.blockSignals(False)
            hay_fuente = self.actualizar_estaciones()
            clave = self.combo_fuente.currentData()
            fuente, estacion = FUENTES[clave], self.estacion()
            primero, ultimo = limites(clave, estacion)
            lat, lon = self.spin_lat.value(), self.spin_lon.value()
            texto = f"{abs(lat):.4f}° {'N' if lat >= 0 else 'S'}, {abs(lon):.4f}° {'E' if lon >= 0 else 'W'}"
            if self.origen_punto:
                texto = f"{texto}: {self.origen_punto}."
            else:
                texto += "."
            texto += "" if clave == "navarra" else \
                " One point is enough for most watersheds: the climate cells are larger than them."
            self.lbl_punto.setText(texto)
            inicio, fin = self.periodo()
            puede = hay_fuente
            partes = []
            if self.origen_periodo:
                partes.append(f"Proposed: {self.origen_periodo}.")
            if fin < inicio:
                partes.append("<span style='color:#a83232'>The end is before the start.</span>")
                puede = False
            else:
                anos = (fin - inicio).days / 365.25
                partes.append(f"{anos:.1f} years.")
                if clave == "navarra" and estacion is None:
                    pass #sin estación aún no se sabe qué años hay
                elif inicio < primero:
                    partes.append(f"<span style='color:#b36b00'>{(estacion or fuente)['nombre'].split(' (')[0]} starts on "
                                  f"{primero:%d/%m/%Y}: the climate will start then.</span>")
                if estacion is not None and fin > ultimo:
                    partes.append(f"<span style='color:#b36b00'>The files of {estacion['nombre']} end in {estacion['hasta']}: "
                                  f"the climate will end on {ultimo:%d/%m/%Y}.</span>")
                elif clave != "navarra" and fin > ultimo:
                    partes.append(f"<span style='color:#b36b00'>The last days take about a week to be published: the "
                                  f"climate will end on {ultimo:%d/%m/%Y}.</span>")
                if max(inicio, primero) > min(fin, ultimo):
                    partes.append("<span style='color:#a83232'>No data in this period for this source.</span>")
                    puede = False
            partes.append("The climate must cover the whole simulation period; a year more before it lets the "
                          "model settle (warm-up).")
            self.lbl_periodo.setText(" ".join(partes))
            self.lbl_fuente.setText(fuente["descripcion"])
            self.dibujar_punto()
            if self.tarea is None:
                self.b_descargar.setEnabled(puede)
            self.ajustar_alturas()

        def ajustar_alturas(self):
            """Altura de las etiquetas de varias líneas para el ancho de la ventana (Qt no la calcula bien)"""
            for etiqueta in self.findChildren(QtWidgets.QLabel):
                if etiqueta.wordWrap():
                    ancho = etiqueta.width() if etiqueta.isVisible() and etiqueta.width() > 50 else \
                        self.width() - 2 * self.layout().contentsMargins().left()
                    etiqueta.setMinimumHeight(etiqueta.heightForWidth(ancho) if etiqueta.text() else 0)

        def resizeEvent(self, evento):
            super().resizeEvent(evento)
            self.ajustar_alturas()

        def showEvent(self, evento):
            super().showEvent(evento)
            self.ajustar_alturas()
            self.dibujar_punto()

        #------------------------------------------------------------------------------------------------- descarga
        def entradas(self, activas):
            for widget in (self.spin_lat, self.spin_lon, self.b_mapa, self.fecha_inicio, self.fecha_fin,
                           self.combo_fuente, self.avanzado, self.chk_estacion):
                widget.setEnabled(activas)

        def descargar_o_cancelar(self):
            if self.tarea is not None:
                self.tarea.cancel()
                self.lbl_estado.setText("Cancelling...")
                return
            clave = self.combo_fuente.currentData()
            lat, lon = self.spin_lat.value(), self.spin_lon.value()
            inicio, fin = self.periodo()
            estacion = self.estacion()
            if estacion is not None:
                lat, lon = estacion["lat"], estacion["lon"]
            self.texto_estado = "Starting..."

            def trabajo(tarea, clave, lat, lon, inicio, fin):
                def progreso(fraccion, texto):
                    self.texto_estado = texto
                    if fraccion is not None:
                        tarea.setProgress(fraccion * 100)
                return (clave, estacion, lat, lon) + descargar_clima(clave, lat, lon, inicio, fin, progreso,
                                                                     tarea.isCanceled, estacion)

            self.tarea = QgsTask.fromFunction("Downloading climate", trabajo, clave, lat, lon, inicio, fin,
                                              on_finished=self.terminado)
            self.tarea.progressChanged.connect(self.progreso)
            self.entradas(False)
            self.b_descargar.setText("Cancel")
            self.barra.setValue(0)
            self.barra.show()
            self.lbl_estado.setText(self.texto_estado)
            QgsApplication.taskManager().addTask(self.tarea)

        def progreso(self, valor):
            self.barra.setValue(int(valor))
            self.lbl_estado.setText(self.texto_estado)
            self.ajustar_alturas()

        def terminado(self, excepcion, resultado=None):
            self.tarea = None
            self.entradas(True)
            self.b_descargar.setText("Download")
            self.barra.hide()
            if isinstance(excepcion, Cancelado) or (excepcion is None and resultado is None):
                self.lbl_estado.setText("Download cancelled.")
                self.actualizar()
                return
            if excepcion is not None:
                mensaje = str(excepcion) if isinstance(excepcion, ErrorDescarga) else \
                    f"Unexpected error while downloading the climate: {excepcion}"
                self.lbl_estado.setText("<span style='color:#a83232'>" + mensaje + "</span>")
                self.actualizar()
                QtWidgets.QMessageBox.warning(self, "Download climate", mensaje)
                return
            clave, estacion, lat, lon, salida, informe, elevacion = resultado
            medida = salida.attrs.get("lluvia_medida", 1)
            if medida < 0.8 and QtWidgets.QMessageBox.question(
                    self, "Download climate", f"{'The interpolation' if 'partes' in estacion else estacion['nombre']} only has measured rain on {medida * 100:.0f}% of the days "
                    "of this period; the rest would be filled with the ERA5 reanalysis.\n\nUse it anyway? With No you can "
                    "choose another station or other dates.") != QtWidgets.QMessageBox.StandardButton.Yes:
                self.lbl_estado.setText("Not created: choose another station or other dates.")
                self.actualizar()
                return
            corto = _nombre_simple(estacion["nombre"]) if estacion else FUENTES[clave]["corto"]
            ruta_diario = nombre_libre(carpeta_destino, f"climate_daily_{corto}")
            ruta_estacion = nombre_libre(carpeta_destino, f"climate_station_{corto}") \
                if self.chk_estacion.isChecked() else None
            try:
                guardar(salida, fila_estacion(clave, lat, lon, elevacion, salida, estacion), ruta_diario, ruta_estacion)
            except OSError as e:
                mensaje = f"The climate files could not be written in {carpeta_destino}: {e}"
                self.lbl_estado.setText("<span style='color:#a83232'>" + mensaje + "</span>")
                QtWidgets.QMessageBox.warning(self, "Download climate", mensaje)
                return
            texto = [("Source: Meteo Navarra, several stations" if estacion and "partes" in estacion else
                      f"Source: Meteo Navarra, station {estacion['nombre']} ({estacion['tipo'].lower()}), at "
                      f"{estacion['km']:.1f} km" if estacion else
                      f"Source: {FUENTES[clave]['nombre']}, point {lat:.4f}, {lon:.4f}")
                     + (f" (elevation of the data {float(elevacion):.0f} m)" if elevacion is not None else "") + "."]
            texto += [t for nivel, t in informe if nivel != "error"]
            texto.append(resumen(salida))
            self.lbl_estado.setText("Downloaded.")
            self.close()
            al_terminar(ruta_diario, ruta_estacion, "\n".join(texto))

        def closeEvent(self, evento):
            self.cerrada = True
            self.espera_estaciones.stop()
            if self.tarea_estaciones is not None:
                self.tarea_estaciones.cancel()
            if self.tarea is not None:
                self.tarea.cancel()
            if self.herramienta is not None:
                self.terminar_en_mapa()
            self.marcador.hide()
            self.lienzo.scene().removeItem(self.marcador)
            super().closeEvent(evento)

    return VentanaDescargaClima()
