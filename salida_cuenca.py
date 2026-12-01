"""Excel con los resultados a la salida de la cuenca (outlet) de un tipo de resultado de la ventana Outputs.

AnnAGNPS escribe lo que sale por el outlet, día a día, en AnnAGNPS_TBL_Gaging_Station_Data_Hyd.csv (filas con Reach ID
"OUTLET"; hace falta Gaging_Station_Hyd=T en Output Options - TBL, la casilla "Scenario analysis" de Processing). Es lo
que sale de la cuenca, no la suma de las celdas: lo que se deposita por el camino no llega al outlet.

El libro (xlsxwriter, en libraries/) tiene: Summary (cifras clave, totales por año y media por mes, con gráficos),
Daily (cada día, con gráfico de la serie y la lluvia), Monthly (total de cada mes) y Notes (qué es cada columna).
"""
import datetime
import os
import re

import pandas as pd

from .libraries.xlsxwriter import Workbook
from .libraries.xlsxwriter.exceptions import FileCreateError
from .libraries.xlsxwriter.utility import xl_col_to_name

FICHERO_OUTLET = "AnnAGNPS_TBL_Gaging_Station_Data_Hyd.csv"
MESES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

#Por tipo de resultado de la ventana Outputs (self.data_type): título, nombre corto para el fichero, columnas del
#fichero del outlet [(nombre en el Excel, columnas que se suman (sin unidades), explicación)]. La primera es la
#principal; "partes" (índices) son las que suman la principal, para el gráfico apilado por año
VARIABLES = {
    "Runoff": {
        "titulo": "Water at the watershed outlet", "fichero": "Water",
        "columnas": [("Total streamflow", ["Total Streamflow"], "All the water leaving the watershed: direct runoff + baseflow."),
                     ("Direct runoff", ["Direct Runoff"], "Surface runoff of the storms that reaches the outlet."),
                     ("Baseflow", ["Baseflow"], "Subsurface flow that reaches the outlet."),
                     ("Peak discharge", ["Event-Peak Discharge"], "Highest flow of the day at the outlet.")],
        "partes": [1, 2]},
    "Subtotal": {
        "titulo": "Sediment at the watershed outlet", "fichero": "Sediment",
        "columnas": [("Total sediment", ["Sediment: All: Total"], "All the sediment leaving the watershed."),
                     ("From sheet & rill", ["Sediment: Sheet & Rill: Total"], "Part of it eroded by sheet and rill erosion of the cells."),
                     ("From gullies in cells", ["Sediment: Gully-Cell: Total"], "Part of it from the ephemeral gullies of the cells."),
                     ("From gullies in reaches", ["Sediment: Gully-Reach: Total"], "Part of it from the gullies along the reaches."),
                     ("From ponds", ["Sediment: Pond: Total"], "Part of it from the ponds."),
                     ("From the reaches", ["Sediment: Reach: Total"], "Part of it eroded from the bed and banks of the reaches.")],
        "partes": [1, 2, 3, 4, 5]},
    "Sheet & Rill": {
        "titulo": "Sheet & rill sediment at the watershed outlet", "fichero": "Sheet_rill_sediment",
        "columnas": [("Sheet & rill sediment", ["Sediment: Sheet & Rill: Total"], "Sediment from sheet and rill erosion leaving the watershed."),
                     ("Clay", ["Sediment: Sheet & Rill: Clay"], "Clay particles."),
                     ("Silt", ["Sediment: Sheet & Rill: Silt"], "Silt particles."),
                     ("Sand", ["Sediment: Sheet & Rill: Sand"], "Sand particles."),
                     ("Small aggregates", ["Sediment: Sheet & Rill: Small Aggregate"], "Small aggregates."),
                     ("Large aggregates", ["Sediment: Sheet & Rill: Large Aggregate"], "Large aggregates.")],
        "partes": [1, 2, 3, 4, 5]},
    "Gully": {
        "titulo": "Gully sediment at the watershed outlet", "fichero": "Gully_sediment",
        "columnas": [("Gully sediment", ["Sediment: Gully-Cell: Total", "Sediment: Gully-Reach: Total"],
                      "Sediment from gullies leaving the watershed (in cells + in reaches)."),
                     ("From gullies in cells", ["Sediment: Gully-Cell: Total"], "Ephemeral gullies of the cells."),
                     ("From gullies in reaches", ["Sediment: Gully-Reach: Total"], "Gullies along the reaches.")],
        "partes": [1, 2]},
    "Pond": {
        "titulo": "Pond sediment at the watershed outlet", "fichero": "Pond_sediment",
        "columnas": [("Pond sediment", ["Sediment: Pond: Total"], "Sediment from the ponds leaving the watershed."),
                     ("Clay", ["Sediment: Pond: Clay"], "Clay particles."),
                     ("Silt", ["Sediment: Pond: Silt"], "Silt particles."),
                     ("Sand", ["Sediment: Pond: Sand"], "Sand particles."),
                     ("Small aggregates", ["Sediment: Pond: Small Aggregate"], "Small aggregates."),
                     ("Large aggregates", ["Sediment: Pond: Large Aggregate"], "Large aggregates.")],
        "partes": [1, 2, 3, 4, 5]},
    "Nitrogen": {
        "titulo": "Nitrogen at the watershed outlet", "fichero": "Nitrogen",
        "columnas": [("Total nitrogen", ["Nitrogen: Total"], "All the nitrogen leaving the watershed."),
                     ("Dissolved nitrogen", ["Nitrogen: Dissolved"], "Nitrogen dissolved in the water (e.g. nitrate)."),
                     ("Attached nitrogen", ["Nitrogen: Attached"], "Nitrogen attached to the sediment.")],
        "partes": [1, 2]},
    "Phosphorus": {
        "titulo": "Phosphorus at the watershed outlet", "fichero": "Phosphorus",
        "columnas": [("Total phosphorus", ["Phosphorus: Total"], "All the phosphorus leaving the watershed."),
                     ("Dissolved phosphorus", ["Phosphorus: Dissolved"], "Phosphorus dissolved in the water."),
                     ("Attached inorganic P", ["Phosphorus: Attached Inorganic"], "Inorganic phosphorus attached to the sediment."),
                     ("Attached organic P", ["Phosphorus: Attached Organic"], "Organic phosphorus attached to the sediment.")],
        "partes": [1, 2, 3]},
    "Carbon": {
        "titulo": "Organic carbon at the watershed outlet", "fichero": "Organic_carbon",
        "columnas": [("Total organic carbon", ["Organic Carbon: Total"], "All the organic carbon leaving the watershed."),
                     ("Dissolved organic carbon", ["Organic Carbon: Dissolved"], "Organic carbon dissolved in the water."),
                     ("Attached organic carbon", ["Organic Carbon: Attached"], "Organic carbon attached to the sediment.")],
        "partes": [1, 2]},
}
LLUVIA = ("Rainfall", ["Rainfall"], "Rainfall of the day on the watershed.")


