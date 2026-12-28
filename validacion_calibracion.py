# -*- coding: utf-8 -*-
"""Reparto de los datos observados de la calibración en un periodo de calibración (lo único que ve el optimizador) y un
periodo de test (se guarda aparte para comprobar que el ajuste también vale con datos que no ha visto). El reparto es
siempre por fechas seguidas, no al azar: los días próximos se parecen y mezclarlos daría un test demasiado optimista."""
import math

import numpy as np
import pandas as pd
import matplotlib.dates as mdates
from qgis.PyQt import QtWidgets
from qgis.PyQt.QtCore import QDate, pyqtSignal

PORCENTAJE = 30 #parte de test por defecto
MINIMO_VALORES = 10 #con menos valores no se propone el reparto (se puede marcar a mano)
MINIMO_CONTRASTE = 10 #valores de un periodo para poder hacer con él el contraste de hipótesis
METRICAS = ("NSE", "KGE", "RMSE", "PBIAS")
COLOR_CALIBRACION, COLOR_TEST = "#3f6ea5", "#d9822b"
UNIDADES = {"Daily": ("day", "days"), "Monthly": ("month", "months"), "Annual": ("year", "years")}


class Division:
    """Reparto por la fecha de corte: el test es lo posterior o igual (al_final) o lo anterior a ella"""

    def __init__(self, corte, al_final=True):
        self.corte, self.al_final = pd.Timestamp(corte), al_final

    def es_test(self, fechas):
        fechas = pd.DatetimeIndex(pd.to_datetime(fechas))
        return np.asarray(fechas >= self.corte if self.al_final else fechas < self.corte)


def division_por_porcentaje(fechas, porcentaje, al_final=True):
    """Division con ese porcentaje de los valores como test (al menos una fecha en cada periodo). None con una sola fecha"""
    fechas = pd.DatetimeIndex(pd.to_datetime(fechas)).sort_values()
    unicas = fechas.unique()
    if len(unicas) < 2:
        return None
    n = min(max(int(round(len(fechas) * porcentaje / 100)), 1), len(fechas) - 1)
    corte = fechas[len(fechas) - n] if al_final else fechas[n]
    return Division(max(corte, unicas[1]), al_final)


def texto_periodo(fechas, paso="Daily"):
    fechas = pd.DatetimeIndex(pd.to_datetime(fechas))
    formato = {"Monthly": "%m/%Y", "Annual": "%Y"}.get(paso, "%d/%m/%Y")
    if not len(fechas):
        return "no data"
    inicio, fin = fechas.min().strftime(formato), fechas.max().strftime(formato)
    return inicio if inicio == fin else f"{inicio} - {fin}"


def numero(valor):
    return f"{valor:.4g}" if valor is not None and np.isfinite(valor) else "not calculable"


def metricas(observado, simulado, calcular):
    """{métrica: valor} (NaN si no se puede calcular). calcular(obs, sim, métrica) -> (valor, valor a minimizar)"""
    resultado = {}
    for metrica in METRICAS:
        with np.errstate(divide="ignore", invalid="ignore"):
            try:
                resultado[metrica] = float(calcular(observado, simulado, metrica)[0]) if len(observado) else math.nan
            except (ValueError, ZeroDivisionError):
                resultado[metrica] = math.nan
    return resultado


def ajuste_por_periodo(df, calcular):
    """[(periodo, fechas, métricas)] de los valores comparados (columnas date, value_observed, value_simulated, period)"""
    salida = []
    for periodo in ("Calibration", "Test"):
        parte = df[df["period"] == periodo]
        salida.append((periodo, parte["date"], metricas(parte["value_observed"].values, parte["value_simulated"].values,
                                                        calcular)))
    return salida


def lineas_informe(df, calcular):
    """Líneas del informe con el ajuste de los dos periodos"""
    (_, f_cal, m_cal), (_, f_test, m_test) = ajuste_por_periodo(df, calcular)
    lineas = [f"Calibration period: {texto_periodo(f_cal)} ({len(f_cal)} values)",
              f"Test period (not used by the optimizer): {texto_periodo(f_test)} ({len(f_test)} values)",
              "Goodness of fit (calibration | test):"]
    return lineas + [f"  {m}: {numero(m_cal[m])} | {numero(m_test[m])}" for m in METRICAS]


def resumen(df, metrica, calcular):
    """Frase con la métrica en los dos periodos, para el mensaje final"""
    (_, _, m_cal), (_, _, m_test) = ajuste_por_periodo(df, calcular)
    return f" {metrica}: {numero(m_cal[metrica])} in the calibration period, {numero(m_test[metrica])} in the test period."


