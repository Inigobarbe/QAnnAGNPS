# -*- coding: utf-8 -*-
"""Pasos de las visitas guiadas (visita_guiada.py) de cada pestaña y ventana del plugin.

Cada función recibe el plugin (qannagnps) y devuelve la lista de pasos. Los objetivos se buscan por objectName al
mostrar cada paso (elementos(...)), así que si un elemento no existe o está oculto el paso simplemente se salta.
Textos en inglés (interfaz); comentarios en castellano, como el resto del plugin.
"""

from .visita_guiada import paso, Zona
from .procesamiento_inputs import ENTRADA_POR_SECCION


def elementos(contenedor, *nombres):
    """Función que devuelve los widgets/layouts de contenedor con esos objectName (los que existan)"""
    def resolver():
        encontrados = [getattr(contenedor, n, None) for n in nombres]
        encontrados = [e for e in encontrados if e is not None]
        return encontrados or None
    return resolver


def pestana(pestanas, pagina):
    """Función que devuelve la pestaña (en la barra) de la página pagina de un QTabWidget"""
    def resolver():
        barra = pestanas.tabBar()
        indice = pestanas.indexOf(pagina() if callable(pagina) else pagina)
        return Zona(barra, barra.tabRect(indice)) if indice >= 0 else None
    return resolver


def mostrar_pestana(pestanas, pagina):
    return lambda: pestanas.setCurrentWidget(pagina)


#---------------------------------------------------------------------------------------------------- ventana principal
def pasos_introduccion(p):
    d = p.dlg
    return [
        paso("Welcome to QAnnAGNPS",
             "This tour explains what AnnAGNPS and this plugin are and walks you through every tab, highlighting each "
             "element.<br><br>Move with <b>Next ›</b> and <b>‹ Back</b> (or the arrow keys) and close it at any "
             "time with <b>Close tour</b> (or Esc).",
             antes=mostrar_pestana(d.tabWidget, d.tab)),
        paso("What is AnnAGNPS?",
             "<b>AnnAGNPS</b> (Annualized Agricultural Non-Point Source) is a watershed model of the USDA. "
             "<b>Non-point source</b> pollution is the diffuse one, carried by the runoff from the whole land surface "
             "rather than from one pipe. Day by day, AnnAGNPS simulates the runoff, the erosion (sheet and rill, gully "
             "and ephemeral gully) and the loads of sediment, nitrogen, phosphorus and organic carbon of agricultural "
             "watersheds, and how management practices change them.<br><br>"
             "It works on <b>cells</b> (small areas, each with one soil and one land use, that drain into one stretch of "
             "stream) and <b>reaches</b> (the stretches of the stream network). <b>TopAGNPS</b>, its GIS preprocessor, "
             "creates them from a DEM, a raster with the elevation of the terrain."),
        paso("What does QAnnAGNPS do?",
             "It runs the whole workflow from QGIS, without editing the input files by hand:<br>"
             "1. <b>Preprocessing</b>: delineates the watershed with TopAGNPS.<br>"
             "2. <b>Processing</b>: prepares the input files of AnnAGNPS and runs it.<br>"
             "3. <b>Results</b>: maps and graphs of runoff, erosion and nutrients.<br>"
             "4. <b>Analyses</b>: sensitivity, calibration against observed data and comparison of scenarios."),
        paso("The tabs",
             "The tabs follow the order of a study, from left to right. Each tab has a <b>Tour</b> button (top right) "
             "that explains only that tab, and the other windows of the plugin have their own. In Preprocessing and "
             "Processing, the small Tour button next to the title of each section opens the tour right at that section.",
             objetivo=lambda: d.tabWidget.tabBar()),
    ]


def pasos_about(p):
    d = p.dlg
    ir = mostrar_pestana(d.tabWidget, d.tab)
    return [
        paso("About: your projects",
             "This tab manages the projects and the help of the plugin.",
             objetivo=pestana(d.tabWidget, d.tab), antes=ir),
        paso("Current project",
             "Everything happens in a project: a folder with the name of the project inside the <b>working directory</b>. "
             "Choose the working directory with the search button and type the name; the subfolders "
             "(Preprocessing_inputs, Processing_outputs...) are created when they are needed. The internal folder of the "
             "saved projects (QAnnAGNPS_Projects) can't be the working directory.",
             objetivo=elementos(d, "frame_4"), antes=ir),
        paso("Save project",
             "Keeps a copy of the project: inputs, outputs, analyses and the layers used with their CRS. The sensitivity "
             "analysis, the calibration and the scenario analysis work on <b>saved projects</b>, so save it once it runs.",
             objetivo=elementos(d, "pb_save"), antes=ir),
        paso("Saved projects",
             "The projects saved on this computer. <b>Load project</b> copies the chosen one into the working directory "
             "and adds its layers to QGIS; <b>Delete project</b> removes its saved copy.",
             objetivo=elementos(d, "frame_9"), antes=ir),
        paso("Help and getting started",
             "A short <b>Getting Started</b> guide, this tour, and the technical documentation of AnnAGNPS (PDF).",
             objetivo=elementos(d, "frame_3"), antes=ir),
        paso("Start from example",
             "Fills the current project with a small example watershed of Ohio (USA) distributed with AnnAGNPS, for "
             "Preprocessing and Processing, ready to run. The quickest way to see the whole plugin working.",
             objetivo=lambda: getattr(p, "boton_ejemplo_about", None), antes=ir),
        paso("More information",
             "The source code of the plugin and the scientific article that describes it.",
             objetivo=elementos(d, "pg_github", "article"), antes=ir),
    ]


