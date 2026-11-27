# -*- coding: utf-8 -*-
"""Importador de clima diario: convierte el CSV de una estación meteorológica (cualquier nombre y orden de
columnas, separado por "," o ";", con coma o punto decimal) al fichero DAILY CLIMATE INFORMATION de AnnAGNPS
(climate_daily.csv, en SI). La parte de conversión no usa Qt, para poder probarla sin QGIS; la ventana
(DialogoImportarClima) solo elige el fichero, asigna columnas y enseña el informe."""

import csv
import io
import os
import re
import unicodedata

import numpy as np
import pandas as pd

#Columnas del fichero de AnnAGNPS (Input_Specifications, DAILY CLIMATE INFORMATION), en su orden
COLUMNAS_ANNAGNPS = ["Month", "Day", "Year", "Max_Air_Temperature", "Min_Air_Temperature", "Precip", "Dew_Point",
                     "Sky_Cover", "Wind_Speed", "Wind_Direction", "Solar_Radiation", "Storm_Type_ID", "Potential_ET",
                     "Actual_ET", "Actual_EI", "Input_Units_Code"]

#Variables que se pueden asignar: (clave, texto en la ventana, columna de AnnAGNPS, obligatoria, rango SI válido)
VARIABLES = [
    ("tmax", "Maximum temperature (°C)", "Max_Air_Temperature", True, (-75, 65)),
    ("tmin", "Minimum temperature (°C)", "Min_Air_Temperature", True, (-75, 65)),
    ("precip", "Precipitation (mm)", "Precip", True, (0, 750)),
    ("dew", "Dew point (°C)", "Dew_Point", False, (-75, 65)),
    ("sky", "Sky cover (%)", "Sky_Cover", False, (0, 100)),
    ("wind", "Wind speed", "Wind_Speed", False, (0, 90)),
    ("wind_dir", "Wind direction (degrees)", "Wind_Direction", False, (0, 360)),
    ("solar", "Solar radiation", "Solar_Radiation", False, (0, 1367)),
]

#Unidades de origen con conversión a las de AnnAGNPS
UNIDADES_VIENTO = {"m/s": 1.0, "km/h": 1 / 3.6}
UNIDADES_SOLAR = {"W/m² (daily mean)": 1.0, "MJ/m² per day": 1e6 / 86400}

#Nombres habituales de cada columna (en minúsculas y sin tildes), para asignarlas solas al abrir el fichero
PATRONES = {
    "date": r"^(fecha|date|time|dia_fecha|datetime|dt)$|fecha|date",
    "year": r"^(ano|anio|year|yr|yyyy)$",
    "month": r"^(mes|month|mm)$",
    "day": r"^(dia|day|dd)$",
    "tmax": r"t.?max|max.*temp|temp.*max|^tx$|maxima",
    "tmin": r"t.?min|min.*temp|temp.*min|^tn$|minima",
    "precip": r"prec|lluv|rain|^pp|ppt|^p$|pluv",
    "dew": r"roci|dew|^td$|punto.?roc",
    "sky": r"nub|cloud|sky",
    "wind": r"vel.*vien|vien.*vel|wind.*sp|^ws$|^vv|^u2$|^viento$|velmedia|wind$",
    "wind_dir": r"dir|^dv$|^wd$",
    "solar": r"rad|solar|^rs$|^sr$",
}

FORMATOS_FECHA = ["%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%y", "%Y%m%d", "%d.%m.%Y"]


def _n(numero, singular, plural=None):
    """ "1 day" / "3 days" """
    return f"{numero} {singular if numero == 1 else (plural or singular + 's')}"


def _simple(texto):
    texto = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", "_", texto.strip().lower())


