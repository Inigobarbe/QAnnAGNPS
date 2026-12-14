"""Exportar e importar proyectos guardados (escenarios) entre ordenadores.

Los proyectos guardados están en la carpeta de proyectos guardados de cada ordenador (~/QAnnAGNPS_Projects), así que
lo que se guardaba en un ordenador del aula no se podía llevar a casa. Aquí:
- Exportar: los proyectos elegidos (y, si se quiere, el proyecto base de cada escenario, que es con el que se compara)
  van a un solo .zip con un manifiesto (qannagnps_projects.json) con sus nombres y los colores elegidos.
- Importar: el .zip se descomprime en la carpeta de proyectos guardados de este ordenador. Si ya hay un proyecto con
  el mismo nombre se pregunta si reemplazarlo o importar con otro nombre ("X (2)"); al renombrar se corrige el fichero
  de ajustes (<nombre>.csv) y el proyecto base de los escenarios que salen de él.

Las rutas absolutas del fichero de ajustes no hay que tocarlas: load_project solo usa las dos últimas partes
(Processing_inputs\\fichero) y el análisis de escenarios lee directamente las carpetas guardadas.
"""

import json
import os
import re
import shutil
import zipfile
from datetime import datetime

from qgis.PyQt import QtWidgets
from qgis.PyQt.QtCore import Qt, QCoreApplication
from qgis.PyQt.QtGui import QColor

FICHERO_MANIFIESTO = "qannagnps_projects.json"
FICHERO_ESCENARIO = "qannagnps_scenario.json"
CARPETA_ZIP = "projects"
#Carpetas de análisis que pueden ser grandes y no hacen falta para comparar escenarios (opcionales al exportar)
CARPETAS_ANALISIS = ("Sensitivity_analysis", "Calibration")
CARPETAS_PROYECTO = ("Preprocessing_inputs", "Preprocessing_outputs", "Processing_inputs", "Processing_outputs")
#Lo único que lee el análisis de escenarios (escenarios.py): la tabla del outlet y la de cárcavas efímeras de
#Processing_outputs, y Processing_inputs (annagnps_master.csv y sus ficheros, para decir qué entradas cambian respecto
#al base, y qannagnps_scenario.json). Exportar solo esto es "Scenario only": mucho más pequeño, pero el proyecto no se
#puede abrir (Load project) ni volver a ejecutar en el otro ordenador
SALIDAS_ESCENARIO = ("AnnAGNPS_TBL_Gaging_Station_Data_Hyd.csv", "AnnAGNPS_SIM_Ephemeral_Gully_Summary.csv")
#Marca de un proyecto importado con solo los datos del escenario
FICHERO_SOLO_ESCENARIO = "qannagnps_scenario_only.json"


class ErrorPaquete(Exception):
    """El fichero elegido no es un paquete de proyectos válido (mensaje para el usuario)"""


#------------------------------------------------------------------------------------------------- lógica (sin Qt)
def es_proyecto(carpeta):
    return any(os.path.isdir(os.path.join(carpeta, s)) for s in ("Processing_inputs", "Preprocessing_inputs"))


def base_de(carpeta):
    """Proyecto base del escenario guardado en carpeta ("" si no es un escenario)"""
    try:
        with open(os.path.join(carpeta, "Processing_inputs", FICHERO_ESCENARIO), encoding="utf-8") as f:
            datos = json.load(f)
        return str(datos.get("base_project") or "").strip() if isinstance(datos, dict) else ""
    except (OSError, ValueError):
        return ""


def con_bases(carpeta_guardados, nombres, guardados):
    """nombres + el proyecto base de cada escenario (y el base de ese, etc.) si está guardado. Devuelve (lista
    completa en el orden de guardados, añadidos)"""
    por_minusculas = {g.lower(): g for g in guardados}
    elegidos = {n.lower() for n in nombres}
    anadidos = []
    pendientes = list(nombres)
    while pendientes:
        base = por_minusculas.get(base_de(os.path.join(carpeta_guardados, pendientes.pop())).lower())
        if base and base.lower() not in elegidos:
            elegidos.add(base.lower())
            anadidos.append(base)
            pendientes.append(base)
    return [g for g in guardados if g.lower() in elegidos], anadidos