def pasos_preprocessing(p):
    d = p.dlg
    ir = mostrar_pestana(d.tabWidget, d.tab_2)
    return [
        paso("Preprocessing: TopAGNPS",
             "Here TopAGNPS delineates the watershed from a DEM (a raster with the elevation of the terrain): it finds the "
             "area that drains to the outlet and divides it into <b>cells</b> (small areas that drain into one stretch of "
             "stream) and <b>reaches</b> (the stretches of the stream network). Then each cell gets its soil type and land "
             "management.",
             objetivo=pestana(d.tabWidget, d.tab_2), antes=ir),
        paso("How this tab works: CSV control files",
             "TopAGNPS does not read this window. It reads its <b>control files</b>: CSV files (TOPAGNPS.csv, "
             "AGBUF.csv, PEG.csv...) in the Preprocessing_inputs folder of the project. The tab gives you two levels:"
             "<br><br><b>1. Basic</b>: the fields of this tab, with the most important inputs. Enough for most "
             "projects.<br><b>2. Advanced</b>: <b>Modify Control Files</b> (further down) opens the control files "
             "themselves, with every option they have.<br><br>When you press <b>Execute</b>, the fields you have "
             "changed are written into those CSV files and then TopAGNPS runs. Empty fields do not overwrite the "
             "files, so a value set in the advanced level is kept. Values shown in grey are the defaults used when a "
             "field is left empty.",
             objetivo=pestana(d.tabWidget, d.tab_2), antes=ir),
        paso("Start from example",
             "Fills this tab with the example watershed (DEM, buffer and vegetation rasters, soils and land use maps and control files).",
             objetivo=lambda: getattr(p, "boton_ejemplo_preprocesamiento", None), antes=ir),
        paso("Watershed delineation",
             "The <b>DEM</b>: a raster loaded in QGIS, or a file chosen with the folder button. No DEM? <b>Download DEM of "
             "an area</b> gets one from the internet for the area you mark on the map, ready for TopAGNPS.<br>"
             "The <b>critical source area</b> (ha) is the area that must drain to a point for a channel to start there, "
             "and the <b>minimum source channel length</b> (m) drops the channels shorter than it. Together they set how "
             "dense the stream network is: smaller values give more reaches and more, smaller cells (more detail, but "
             "slower runs).<br>"
             "The <b>outlet</b> is the point where the watershed drains, for example a gauging station: everything "
             "upstream of it is delineated. Type its coordinates, in the coordinate system (CRS) of the DEM, or tick "
             "<b>Add outlet in the map</b> and click on the stream in the QGIS map.",
             objetivo=elementos(d, "label_watershed", "label", "comboBox", "pb_dem", "pb_download_dem", "label_csa",
                                "line_csa", "label_mscl",
                                "line_mscl", "label_outlet_x", "line_outlet_x", "label_outlet_y", "line_outlet_y",
                                "checkBox_2"), antes=ir),
        paso("Riparian buffers (optional)",
             "A riparian buffer is a strip of grass or forest along the channels that traps part of the sediment and "
             "nutrients of the runoff. To include them, AgBuf needs two rasters you prepare, as .asc on the same grid as "
             "the DEM:<br>- <b>Buffer raster</b>: buffer pixels = 2.<br>- <b>Vegetation raster</b>: one value for "
             "forest and one for grass, typed in <b>Forest value</b> / <b>Grass value</b>.<br>After running TopAGNPS, "
             "tick the TopAGNPS box of <b>Riparian buffers</b> in the Processing tab to use them. <b>How to prepare the "
             "rasters...</b> explains it step by step. Leave both rasters empty if there are no buffers.",
             objetivo=elementos(d, "label_vegetation", "label_vegetation_help", "pb_vegetation_help", "label_13",
                                "comboBox_2", "pb_buffer", "label_14", "comboBox_3",
                                "pb_vegetation", "label_forest", "line_forest", "label_grass", "line_grass",
                                "label_c_threshold", "line_c_threshold", "label_r_threshold", "line_r_threshold"),
             antes=ir),
        paso("Ephemeral gullies (optional)",
             "An <b>ephemeral gully</b> is a small channel that concentrated runoff cuts in a field. Tillage fills it in, "
             "but it forms again in the same place every year, and it can be a large source of sediment. Tick "
             "<b>Simulate ephemeral gullies</b> so that PEG (a module of TopAGNPS) finds where they can form, in one of "
             "two ways:<br>- A <b>points file</b>: a CSV with the x,y of gullies you know.<br>- A <b>threshold</b>. The "
             "<b>CTI</b> (compound topographic index) combines the drainage area, the slope and the curvature of the "
             "terrain: it is high where the runoff gathers in steep hollows, where gullies form. Places with a CTI above "
             "your <b>CTI value</b> become gullies, so a higher value gives fewer gullies. The <b>accumulation "
             "percentage</b> is the other kind of threshold, given as a percent. Use only one of the two.<br>With a "
             "points file, the threshold filters its points.",
             objetivo=elementos(d, "label_peg", "check_peg", "label_peg_input", "line_peg_input", "pb_peg_input",
                                "label_cti", "line_cti", "label_accum_pct", "line_accum_pct"), antes=ir),
        paso("Advanced level: the control files",
             "<b>Modify Control Files</b> opens the CSV control files that TopAGNPS really reads, one per component "
             "(TopAGNPS, AgBuf, PEG, AgWet...), with all their options. Use it for what the fields above don't cover: "
             "wetlands (AgWet), potholes, which are closed hollows that hold water (POTHOLE), the erosion of the channel "
             "banks (CONCEPTS), how the DEM is processed...<br><br>Both levels are the same "
             "files: a value typed in a field of this tab also appears there, and both are written when you press "
             "<b>Execute</b>.",
             objetivo=elementos(d, "label_29", "label_42", "pbControl"), antes=ir),
        paso("Soil type and management",
             "Each cell gets the soil and the land management that cover most of it. Choose a <b>soil map</b> and a "
             "<b>management map</b> (polygon layers loaded in QGIS) and the column with their IDs. Those IDs link each "
             "cell to a row of the soil file and of the management field file of the Processing tab, so the maps and the "
             "files must use the same IDs. The management map must cover the whole watershed (forests, roads... too), "
             "not only the fields. If the whole watershed has one soil or one land use, type a <b>unique soil type</b> "
             "or <b>landuse</b> instead. No maps? <b>Download soils of the DEM area</b> (SoilGrids or, in "
             "Navarra, the 1:25,000 soil map of IDENA with lab analyses) and <b>Management "
             "from CAP parcels</b> (the parcels declared in Spain, FEGA, plus the ESA WorldCover land cover outside "
             "them) make them from public data, with the matching files for "
             "the Processing tab (estimated values: review them).",
             objetivo=elementos(d, "label_17", "label_2", "cbSoil", "pb_soil", "label_4", "cbColumnSoil", "pb_download_soils", "label_3",
                                "cbMan", "pb_management", "label_5", "cbColumnMan", "pb_management_cap", "label_8",
                                "lineEdit", "label_9",
                                "lineEdit_2"), antes=ir),
        paso("Execution",
             "With <b>Execute TopAGNPS</b> ticked, <b>Execute</b> writes the fields you changed into the CSV control "
             "files and runs TopAGNPS. Then "
             "the Processing tab can use its files, and its layers (cells, reaches, watershed boundary...) can be added "
             "to QGIS with <b>TopAGNPS outputs</b>, next to <b>Execute</b> (also the <b>Outputs</b> button of the QGIS toolbar).",
             objetivo=elementos(d, "label_30", "cbTop", "button_results_pre", "pushButton_6", "pushButton_7"), antes=ir),
    ]