def leer_fichero_estacion(ruta):
    """DataFrame (todo como texto) del fichero de la estación y una descripción de cómo se ha leído.
    Detecta la codificación, el separador ("," ";" tabulador) y si los decimales llevan coma."""
    if os.path.splitext(ruta)[1].lower() in (".xls", ".xlsx", ".ods"):
        raise ValueError("Excel files can't be read directly: open it in Excel and save it as CSV "
                         "(\"CSV UTF-8 (comma delimited)\"), then choose the CSV file.")
    with open(ruta, "rb") as fichero:
        bruto = fichero.read()
    try:
        texto = bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = bruto.decode("ISO-8859-1")
    lineas = [l for l in texto.splitlines() if l.strip()]
    if len(lineas) < 2:
        raise ValueError("The file is empty or has only one row.")
    muestra = "\n".join(lineas[:50])
    separador = max([";", ",", "\t"], key=lambda s: (min(l.count(s) for l in lineas[:20]), s == ";"))
    if min(l.count(separador) for l in lineas[:20]) == 0:
        raise ValueError("The columns of the file couldn't be found: they must be separated by commas, semicolons or tabs.")
    df = pd.read_csv(io.StringIO("\n".join(lineas)), sep=separador, dtype=str, skipinitialspace=True,
                     keep_default_na=False, engine="python")
    df.columns = [str(c).strip() for c in df.columns]
    #Coma decimal: con ";" o tabulador, si hay números como "12,5"
    #re.M: ^ y $ en cada línea. Sin él, un número con coma en la última columna (p. ej. "fecha;precip" con "12,5") no se
    #detectaba salvo en la última línea de la muestra, y esa lluvia se leía como vacía y se ponía a 0 mm
    decimal_coma = separador != "," and bool(re.search(r"(^|[;\t])\s*-?\d+,\d+\s*($|[;\t])", muestra, re.M))
    nombre_sep = {";": "semicolons", ",": "commas", "\t": "tabs"}[separador]
    descripcion = (f"{len(df)} rows and {len(df.columns)} columns, separated by {nombre_sep}"
                   + (", decimal comma" if decimal_coma else ""))
    df.attrs["decimal_coma"] = decimal_coma
    return df, descripcion


def adivinar_columnas(columnas):
    """{clave: columna} con las columnas cuyo nombre parece el de cada variable (cada columna se usa una vez)"""
    asignadas, usadas = {}, set()
    for clave in ["year", "month", "day", "date", "tmax", "tmin", "precip", "dew", "sky", "wind_dir", "wind", "solar"]:
        for columna in columnas:
            if columna in usadas:
                continue
            simple = _simple(columna)
            if clave == "wind" and re.search(PATRONES["wind_dir"], simple):
                continue
            if clave == "date" and ("year" in asignadas or re.search(PATRONES["year"], simple)):
                continue
            if re.search(PATRONES[clave], simple):
                asignadas[clave] = columna
                usadas.add(columna)
                break
    #En el diálogo solo están Year, Month y Day (Date sobraba). Si el fichero solo tiene una columna de fecha
    #completa (25/03/2022), se pone esa misma columna en los tres y _fechas la lee como fecha
    fecha = asignadas.pop("date", None)
    if fecha is not None and not {"year", "month", "day"} <= set(asignadas):
        for clave in ("year", "month", "day"):
            asignadas[clave] = fecha
    return asignadas


def _numeros(serie, decimal_coma):
    texto = serie.astype(str).str.strip()
    if decimal_coma:
        texto = texto.str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
    #Ip, trazas, "-", vacíos... -> NaN; "Ip" (inapreciable) en precipitación de AEMET es 0
    texto = texto.replace({"Ip": "0", "ip": "0", "IP": "0"})
    return pd.to_numeric(texto, errors="coerce")