def es_solo_escenario(carpeta):
    """True si el proyecto guardado en carpeta se importó con solo los datos del escenario"""
    return os.path.isfile(os.path.join(carpeta, FICHERO_SOLO_ESCENARIO))


def ficheros_proyecto(carpeta, con_analisis=False, solo_escenario=False):
    """[(ruta, ruta relativa)] de los ficheros de un proyecto guardado. Nunca las carpetas Core_N de sensibilidad y
    calibración (una ejecución completa por núcleo); Sensitivity_analysis y Calibration solo si con_analisis.
    solo_escenario: solo lo que usa el análisis de escenarios (Processing_inputs y SALIDAS_ESCENARIO)"""
    if solo_escenario:
        resultado = [(r, os.path.join("Processing_inputs", rel)) for r, rel in
                     ficheros_proyecto(os.path.join(carpeta, "Processing_inputs"), True)]
        for fichero in SALIDAS_ESCENARIO:
            ruta = os.path.join(carpeta, "Processing_outputs", fichero)
            if os.path.isfile(ruta):
                resultado.append((ruta, os.path.join("Processing_outputs", fichero)))
        return resultado
    resultado = []
    for raiz, carpetas, ficheros in os.walk(carpeta):
        relativa = os.path.relpath(raiz, carpeta)
        partes = [] if relativa == "." else relativa.split(os.sep)
        if not partes:
            carpetas[:] = [c for c in carpetas if con_analisis or c not in CARPETAS_ANALISIS]
        elif len(partes) == 1 and partes[0] in CARPETAS_ANALISIS:
            carpetas[:] = [c for c in carpetas if not c.startswith("Core_")]
        for fichero in ficheros:
            ruta = os.path.join(raiz, fichero)
            resultado.append((ruta, os.path.join(*partes, fichero) if partes else fichero))
    return resultado


def tamano(ficheros):
    total = 0
    for ruta, _ in ficheros:
        try:
            total += os.path.getsize(ruta)
        except OSError:
            pass
    return total


def texto_tamano(octetos):
    for unidad in ("bytes", "KB", "MB", "GB"):
        if octetos < 1024 or unidad == "GB":
            return f"{octetos:.0f} {unidad}" if unidad == "bytes" else f"{octetos:.1f} {unidad}"
        octetos /= 1024