def pasos_processing(p):
    d = p.dlg
    ir = mostrar_pestana(d.tabWidget, d.tab_3)
    def fila(seccion):
        return lambda: (getattr(p, "filas_procesamiento", {}).get(seccion) or {}).get("widget")
    return [
        paso("Processing: AnnAGNPS",
             "Here you prepare the input data of AnnAGNPS and run it.",
             objetivo=pestana(d.tabWidget, d.tab_3), antes=ir),
        paso("How this tab works: CSV input files",
             "AnnAGNPS reads its inputs from <b>CSV files</b>, one per type of data (cells, soils, crops, operations, "
             "climate...), up to 67. The list of files to use is <b>annagnps_master.csv</b>, which the plugin writes in "
             "the Processing_inputs folder when you press <b>Execute</b>. The tab gives you two levels:<br><br>"
             "<b>1. Basic</b>: the cards below, with the files that almost every project needs, and a few simple "
             "values (simulation period, units...) that you type directly.<br><b>2. Advanced</b>: <b>All AnnAGNPS "
             "input files (advanced)</b>, at the bottom, with every file, also the less common ones.<br><br>Both levels "
             "are the same list: a file chosen in one appears in the other. For each file you choose an existing CSV "
             "or create it, and open it as a table to edit its values. Nothing is written until you press "
             "<b>Execute</b>, so you can fill the cards in any order.",
             objetivo=pestana(d.tabWidget, d.tab_3), antes=ir),
        paso("Watershed",
             "The files that describe the watershed: the <b>cells</b> (area, slope, soil and management of each one), the "
             "<b>reaches</b> (length, slope... of each stretch of channel) and, if there are any, the ephemeral gullies, "
             "wetlands and riparian buffers. TopAGNPS creates them in the Preprocessing tab: <b>Use the files created by "
             "TopAGNPS</b> takes them from there, and each one also has its own TopAGNPS box.",
             objetivo=elementos(d, "vl_card_watershed"), antes=ir),
        paso("Each file",
             "Each row is an input file: an icon with its status (hover over it to see if it is ready or what is wrong), "
             "its name, the <b>folder</b> button to choose the file and the <b>table</b> button to see or edit it as a "
             "table, or to create it if there is none. Required files are marked with *.",
             objetivo=fila("Cell Data"), antes=ir),
        paso("Soils and land management",
             "<b>Soils</b>: the properties of each soil and of its layers (texture, organic matter, how fast water "
             "infiltrates...).<br><b>Land management</b>: each <b>management field</b> follows a <b>management "
             "schedule</b>, the list of operations (tillage, planting, fertilizing, harvest...) with their dates, "
             "repeated every rotation. The <b>runoff curve number</b> (CN, from 0 to 100) sets how much of the rain "
             "becomes runoff for each land cover and type of soil: the higher, the more runoff.<br>"
             "The cells refer to the soils and management fields by their IDs. <b>View the schedules as a timeline</b> "
             "draws the operations of each management schedule along the year.",
             objetivo=elementos(d, "vl_card_soils", "vl_card_management"), antes=ir),
        paso("Climate",
             "The <b>climate station</b> (where it is: latitude, elevation...) and its <b>daily climate</b>: one row per "
             "day with the precipitation, the maximum and minimum temperature, the dew point, the sky cover and the "
             "wind. It must cover the whole simulation period. The daily file can also be created from the CSV of a "
             "weather station with the import button of this card. With no station, <b>Download from the internet</b> "
             "creates both files: in Navarre (Spain), with the data measured by a station of Meteo Navarra near the "
             "watershed; anywhere in the world, with the climate of a point (ERA5 reanalysis or NASA POWER), which is model "
             "data, with a daily rain smoother than a rain gauge.",
             objetivo=elementos(d, "vl_card_climate"), antes=ir),
        paso("Simulation",
             "The simulation period, the units of the results, the name of the watershed and the output options. They "
             "are written to their files when you press <b>Execute</b>.",
             objetivo=elementos(d, "vl_card_simulation"), antes=ir),
        paso("Other files and the advanced level",
             "<b>All AnnAGNPS input files (advanced)</b> opens the full list of the CSV files AnnAGNPS can read, grouped "
             "like annagnps_master.csv (Watershed, General, Climate, Simulation). Use it for the files that are not in "
             "the cards: feedlots, ponds, impoundments, point sources, classic gullies, geology, calibration data, the "
             "detailed output options...<br><br><b>Start from "
             "example</b> fills the files not set yet with those of the example watershed, and <b>Import master "
             "file</b> takes all the files listed in the annagnps_master.csv of an existing AnnAGNPS project.",
             objetivo=elementos(d, "vl_card_other"), antes=ir),
        paso("Execution",
             "<b>Check inputs</b> reviews the files before running. With <b>Execute AnnAGNPS</b> ticked, <b>Execute</b> "
             "writes the values typed in the cards into their CSV files, writes annagnps_master.csv with the list of "
             "files and runs AnnAGNPS (after TopAGNPS, if <b>Execute TopAGNPS</b> is ticked in Preprocessing).",
             objetivo=elementos(d, "vl_card_execution"), antes=ir),
        paso("Results",
             "When AnnAGNPS finishes, <b>AnnAGNPS outputs</b> (here, or in the message shown at the end) opens the maps and "
             "graphs of runoff, erosion and nutrients. The <b>Outputs</b> button of the QGIS toolbar opens them too, "
             "without opening this window.",
             objetivo=elementos(d, "button_results_proc"), antes=ir),
    ]