def _fechas(df, asignacion):
    """Serie de fechas y el formato usado. Una columna de fecha completa (25/03/2022, 2022-03-25...) puede venir como
    "date" o como la misma columna elegida en year, month y day"""
    columna_fecha = asignacion.get("date")
    if not columna_fecha and asignacion.get("year") and asignacion.get("year") == asignacion.get("month") == asignacion.get("day"):
        columna_fecha = asignacion["year"]
    if columna_fecha:
        texto = df[columna_fecha].astype(str).str.strip().str.split(" ").str[0]
        mejor, formato = None, None
        for f in FORMATOS_FECHA:
            fechas = pd.to_datetime(texto, format=f, errors="coerce")
            if mejor is None or fechas.notna().sum() > mejor.notna().sum():
                mejor, formato = fechas, f
        return mejor, formato.replace("%d", "dd").replace("%m", "mm").replace("%Y", "yyyy").replace("%y", "yy")
    partes = {k: pd.to_numeric(df[asignacion[k]], errors="coerce") for k in ("year", "month", "day")}
    fechas = pd.to_datetime(pd.DataFrame({"year": partes["year"], "month": partes["month"], "day": partes["day"]}),
                            errors="coerce")
    return fechas, "year, month and day columns"


def convertir(df, asignacion, unidad_viento="m/s", unidad_solar="W/m² (daily mean)", rellenar=True):
    """(DataFrame con las columnas de AnnAGNPS o None, informe). informe = lista de (nivel, texto), nivel
    "error" (no se puede importar), "warning" o "info". asignacion: {clave: columna del fichero}."""
    informe = []
    decimal_coma = df.attrs.get("decimal_coma", False)
    if not asignacion.get("date") and not all(asignacion.get(k) for k in ("year", "month", "day")):
        return None, [("error", "Choose the year, month and day columns (if the file has a single date column, "
                                "choose that column in the three).")]
    faltan = [texto for clave, texto, _, obligatoria, _ in VARIABLES if obligatoria and not asignacion.get(clave)]
    if faltan:
        return None, [("error", "Choose the column of: " + ", ".join(faltan) + ".")]
    if not asignacion.get("sky") and not asignacion.get("solar"):
        return None, [("error", "AnnAGNPS needs the sky cover or the solar radiation: choose one of the two columns. "
                                "If the station doesn't measure them, take them from a nearby station.")]

    fechas, formato = _fechas(df, asignacion)
    validas = fechas.notna()
    if validas.sum() == 0:
        return None, [("error", "No date could be read: check the year, month and day columns (a single date column "
                                "must have dates like 25/03/2022 or 2022-03-25).")]
    if (~validas).sum():
        informe.append(("warning", f"{_n(int((~validas).sum()), 'row')} without a valid date ignored."))

    datos = pd.DataFrame({"fecha": fechas})
    for clave, texto, columna_ann, obligatoria, (minimo, maximo) in VARIABLES:
        if not asignacion.get(clave):
            continue
        valores = _numeros(df[asignacion[clave]], decimal_coma)
        if clave == "wind":
            valores = valores * UNIDADES_VIENTO[unidad_viento]
        if clave == "solar":
            valores = valores * UNIDADES_SOLAR[unidad_solar]
        if valores.notna().sum() == 0:
            if obligatoria:
                return None, informe + [("error", f"{texto}: the column \"{asignacion[clave]}\" has no numbers.")]
            informe.append(("info", f"{texto}: the column \"{asignacion[clave]}\" is empty, so it is not used."))
            continue
        fuera = valores.notna() & ((valores < minimo) | (valores > maximo))
        if fuera.sum():
            informe.append(("warning", f"{texto}: {_n(int(fuera.sum()), 'value')} out of the valid range "
                                       f"({minimo} to {maximo}) have been treated as missing."))
            valores[fuera] = np.nan
        datos[columna_ann] = valores
    datos = datos[validas]
    if "Sky_Cover" not in datos and "Solar_Radiation" not in datos:
        return None, informe + [("error", "AnnAGNPS needs the sky cover or the solar radiation, and the chosen columns "
                                          "are empty. Take them from a nearby station.")]

    #Días repetidos: se queda el primero
    repetidos = datos["fecha"].duplicated()
    if repetidos.sum():
        informe.append(("warning", f"{_n(int(repetidos.sum()), 'repeated day')}: only the first row of each day is used."))
        datos = datos[~repetidos]
    datos = datos.sort_values("fecha").set_index("fecha")

    #Días que faltan: AnnAGNPS necesita todos los días seguidos
    todos = pd.date_range(datos.index.min(), datos.index.max(), freq="D")
    dias_faltan = len(todos) - len(datos)
    hueco_largo = _hueco_mas_largo(todos.difference(datos.index))
    datos = datos.reindex(todos)

    #Temperaturas cambiadas (máxima < mínima)
    cambiadas = datos["Max_Air_Temperature"] < datos["Min_Air_Temperature"]
    if cambiadas.sum():
        informe.append(("warning", f"{_n(int(cambiadas.sum()), 'day')} with the maximum temperature lower than the minimum: "
                                   "swapped."))
        tmax = datos.loc[cambiadas, "Max_Air_Temperature"].copy()
        datos.loc[cambiadas, "Max_Air_Temperature"] = datos.loc[cambiadas, "Min_Air_Temperature"]
        datos.loc[cambiadas, "Min_Air_Temperature"] = tmax

    #Huecos
    huecos = {c: int(datos[c].isna().sum()) for c in datos.columns}
    if dias_faltan or any(huecos.values()):
        if not rellenar:
            texto = (f"{_n(dias_faltan, 'day')} missing in the file" if dias_faltan else "There are empty values")
            return None, informe + [("error", texto + " and AnnAGNPS needs a value for every day. Tick "
                                                      "\"Fill the gaps\" or complete the file.")]
        partes = []
        if dias_faltan:
            partes.append(f"{_n(dias_faltan, 'missing day')} added")
        for columna in datos.columns:
            if huecos[columna] == 0:
                continue
            if columna == "Precip":
                datos[columna] = datos[columna].fillna(0)
                partes.append(f"precipitation: {_n(huecos[columna], 'empty value')} set to 0 mm")
            else:
                datos[columna] = datos[columna].interpolate(limit_direction="both")
                partes.append(f"{columna.replace('_', ' ').lower()}: {_n(huecos[columna], 'value')} interpolated")
        informe.append(("warning", "Gaps filled: " + "; ".join(partes) + ". Check them if they are many."))
        if hueco_largo and hueco_largo[0] > 7:
            informe.append(("warning", f"The longest run of missing days is {hueco_largo[0]} days ({hueco_largo[1]:%d/%m/%Y} - "
                                       f"{hueco_largo[2]:%d/%m/%Y}): the filled values there are not reliable; better "
                                       "complete them with data of a nearby station."))

    #Variables que AnnAGNPS necesita y la estación no tiene: valores habituales (FAO-56)
    if "Dew_Point" not in datos:
        datos["Dew_Point"] = datos["Min_Air_Temperature"]
        informe.append(("info", "Dew point not available: the minimum temperature is used (usual estimate, FAO-56)."))
    if "Wind_Speed" not in datos:
        datos["Wind_Speed"] = 2.0
        informe.append(("info", "Wind speed not available: 2 m/s is used every day (FAO-56 default)."))
    if "Wind_Direction" not in datos:
        datos["Wind_Direction"] = 0.0
        informe.append(("info", "Wind direction not available: 0 degrees (north) is used every day."))

    salida = pd.DataFrame({"Month": datos.index.month, "Day": datos.index.day, "Year": datos.index.year})
    for columna in COLUMNAS_ANNAGNPS[3:]:
        if columna in datos:
            salida[columna] = datos[columna].round(2).values
        elif columna == "Input_Units_Code":
            salida[columna] = 1
        else:
            salida[columna] = ""
    informe.insert(0, ("info", f"{_n(len(salida), 'day')}, from {datos.index.min():%d/%m/%Y} to {datos.index.max():%d/%m/%Y} "
                               f"(dates read as {formato})."))
    return salida, informe