def leer_serie(lineas):
    """Serie de la mejor combinación de un informe de calibración: (fechas, observado, simulado, es_test).
    es_test es None en los informes sin reparto (los de versiones anteriores también)"""
    inicio = next((k for k, linea in enumerate(lineas) if linea.startswith("date,")), None)
    fechas, observado, simulado, test = [], [], [], []
    if inicio is None:
        return fechas, observado, simulado, None
    con_periodo = lineas[inicio].strip().split(",")[3:4] == ["period"]

    def valor(partes, i):
        try:
            return float(partes[i])
        except (IndexError, ValueError):
            return 0
    for linea in lineas[inicio + 1:]:
        if "Results of each iteration" in linea:
            break
        partes = linea.strip().split(",")
        fechas.append(pd.to_datetime(partes[0], errors="coerce"))
        observado.append(valor(partes, 1))
        simulado.append(valor(partes, 2))
        test.append(con_periodo and partes[3:4] == ["Test"])
    return fechas, observado, simulado, (np.array(test, dtype=bool) if con_periodo and any(test) else None)


def sombrear(eje, fechas, es_test):
    """Sombrea en un gráfico temporal el periodo de test y rotula los dos. Devuelve lo dibujado, para poder quitarlo"""
    fechas = mdates.date2num(pd.DatetimeIndex(pd.to_datetime(fechas)).to_pydatetime())
    es_test = np.asarray(es_test, dtype=bool)
    if not es_test.any() or es_test.all():
        return []
    limites = eje.get_xlim()
    al_final = fechas[es_test].min() > fechas[~es_test].min()
    if al_final:
        corte = (fechas[~es_test].max() + fechas[es_test].min()) / 2
        tramo = (corte, limites[1])
    else:
        corte = (fechas[es_test].max() + fechas[~es_test].min()) / 2
        tramo = (limites[0], corte)
    dibujado = [eje.axvspan(*tramo, color=COLOR_TEST, alpha=0.13, linewidth=0, zorder=0),
                eje.axvline(corte, color=COLOR_TEST, linestyle="--", linewidth=1.3, zorder=1)]
    #Los rótulos a cada lado del corte, dentro del gráfico
    for texto, color, izquierda in (("Calibration", COLOR_CALIBRACION, al_final), ("Test", COLOR_TEST, not al_final)):
        dibujado.append(eje.annotate(texto, xy=(corte, 1), xycoords=("data", "axes fraction"),
                                     xytext=(-6 if izquierda else 6, -5), textcoords="offset points",
                                     ha="right" if izquierda else "left", va="top", color=color, fontsize=10,
                                     weight="bold", zorder=5))
    eje.set_xlim(limites)
    return dibujado