def pasos_sensitivity(p):
    d = p.dlg
    ir = mostrar_pestana(d.tabWidget, d.tab_4)
    return [
        paso("Sensitivity and uncertainty analysis",
             "How much the results change when the input parameters change. A <b>parameter</b> is any value of the "
             "input files: a curve number, a property of a soil, a coefficient... Knowing which ones matter most tells "
             "you which to measure carefully and which to calibrate.<br><br>These analyses work on <b>saved "
             "projects</b> (About > Save project) and run AnnAGNPS many times, in parallel on the cores of the computer.",
             objetivo=pestana(d.tabWidget, d.tab_4), antes=ir),
        paso("Global analysis (Sobol or Morris)",
             "Varies all the chosen parameters at once, at random within the ranges you give, and ranks them by their "
             "influence on each output. <b>Sobol</b> measures how much of the variation of an output comes from each "
             "parameter, alone and combined with the others (more runs). <b>Morris</b> is a quicker screening that "
             "separates the influential parameters from the negligible ones. It also shows the <b>uncertainty</b> of "
             "the outputs: the range of results they can take with those parameter ranges. The second button opens "
             "the graphs of its results.",
             objetivo=elementos(d, "label_21", "sensitivity", "label_35", "results_sensitivity"), antes=ir),
        paso("One-at-a-time analysis",
             "Varies one parameter at a time, in steps between a minimum and a maximum, keeping the others at their "
             "project values, to see how each output responds to it. Simple and easy to read, but it does not show how "
             "parameters act together. The second button opens its graphs.",
             objetivo=elementos(d, "label_oat_1", "oat", "label_oat_2", "results_oat"), antes=ir),
    ]


def pasos_calibration(p):
    d = p.dlg
    ir = mostrar_pestana(d.tabWidget, d.tab_5)
    return [
        paso("Calibration",
             "<b>Calibrating</b> is adjusting the parameter values of a saved project until its results match measured "
             "data, for example the runoff measured at the outlet. A calibrated model can then be trusted more to "
             "compare scenarios.",
             objetivo=pestana(d.tabWidget, d.tab_5), antes=ir),
        paso("Perform calibration",
             "Choose the parameters to calibrate with their ranges, the output and your observed data. An optimizer "
             "runs AnnAGNPS round after round, each time with values chosen from what the previous runs taught it "
             "(Bayesian optimization), and keeps the values with the best fit. The fit is measured with a metric: "
             "<b>NSE</b> or <b>KGE</b> (1 is a perfect fit) or <b>RMSE</b> or <b>PBIAS</b> (0 is a perfect fit).",
             objetivo=elementos(d, "label_39", "calibration"), antes=ir),
        paso("Calibration results",
             "Compares the simulated and observed data of a calibration, in a graph of one against the other and along "
             "time, and tests statistically whether the fit is good enough.",
             objetivo=elementos(d, "label_40", "calibration_results"), antes=ir),
        paso("Identifiability analysis",
             "A parameter is <b>identifiable</b> when changing it clearly changes the fit to your observed data. If it "
             "doesn't, many values fit equally well and calibrating it is pointless. This analysis shows which "
             "parameters are identifiable, so run it before calibrating to choose them.",
             objetivo=elementos(d, "label_41", "identifiability"), antes=ir),
        paso("Identifiability results",
             "Opens the results of an identifiability analysis: how much each parameter changes the fit, from the most "
             "to the least identifiable. Without a file chosen, the latest analysis of the open project is shown.",
             objetivo=elementos(d, "label_identifiability_results", "identifiability_results"), antes=ir),
    ]


def pasos_scenario(p):
    d = p.dlg
    ir = mostrar_pestana(d.tabWidget, d.tab_6)
    return [
        paso("Scenario analysis",
             "A <b>scenario</b> is a saved project that represents one possible situation of the watershed, for example "
             "the current management against no-till or against grassed waterways. This tab compares their results.",
             objetivo=pestana(d.tabWidget, d.tab_6), antes=ir),
        paso("Compare scenarios",
             "Opens a window that plots an output of several saved projects together, daily, monthly or annually, "
             "optionally with observed data. It also has an ephemeral gully analysis, which compares the projects using "
             "only the ephemeral gully erosion.",
             objetivo=elementos(d, "label_45", "scenario"), antes=ir),
    ]


PASOS_PESTANAS = {"tab": pasos_about, "tab_2": pasos_preprocessing, "tab_3": pasos_processing,
                  "tab_4": pasos_sensitivity, "tab_5": pasos_calibration, "tab_6": pasos_scenario}


def pasos_completa(p):
    """La visita completa (About): introducción, About y cada pestaña"""
    final = paso("That's all",
                 "Every tab and window has its own <b>Tour</b> button, and hovering over a field shows what it is. A good "
                 "start: <b>About > Start from example</b> and then <b>Execute</b> in the Processing tab.",
                 antes=mostrar_pestana(p.dlg.tabWidget, p.dlg.tab))
    pasos = pasos_introduccion(p)
    for funcion in (pasos_about, pasos_preprocessing, pasos_processing, pasos_sensitivity, pasos_calibration,
                    pasos_scenario):
        pasos += funcion(p)
    return pasos + [final]


