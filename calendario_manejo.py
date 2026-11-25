# -*- coding: utf-8 -*-
"""Calendario de manejo visual: dibuja cada calendario (Mgmt_Schd_ID) de MANAGEMENT SCHEDULE DATA como una línea
temporal a lo largo de los años de la rotación, con el periodo de cada cultivo (de la siembra a la cosecha o
muerte del cultivo, según los Effect_Code de MANAGEMENT OPERATION DATA) y una marca para cada operación,
fertilización, riego, cambio de número de curva y pesticida. Sin Qt: devuelve una figura de matplotlib."""

from datetime import date
import textwrap

from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from .procesamiento_inputs import leer_filas_csv, normalizar_id

DIAS_ANIO = 365
#Effect_Code de MANAGEMENT OPERATION DATA: 6 = cosecha, 8 = muerte del cultivo (fin del periodo del cultivo)
FIN_CULTIVO = {"6", "8"}
COLORES_CULTIVO = ["#8fbf6a", "#e3b448", "#6aa7d9", "#d98c6a", "#a98bd1", "#5fbfae", "#d9739f", "#b8b15a"]
#Calendarios que se dibujan sin preguntar; con más, se eligen antes (ver resumen_calendarios). Con 74 calendarios la
#figura medía 35 x 116 pulgadas, tardaba 6 minutos y en la ventana cada fila quedaba de pocos píxeles
MAX_CALENDARIOS = 8
#Grupos de eventos rotulados por año y calendario: con más, las etiquetas se pisarían y solo se dibujan las marcas
MAX_ETIQUETAS_ANIO = 16
MARCAS = {  #tipo: (marcador, color, texto de la leyenda)
    "operacion": ("v", "#4a4f55", "Operation"),
    "fertilizante": ("o", "#2f6db5", "Fertilizer"),
    "riego": ("o", "#35b6c9", "Irrigation"),
    "curva": ("D", "#8e5bb5", "Curve number change"),
    "pesticida": ("P", "#c0392b", "Pesticide"),
}


def _tabla(ruta):
    """Lista de diccionarios {columna en minúsculas: valor} de un CSV, o [] si no se puede leer"""
    if not ruta:
        return []
    leido = leer_filas_csv(ruta)
    if not leido or not leido[0]:
        return []
    cabecera = [c.lower() for c in leido[0]]
    return [{c: (fila[i].strip() if i < len(fila) else "") for i, c in enumerate(cabecera)} for fila in leido[1]]


def _dia(anio, mes, dia):
    """Día de la rotación (0 = 1 de enero del año 1)"""
    try:
        mes, dia = int(float(mes)), int(float(dia))
        anio = int(float(anio)) if str(anio).strip() else 1
        dia = min(dia, 28) if mes == 2 else dia
        return (anio - 1) * DIAS_ANIO + (date(2001, mes, dia) - date(2001, 1, 1)).days
    except (ValueError, TypeError):
        return None