class ErrorSalidaCuenca(Exception):
    """Problema que el usuario puede arreglar (falta el fichero, no hay datos en el periodo...)"""


def leer_tabla_outlet(ruta):
    """(filas diarias del outlet con 'date', área de drenaje en ha o None) de AnnAGNPS_TBL_Gaging_Station_Data_Hyd.csv"""
    import csv
    with open(ruta, encoding="ISO-8859-1") as f:
        filas = list(csv.reader(f))
    cabecera, datos, area = None, [], None
    for fila in filas:
        if not fila:
            continue
        primera = fila[0].strip()
        #Pie: "Drainage Area = ,19.86, [ha]," (o "Drainage Area at W/S Outlet = ,19.86,[ha],")
        if primera.startswith("Drainage Area") and len(fila) > 2 and area is None:
            try:
                valor = float(fila[1])
                unidad = fila[2].strip().strip("[]").lower()
                area = valor if unidad == "ha" else valor * 100 if unidad == "km2" else valor * 0.404686 if unidad == "ac" else None
            except ValueError:
                pass
            continue
        if cabecera is None:
            if primera == "Gregorian Day":
                cabecera = [c.strip() for c in fila]
            continue
        datos.append(fila[:len(cabecera)])
    if cabecera is None:
        raise ErrorSalidaCuenca(f"{os.path.basename(ruta)} has no daily table (no 'Gregorian Day' row).")
    df = pd.DataFrame(datos, columns=cabecera)
    for c in ("Gregorian Day", "Year", "Month", "Day"):
        df[c] = pd.to_numeric(df[c].astype(str).str.strip(), errors="coerce")
    df = df.dropna(subset=["Gregorian Day", "Year", "Month", "Day"])
    if "Reach ID" in df.columns:
        df = df[df["Reach ID"].astype(str).str.strip().str.upper().isin(["OUTLET", "W/S OUTLET"])]
    df = df.assign(date=pd.to_datetime({"year": df["Year"].astype(int), "month": df["Month"].astype(int),
                                        "day": df["Day"].astype(int)}))
    return df.reset_index(drop=True), area