#---------------------------------------------------------------------------------------------------- otras ventanas
def pasos_inputs(p):
    d = p.inputs
    def tab(i):
        return lambda: d.pestanas_inputs.setCurrentIndex(i) if hasattr(d, "pestanas_inputs") else None
    return [
        paso("AnnAGNPS input files",
             "All the input files of AnnAGNPS by section, also the less common ones (the cards of the Processing tab "
             "show the usual ones; both are always in sync)."),
        paso("Tools",
             "Import the files listed in an existing <b>master file</b> (annagnps_master.csv), <b>check</b> that every "
             "path exists, see the <b>documentation</b> of the columns of each file and open the official input "
             "specifications (PDF).",
             objetivo=elementos(d, "pb_master", "path", "pb_doc", "pushButton")),
        paso("Sections",
             "The files are grouped as in AnnAGNPS: Watershed, General (soils, management, crops...), Climate and "
             "Simulation.",
             objetivo=lambda: d.pestanas_inputs.tabBar() if hasattr(d, "pestanas_inputs") else None, antes=tab(0)),
        paso("Folder of the section",
             "The folder where the files of this section are. <b>Change</b> chooses another one; <b>Clear selection</b> "
             "empties all the files of the section.",
             objetivo=elementos(d, "label_25", "l_1", "change_w", "clear_w"), antes=tab(0)),
        paso("A file",
             "Each row is a file: its name and three buttons, to <b>choose</b> the file, to <b>create</b> a new CSV file "
             "with its columns and to <b>see or edit</b> it as a table. Required files are marked with *.",
             objetivo=elementos(d, "label_2", ENTRADA_POR_SECCION["Cell Data"].linea), antes=tab(0)),
        paso("TopAGNPS boxes",
             "Ticked, the file is the one created by TopAGNPS in the Preprocessing tab (cells, reaches, gullies, "
             "riparian buffers and wetlands).",
             objetivo=elementos(d, "checkBox", "nota_topagnps_inputs"), antes=tab(0)),
    ]


def pasos_output(p):
    d = p.output
    ann = lambda: d.tabWidget.setCurrentWidget(d.tab_4)
    return [
        paso("Results of the project",
             "Maps and graphs of the results of AnnAGNPS and the layers created by TopAGNPS.", antes=ann),
        paso("AnnAGNPS and TopAGNPS outputs", "The two kinds of results, one per tab.",
             objetivo=lambda: d.tabWidget.tabBar(), antes=ann),
        paso("Results folder",
             "The Processing_outputs folder of the project is used by default; choose another one with the search "
             "button, or open it in the file explorer. Below it, what is missing or the next thing to do.",
             objetivo=elementos(d, "tarjeta_carpeta_salidas"), antes=ann),
        paso("What to look at",
             "<b>Overview</b> sums up the whole watershed; below, runoff, each source of sediment and the nutrients.",
             objetivo=elementos(d, "menu_resultados"), antes=ann),
        paso("Watershed overview",
             "The average annual results of the simulation: precipitation, runoff, erosion and sediment, nitrogen, "
             "phosphorus and organic carbon at the outlet. Click on a figure to see the details of that result.",
             objetivo=lambda: [p.contenido_resumen_salidas], antes=lambda: (ann(), p.mostrar_resumen_salidas())),
        paso("Map of the cells",
             "Adds to the QGIS map a layer of the cells with all their average annual results, coloured by the "
             "variable you choose. <b>Critical cells</b>, below, are the ones that yield most sediment per hectare.",
             objetivo=lambda: [p.combo_mapa_resumen, p.boton_mapa_resumen], antes=lambda: (ann(), p.mostrar_resumen_salidas())),
        paso("Filters",
             "In each result, limit it to one cell and to a period of dates (choose them in the calendars); "
             "<b>Whole period</b> resets them.",
             objetivo=elementos(d, "run_cell", "fecha_inicio_salida", "fecha_fin_salida", "filter_run"),
             antes=lambda: (ann(), d.pushButton_6.click())),
        paso("Key figures",
             "The total of the period, the average per year and the highest and lowest years, for the chosen cell and dates.",
             objetivo=lambda: list(p.cifras_detalle.values()), antes=ann),
        paso("Graphs",
             "The evolution, the values by month, year and season and the ten highest days, drawn here. "
             "<b>Open in window</b> opens the graph in its own window and <b>Save image</b> saves it. "
             "<b>Show on map</b> adds the result of each cell to the QGIS map.",
             objetivo=lambda: [p.contenedor_grafico_salida.parentWidget(), d.spatial_run], antes=ann),
        paso("TopAGNPS outputs",
             "Adds to QGIS the layers created by TopAGNPS, grouped in Watershed, Terrain and Erosion and flow paths. Each "
             "row says what the layer is; <b>Raster</b> and <b>Vector</b> add it in that format. "
             "A button is greyed out when its file is not in the chosen folder.",
             objetivo=elementos(d, "frame"), antes=lambda: d.tabWidget.setCurrentWidget(d.tab)),
        paso("Main layers",
             "<b>Add main layers</b> adds the watershed boundary, the cells and the reaches at once.",
             objetivo=elementos(d, "button_main_layers", "label_topagnps_status"),
             antes=lambda: d.tabWidget.setCurrentWidget(d.tab)),
    ]


def pasos_parametros(d, combo_proyecto, intro, rango, salida, ejecucion):
    """Pasos comunes de las ventanas de análisis (sensibilidad, one-at-a-time, calibración, identificabilidad)"""
    return [
        paso(intro[0], intro[1]),
        paso("Project and results file",
             "The saved project to analyse (About > Save project) and the name of the CSV file where the results are "
             "saved.",
             objetivo=elementos(d, combo_proyecto, "file_save", "label_7", "label_11", "label_12", "label_project",
                                "label_file_save")),
        paso("Find a parameter",
             "A parameter is a column of an input file of AnnAGNPS. Type part of its name, or browse by group: "
             "<b>Spatial</b> (values of cells and reaches), Watershed, General (soils, management, crops...), Climate "
             "and Simulation. Click on a parameter to choose it: then hovering over the <b>Parameter</b> field explains "
             "what it is, and Minimum/Maximum show its units and valid range in grey.",
             objetivo=elementos(d, "label", "search", "Spatial", "Watershed", "General", "Climate", "Simulation")),
        paso("Its range", rango + " <b>Row</b> is the row of the file the parameter is in, for files with several "
             "rows (0 = first row). For <b>Curve Number Shift</b> (a value added to the curve numbers of one row of "
             "the curve number file), the row is chosen from a list with the curve numbers of the project.",
             objetivo=elementos(d, "frame_4")),
        paso("Chosen parameters",
             "The parameters added so far. The list is kept for the selected project and restored the next time. "
             "<b>Save</b> and <b>Load</b> keep named sets of parameters as .json files (a .json file can also be dropped "
             "on the table), and the red button empties the table.",
             objetivo=lambda: d.table.parentWidget() if d.table.parentWidget() is not d.frame else d.table),
        paso("Studied output", salida, objetivo=elementos(d, "frame_5")),
        paso("Run", ejecucion, objetivo=elementos(d, "frame_8")),
    ]