class PanelTest(QtWidgets.QWidget):
    """Fila de la ventana "Observed data" para elegir qué parte de la serie se guarda para el test"""
    cambiado = pyqtSignal()

    def __init__(self, padre=None):
        super().__init__(padre)
        self.fechas, self.paso = pd.DatetimeIndex([]), "Daily"
        self.elegido = None #lo que ha marcado el usuario en la casilla (None: lo propone el complemento)
        self.por_fecha = False #el usuario ha escrito la fecha en vez del porcentaje

        caja = QtWidgets.QVBoxLayout(self)
        caja.setContentsMargins(0, 0, 0, 0)
        caja.setSpacing(4)
        fila = QtWidgets.QHBoxLayout()
        self.casilla = QtWidgets.QCheckBox("Keep part of the data to test the calibration:", self)
        self.casilla.setToolTip("The optimizer only uses the calibration period. The test period is kept aside, and at the "
                                "end\nthe fit is also measured there, to check that the calibrated values work with data "
                                "they have not seen.")
        self.cual = QtWidgets.QComboBox(self)
        self.cual.addItem("the last", True)
        self.cual.addItem("the first", False)
        self.porcentaje = QtWidgets.QSpinBox(self)
        self.porcentaje.setRange(5, 90)
        self.porcentaje.setSingleStep(5)
        self.porcentaje.setValue(PORCENTAJE)
        self.porcentaje.setSuffix(" %")
        self.lbl_fecha = QtWidgets.QLabel("from", self)
        self.fecha = QtWidgets.QDateEdit(self)
        self.fecha.setDisplayFormat("dd/MM/yyyy")
        self.fecha.setCalendarPopup(True)
        self.fecha.setMinimumWidth(120) #con el estilo de los diálogos se cortaba el año
        for widget in (self.casilla, self.cual, self.porcentaje, self.lbl_fecha, self.fecha):
            fila.addWidget(widget)
        fila.addStretch(1)
        caja.addLayout(fila)
        self.resumen = QtWidgets.QLabel(self)
        self.resumen.setWordWrap(True)
        caja.addWidget(self.resumen)
        self.casilla.setEnabled(False) #hasta que haya datos

        self.casilla.clicked.connect(self.al_marcar)
        self.cual.currentIndexChanged.connect(self.al_cambiar_porcentaje)
        self.porcentaje.valueChanged.connect(self.al_cambiar_porcentaje)
        self.fecha.dateChanged.connect(self.al_cambiar_fecha)
        self.poner_fecha()
        self.actualizar()

    #------------------------------------------------------------------------------------------------- estado
    def al_final(self):
        return bool(self.cual.currentData())

    def division(self):
        """Division elegida, None si toda la serie es para calibrar"""
        if not self.casilla.isChecked() or len(self.fechas.unique()) < 2:
            return None
        if not self.por_fecha:
            return division_por_porcentaje(self.fechas, self.porcentaje.value(), self.al_final())
        dia = pd.Timestamp(self.fecha.date().toString("yyyy-MM-dd"))
        return Division(dia if self.al_final() else dia + pd.Timedelta(days=1), self.al_final())

    def set_datos(self, fechas, paso):
        """Fechas de los valores que se van a comparar (ya agrupados según el paso de tiempo)"""
        fechas = pd.DatetimeIndex(pd.to_datetime(fechas)).sort_values()
        if paso == self.paso and fechas.equals(self.fechas):
            return
        self.fechas, self.paso = fechas, paso
        posible = len(fechas.unique()) >= 2
        self.casilla.setEnabled(posible)
        self.casilla.setChecked(posible and (len(fechas) >= MINIMO_VALORES if self.elegido is None else self.elegido))
        self.por_fecha = False
        self.poner_fecha()
        self.actualizar()

    def poner_fecha(self):
        """Límites del campo de fecha y, si manda el porcentaje, la fecha que le corresponde"""
        unicas = self.fechas.unique()
        self.fecha.blockSignals(True)
        if len(unicas) >= 2:
            qdate = lambda f: QDate(f.year, f.month, f.day)
            un_dia = pd.Timedelta(days=1)
            if self.al_final():
                self.fecha.setDateRange(qdate(unicas[0] + un_dia), qdate(unicas[-1]))
            else:
                self.fecha.setDateRange(qdate(unicas[0]), qdate(unicas[-1] - un_dia))
            if not self.por_fecha:
                es_test = division_por_porcentaje(self.fechas, self.porcentaje.value(), self.al_final()).es_test(self.fechas)
                test = self.fechas[es_test]
                self.fecha.setDate(qdate(test.min() if self.al_final() else test.max()))
        self.fecha.blockSignals(False)

    #------------------------------------------------------------------------------------------------- cambios
    def al_marcar(self, marcada):
        self.elegido = marcada
        self.actualizar()
        self.cambiado.emit()

    def al_cambiar_porcentaje(self, *_):
        self.por_fecha = False
        self.poner_fecha()
        self.actualizar()
        self.cambiado.emit()

    def al_cambiar_fecha(self, *_):
        self.por_fecha = True
        division = self.division()
        if division is not None:
            self.porcentaje.blockSignals(True)
            self.porcentaje.setValue(int(round(100 * division.es_test(self.fechas).mean())))
            self.porcentaje.blockSignals(False)
        self.actualizar()
        self.cambiado.emit()

    def actualizar(self):
        division = self.division()
        for widget in (self.cual, self.porcentaje, self.lbl_fecha, self.fecha):
            widget.setEnabled(division is not None)
        self.lbl_fecha.setText("from" if self.al_final() else "until")
        n, (uno, varios) = len(self.fechas), UNIDADES.get(self.paso, ("value", "values"))
        cuantos = lambda k: f"{k} {uno if k == 1 else varios}"
        if division is not None:
            es_test = division.es_test(self.fechas)
            texto = " &nbsp; ".join(
                f"<span style='color:{color}'>■</span> <b>{nombre}</b>: {texto_periodo(self.fechas[parte], self.paso)} "
                f"({cuantos(int(parte.sum()))})"
                for nombre, color, parte in (("Calibration", COLOR_CALIBRACION, ~es_test), ("Test", COLOR_TEST, es_test)))
        elif n == 0:
            texto = "Select the file to see the calibration and test periods."
        elif not self.casilla.isEnabled():
            texto = "There is a single value to compare, so it can't be divided: it is used to calibrate."
        else:
            texto = f"All the data ({cuantos(n)}) are used to calibrate, so there is nothing left to test the result with."
            if n < MINIMO_VALORES and self.elegido is None:
                texto += " Not proposed because there are few values, but you can tick it."
        self.resumen.setText(texto)