def leer_calendarios(ruta_calendario, ruta_operaciones=None):
    """({calendario: [evento ordenado]}, años de la rotación, avisos). Evento: dict con dia, texto y lo que cambia"""
    filas = _tabla(ruta_calendario)
    efectos = {}
    for fila in _tabla(ruta_operaciones):
        codigos = {normalizar_id(fila.get(f"effect_code_0{i}", "")) for i in range(1, 6)}
        efectos[normalizar_id(fila.get("mgmt_operation_id", ""))] = codigos - {""}
    calendarios, avisos, actual = {}, [], ""
    sin_fecha = 0
    for fila in filas:
        actual = normalizar_id(fila.get("mgmt_schd_id", "")) or actual
        if not actual:
            continue
        dia = _dia(fila.get("event_year", ""), fila.get("event_month", ""), fila.get("event_day", ""))
        #Sin fecha pero con un cultivo o no-cultivo (p. ej. vegetación permanente): desde el principio de la rotación
        if dia is None and not any(fila.get(c, "").strip() for c in ("event_month", "event_day")) and \
                (normalizar_id(fila.get("new_crop_id", "")) or normalizar_id(fila.get("new_non-crop_id", ""))):
            dia = 0
        if dia is None:
            sin_fecha += 1
            continue
        op = normalizar_id(fila.get("mgmt_operation_id", ""))
        evento = {"dia": dia, "operacion": op, "efectos": efectos.get(op, set()),
                  "cultivo": normalizar_id(fila.get("new_crop_id", "")),
                  "no_cultivo": normalizar_id(fila.get("new_non-crop_id", "")),
                  "fertilizante": normalizar_id(fila.get("fertilizer_application_id", "")),
                  "riego": normalizar_id(fila.get("irrigation_application_id", "")),
                  "curva": normalizar_id(fila.get("curve_number_id", "")),
                  "pesticida": ", ".join(p for p in (normalizar_id(fila.get(f"pest_app_id_{i}", "")) for i in range(1, 6)) if p)}
        calendarios.setdefault(actual, []).append(evento)
    if sin_fecha:
        avisos.append(f"{sin_fecha} rows without a valid date (Event_Month, Event_Day) are not drawn.")
    for eventos in calendarios.values():
        eventos.sort(key=lambda e: e["dia"])
    anios = max([e["dia"] // DIAS_ANIO + 1 for ev in calendarios.values() for e in ev] or [1])
    return calendarios, anios, avisos


def periodos_cultivo(eventos, total):
    """[(inicio, fin, nombre, es_cultivo)] de cada cultivo o no-cultivo. Un cultivo dura hasta la siguiente cosecha o
    muerte (Effect_Code 6 u 8) o hasta el siguiente cultivo; la rotación se repite, así que si no termina antes del
    final sigue al principio hasta la primera cosecha."""
    periodos = []
    inicios = [(i, e) for i, e in enumerate(eventos) if e["cultivo"] or e["no_cultivo"]]
    for k, (i, e) in enumerate(inicios):
        nombre, es_cultivo = (e["cultivo"], True) if e["cultivo"] else (e["no_cultivo"], False)
        fin = None
        for siguiente in eventos[i + 1:]:
            if (es_cultivo and siguiente["efectos"] & FIN_CULTIVO and siguiente["dia"] >= e["dia"]) or \
               siguiente["cultivo"] or siguiente["no_cultivo"]:
                fin = siguiente["dia"]
                break
        if fin is not None:
            periodos.append((e["dia"], fin, nombre, es_cultivo))
            continue
        periodos.append((e["dia"], total, nombre, es_cultivo))
        #Vuelta al principio de la rotación
        for anterior in eventos:
            if anterior["dia"] >= e["dia"]:
                break
            if (es_cultivo and anterior["efectos"] & FIN_CULTIVO) or anterior["cultivo"] or anterior["no_cultivo"]:
                if anterior["dia"] > 0:
                    periodos.append((0, anterior["dia"], nombre, es_cultivo))
                break
    return periodos


def _uso_calendarios(ruta_campos, ruta_celdas):
    """({calendario: [campos que lo usan]}, {campo: número de celdas})"""
    campos_de = {}
    for fila in _tabla(ruta_campos):
        campos_de.setdefault(normalizar_id(fila.get("mgmt_schd_id", "")), []).append(normalizar_id(fila.get("field_id", "")))
    celdas_de = {}
    for fila in _tabla(ruta_celdas):
        campo = normalizar_id(fila.get("mgmt_field_id", ""))
        celdas_de[campo] = celdas_de.get(campo, 0) + 1
    return campos_de, celdas_de


def resumen_calendarios(ruta_calendario, ruta_campos=None, ruta_celdas=None):
    """[(calendario, eventos, campos que lo usan, celdas o None si no se sabe)] para elegir cuáles dibujar"""
    calendarios, _, _ = leer_calendarios(ruta_calendario)
    campos_de, celdas_de = _uso_calendarios(ruta_campos, ruta_celdas)
    resumen = []
    for nombre in sorted(calendarios):
        campos = [c for c in campos_de.get(nombre, []) if c]
        celdas = sum(celdas_de.get(c, 0) for c in campos) if celdas_de else None
        resumen.append((nombre, len(calendarios[nombre]), campos, celdas))
    return resumen


def figura_calendario(ruta_calendario, ruta_operaciones=None, ruta_campos=None, ruta_celdas=None, elegidos=None):
    """(Figure, avisos) con la línea temporal de los calendarios de manejo (todos, o solo los de elegidos)"""
    calendarios, anios, avisos = leer_calendarios(ruta_calendario, ruta_operaciones)
    if not calendarios:
        raise ValueError("The management schedule file has no events with a schedule ID and a date.")
    if elegidos is not None:
        calendarios = {n: e for n, e in calendarios.items() if n in set(elegidos)}
        if not calendarios:
            raise ValueError("None of the chosen management schedules is in the file.")
        #Los años de la rotación, solo de los que se dibujan
        anios = max(e["dia"] // DIAS_ANIO + 1 for ev in calendarios.values() for e in ev)
    total = anios * DIAS_ANIO

    #Qué campos usan cada calendario y cuántas celdas tiene cada campo
    campos_de, celdas_de = _uso_calendarios(ruta_campos, ruta_celdas)

    nombres = sorted(calendarios)
    cultivos = sorted({p[2] for n in nombres for p in periodos_cultivo(calendarios[n], total)})
    color_de = {c: COLORES_CULTIVO[i % len(COLORES_CULTIVO)] for i, c in enumerate(cultivos)}

    ancho = max(9, 3.4 * anios + 4.5)
    figura = Figure(figsize=(ancho, 1.4 + 1.55 * len(nombres)))
    eje = figura.add_subplot(111)
    #Ancho aproximado de un texto de 7 pt en días del eje, para repartir las etiquetas en niveles sin que se pisen
    dias_por_pt = total / (ancho * 0.72 * 72)
    omitidas = 0
    puntos = {tipo: ([], []) for tipo in MARCAS}  #tipo: (x, y) de todas sus marcas, para dibujarlas de una vez
    sin_etiquetas = []
    for i, nombre in enumerate(nombres):
        y = len(nombres) - 1 - i
        eventos = calendarios[nombre]
        eje.plot([0, total], [y, y], color="#c9d1d9", linewidth=1, zorder=1)
        periodos = periodos_cultivo(eventos, total)
        for es_cultivo in (True, False):
            de_tipo = [p for p in periodos if p[3] == es_cultivo]
            if de_tipo:
                eje.barh([y] * len(de_tipo), [max(f - a, 2) for a, f, _, _ in de_tipo], left=[a for a, _, _, _ in de_tipo],
                         height=0.3, color=[color_de[c] for _, _, c, _ in de_tipo], alpha=0.85 if es_cultivo else 0.45,
                         hatch=None if es_cultivo else "//", edgecolor="white", zorder=2)
        for inicio, fin, cultivo, es_cultivo in periodos:
            if fin - inicio > 25 * anios:
                eje.text(inicio + (fin - inicio) / 2, y, cultivo, ha="center", va="center", fontsize=8, zorder=4,
                         color="#1f2a33")
        #Marcas: operaciones encima de la barra, el resto debajo
        for e in eventos:
            for tipo in MARCAS:
                if (tipo == "operacion" and e["operacion"]) or (tipo != "operacion" and e[tipo]):
                    puntos[tipo][0].append(e["dia"])
                    puntos[tipo][1].append(y + (0.22 if tipo == "operacion" else -0.22))
        #Etiquetas encima: los eventos de días seguidos (p. ej. grada, rulo y siembra) van juntos en una, y las
        #etiquetas se reparten en niveles para que no se pisen
        grupos = []
        for e in eventos:
            #Los riegos solo con su marca: suelen ser muchos seguidos y sus nombres tapaban todo lo demás
            textos = [e["operacion"]] + [f"{pref}{e[c]}" for c, pref in (("fertilizante", "fert. "), ("curva", "CN "),
                                                                          ("pesticida", "pest. ")) if e[c]]
            textos = [x for x in textos if x]
            if not textos:
                continue
            if grupos and e["dia"] - grupos[-1][1] <= 6:
                grupos[-1][1] = e["dia"]
                grupos[-1][2].extend(x for x in textos if x not in grupos[-1][2])
            else:
                grupos.append([e["dia"], e["dia"], textos])
        #Demasiados eventos para rotularlos sin que se pisen: solo las marcas
        if len(grupos) > MAX_ETIQUETAS_ANIO * anios:
            sin_etiquetas.append(nombre)
            continue
        ocupado = []  #por nivel, tramos [desde, hasta] (en días) que ya tienen texto
        for inicio, _, textos in grupos:
            texto = textwrap.shorten(" + ".join(textos), 48, placeholder="…")
            largo = len(texto) * 7 * 0.72 * dias_por_pt + 12
            derecha = inicio + largo > total  #no cabe hasta el final: se escribe hacia la izquierda
            tramo = (inicio - largo, inicio) if derecha else (inicio, inicio + largo)
            libre = lambda n: all(tramo[1] < a or tramo[0] > b for a, b in ocupado[n])
            nivel = next((n for n in range(len(ocupado)) if libre(n)), None)
            if nivel is None:
                if len(ocupado) < 4:
                    ocupado.append([])
                    nivel = len(ocupado) - 1
                else:
                    #Sin sitio en ningún nivel: no se escribe (antes iba encima de otra y quedaba una mancha)
                    omitidas += 1
                    continue
            ocupado[nivel].append(tramo)
            eje.annotate(texto, (inicio, y + 0.22), xytext=(2 if derecha else -2, 7 + 10 * nivel), textcoords="offset points",
                         ha="right" if derecha else "left", va="bottom", fontsize=7, color="#3b4650", zorder=6,
                         arrowprops=dict(arrowstyle="-", color="#b5bec7", linewidth=0.6) if nivel else None)
    for tipo, (marcador, color, _) in MARCAS.items():
        if puntos[tipo][0]:
            eje.scatter(puntos[tipo][0], puntos[tipo][1], marker=marcador, s=34, color=color, zorder=5,
                        edgecolors="white", linewidths=0.6)
    if omitidas:
        avisos.append(f"{omitidas} event names did not fit without overlapping and are not written (their marks are "
                      "drawn). Zoom in with the magnifier of the graph window, or draw fewer years of the rotation.")
    if sin_etiquetas:
        avisos.append(f"Too many events to write their names without overlapping in {', '.join(sin_etiquetas)}: only "
                      "their marks are drawn. Zoom in with the magnifier of the graph window to tell them apart.")
    #Eje Y: calendario, campos que lo usan y celdas
    etiquetas = []
    for nombre in nombres:
        campos = [c for c in campos_de.get(nombre, []) if c]
        detalle = ""
        if campos:
            celdas = sum(celdas_de.get(c, 0) for c in campos)
            detalle = f"\nfields: {textwrap.shorten(', '.join(campos), 28, placeholder='…')}" + (f" · {celdas} cells" if celdas_de else "")
        elif ruta_campos:
            detalle = "\n(not used by any field)"
        etiquetas.append(nombre + detalle)
    eje.set_yticks(range(len(nombres)))
    eje.set_yticklabels(list(reversed(etiquetas)), fontsize=9)
    eje.set_ylim(-0.6, len(nombres) - 0.25)
    #Eje X: meses y años de la rotación
    inicio_mes = [(date(2001, m, 1) - date(2001, 1, 1)).days for m in range(1, 13)]
    eje.set_xticks([a * DIAS_ANIO + d for a in range(anios) for d in inicio_mes])
    eje.set_xticklabels(["JFMAMJJASOND"[m] for a in range(anios) for m in range(12)], fontsize=7, color="#55606b")
    for a in range(anios + 1):
        eje.axvline(a * DIAS_ANIO, color="#8a96a3", linewidth=0.8, linestyle="--", zorder=0)
    for a in range(anios):
        eje.text(a * DIAS_ANIO + DIAS_ANIO / 2, 1.0, f"Year {a + 1} of the rotation", transform=eje.get_xaxis_transform(),
                 ha="center", va="bottom", fontsize=9, color="#2c3e50")
    eje.set_xlim(-5, total + 5)
    for lado in ("top", "right", "left"):
        eje.spines[lado].set_visible(False)
    eje.tick_params(axis="y", length=0)
    figura.suptitle("Management schedules", fontsize=12, color="#2c3e50")
    leyenda = [Patch(facecolor=color_de[c], label=c) for c in cultivos]
    leyenda += [Line2D([], [], marker=m, color="white", markerfacecolor=col, markeredgecolor=col, markersize=7, label=t) for m, col, t in MARCAS.values()]
    eje.legend(handles=leyenda, loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=8, frameon=False)
    if not ruta_operaciones:
        avisos.append("Without the management operation file, crops are drawn until the next crop (harvests unknown).")
    return figura, avisos