def pasos_sensitivity_dialog(p):
    return pasos_parametros(
        p.sensitivity_dialog, "project_sensitivity",
        ("Sensitivity analysis",
         "Set up a global sensitivity and uncertainty analysis of a saved project: AnnAGNPS is run many times with "
         "random values of the chosen parameters, to see which ones change the results most."),
        "The <b>minimum</b> and <b>maximum</b> of the values to try and their <b>distribution</b>, that is, how the "
        "values are drawn: <b>Uniform</b>, every value between the limits equally likely; <b>Triangular</b> or "
        "<b>Normal</b>, values near a central one more likely; the logarithmic ones, for parameters that span several "
        "orders of magnitude. If unsure, use Uniform. <b>Add</b> puts the parameter in the list below.",
        "The outputs of AnnAGNPS whose sensitivity is computed.",
        "<b>Sobol</b> tells how much of the variation of each output comes from each parameter, alone and combined "
        "with others; it needs more runs. <b>Morris</b> is a quicker screening that ranks the parameters by their "
        "influence. <b>M</b> is the size of the sample (Sobol) or the number of trajectories (Morris): larger is more "
        "reliable but slower. <b>Samples</b> shows how many AnnAGNPS runs that means. <b>Accept</b> starts the "
        "analysis.")


def pasos_oat_dialog(p):
    return pasos_parametros(
        p.oat_dialog, "project_oat",
        ("One-at-a-time analysis", "Set up an analysis that varies one parameter at a time in a saved project."),
        "Its <b>current value</b> in the project, and the <b>minimum</b>, <b>maximum</b> and <b>step</b> of the values to "
        "try: for example 60, 90 and 10 try 60, 70, 80 and 90. <b>Add</b> puts it in the list.",
        "The outputs of AnnAGNPS to compare.",
        "The total number of AnnAGNPS runs (one baseline run plus one per value of each parameter). <b>Accept</b> starts "
        "the analysis.")


def pasos_calibration_dialog(p):
    return pasos_parametros(
        p.dlg_calibration, "project_calibration",
        ("Calibration",
         "Set up the calibration of a saved project: the plugin searches the values of the chosen parameters that make "
         "the results of AnnAGNPS closest to your observed data."),
        "The <b>minimum</b> and <b>maximum</b> values the optimizer can try: realistic limits for the parameter. "
        "<b>Add</b> puts it in the list. For <b>Ephemeral Gully Width Equation</b>, tick instead the formulas for the "
        "width of the gullies that the calibration can choose from.",
        "The output of AnnAGNPS compared with the observed data, and <b>Observed data</b>, the CSV file with your "
        "measurements, its time step and the part of the data kept to test the result.",
        "The <b>objective metric</b> that measures the fit:<br>- <b>NSE</b>: 1 = perfect; below 0, worse than just "
        "using the average of the observations.<br>- <b>KGE</b>: 1 = perfect; combines correlation, bias and "
        "variability.<br>- <b>RMSE</b>: typical error, in the units of the output; 0 = perfect.<br>- <b>PBIAS</b>: "
        "% that the model over- or underestimates; 0 = perfect.<br><b>Maximum iteration</b> is the number of AnnAGNPS "
        "runs, and the "
        "<b>tolerance</b> stops earlier if the best fit improves less than it for 3 rounds. <b>Save calibrated "
        "project</b> creates a new project with the best values. <b>Run</b> starts.")


def pasos_identifiability_dialog(p):
    return pasos_parametros(
        p.dlg_identifiability, "project_identifiability",
        ("Identifiability analysis",
         "Which parameters can be determined with your observed data: those whose changes clearly change the fit. The "
         "others can take many values with the same fit, so it is not worth calibrating them."),
        "The <b>minimum</b> and <b>maximum</b> of the values to try and their <b>distribution</b>, how the values are "
        "drawn (<b>Uniform</b>: every value equally likely; if unsure, use it). <b>Add</b> puts it in the list.",
        "The output of AnnAGNPS compared with the observed data, and <b>Observed data</b>, the CSV file with your "
        "measurements.",
        "The <b>metric</b> of the fit (NSE, KGE, RMSE or PBIAS, as in the calibration), the <b>method</b> (Sobol, "
        "Morris or FAST, three ways of computing the influence of each parameter on the fit; Morris needs the fewest "
        "runs) and the size of the sample, with the number of AnnAGNPS runs it means. <b>Run</b> starts the analysis.")


def pasos_observed(p):
    d = p.dlg_calibration_inputs
    return [
        paso("Observed data", "The measurements to compare with the results of AnnAGNPS."),
        paso("File", "A CSV file whose first column is the date and the second one the observed value.",
             objetivo=elementos(d, "label", "lineEdit", "browse")),
        paso("Time step", "Whether the values are daily, monthly or annual.",
             objetivo=elementos(d, "label_2", "daily", "monthly", "annual")),
        paso("Test period",
             "Only for the calibration. Part of the data (the last 30 % unless you change it) is kept aside: the "
             "optimizer doesn't use it, and at the end the fit is also measured there. If it is much worse than in the "
             "calibration period, the calibrated values only work for the data they were adjusted to.",
             objetivo=elementos(d, "panel_test")),
        paso("Preview", "A graph of the observed data, to check that it was read correctly, with the test period shaded.",
             objetivo=elementos(d, "frame")),
    ]