def _columna(df, nombre):
    #Columna del fichero con ese nombre y cualquier unidad: "Nitrogen: Total [kg]" -> (columna, "kg")
    for c in df.columns:
        m = re.fullmatch(r"(.+?)\s*\[([^\]]*)\]", c)
        if m and m.group(1).strip().lower() == nombre.lower():
            return c, m.group(2).strip()
    return None, None


def preparar(df, area, tipo, inicio=None, fin=None):
    """Tabla diaria del periodo: DataFrame con 'Date', la lluvia y las variables del tipo (en el orden de VARIABLES),
    y la lista de columnas [(nombre con unidades, unidad, explicación)]. El agua (Mg) se pasa a mm con el área (1 Mg de
    agua = 1 m3; 1 mm en 1 ha = 10 m3) y también se da el volumen en m3"""
    if tipo not in VARIABLES:
        raise ErrorSalidaCuenca(f"There is no outlet table for {tipo}.")
    if inicio is not None:
        df = df[df["date"] >= pd.Timestamp(inicio)]
    if fin is not None:
        df = df[df["date"] <= pd.Timestamp(fin)]
    if df.empty:
        raise ErrorSalidaCuenca("There are no outlet results between these dates: choose dates inside the simulation "
                                "period (\"Whole period\").")
    tabla = pd.DataFrame({"Date": df["date"].values})
    columnas = []
    for nombre, origen, explicacion in [LLUVIA] + VARIABLES[tipo]["columnas"]:
        valores, unidad = None, None
        for parte in origen:
            c, u = _columna(df, parte)
            if c is None:
                continue
            v = pd.to_numeric(df[c].astype(str).str.strip(), errors="coerce").fillna(0).values
            valores = v if valores is None else valores + v
            unidad = u
        if valores is None:
            continue
        unidad = {"cms": "m³/s", "cfs": "ft³/s"}.get(unidad, unidad)
        if tipo == "Runoff" and unidad == "Mg" and area:
            #Agua: mm sobre la cuenca (y el volumen, en m3)
            tabla[f"{nombre} (mm)"] = valores / (area * 10.0)
            columnas.append((f"{nombre} (mm)", "mm", explicacion + " Depth over the drainage area."))
            tabla[f"{nombre} (m³)"] = valores
            columnas.append((f"{nombre} (m³)", "m³", explicacion + " Volume (1 Mg of water = 1 m³)."))
        else:
            tabla[f"{nombre} ({unidad})"] = valores
            columnas.append((f"{nombre} ({unidad})", unidad, explicacion))
    if len(columnas) < 2:
        raise ErrorSalidaCuenca(f"The outlet file has no columns for {VARIABLES[tipo]['titulo'].lower()}.")
    return tabla, columnas