def exportar(carpeta_guardados, nombres, ruta_zip, colores=None, con_analisis=False, progreso=None,
             solo_escenario=False):
    """Escribe los proyectos nombres en ruta_zip (enteros, o solo_escenario: lo que usa el análisis de escenarios).
    progreso(hecho, total, texto) devuelve False para cancelar (se devuelve False y no queda el .zip a medias)"""
    listas = {n: ficheros_proyecto(os.path.join(carpeta_guardados, n), con_analisis, solo_escenario) for n in nombres}
    total = sum(tamano(l) for l in listas.values()) or 1
    hecho = 0
    temporal = ruta_zip + ".part"
    try:
        with zipfile.ZipFile(temporal, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            manifiesto = {"format": "QAnnAGNPS projects", "version": 1,
                          "created": datetime.now().isoformat(timespec="seconds"),
                          "content": "scenario_only" if solo_escenario else "whole_project",
                          "projects": [{"name": n, "base_project": base_de(os.path.join(carpeta_guardados, n))}
                                       for n in nombres],
                          "colors": {n: c for n, c in (colores or {}).items() if n in nombres}}
            z.writestr(FICHERO_MANIFIESTO, json.dumps(manifiesto, ensure_ascii=False, indent=1))
            for nombre, lista in listas.items():
                if solo_escenario:
                    z.writestr(f"{CARPETA_ZIP}/{nombre}/{FICHERO_SOLO_ESCENARIO}", json.dumps(
                        {"exported": manifiesto["created"],
                         "note": "Only the data Scenario analysis needs: it can be compared, not opened or run"}))
                for ruta, relativa in lista:
                    if solo_escenario and relativa == FICHERO_SOLO_ESCENARIO:
                        continue
                    if progreso is not None and progreso(hecho, total, f"{nombre}\n{relativa}") is False:
                        raise InterruptedError
                    z.write(ruta, "/".join([CARPETA_ZIP, nombre] + relativa.split(os.sep)))
                    try:
                        hecho += os.path.getsize(ruta)
                    except OSError:
                        pass
        os.replace(temporal, ruta_zip)
        return True
    except InterruptedError:
        return False
    finally:
        if os.path.exists(temporal):
            try:
                os.remove(temporal)
            except OSError:
                pass


def _partes_seguras(nombre_miembro):
    """Partes de la ruta de un miembro del zip, o None si sale de la carpeta (ruta absoluta, unidad, '..')"""
    nombre = nombre_miembro.replace("\\", "/")
    if nombre.startswith("/") or ":" in nombre:
        return None
    partes = [p for p in nombre.split("/") if p not in ("", ".")]
    if any(p == ".." for p in partes):
        return None
    return partes


def leer_paquete(ruta_zip):
    """{"proyectos": {nombre: prefijo dentro del zip}, "colores": {...}, "bases": {nombre: base},
    "solo_escenario": {nombres exportados con solo los datos del escenario}}.
    Vale el .zip de 'Export…' y también un .zip hecho a mano con carpetas de proyectos guardados"""
    try:
        z = zipfile.ZipFile(ruta_zip)
    except (OSError, zipfile.BadZipFile) as e:
        raise ErrorPaquete(f"The file can't be opened as a .zip file:\n{ruta_zip}\n\n{e}")
    with z:
        nombres = z.namelist()
        manifiesto = {}
        if FICHERO_MANIFIESTO in nombres:
            try:
                manifiesto = json.loads(z.read(FICHERO_MANIFIESTO).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                manifiesto = {}
        #Carpetas de proyecto: la que tiene dentro Processing_inputs o Preprocessing_inputs (en cualquier nivel)
        proyectos = {}
        for miembro in nombres:
            partes = _partes_seguras(miembro)
            if partes is None:
                raise ErrorPaquete(f"The file has a path that is not allowed ({miembro}): it is not a QAnnAGNPS "
                                   "projects file.")
            for i, parte in enumerate(partes[:-1]):
                if parte in CARPETAS_PROYECTO and i >= 1:
                    nombre = partes[i - 1]
                    prefijo = "/".join(partes[:i]) + "/"
                    actual = proyectos.get(nombre)
                    if actual is None or len(prefijo) < len(actual):
                        proyectos[nombre] = prefijo
                    break
        miembros = {m.replace("\\", "/") for m in nombres}
        solo = {n for n, prefijo in proyectos.items() if prefijo + FICHERO_SOLO_ESCENARIO in miembros}
    if not proyectos:
        raise ErrorPaquete(f"There are no QAnnAGNPS projects in\n{ruta_zip}\n\nUse a file made with 'Export…' "
                           "(Scenario analysis or the About tab).")
    bases = {}
    for entrada in manifiesto.get("projects", []) if isinstance(manifiesto, dict) else []:
        if isinstance(entrada, dict) and entrada.get("name") in proyectos:
            bases[entrada["name"]] = str(entrada.get("base_project") or "")
    colores = manifiesto.get("colors", {}) if isinstance(manifiesto, dict) else {}
    colores = {str(k): str(v) for k, v in colores.items() if k in proyectos and QColor(str(v)).isValid()} \
        if isinstance(colores, dict) else {}
    return {"proyectos": proyectos, "colores": colores, "bases": bases, "solo_escenario": solo}


def nombre_libre(nombre, ocupados):
    """nombre, o "nombre (2)", "nombre (3)"... el primero que no esté en ocupados (en minúsculas). "X (2)" sigue con
    "X (3)", no "X (2) (2)\""""
    if nombre.lower() not in ocupados:
        return nombre
    numerado = re.match(r"^(.*) \((\d+)\)$", nombre)
    raiz, i = (numerado.group(1), int(numerado.group(2)) + 1) if numerado else (nombre, 2)
    while f"{raiz} ({i})".lower() in ocupados:
        i += 1
    return f"{raiz} ({i})"


def importar(ruta_zip, carpeta_guardados, paquete, destinos, progreso=None):
    """Descomprime los proyectos del paquete: destinos = {nombre en el zip: nombre con el que se guarda} (los que no
    están no se importan). Si el destino ya existe se reemplaza. Se descomprime primero a una carpeta temporal y luego
    se cambia de sitio, para no dejar un proyecto a medias si algo falla. Devuelve la lista de destinos importados"""
    os.makedirs(carpeta_guardados, exist_ok=True)
    prefijos = paquete["proyectos"]
    importados = []
    with zipfile.ZipFile(ruta_zip) as z:
        miembros = [m for m in z.infolist() if not m.is_dir()]
        por_proyecto = {n: [m for m in miembros if m.filename.replace("\\", "/").startswith(prefijos[n])]
                        for n in destinos}
        total = sum(m.file_size for lista in por_proyecto.values() for m in lista) or 1
        hecho = 0
        for nombre, destino in destinos.items():
            final = os.path.join(carpeta_guardados, destino)
            temporal = os.path.join(carpeta_guardados, f".importing_{destino}")
            shutil.rmtree(temporal, ignore_errors=True)
            try:
                for miembro in por_proyecto[nombre]:
                    relativa = miembro.filename.replace("\\", "/")[len(prefijos[nombre]):]
                    partes = _partes_seguras(relativa)
                    if not partes:
                        continue
                    if progreso is not None and progreso(hecho, total, f"{destino}\n{'/'.join(partes)}") is False:
                        raise InterruptedError
                    ruta = os.path.join(temporal, *partes)
                    os.makedirs(os.path.dirname(ruta), exist_ok=True)
                    with z.open(miembro) as origen, open(ruta, "wb") as salida:
                        shutil.copyfileobj(origen, salida, 1024 * 1024)
                    hecho += miembro.file_size
                ajustar_proyecto(temporal, nombre, destino, destinos)
                if os.path.exists(final):
                    shutil.rmtree(final)
                os.replace(temporal, final)
                importados.append(destino)
            except InterruptedError:
                shutil.rmtree(temporal, ignore_errors=True)
                break
            except Exception:
                shutil.rmtree(temporal, ignore_errors=True)
                raise
    return importados


def ajustar_proyecto(carpeta, nombre, destino, destinos):
    """Si el proyecto se importa con otro nombre: su fichero de ajustes pasa a <destino>.csv. Y si su proyecto base se
    importa con otro nombre, el escenario apunta al nuevo"""
    if destino != nombre:
        antiguo = os.path.join(carpeta, nombre + ".csv")
        if os.path.isfile(antiguo):
            os.replace(antiguo, os.path.join(carpeta, destino + ".csv"))
    ruta = os.path.join(carpeta, "Processing_inputs", FICHERO_ESCENARIO)
    if not os.path.isfile(ruta):
        return
    try:
        with open(ruta, encoding="utf-8") as f:
            datos = json.load(f)
    except (OSError, ValueError):
        return
    if not isinstance(datos, dict):
        return
    base = str(datos.get("base_project") or "")
    nuevo = next((d for n, d in destinos.items() if n.lower() == base.lower()), None)
    if nuevo and nuevo != base:
        datos["base_project"] = nuevo
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=1)


#------------------------------------------------------------------------------------------------- ventanas
def _progreso(padre, titulo):
    dialogo = QtWidgets.QProgressDialog("", "Cancel", 0, 1000, padre)
    dialogo.setWindowTitle(titulo)
    dialogo.setWindowModality(Qt.WindowModality.WindowModal)
    dialogo.setMinimumDuration(300)
    dialogo.setMinimumWidth(420)

    def avanzar(hecho, total, texto):
        dialogo.setValue(int(1000 * hecho / max(total, 1)))
        dialogo.setLabelText(texto)
        QCoreApplication.processEvents()
        return not dialogo.wasCanceled()
    return dialogo, avanzar


def dialogo_exportar(p, padre, preseleccion=()):
    """'Export…': elegir proyectos guardados, opciones y el fichero .zip (p: el plugin)"""
    carpeta = p.carpeta_guardar_proyectos
    guardados = p.proyectos_guardados()
    if not guardados:
        p.warning_message("There are no saved projects to export yet. Save the project (About tab) first.\n\n"
                          f"Saved projects are kept in:\n{carpeta}")
        return
    #Orden de árbol: cada proyecto seguido de sus escenarios
    bases = {n: base_de(os.path.join(carpeta, n)) for n in guardados}
    por_minusculas = {g.lower(): g for g in guardados}
    hijos = {}
    for n in guardados:
        b = por_minusculas.get(bases[n].lower())
        hijos.setdefault(b if b and b != n else None, []).append(n)
    orden, vistos = [], set()

    def anadir(n, nivel):
        if n in vistos:
            return
        vistos.add(n)
        orden.append((n, nivel))
        for h in sorted(hijos.get(n, []), key=str.lower):
            anadir(h, nivel + 1)
    for n in sorted(hijos.get(None, []), key=str.lower):
        anadir(n, 0)
    for n in guardados:
        anadir(n, 0)

    dialogo = QtWidgets.QDialog(padre)
    dialogo.setWindowTitle("Export saved projects")
    dialogo.setStyleSheet(p.dlg.styleSheet())
    capa = QtWidgets.QVBoxLayout(dialogo)
    explicacion = QtWidgets.QLabel(
        "Choose the scenarios to take to another computer. They are saved in one .zip file; on the other computer "
        "use <b>Import…</b> (Scenario analysis or the About tab) and they can be compared there straight away, "
        "without running them again.")
    explicacion.setWordWrap(True)
    capa.addWidget(explicacion)
    lista = QtWidgets.QListWidget()
    lista.setMinimumSize(380, 220)
    elegidos = {n.lower() for n in preseleccion}
    for nombre, nivel in orden:
        elemento = QtWidgets.QListWidgetItem(("      " * nivel + "└ " if nivel else "") + nombre)
        elemento.setData(Qt.ItemDataRole.UserRole, nombre)
        elemento.setFlags(elemento.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        elemento.setCheckState(Qt.CheckState.Checked if nombre.lower() in elegidos else Qt.CheckState.Unchecked)
        if bases[nombre]:
            elemento.setToolTip(f"Scenario made from '{bases[nombre]}'")
        lista.addItem(elemento)
    capa.addWidget(lista)
    fila = QtWidgets.QHBoxLayout()
    b_todos, b_ninguno = QtWidgets.QPushButton("All"), QtWidgets.QPushButton("None")
    p.apply_flat_icon_style([b_todos, b_ninguno])
    fila.addWidget(b_todos)
    fila.addWidget(b_ninguno)
    fila.addStretch(1)
    capa.addLayout(fila)
    chk_bases = QtWidgets.QCheckBox("Also include the base project of each chosen scenario (needed to compare them)")
    chk_bases.setChecked(True)
    capa.addWidget(chk_bases)
    #Qué se exporta: por defecto solo lo que usa el análisis de escenarios
    titulo_contenido = QtWidgets.QLabel("What to export")
    titulo_contenido.setStyleSheet("font-weight: bold; margin-top: 6px;")
    capa.addWidget(titulo_contenido)
    r_escenario = QtWidgets.QRadioButton("Scenario only: what Scenario analysis needs (much smaller)")
    r_escenario.setToolTip("The AnnAGNPS inputs (Processing_inputs) and the outlet results that Scenario analysis "
                           "compares. On the other computer the scenarios can be compared, but not opened with Load "
                           "project nor run again.")
    r_completo = QtWidgets.QRadioButton("Whole project: to open it, change it and run it again on the other computer")
    r_completo.setToolTip("Every folder of the project: Preprocessing inputs and outputs (TopAGNPS), Processing inputs "
                          "and every AnnAGNPS output.")
    r_escenario.setChecked(True)
    chk_analisis = QtWidgets.QCheckBox("Include sensitivity analysis and calibration results")
    chk_analisis.setToolTip("The per-core folders (Core_1, Core_2...) are never exported.")
    chk_analisis.setEnabled(False)
    sangria = QtWidgets.QHBoxLayout()
    sangria.addSpacing(22)
    sangria.addWidget(chk_analisis)
    capa.addWidget(r_escenario)
    capa.addWidget(r_completo)
    capa.addLayout(sangria)
    r_completo.toggled.connect(chk_analisis.setEnabled)
    lbl_tamano = QtWidgets.QLabel()
    lbl_tamano.setStyleSheet("color: #55606b;")
    capa.addWidget(lbl_tamano)
    botones = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
    b_exportar = botones.addButton("Export…", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
    botones.accepted.connect(dialogo.accept)
    botones.rejected.connect(dialogo.reject)
    capa.addWidget(botones)

    cache_tamanos = {}

    def opciones():
        """(con_analisis, solo_escenario) de ficheros_proyecto"""
        return (r_completo.isChecked() and chk_analisis.isChecked(), r_escenario.isChecked())

    def seleccion():
        marcados = [lista.item(i).data(Qt.ItemDataRole.UserRole) for i in range(lista.count())
                    if lista.item(i).checkState() == Qt.CheckState.Checked]
        anadidos = []
        if chk_bases.isChecked() and marcados:
            marcados, anadidos = con_bases(carpeta, marcados, guardados)
        return marcados, anadidos

    def actualizar(*_):
        marcados, anadidos = seleccion()
        b_exportar.setEnabled(bool(marcados))
        if not marcados:
            lbl_tamano.setText("Tick at least one project.")
            return
        total = 0
        for n in marcados:
            clave = (n,) + opciones()
            if clave not in cache_tamanos:
                cache_tamanos[clave] = tamano(ficheros_proyecto(os.path.join(carpeta, n), *opciones()))
            total += cache_tamanos[clave]
        texto = f"{len(marcados)} project{'s' if len(marcados) > 1 else ''}, {texto_tamano(total)} before compression."
        if anadidos:
            texto += f"\nBase projects added: {', '.join(anadidos)}"
        lbl_tamano.setText(texto)

    def marcar(valor):
        lista.blockSignals(True)
        for i in range(lista.count()):
            lista.item(i).setCheckState(Qt.CheckState.Checked if valor else Qt.CheckState.Unchecked)
        lista.blockSignals(False)
        actualizar()
    b_todos.clicked.connect(lambda: marcar(True))
    b_ninguno.clicked.connect(lambda: marcar(False))
    lista.itemChanged.connect(actualizar)
    chk_bases.toggled.connect(actualizar)
    chk_analisis.toggled.connect(actualizar)
    r_escenario.toggled.connect(actualizar)
    actualizar()
    if dialogo.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return
    marcados, _ = seleccion()
    if not marcados:
        return

    sugerido = (marcados[0] if len(marcados) == 1 else "QAnnAGNPS_scenarios") + \
        f"_{datetime.now():%Y-%m-%d}.zip"
    inicio = p.carpeta_inicio() or os.path.expanduser("~")
    ruta, _ = QtWidgets.QFileDialog.getSaveFileName(padre, "Export projects to", os.path.join(inicio, sugerido),
                                                    "QAnnAGNPS projects (*.zip)")
    if not ruta:
        return
    if not ruta.lower().endswith(".zip"):
        ruta += ".zip"
    if os.path.normcase(os.path.abspath(ruta)).startswith(os.path.normcase(os.path.abspath(carpeta)) + os.sep):
        p.warning_message(f"Choose a folder outside the saved-projects folder\n{carpeta}")
        return
    progreso, avanzar = _progreso(padre, "Exporting projects")
    try:
        con_analisis, solo_escenario = opciones()
        completo = exportar(carpeta, marcados, ruta, p.scenario_custom_colors(), con_analisis, avanzar, solo_escenario)
    except OSError as e:
        progreso.close()
        p.warning_message(f"The projects could not be exported. Reason: {e}", tipo="error")
        return
    progreso.close()
    if not completo:
        return
    p.warning_message(f"{len(marcados)} {'scenario' if solo_escenario else 'project'}{'s' if len(marcados) > 1 else ''} "
                      f"exported{' (scenario only)' if solo_escenario else ''} "
                      f"({texto_tamano(os.path.getsize(ruta))}):\n{ruta}\n\n" + "\n".join(f"  • {n}" for n in marcados) +
                      "\n\nCopy this file to the other computer (USB, e-mail, cloud...) and there use Import… in "
                      "Scenario analysis or in the About tab of QAnnAGNPS.", tipo="success")


def dialogo_importar(p, padre):
    """'Import…': elegir el .zip, decidir qué hacer con los nombres que ya existen y descomprimir. Devuelve la lista
    de proyectos importados (con su nombre en este ordenador)"""
    inicio = p.carpeta_inicio() or os.path.expanduser("~")
    ruta, _ = QtWidgets.QFileDialog.getOpenFileName(padre, "Import projects", inicio, "QAnnAGNPS projects (*.zip)")
    if not ruta:
        return []
    try:
        paquete = leer_paquete(ruta)
    except ErrorPaquete as e:
        p.warning_message(str(e), tipo="error")
        return []
    carpeta = p.carpeta_guardar_proyectos
    nombres = sorted(paquete["proyectos"], key=str.lower)
    existentes = {n.lower() for n in os.listdir(carpeta)} if os.path.isdir(carpeta) else set()
    repetidos = [n for n in nombres if n.lower() in existentes]
    destinos = {n: n for n in nombres}
    if repetidos:
        #Reemplazar un proyecto entero por uno con solo los datos del escenario le quitaría el resto
        reales = {n.lower(): n for n in os.listdir(carpeta)}
        se_pierden = [n for n in repetidos if n in paquete["solo_escenario"]
                      and not es_solo_escenario(os.path.join(carpeta, reales[n.lower()]))]
        caja = QtWidgets.QMessageBox(padre)
        caja.setIcon(QtWidgets.QMessageBox.Icon.Question)
        caja.setWindowTitle("Import projects")
        caja.setText(f"{'These projects are' if len(repetidos) > 1 else 'This project is'} already saved on this "
                     "computer:\n\n" + "\n".join(f"  • {n}" for n in repetidos) +
                     "\n\nReplace them with the imported ones, or keep both (the imported ones get a new name, "
                     "e.g. '" + nombre_libre(repetidos[0], existentes) + "')?" +
                     ("\n\nCareful: the file only has the scenario data of " + ", ".join(se_pierden) + ". Replacing "
                      "the whole project saved here would leave only that (it could not be opened or run any more)."
                      if se_pierden else ""))
        b_reemplazar = caja.addButton("Replace", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        b_ambos = caja.addButton("Keep both", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        caja.addButton("Cancel", QtWidgets.QMessageBox.ButtonRole.RejectRole)
        caja.setDefaultButton(b_ambos)
        caja.exec()
        if caja.clickedButton() is b_ambos:
            ocupados = existentes | {n.lower() for n in nombres}
            for n in repetidos:
                destinos[n] = nombre_libre(n, ocupados)
                ocupados.add(destinos[n].lower())
        elif caja.clickedButton() is not b_reemplazar:
            return []
    progreso, avanzar = _progreso(padre, "Importing projects")
    try:
        importados = importar(ruta, carpeta, paquete, destinos, avanzar)
    except (OSError, zipfile.BadZipFile) as e:
        progreso.close()
        p.warning_message(f"The projects could not be imported. Reason: {e}\n\nIf a project is open in another "
                          "program (e.g. a CSV in Excel), close it and try again.", tipo="error")
        return []
    progreso.close()
    #Colores elegidos en el otro ordenador (si aquí no se eligió otro para ese nombre)
    personalizados = p.scenario_custom_colors()
    for n, color in paquete["colores"].items():
        destino = destinos.get(n)
        if destino in importados and (destino not in personalizados or destino in repetidos):
            p.set_scenario_color(destino, color)
    p.update_saved_projects()
    if importados:
        renombrados = [f"  • {n} → {destinos[n]}" for n in nombres if destinos[n] != n and destinos[n] in importados]
        p.warning_message(f"{len(importados)} project{'s' if len(importados) > 1 else ''} imported:\n" +
                          "\n".join(f"  • {n}" for n in importados) +
                          (("\n\nImported with a new name:\n" + "\n".join(renombrados)) if renombrados else "") +
                          ("\n\nCompare them in Scenario analysis. They only have the scenario data: they can't be "
                           "opened with Load project nor run again."
                           if all(n in paquete["solo_escenario"] for n in nombres if destinos[n] in importados) else
                           "\n\nCompare them in Scenario analysis, or open one with Load project (About tab)."),
                          tipo="success")
    return importados