def pasos_results_sensitivity(p):
    d = p.dlg_results_sensitivity
    return [
        paso("Sensitivity analysis results", "The graphs of a global sensitivity and uncertainty analysis."),
        paso("Results files", "The CSV files of the Morris and Sobol analyses (in the Sensitivity_analysis folder).",
             objetivo=elementos(d, "label_results_files_title", "label_128", "csv_results_morris", "browse", "label_129",
                                "csv_results_2", "browse_2")),
        paso("Output", "The output of AnnAGNPS whose results are shown.", objetivo=elementos(d, "frame_18")),
        paso("Method and graph",
             "Morris or Sobol, and the <b>sensitivity</b> of each parameter or the <b>uncertainty</b> of the output. "
             "How to read them:<br>- <b>Morris</b>: one point per parameter. Further right (μ*), more influence on the "
             "output; higher up (σ), its effect depends more on the other parameters or is not linear.<br>"
             "- <b>Sobol</b>: bars per parameter. <b>S1</b> is the share of the variation of the output due to the "
             "parameter alone; <b>ST</b>, including its combinations with others. Near 0: the parameter hardly matters."
             "<br>- <b>Uncertainty</b>: a histogram of the values the output took in all the runs, and their "
             "cumulative frequency: how wide the range of possible results is.",
             objetivo=elementos(d, "frame_26")),
        paso("Graph", "The graph, which can be saved as an image with <b>Print Plot</b>.",
             objetivo=elementos(d, "frame_64", "print_graph_sensitivity")),
    ]


def pasos_results_oat(p):
    d = p.dlg_results_oat
    return [
        paso("One-at-a-time results", "How each output responds to each swept parameter."),
        paso("Results file", "The CSV file of the analysis (in the OAT_analysis folder).",
             objetivo=elementos(d, "label_results_files_title", "csv_results", "browse")),
        paso("Swept parameter", "The parameter whose values are on the horizontal axis. A steep line means the output "
             "is very sensitive to it; a flat one, that it hardly matters.",
             objetivo=elementos(d, "label_parameter_title", "combo_oat_parameter")),
        paso("Output", "The output of AnnAGNPS on the vertical axis.", objetivo=elementos(d, "frame_18")),
        paso("Graph", "The graph, which can be saved as an image with <b>Print Plot</b>.",
             objetivo=elementos(d, "frame_64", "print_graph")),
    ]


def pasos_results_identifiability(p):
    d = p.dlg_results_identifiability
    return [
        paso("Identifiability results", "Which parameters can be determined with the observed data."),
        paso("Results file", "The CSV file of the analysis (in the Identifiability_analysis folder).",
             objetivo=elementos(d, "label", "results", "browse")),
        paso("Indices", "The sensitivity index of each parameter on the fit to the observed data: the higher, the "
             "more the fit depends on it, so the better your data can tell its right value. Parameters with an index "
             "near 0 are not identifiable: leave them out of the calibration.",
             objetivo=elementos(d, "label_indices_title", "table_results")),
        paso("Runs", "The parameter values and the fit of each AnnAGNPS run.",
             objetivo=elementos(d, "label_executions_title", "table_executions")),
        paso("Graph", "The graph, which can be saved as an image with <b>Print Plot</b>.",
             objetivo=elementos(d, "frame", "print_graph")),
    ]


def pasos_calibration_results(p):
    d = p.dlg_calibration_results
    return [
        paso("Calibration results", "How well the calibrated project reproduces the observed data."),
        paso("Results file", "The CSV file of the calibration (in the Calibration folder).",
             objetivo=elementos(d, "results", "browse")),
        paso("Graph type",
             "<b>1:1 graph</b>: simulated against observed, one point per date; the closer the points are to the "
             "diagonal, the better the fit. <b>Graph fit</b>: both series along time. If part of the data was kept as "
             "test period, both graphs tell it apart. <b>Hypothesis testing</b> checks "
             "whether the fit is good enough statistically.",
             objetivo=elementos(d, "frame_4")),
        paso("Graph", "The graph, which can be saved as an image with <b>Print Plot</b>.",
             objetivo=elementos(d, "frame", "print_graph")),
    ]


def pasos_fiteval(p):
    d = p.dlg_fiteval_calibration
    return [
        paso("Hypothesis testing", "Whether the fit between simulated and observed data is statistically acceptable. If the "
             "calibration kept a test period, it is done with it, as the calibration did not use it; <b>Period</b> "
             "changes to the calibration period or to both."),
        paso("Goodness of fit", "The metrics of the fit: <b>NSE</b> (1 = perfect; below 0, worse than the average of "
             "the observations) and <b>RMSE</b> (typical error, in the units of the output; 0 = perfect).",
             objetivo=elementos(d, "frame_3")),
        paso("Threshold",
             "The NSE you consider acceptable (0.65 is a usual choice). The NSE is recomputed many times resampling "
             "your dates at random (bootstrapping), which shows how much it could change with other data. The "
             "<b>p-value</b> is the share of those NSE values that fall below the threshold. Below 0.05, you can accept, "
             "with 95% confidence, that the NSE is above the threshold, so the fit is acceptable; the window says it in "
             "words below.",
             objetivo=elementos(d, "frame_4")),
        paso("Graph", "The histogram of the resampled NSE values and their cumulative probability, with the threshold "
             "as a line. It can be saved as an image with <b>Print Plot</b>.",
             objetivo=elementos(d, "frame", "print_graph")),
    ]