def escribir_excel(ruta, tabla, columnas, tipo, area, proyecto, fichero_origen):
    """Libro de Excel con Summary, Daily, Monthly y Notes (ver el docstring del módulo)"""
    info = VARIABLES[tipo]
    lluvia = columnas[0][0] if columnas[0][0].startswith("Rainfall") else None
    variables = [c for c in columnas if c[0] != lluvia]
    #En Runoff hay mm y m3 de cada una: los gráficos y cifras, con mm (las de volumen van en las tablas)
    graficables = [c for c in variables if c[1] != "m³"]
    principal, unidad = graficables[0][0], graficables[0][1]
    partes = []
    for i in info.get("partes", []):
        nombre = info["columnas"][i][0]
        partes += [c[0] for c in graficables if c[0].startswith(nombre + " (")]
    inicio, fin = tabla["Date"].min(), tabla["Date"].max()
    anios = ((fin - inicio).days + 1) / 365.25

    libro = Workbook(ruta, {"nan_inf_to_errors": True})
    libro.set_properties({"title": info["titulo"], "subject": "AnnAGNPS results at the watershed outlet",
                          "comments": f"From {fichero_origen}"})
    AZUL, GRIS, CLARO = "#1F3B5C", "#6B7785", "#EEF3F9"
    f_titulo = libro.add_format({"bold": True, "font_size": 18, "font_color": AZUL})
    f_sub = libro.add_format({"font_color": GRIS, "font_size": 10})
    f_seccion = libro.add_format({"bold": True, "font_size": 13, "font_color": AZUL, "bottom": 2, "bottom_color": AZUL})
    f_kpi_t = libro.add_format({"font_color": GRIS, "font_size": 9, "bg_color": CLARO, "align": "center", "valign": "vcenter",
                                "top": 1, "left": 1, "right": 1, "border_color": "#C3CCD4"})
    f_kpi_v = libro.add_format({"bold": True, "font_size": 20, "font_color": AZUL, "bg_color": CLARO, "align": "center",
                                "valign": "vcenter", "num_format": "#,##0.00", "left": 1, "right": 1, "border_color": "#C3CCD4"})
    f_kpi_u = libro.add_format({"font_color": GRIS, "font_size": 9, "bg_color": CLARO, "align": "center", "valign": "vcenter",
                                "bottom": 1, "left": 1, "right": 1, "border_color": "#C3CCD4"})
    f_texto = libro.add_format({"text_wrap": True, "valign": "top"})
    f_negrita = libro.add_format({"bold": True, "valign": "top"})
    COLORES = ["#3F6EA5", "#E69F00", "#2E8B57", "#C0392B", "#8E6BB8", "#7F8C8D"]

    #Formatos de las tablas, hechos a mano (los estilos de tabla de Excel no se veían en todas las versiones):
    #cabecera azul, filas alternas y fila de total. formatos: {columna: tipo} con tipo "fecha", "entero" o "texto"
    base_celda = {"border": 1, "border_color": "#D5DCE3", "valign": "vcenter"}
    cache_formatos = {}

    def formato(tipo, banda=False, total=False):
        clave = (tipo, banda, total)
        if clave not in cache_formatos:
            d = dict(base_celda)
            d.update({"fecha": {"num_format": "dd/mm/yyyy", "align": "left"}, "entero": {"num_format": "0", "align": "left"},
                      "texto": {"align": "left"}, "num": {"num_format": "#,##0.000"}}[tipo])
            if banda:
                d["bg_color"] = "#F3F6FA"
            if total:
                d.update({"bold": True, "top": 2, "top_color": AZUL, "bg_color": "#E4ECF5"})
            cache_formatos[clave] = libro.add_format(d)
        return cache_formatos[clave]
    f_cabecera = libro.add_format(dict(base_celda, bold=True, font_color="#FFFFFF", bg_color="#3F6EA5", text_wrap=True,
                                       align="center", border_color="#3F6EA5"))

    def tabla_excel(hoja, fila, col, df, formatos, total=False, filtro=False):
        #df en (fila, col) con cabecera; devuelve la última fila de datos
        hoja.set_row(fila, 32)
        for j, c in enumerate(df.columns):
            hoja.write(fila, col + j, c, f_cabecera)
            #Con filtro, sitio para su botón al final de la cabecera
            hoja.set_column(col + j, col + j, max(11, min(24, len(c) * 0.75 + 4)) + (4 if filtro else 0))
        tipos = [formatos.get(c, "num") for c in df.columns]
        for i, valores in enumerate(df.itertuples(index=False)):
            for j, v in enumerate(valores):
                hoja.write(fila + 1 + i, col + j, v, formato(tipos[j], banda=i % 2 == 1))
        ultima = fila + len(df)
        if total:
            hoja.write(ultima + 1, col, "Total", formato("texto", total=True))
            for j in range(1, len(df.columns)):
                columna = xl_col_to_name(col + j)
                hoja.write_formula(ultima + 1, col + j, f"=SUM({columna}{fila + 2}:{columna}{ultima + 1})",
                                   formato("num", total=True), float(df.iloc[:, j].sum()))
        if filtro:
            hoja.autofilter(fila, col, ultima, col + len(df.columns) - 1)
        return ultima

    def formato_eje(valores):
        maximo = float(pd.Series(valores).abs().max() or 0)
        return "#,##0" if maximo >= 10 else "0.0" if maximo >= 1 else "0.00"

    periodo = f"{inicio:%d/%m/%Y} – {fin:%d/%m/%Y}"
    subtitulo = (f"Project: {proyecto}   ·   Period: {periodo} ({anios:.1f} years)"
                 + (f"   ·   Drainage area: {area:,.2f} ha" if area else ""))

    #---- Summary
    hoja = libro.add_worksheet("Summary")
    hoja.hide_gridlines(2)
    hoja.set_column(0, 0, 2)
    hoja.set_column(1, 12, 14)
    hoja.write(0, 1, info["titulo"], f_titulo)
    hoja.write(1, 1, subtitulo, f_sub)
    hoja.write(2, 1, "What leaves the watershed through its outlet (AnnAGNPS reach OUTLET), day by day. It is not the "
                     "sum of the cells: part of what the cells yield is deposited on the way.", f_sub)
    serie = tabla.set_index("Date")[principal]
    total = float(serie.sum())
    dia_max = serie.idxmax() if len(serie) else None
    kpis = [("Total of the period", total, unidad),
            ("Average per year", total / anios if anios else 0, f"{unidad}/year")]
    if area:
        kpis.append(("Average per year and hectare", total / anios / area if anios else 0,
                     f"{unidad}/ha/year" if unidad != "mm" else "mm/year"))
    kpis.append(("Highest day", float(serie.max()), f"{unidad} on {dia_max:%d/%m/%Y}" if dia_max is not None else unidad))
    if unidad == "mm":
        #mm por hectárea no tiene sentido: la lámina ya es por superficie
        kpis = [k for k in kpis if k[0] != "Average per year and hectare"]
    for i, (texto, valor, detalle) in enumerate(kpis):
        c = 1 + i * 3
        hoja.merge_range(4, c, 4, c + 1, texto, f_kpi_t)
        hoja.merge_range(5, c, 5, c + 1, valor, f_kpi_v)
        hoja.merge_range(6, c, 6, c + 1, detalle, f_kpi_u)
    hoja.set_row(5, 34)
    hoja.write(7, 1, f"Figures of {principal.lower()}.", f_sub)

    #Por año
    fila = 9
    hoja.write(fila, 1, "Total of each year", f_seccion)
    #Qué es cada fila, para que no se confunda con medias (y avisar si el primer/último año no está completo)
    nota_anio = "Each row = total of that calendar year; the Total row = sum of all the years."
    if (inicio.month, inicio.day) != (1, 1) or (fin.month, fin.day) != (12, 31):
        nota_anio += " The first/last year only includes the days inside the period."
    fila += 1
    hoja.write(fila, 1, nota_anio, f_sub)
    por_anio = tabla.assign(Year=tabla["Date"].dt.year).groupby("Year")[[c[0] for c in columnas]].sum().reset_index()
    anual = por_anio[["Year"] + [principal] + [p for p in partes if p != principal] + ([lluvia] if lluvia else [])]
    ultima = tabla_excel(hoja, fila + 1, 1, anual, {"Year": "entero"}, total=True)
    grafico = libro.add_chart({"type": "column", "subtype": "stacked" if partes else None} if partes else {"type": "column"})
    nombres_cols = list(anual.columns)
    for i, p in enumerate(partes or [principal]):
        k = nombres_cols.index(p) + 1
        grafico.add_series({"name": ["Summary", fila + 1, k], "categories": ["Summary", fila + 2, 1, ultima, 1],
                            "values": ["Summary", fila + 2, k, ultima, k], "fill": {"color": COLORES[i % len(COLORES)]},
                            "gap": 60})
    grafico.set_title({"name": f"{principal}: total of each year" if not partes else f"{principal}: total of each year, by part",
                       "name_font": {"size": 11, "color": AZUL}})
    grafico.set_y_axis({"name": unidad, "num_format": formato_eje(anual[principal]), "major_gridlines": {"visible": True, "line": {"color": "#E3E8ED"}}})
    grafico.set_legend({"position": "bottom"} if partes else {"none": True})
    grafico.set_chartarea({"border": {"none": True}})
    grafico.set_size({"width": 620, "height": 300})
    col_grafico = 1 + len(anual.columns) + 1
    hoja.insert_chart(fila + 1, col_grafico, grafico)

    #Media de cada mes del año
    fila = max(ultima + 4, fila + 18)
    hoja.write(fila, 1, "Average month (mean of the monthly totals of all the years)", f_seccion)
    mensual = tabla.assign(Year=tabla["Date"].dt.year, Month=tabla["Date"].dt.month)
    mensual = mensual.groupby(["Year", "Month"])[[c[0] for c in columnas]].sum().reset_index()
    media_mes = mensual.groupby("Month")[[principal] + ([lluvia] if lluvia else [])].mean().reindex(range(1, 13)).fillna(0)
    #Cuántos años entran en cada media (la columna "Years" lo dice; la suma de todos los años = media × años)
    media_mes["Years"] = mensual.groupby("Month").size().reindex(range(1, 13)).fillna(0).astype(int)
    media_mes = media_mes.reset_index()
    media_mes["Month"] = [MESES[m - 1] for m in media_mes["Month"]]
    fila += 1
    hoja.write(fila, 1, "Each row = total of that month in a typical year: the monthly totals of every year averaged "
                        "(e.g. Jan = mean of the Januaries). It is not the sum of all the years (that is average × Years), "
                        "which is what the monthly graph of the Outputs window shows.", f_sub)
    ultima_mes = tabla_excel(hoja, fila + 1, 1, media_mes, {"Month": "texto", "Years": "entero"})
    grafico = libro.add_chart({"type": "column"})
    grafico.add_series({"name": ["Summary", fila + 1, 2], "categories": ["Summary", fila + 2, 1, ultima_mes, 1],
                        "values": ["Summary", fila + 2, 2, ultima_mes, 2], "fill": {"color": COLORES[0]}, "gap": 50})
    if lluvia:
        linea = libro.add_chart({"type": "line"})
        linea.add_series({"name": ["Summary", fila + 1, 3], "categories": ["Summary", fila + 2, 1, ultima_mes, 1],
                          "values": ["Summary", fila + 2, 3, ultima_mes, 3], "y2_axis": True,
                          "line": {"color": "#7FA7D1", "width": 2, "dash_type": "dash"},
                          "marker": {"type": "circle", "size": 4, "fill": {"color": "#7FA7D1"}, "border": {"color": "#7FA7D1"}}})
        grafico.combine(linea)
        linea.set_y2_axis({"name": "Rainfall (mm)", "num_format": "#,##0"})
    grafico.set_title({"name": f"{principal}: average month (mean of all the years)", "name_font": {"size": 11, "color": AZUL}})
    grafico.set_y_axis({"name": unidad, "num_format": formato_eje(media_mes[principal]), "major_gridlines": {"visible": True, "line": {"color": "#E3E8ED"}}})
    grafico.set_legend({"position": "bottom"})
    grafico.set_chartarea({"border": {"none": True}})
    grafico.set_size({"width": 620, "height": 300})
    hoja.insert_chart(fila + 1, 1 + len(media_mes.columns) + 1, grafico)
    hoja.activate()

    #---- Daily
    diaria = libro.add_worksheet("Daily")
    diaria.freeze_panes(3, 1)
    diaria.write(0, 0, f"{info['titulo']}: every day", f_titulo)
    diaria.write(1, 0, subtitulo, f_sub)
    diaria.set_column(0, 0, 12)
    diaria.set_column(1, len(tabla.columns) - 1, 17)
    datos = tabla.copy()
    datos["Date"] = datos["Date"].dt.to_pydatetime()
    ultima_d = tabla_excel(diaria, 2, 0, datos, {"Date": "fecha"}, filtro=True)
    grafico = libro.add_chart({"type": "line"})
    k = list(tabla.columns).index(principal)
    grafico.add_series({"name": ["Daily", 2, k], "categories": ["Daily", 3, 0, ultima_d, 0],
                        "values": ["Daily", 3, k, ultima_d, k], "line": {"color": COLORES[0], "width": 1.25}})
    if lluvia:
        kl = list(tabla.columns).index(lluvia)
        barras = libro.add_chart({"type": "column"})
        barras.add_series({"name": ["Daily", 2, kl], "categories": ["Daily", 3, 0, ultima_d, 0],
                           "values": ["Daily", 3, kl, ultima_d, kl], "y2_axis": True,
                           "fill": {"color": "#9DBAD9"}, "border": {"none": True}, "gap": 0})
        grafico.combine(barras)
        #Lluvia colgando de arriba, como un hietograma
        barras.set_y2_axis({"name": "Rainfall (mm)", "reverse": True, "num_format": "#,##0"})
    grafico.set_title({"name": f"{principal} leaving the watershed, every day", "name_font": {"size": 11, "color": AZUL}})
    grafico.set_x_axis({"date_axis": True, "num_format": "mm/yyyy", "major_gridlines": {"visible": False}})
    grafico.set_y_axis({"name": unidad, "num_format": formato_eje(tabla[principal]), "major_gridlines": {"visible": True, "line": {"color": "#E3E8ED"}}})
    grafico.set_legend({"position": "bottom"})
    grafico.set_chartarea({"border": {"none": True}})
    grafico.set_size({"width": 900, "height": 380})
    diaria.insert_chart(2, len(tabla.columns) + 1, grafico)

    #---- Monthly
    hoja_m = libro.add_worksheet("Monthly")
    hoja_m.freeze_panes(3, 0)
    hoja_m.write(0, 0, f"{info['titulo']}: total of each month", f_titulo)
    hoja_m.write(1, 0, subtitulo, f_sub)
    hoja_m.set_column(0, 1, 9)
    hoja_m.set_column(2, len(mensual.columns) - 1, 17)
    mensual_x = mensual.copy()
    mensual_x["Month"] = [MESES[m - 1] for m in mensual_x["Month"]]
    tabla_excel(hoja_m, 2, 0, mensual_x, {"Year": "entero", "Month": "texto"}, filtro=True)

    #---- Notes
    notas = libro.add_worksheet("Notes")
    notas.set_column(0, 0, 32)
    notas.set_column(1, 1, 90)
    notas.write(0, 0, "About this file", f_titulo)
    filas = [("Source", f"{fichero_origen}, rows of the reach OUTLET (the watershed outlet)."),
             ("What it is", "What leaves the watershed through its outlet each day, as computed by AnnAGNPS. It is "
                            "not the sum of the cells: part of what the cells yield is deposited before the outlet."),
             ("Period", periodo + " (the dates chosen in the Outputs window)."),
             ("Drainage area", f"{area:,.2f} ha" if area else "Not found in the file.")]
    filas += [(nombre, explicacion) for nombre, _, explicacion in columnas]
    filas.append(("Created", f"{datetime.datetime.now():%d/%m/%Y %H:%M} with QAnnAGNPS."))
    for i, (a, b) in enumerate(filas, start=2):
        notas.write(i, 0, a, f_negrita)
        notas.write(i, 1, b, f_texto)
    try:
        libro.close()
    except FileCreateError as e:
        #Normalmente, el fichero está abierto en Excel: quien llama lo guarda con otro nombre
        raise PermissionError(str(e))


def nombre_fichero(tipo, inicio, fin):
    return f"Outlet_{VARIABLES[tipo]['fichero']}_{inicio:%Y%m%d}-{fin:%Y%m%d}.xlsx"