def _hueco_mas_largo(faltan):
    """(días, primero, último) del tramo más largo de días seguidos que faltan, o None"""
    if len(faltan) == 0:
        return None
    mejor, inicio, anterior = None, faltan[0], faltan[0]
    for dia in list(faltan[1:]) + [None]:
        if dia is not None and (dia - anterior).days == 1:
            anterior = dia
            continue
        largo = (anterior - inicio).days + 1
        if mejor is None or largo > mejor[0]:
            mejor = (largo, inicio, anterior)
        if dia is not None:
            inicio = anterior = dia
    return mejor


def guardar(salida, ruta):
    salida.to_csv(ruta, index=False, float_format="%g", quoting=csv.QUOTE_MINIMAL)


#VENTANA

def crear_dialogo(padre, estilo, carpeta_inicial, ruta_salida_defecto):
    """Ventana del importador. Devuelve la ruta del fichero creado, o None si se cancela."""
    from qgis.PyQt import QtWidgets
    from qgis.PyQt.QtCore import Qt

    dlg = QtWidgets.QDialog(padre)
    dlg.setWindowTitle("Import daily climate from station data")
    dlg.setStyleSheet(estilo)
    dlg.resize(820, 680)
    principal = QtWidgets.QVBoxLayout(dlg)

    ayuda = QtWidgets.QLabel(
        "Choose the CSV file of the weather station (one row per day). The columns are recognised by their names; "
        "check them below. The file is converted to the daily climate file of AnnAGNPS (SI units).")
    ayuda.setWordWrap(True)
    ayuda.setStyleSheet("color: #55606b;")
    principal.addWidget(ayuda)

    fila = QtWidgets.QHBoxLayout()
    ruta_origen = QtWidgets.QLineEdit()
    ruta_origen.setPlaceholderText("Station file (CSV or TXT)")
    ruta_origen.setReadOnly(True)
    buscar = QtWidgets.QPushButton("Choose file...")
    fila.addWidget(ruta_origen, 1)
    fila.addWidget(buscar)
    principal.addLayout(fila)
    lectura = QtWidgets.QLabel("")
    lectura.setStyleSheet("color: #55606b;")
    principal.addWidget(lectura)

    vista = QtWidgets.QTableWidget()
    vista.setMinimumHeight(140)
    vista.setMaximumHeight(170)
    vista.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
    principal.addWidget(vista)

    caja = QtWidgets.QGroupBox("Columns")
    rejilla = QtWidgets.QGridLayout(caja)
    combos = {}
    #Sin "Date": la fecha son el año, el mes y el día (una columna de fecha completa se elige en los tres)
    filas_rejilla = [("year", "Year *"), ("month", "Month *"), ("day", "Day *")] + \
                    [(clave, texto + (" *" if obligatoria else "")) for clave, texto, _, obligatoria, _ in VARIABLES]
    for i, (clave, texto) in enumerate(filas_rejilla):
        etiqueta = QtWidgets.QLabel(texto)
        combo = QtWidgets.QComboBox()
        combo.setMinimumWidth(200)
        combos[clave] = combo
        r, c = (i % 6, (i // 6) * 3)
        rejilla.addWidget(etiqueta, r, c)
        rejilla.addWidget(combo, r, c + 1)
    unidad_viento = QtWidgets.QComboBox(); unidad_viento.addItems(list(UNIDADES_VIENTO))
    unidad_solar = QtWidgets.QComboBox(); unidad_solar.addItems(list(UNIDADES_SOLAR))
    for clave, combo_unidad in (("wind", unidad_viento), ("solar", unidad_solar)):
        i = [k for k, _ in filas_rejilla].index(clave)
        rejilla.addWidget(combo_unidad, i % 6, (i // 6) * 3 + 2)
    nota = QtWidgets.QLabel("* required. Sky cover or solar radiation is required too. If the file has a single "
                            "date column (e.g. 25/03/2022), choose it in Year, Month and Day.")
    nota.setWordWrap(True)
    nota.setStyleSheet("color: #55606b;")
    rejilla.addWidget(nota, 6, 0, 1, 6)
    principal.addWidget(caja)

    rellenar = QtWidgets.QCheckBox("Fill the gaps (temperatures and the rest interpolated, precipitation 0 mm)")
    rellenar.setChecked(True)
    principal.addWidget(rellenar)

    informe = QtWidgets.QLabel("")
    informe.setWordWrap(True)
    informe.setTextFormat(Qt.TextFormat.RichText)
    informe.setAlignment(Qt.AlignmentFlag.AlignTop)
    desplazar = QtWidgets.QScrollArea()
    desplazar.setWidgetResizable(True)
    desplazar.setWidget(informe)
    desplazar.setMinimumHeight(110)
    principal.addWidget(desplazar, 1)

    botones = QtWidgets.QHBoxLayout()
    botones.addStretch(1)
    importar = QtWidgets.QPushButton("Import")
    cancelar = QtWidgets.QPushButton("Cancel")
    importar.setEnabled(False)
    botones.addWidget(importar)
    botones.addWidget(cancelar)
    principal.addLayout(botones)

    estado = {"df": None, "salida": None, "creado": None}
    colores = {"error": "#c0392b", "warning": "#8a5300", "info": "#2c3e50"}

    def asignacion():
        return {clave: combo.currentData() for clave, combo in combos.items() if combo.currentData()}

    def revisar(*_):
        if estado["df"] is None:
            return
        try:
            salida, lineas = convertir(estado["df"], asignacion(), unidad_viento.currentText(),
                                       unidad_solar.currentText(), rellenar.isChecked())
        except Exception as error:
            salida, lineas = None, [("error", f"The file couldn't be converted: {error}")]
        estado["salida"] = salida
        importar.setEnabled(salida is not None)
        import html
        informe.setText("<br>".join(f'<span style="color:{colores[n]};">{"✖ " if n == "error" else ("⚠ " if n == "warning" else "")}'
                                    f'{html.escape(t)}</span>' for n, t in lineas))

    def abrir():
        ruta, _ = QtWidgets.QFileDialog.getOpenFileName(dlg, "Station file", carpeta_inicial,
                                                        "Text files (*.csv *.txt);;All files (*)")
        if not ruta:
            return
        try:
            df, descripcion = leer_fichero_estacion(ruta)
        except Exception as error:
            estado["df"] = None
            lectura.setText("")
            informe.setText(f'<span style="color:#c0392b;">✖ {error}</span>')
            importar.setEnabled(False)
            return
        estado["df"] = df
        ruta_origen.setText(ruta)
        lectura.setText("Read: " + descripcion + ".")
        vista.clear()
        vista.setColumnCount(len(df.columns))
        vista.setHorizontalHeaderLabels(list(df.columns))
        vista.setRowCount(min(5, len(df)))
        for f in range(min(5, len(df))):
            for c in range(len(df.columns)):
                vista.setItem(f, c, QtWidgets.QTableWidgetItem(str(df.iat[f, c])))
        vista.resizeColumnsToContents()
        adivinadas = adivinar_columnas(list(df.columns))
        for clave, combo in combos.items():
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("(not available)", None)
            for columna in df.columns:
                combo.addItem(columna, columna)
            if clave in adivinadas:
                combo.setCurrentIndex(combo.findData(adivinadas[clave]))
            combo.blockSignals(False)
        revisar()

    def aceptar():
        if estado["salida"] is None:
            return
        ruta, _ = QtWidgets.QFileDialog.getSaveFileName(dlg, "Save the AnnAGNPS daily climate file",
                                                        ruta_salida_defecto, "CSV files (*.csv)")
        if not ruta:
            return
        try:
            guardar(estado["salida"], ruta)
        except OSError as error:
            QtWidgets.QMessageBox.warning(dlg, "Import daily climate", f"The file couldn't be saved:\n{error}")
            return
        estado["creado"] = ruta
        dlg.accept()

    buscar.clicked.connect(abrir)
    for combo in list(combos.values()) + [unidad_viento, unidad_solar]:
        combo.currentIndexChanged.connect(revisar)
    rellenar.toggled.connect(revisar)
    importar.clicked.connect(aceptar)
    cancelar.clicked.connect(dlg.reject)
    dlg._abrir = abrir  # para pruebas
    dlg._estado = estado
    dlg.exec()
    return estado["creado"]