def pasos_scenario_dialog(p):
    d = p.dlg_scenario_analysis
    return [
        paso("Scenario analysis",
             "Each saved project is a scenario: the same watershed with another management, conservation practice, "
             "crop or climate. Here you compare their effect on runoff, erosion and nutrient losses."),
        paso("Scenarios",
             "Tick the saved projects to compare; each one keeps its color. <b>no results</b> marks a project run "
             "without the output of the chosen variable: the <b>Run</b> button runs AnnAGNPS again for the ticked "
             "ones. The <b>baseline</b> (usually the current management) is the reference of every change in %.",
             objetivo=elementos(d, "tarjeta_esc_escenarios")),
        paso("Variable",
             "What to compare at the outlet: streamflow, erosion, nitrogen, phosphorus, organic carbon or pesticide, "
             "as a total or <b>per hectare</b> (the usual way of reporting diffuse pollution).",
             objetivo=elementos(d, "tarjeta_esc_variable")),
        paso("Period and time step",
             "The dates compared (type them to look at a shorter period; <b>Whole period</b> goes back) and whether the "
             "time series is daily or monthly/annual sums.",
             objetivo=elementos(d, "tarjeta_esc_periodo")),
        paso("Observed data", "Optionally, a CSV file (date, value) with measurements at the outlet, drawn as dots in "
             "the time series.", objetivo=elementos(d, "tarjeta_esc_observados")),
        paso("Key figures",
             "The average annual value of each ticked scenario and its change with respect to the baseline: green when "
             "it goes down, red when it goes up.", objetivo=elementos(d, "area_kpi_escenarios")),
        paso("Views",
             "Time series, cumulative, annual average, by year, seasonality, exceedance (the big events), <b>all "
             "variables</b> (a heat map of the change of every output) and a table. Each view says below what it "
             "shows; <b>Print Plot</b> saves the image and <b>Export CSV</b> its data.",
             objetivo=elementos(d, "barra_vistas_escenarios", "tarjeta_esc_grafico")),
        paso("Information and ephemeral gullies",
             "More information about this window, and the <b>ephemeral gully analysis</b>, which compares the projects "
             "using only the ephemeral gully erosion.",
             objetivo=elementos(d, "button_info", "button_ephemeral_gully")),
    ]


def pasos_gully_dialog(p):
    d = p.dlg_ephemeral_gully_analysis
    return [
        paso("Ephemeral gully analysis", "Compares saved projects using only the ephemeral gully erosion."),
        paso("Projects", "Tick the saved projects to compare; the graph is drawn as you tick them.",
             objetivo=elementos(d, "frame")),
        paso("Output",
             "What to plot: time series (erosion, length, width, number of gullies...); how <b>concentrated</b> the "
             "erosion is (whether a few days or a few gullies cause most of it); the new gullies of each period; the "
             "<b>longitudinal profile</b> of one gully (its width or depth from its mouth to its head); or the erosion "
             "of each storm against its <b>peak discharge</b> (the highest flow of the storm). The profile works on one "
             "reference project: choose it, the gully, the date and whether to draw the width or the depth.",
             objetivo=elementos(d, "label_outputs_title", "scrollArea_outputs", "frame_profile_picker")),
        paso("Observed data", "Optionally, a CSV file (date, value) with measured data for the time series outputs, "
             "drawn as dots with the results.",
             objetivo=elementos(d, "label_observed_title", "label_observed_hint", "observed_path", "browse_observed",
                                "clear_observed")),
        paso("Period and time step",
             "The dates shown (type them to zoom) and whether the values are daily, monthly or annual (time series and "
             "new gullies). <b>Execute</b> is only needed for a project that was not run with ephemeral gully erosion: "
             "it runs AnnAGNPS again for it.",
             objetivo=elementos(d, "frame_4")),
        paso("Graph", "The graph, which can be saved as an image with <b>Print Plot</b>.",
             objetivo=elementos(d, "frame_3")),
        paso("How to use it", "A longer explanation of every output of this window.",
             objetivo=elementos(d, "button_info")),
    ]


#Botón de visita junto al título de cada sección de Preprocessing y de cada tarjeta de Processing: título (objectName)
#-> (pestaña, título del paso de la visita de esa pestaña en el que empieza)
SECCIONES_VISITA = {
    #Preprocessing
    "label_watershed": ("tab_2", "Watershed delineation"),
    "label_vegetation": ("tab_2", "Riparian buffers (optional)"),
    "label_peg": ("tab_2", "Ephemeral gullies (optional)"),
    "label_29": ("tab_2", "Advanced level: the control files"),
    "label_17": ("tab_2", "Soil type and management"),
    "label_30": ("tab_2", "Execution"),
    #Processing
    "label_titulo_watershed": ("tab_3", "Watershed"),
    "label_titulo_soils": ("tab_3", "Soils and land management"),
    "label_titulo_management": ("tab_3", "Soils and land management"),
    "label_titulo_climate": ("tab_3", "Climate"),
    "label_titulo_simulation": ("tab_3", "Simulation"),
    "label_titulo_other": ("tab_3", "Other files and the advanced level"),
    "label_titulo_execution": ("tab_3", "Execution"),
}


def indice_paso(pasos, titulo):
    """Posición del paso con ese título (0 si no está)"""
    return next((i for i, x in enumerate(pasos) if x.titulo == titulo), 0)


#Lo mismo en las otras ventanas: atributo del plugin (como en VENTANAS_VISITA) -> {título de la sección (objectName):
#título del paso de su visita}. Los títulos que no existan en una ventana se saltan
_ANALISIS = {"label_7": "Project and results file", "label_12": "Project and results file",
             "label_project": "Project and results file", "label": "Find a parameter", "label_10": "Its range",
             "label_parameters_title": "Chosen parameters", "label_14": "Studied output", "label_13": "Run"}
SECCIONES_VENTANAS = {
    "sensitivity_dialog": _ANALISIS,
    "oat_dialog": _ANALISIS,
    "dlg_calibration": _ANALISIS,
    "dlg_identifiability": _ANALISIS,
    "dlg_results_sensitivity": {"label_results_files_title": "Results files", "label_71": "Output",
                                "label_70": "Method and graph"},
    "dlg_results_oat": {"label_results_files_title": "Results file", "label_parameter_title": "Swept parameter",
                        "label_71": "Output"},
    "dlg_results_identifiability": {"label": "Results file", "label_indices_title": "Indices",
                                    "label_executions_title": "Runs"},
    "dlg_scenario_analysis": {"titulo_tarjeta_esc_escenarios": "Scenarios", "titulo_tarjeta_esc_variable": "Variable",
                              "titulo_tarjeta_esc_periodo": "Period and time step",
                              "titulo_tarjeta_esc_observados": "Observed data"},
    "dlg_ephemeral_gully_analysis": {"label_projects_title": "Projects", "label_outputs_title": "Output",
                                     "label_observed_title": "Observed data",
                                     "label_dates_title": "Period and time step", "label_graph_title": "Graph"},
}
