# Análisis de la entrada de datos del procesamiento (AnnAGNPS)

Fecha: 17/11/2026 · Alcance: **solo la entrada de datos de la pestaña *Processing*** (diálogo *AnnAGNPS Inputs*,
editor de tablas y preparación de la ejecución de AnnAGNPS). Este documento es un análisis y una propuesta: **no se ha
modificado código**.

Fuentes revisadas:

- `qannagnps.py`: `initGui` (cableado del diálogo de inputs, líneas ~1260-1530), `add_master`, `search_document`,
  `open_file`, `path_exist`, `delete_lines`, `change_directory_input`, `files_directory`, `table_inputs`,
  `create_file_table`, `REFERENCIAS_TABLAS` y funciones asociadas, `ayuda_tabla_columnas`, `ejecuciones`,
  `ejecucion_completa` (bloque *EJECUCIÓN DE ANNAGNPS*), `create_folder_processing_and_move_files`,
  `secondary_climate_station_ids`, `ephemeral_gully_file`, `file_input`, `errores_annagnps`, `ejecutar_modelo`,
  `save_project` / `load_project` (solo la parte de inputs).
- `ui/annagnps_inputs.ui`, `ui/table_inputs.ui`, `ui/dialog_base.ui` (pestaña *Processing*).
- `Documentation/Input_Specifications.pdf` (v5.51, 04/12/2019), `Documentation/input_columns_help.json` y
  `Documentation/generar_ayuda_columnas.py`.
- Un proyecto guardado real (`~/QAnnAGNPS_Projects/Pitillas`) para ver CSV reales.

> Nota: el `README.md` y `help/source` no contienen documentación del procesamiento (el README es una frase y
> `help/` es la plantilla de Sphinx vacía). La única documentación funcional es el manual de AnnAGNPS
> (`Input_Specifications.pdf`) y los textos de ayuda dentro del propio plugin (*Getting Started*, tooltips).

---

## 1. Resumen de la situación actual

- La pestaña *Processing* tiene solo dos controles: el botón **Set AnnAGNPS Input Files** (`pb_ann`), que abre el
  diálogo *AnnAGNPS Inputs*, y la casilla **Execute AnnAGNPS** (`cbAnn`) con **OK** (`pushButton_4`).
- El diálogo *AnnAGNPS Inputs* es un formulario de **67 huecos de fichero CSV** repartidos en 4 pestañas
  (Watershed 21, General 23, Climate 5, Simulation 18), más una carpeta base por pestaña (*Files directory*).
  Cada hueco es un `QLineEdit` de texto libre con tres botones: buscar fichero, abrir/crear CSV (en Excel) y
  editar en tabla.
- 11 huecos están marcados con `*` (*Required by AnnAGNPS*). Cinco huecos (Cell, Ephemeral Gully, Reach,
  Riparian Buffer, Wetland) pueden marcarse como *Provided by TopAGNPS* y entonces se toman de
  `Preprocessing_outputs`.
- Atajos existentes: **Import from master file** (rellena todo desde un `annagnps_master.csv`), **Check paths**
  (resalta en verde/rojo si existe la ruta) y un **editor de tablas** con ayuda por columna (sacada del PDF),
  filtros, deshacer, gráfico para clima diario y calendario de manejo, y una única comprobación de IDs cruzados
  (`Mgmt_Schd_ID` entre *Management Field* y *Management Schedule*).
- Al ejecutar, el plugin **copia** cada CSV a `Processing_inputs/{watershed,general,climate,simulation}`, escribe
  `annagnps_master.csv` y lanza `AnnAGNPS_v6.00...exe`. **No hay validación del contenido antes de ejecutar**,
  salvo la comprobación de climas secundarios. Los errores de datos aparecen cuando AnnAGNPS ya ha fallado
  (`AnnAGNPS_LOG_Error.csv`), y solo se muestra el primero.

En resumen: la herramienta permite hacerlo todo, pero exige conocer de antemano qué ficheros hacen falta, qué
columnas llevan, en qué unidades y cómo se relacionan los IDs entre ellos. El usuario se entera de casi todos los
errores después de ejecutar.

---

## 2. Inventario de CSV de entrada del procesamiento

### 2.1 Aspectos comunes a todos los CSV

| Aspecto | Situación actual |
|---|---|
| **Quién lee el contenido** | El ejecutable AnnAGNPS (vía `annagnps_master.csv`). El plugin solo **copia** los ficheros (`create_folder_processing_and_move_files`, `copiar_input`). Excepciones en las que el plugin sí lee contenido: ver columna *Lectura por el plugin*. |
| **Formato** | CSV con coma, primera fila de cabecera con los nombres exactos de columna (lista `*_col` en `initGui`, ~líneas 1380-1450). |
| **Unidades** | Casi todos los ficheros tienen una columna `Input_Units_Code` **por fila** (0 = inglesas, 1 = SI; en blanco = 0). `annaid.csv` fija `Input_Units`/`Output_Units` globales. Los rangos en cada sistema están en el PDF y en `input_columns_help.json` (`{inglés} [SI]`). |
| **Codificación** | Lectura con detección (`obtener_codificacion`, chardet o heurística). Los ficheros **nuevos** del editor de tablas se escriben sin `encoding` (ANSI de Windows). `annagnps_master.csv` se escribe en UTF-8 y el resto del plugin lo lee como ISO-8859-1. |
| **Ubicación** | Nombre relativo a la carpeta *Files directory* de su pestaña (`l_1`, `l_23`, `l_47`, `l_53`) o ruta absoluta. La carpeta por defecto es el **directorio de trabajo** (`dlg.project`), no la carpeta del proyecto (`files_directory`). |
| **Validación común hoy** | (a) *Check paths*: existencia de la ruta, a petición, con borde verde/rojo. (b) Al ejecutar: si la copia falla, mensaje con origen, destino y motivo. (c) Nada más: ni cabeceras, ni tipos, ni rangos, ni unidades, ni IDs. |
| **Origen por defecto** | Si se pulsa "crear" con el hueco vacío, se crea `<Files directory>/<nombre por defecto>` **solo con la cabecera** y se abre en Excel (`open_file`) o en el editor de tablas vacío. |

Leyenda de la columna *Obligatorio*: **UI** = lo que marca la interfaz con `*`; **Manual** = tabla *Data Section
Requirements* de `Input_Specifications.pdf` (pág. 5-6). *Dep.* = opcional pero obligatorio si otro fichero hace
referencia a sus IDs.

Leyenda de *Origen*: **U** = lo rellena el usuario; **T** = puede venir de TopAGNPS/AgBuf/AgWet (preprocesamiento);
**C** = columnas que el preprocesamiento rellena a partir de capas QGIS; **D** = el plugin no aporta valores por
defecto (AnnAGNPS aplica sus propios valores por defecto a campos en blanco).

### 2.2 Watershed (carpeta `l_1`, 21 huecos)

| # | Data Section ID (master) | Nombre por defecto | Para qué sirve | Col. | Columnas clave / IDs | Oblig. UI / Manual | Origen | Lectura por el plugin / validación extra |
|---|---|---|---|---|---|---|---|---|
| 1 | Aquaculture Pond Data | `aqua_pond.csv` | Estanques de acuicultura | 13 | `Pond_ID`, `Cell_ID`→Cell, `Mgmt_Schd_ID`→Aquac. Schedule | No / Opcional | U | — |
| 2 | Cell Data | `AnnAGNPS_Cell_Data_Section.csv` | Celdas de la cuenca (área, pendiente, suelo, manejo, tramo receptor, factores) | 34 | `Cell_ID`, `Soil_ID`→Soil, `Mgmt_Field_ID`→Management Field, `Reach_ID`→Reach, `Geology_ID`, `Hydraulic_Geom_ID`, `RCN_Calib_ID`, `Secondary_Climate_File_ID` | **Sí / Sí** | **T + C** (TopAGNPS genera geometría; `Soil_ID` y `Mgmt_Field_ID` salen de las capas de suelo/manejo o de los valores únicos del preprocesamiento) | Lee `Secondary_Climate_File_ID` y comprueba que existen `climate_station_{id}.csv` y `climate_daily_{id}.csv` (única validación previa real). |
| 3 | Classic Gully Data | `classic_gully.csv` | Cárcavas clásicas | 21 | `Gully_ID`, `Cell_ID`, `Reach_ID`, `Soil_ID`, `Mgmt_Field_ID` | No / Opcional | U | — |
| 4 | Ephemeral Gully Data | `AnnAGNPS_Ephemeral_Gully_Data_Section.csv` (o `_Revised_by_AgBuf/AgWet`) | Cárcavas efímeras | 35 | `Gully_ID`, `Cell_ID`, `Reach_ID`, `Soil_ID`, `Mgmt_Field_ID`, `Hydraulic_Geometry_ID`, ecuaciones de anchura | No / Opcional | **T + C** (PEG; suelo/manejo desde capas) | Si es *Provided by TopAGNPS* y no hay control file de PEG/AgBuf/AgWet → error claro. |
| 5 | Feedlot Data | `feedlot.csv` | Cebaderos | 25 | `Feedlot_ID`, `Feedlot_Mgmt_ID`→Feedlot Mgmt, `Cell_ID` | No / Opcional | U | — |
| 6 | Field Pond Data | `field_pond.csv` | Balsas en parcela | 22 | `Pond_ID`, `Cell_ID`, `Pesticide_Reference_ID` | No / Opcional | U | — |
| 7 | Impoundment Data | `impoundment.csv` | Embalses | 12 | `Impoundment_ID`, `Reach_ID` | No / Opcional | U | — |
| 8 | Point Source Data | `point_source.csv` | Fuentes puntuales | 11 | `Point_Source_ID`, `Cell_ID` | No / Opcional | U | — |
| 9 | Reach Data | `AnnAGNPS_Reach_Data_Section.csv` | Tramos de la red de drenaje | 28 | `Reach_ID`, `Receiving_Reach`→Reach, `Hydraulic_Geom_ID` | **Sí / Sí** | **T** | — |
| 10 | RiceWQ Data | `rice.csv` | Arrozales (RiceWQ) | 9 | `RiceWQ_ID`, `Cell_ID`, `Pesticide_Reference_ID`, nombres de fichero | No / (no figura en la tabla del manual) | U | — |
| 11 | Watershed Data | `watershed_data.csv` | Nombre, descripción y coordenadas de la cuenca | 5 | `Wshd_Name`, `Latitude`, `Longitude` | **Sí / Sí** | U (lat/long derivables del DEM/outlet) | — |
| 12 | Wetland Data | `wetland.csv` | Humedales | 17 | `Wetland_ID`, `Reach_ID` | No / Opcional | **T** (AgWet) | — |
| 13-21 | Output Options - Cell / Feedlot / Field Pond / Classic Gully / Ephemeral Gully / Impoundment / Point Source / Reach / Wetland | `out_cells.csv` … `out_wetlands.csv` | Lista de IDs de cada elemento para los que se quiere salida detallada | 1 | `Cell_ID`, `Reach_ID`, etc. | No / Opcional | U | — |

### 2.3 General (carpeta `l_23`, 23 huecos)

| # | Data Section ID | Nombre por defecto | Para qué sirve | Col. | Columnas clave / IDs | Oblig. UI / Manual | Origen | Lectura / validación extra |
|---|---|---|---|---|---|---|---|---|
| 22 | Aquaculture Schedule Data | `aq_pond_schedule.csv` | Calendario de gestión de estanques | 45 | `Pond_Mgmt_Schd_ID`, fecha, `Crop_ID` | No / Dep. (Aquaculture Pond) | U | — |
| 23 | Contour Data | `contour.csv` | Laboreo a nivel | 6 | `Contour_ID` | No / Dep. (Mgmt Schedule) | U | — |
| 24 | Crop Data | `crop.csv` | Parámetros de cultivos | 41 | `Crop_ID` | No / Dep. (Mgmt Schedule) | U | — |
| 25 | Crop Growth Data | `crop_growth.csv` | Curvas de crecimiento | 5 | `Crop_Growth_ID` | No / (no figura) | U | — |
| 26 | Feedlot Management Data | `feedlot_man.csv` | Gestión de cebaderos | 12 | `Mgmt_ID`, fecha | No / Dep. (Feedlot) | U | — |
| 27 | Fertilizer Application Data | `fert_app.csv` | Aplicaciones de fertilizante | 6 | `Application_ID`, `Name_ID`→Fert. Reference | No / Dep. (Mgmt Schedule) | U | — |
| 28 | Fertilizer Reference Data | `fert_ref.csv` | Composición de fertilizantes | 13 | `Reference_ID` | No / Dep. (Fert. Application) | U | — |
| 29 | Geology Data | `geology.csv` | Acuífero / geología | 12 | `Geology_ID` | No / Dep. (Cell, Global IDs) | U | — |
| 30 | Hydraulic Geometry Data | `hyd_geom.csv` | Coeficientes de geometría hidráulica | 9 | `Hydraulic_Geom_ID` | No / Dep. (Cell, EG, Global IDs, Reach) | U | — |
| 31 | Irrigation Application Data | `irr_app.csv` | Riego | 19 | `Application_ID`, fechas | No / Dep. (Mgmt Schedule) | U | — |
| 32 | Management Field Data | `manfield.csv` | Unidad de manejo por parcela (uso, calendario, rocosidad…) | 11 | `Field_ID` (← `Mgmt_Field_ID` de Cell), `Landuse_Type_ID`, `Mgmt_Schd_ID`→Mgmt Schedule, `Tile_Drain_ID` | **Sí / Sí** | U (los `Field_ID` deben coincidir con los valores de la capa de manejo del preprocesamiento) | Es la fuente de la comprobación de `Mgmt_Schd_ID` (solo en el editor de tablas). |
| 33 | Management Operation Data | `manoper.csv` | Operaciones de laboreo | 19 | `Mgmt_Operation_ID` | **Sí / Dep.** (discrepancia) | U | — |
| 34 | Management Schedule Data | `mansched.csv` | Calendario de operaciones por manejo | 23 | `Mgmt_Schd_ID`, fecha (año relativo de rotación), `New_Crop_ID`→Crop, `New_Non-Crop_ID`→Non-Crop, `Curve_Number_ID`→Runoff Curve, `Mgmt_Operation_ID`→Mgmt Operation, `Contour_ID`, `Strip_Crop_ID`, `Fertilizer_Application_ID`, `Irrigation_Application_ID`, `Pest_App_ID_1..5` | **Sí / Sí** | U | Editor de tablas: comprueba que define todos los `Mgmt_Schd_ID` de `manfield.csv` (botón *Add missing*). Gráfico de calendario. |
| 35 | Non-Crop Data | `non_crop.csv` | Vegetación no cultivo | 14 | `Non-Crop_ID` | No / Dep. (Mgmt Schedule) | U | — |
| 36 | Pesticide Application Data | `pest_app.csv` | Aplicaciones de pesticida | 8 | `Application_ID`, `Reference_ID`→Pest. Reference | No / Dep. | U | — |
| 37 | Pesticide Reference Data | `pest_ref.csv` | Propiedades de pesticidas | 9 | `Pesticide_Reference_ID` | No / Dep. | U | — |
| 38 | Reach Nutrient Half-life Data | `reach_nutr.csv` | Semividas de nutrientes en cauce | 3 | — | No / Opcional | U | — |
| 39 | Riparian Buffer Data | `rip_buff.csv` | Franjas de vegetación de ribera | 20 | `Buffer_ID`, `Location_ID` | No / Opcional | **T** (AgBuf) | — |
| 40 | Runoff Curve Number Data | `run_curve.csv` | Números de curva por grupo hidrológico | 5 | `Curve_Number_ID`, `CN_A..D` | **Sí / Sí** | U | — |
| 41 | Soil Data | `soil.csv` | Propiedades de cada tipo de suelo | 12 | `Soil_ID` (← `Soil_ID` de Cell), `Hydrologic_Soil_Group`, `K_Factor`, `Initial_Soil_Conditions_ID`, `Number_of_Soil_Layers` | **Sí / Sí** | U (los `Soil_ID` deben coincidir con los valores de la capa de suelos del preprocesamiento) | — |
| 42 | Soil Layer Data | `soil_layer.csv` | Horizontes de cada suelo | 24 | `Soil_ID`→Soil, `Layer_Number`, texturas, densidad… | **Sí / ?** (no aparece como sección propia en la tabla del manual v5.51) | U | — |
| 43 | Strip Crop Data | `strip_crop.csv` | Cultivo en fajas | 3 | `Strip_Crop_ID` | No / Dep. | U | — |
| 44 | Tile Drain Data | `tile_drain.csv` | Drenaje enterrado | 4 | `Tile_Drain_ID` | No / Dep. (Mgmt Field) | U | — |

### 2.4 Climate (carpeta `l_47`, 5 huecos)

| # | Data Section ID | Nombre por defecto | Para qué sirve | Col. | Columnas clave | Oblig. UI / Manual | Origen | Lectura / validación extra |
|---|---|---|---|---|---|---|---|---|
| 45 | CLIMATE DATA - STATION | `climate_station.csv` | Datos de la estación principal (fechas inicio/fin, lat/long, altitud, tipo de tormenta) | 24 | `Beginning_Climate_Date`, `Ending_Climate_Date` (mm/dd/aaaa), `Latitude`, `Longitude`, `Elevation` | **No / Sí** (discrepancia) | U | — |
| 46 | CLIMATE DATA - DAILY | `climate_daily.csv` | Serie diaria (Tmax, Tmin, precipitación, punto de rocío, viento, radiación, ET…) | 16 | `Month`, `Day`, `Year`, `Precip`, … | **No / Sí** (discrepancia) | U | Gráfico en el editor de tablas (solo visualización). |
| 47 | EI Pct Data | `ei_percentage.csv` | Distribución del índice EI en 24 quincenas | 24 | `EI_Pct_01..24` | No / Opcional | U | — |
| 48 | STORM TYPE DATA - RFD | `storm_type_rfd.csv` | Distribución de lluvia personalizada | ? | El plugin no define columnas (`[""]`) | No / Opcional | U | El editor de tablas no puede crearlo con cabecera. |
| 49 | STORM TYPE DATA - UPDRC | `storm_type_updrc.csv` | Coeficientes de caudal punta | ? | Ídem | No / Opcional | U | Ídem. |
| — | (climas secundarios) | `climate_station_{id}.csv`, `climate_daily_{id}.csv` | Estaciones secundarias por celda | 24 / 16 | Igual que 45/46 | Obligatorios si `Secondary_Climate_File_ID` tiene valor | U | No tienen hueco en la interfaz: se buscan por nombre en la carpeta de clima y se copian. **El patrón de nombre del código no coincide con el del manual** (ver problemas). |

### 2.5 Simulation (carpeta `l_53`, 18 huecos)

| # | Data Section ID | Nombre por defecto | Para qué sirve | Col. | Columnas clave | Oblig. UI / Manual | Origen | Lectura / validación extra |
|---|---|---|---|---|---|---|---|---|
| 50 | AnnAGNPS ID | `annaid.csv` | Versión y unidades globales de entrada/salida | 5 | `Version`, `Input_Units`, `Output_Units` | **Sí / Sí** | U (podría tener valores por defecto) | — |
| 51 | Global Error and Warning Limits Data | `glob_error.csv` | Límites de avisos | 3 | `Keyword_ID` | No / ? (la extracción del PDF es ambigua) | U | — |
| 52 | Global IDs Factors and Flags Data | `glob_id.csv` | Parámetros y opciones globales (ecuaciones de anchura de cárcavas, IDs por defecto, flags) | 59 | `Dflt_Geology_ID`, `Dflt_Hydraulic_Geom_ID`, `Dflt_Init_Soil_Conditions_ID`, `Width_*` | No / Opcional | U | La sensibilidad/calibración lo modifican en sus `Core_N` (fuera de alcance). |
| 53 | Pesticide Initial Conditions Data | `pest_init.csv` | Pesticida inicial | 5 | `Initial_Pesticide_ID` | No / Opcional | U | — |
| 54 | PL Calibration Data | `pl_cal.csv` | Factores de calibración de cargas | 28 | — | No / Opcional | U | — |
| 55 | RCN Calibration Data | `rcn_cal.csv` | Calibración del número de curva | 7 | `RCN_Calib_ID`, `Reach_ID_Site` | No / Dep. (Cell) | U | — |
| 56 | Simulation Period Data | `sim_period.csv` | Fechas de inicio/fin y parámetros de lluvia/EI | 17 | `Simulation_Begin_*`, `Simulation_End_*`, `Rainfall_Fctr`, `10-Year_EI` | **Sí / Sí** | U | — |
| 57 | Soil Initial Conditions Data | `soil_init.csv` | Estado inicial del suelo | 19 | `Initial_Soil_Conditions_ID` | No / Dep. (Soil) | U | — |
| 58 | RUSLE2 Data | `rusle2.csv` | Erosión importada de RUSLE2 | 3 | `RUSLE2_ID`, `RUSLE2_Filename` | No / Dep. (Cell, Global IDs) | U | — |
| 59-67 | Output Options - Global / CSV / DPP / NPT / SIM / AA / EV / TBL / MN/MX | `out_glob.csv`, `out_csv.csv`, `out_dp.csv`, `out_input.csv`, `out_sim.csv`, `out_aa.csv`, `out_ev.csv`, `out_tbl.csv`, `out_minmax.csv` | Qué ficheros de salida genera AnnAGNPS (una fila con `T`/en blanco por columna) | 5-61 | Muchas columnas `Reserved` | No / Opcional | U | La calibración comprueba después que estén activas las salidas que necesita (`check_calibration_output_prerequisites`, fuera de alcance). |

### 2.6 Ficheros que genera el plugin (no los rellena el usuario)

| Fichero | Quién lo genera | Notas |
|---|---|---|
| `Processing_inputs/annagnps_master.csv` | `create_folder_processing_and_move_files` | Lista `Data Section ID` → `.\<sección>\<fichero>`. Lo leen también sensibilidad, calibración, identificabilidad y escenarios. |
| `Processing_inputs/AnnAGNPS.fil` | Copia de `Executables/AnnAGNPS.fil` | Control file que apunta al master. |
| `Processing_inputs/STEAD.fil` | Copia de `Executables/STEAD.fil` | Para el post-proceso STEAD. |

---

## 3. Flujo actual del usuario

### 3.1 Paso a paso

1. Abre el plugin (*Simulate*) → pestaña *About*: elige **Working directory** y **Name of the project**
   (o carga un proyecto guardado).
2. (Normalmente antes) Pestaña *Preprocessing*: ejecuta TopAGNPS con DEM, suelos y manejo. Esto genera
   `Preprocessing_outputs/AnnAGNPS_Cell_Data_Section.csv`, `..._Reach_...`, etc., con `Soil_ID` y
   `Mgmt_Field_ID` copiados de las columnas elegidas de las capas.
3. Pestaña *Processing* → **Set AnnAGNPS Input Files**. Se abre *AnnAGNPS Inputs* con las 4 pestañas.
4. Para cada uno de los ficheros que necesite (11 marcados + los que dependan de sus IDs + clima):
   - a) Si ya tiene el CSV: botón lupa → diálogo de fichero (empieza en `C/`) → se escribe nombre o ruta absoluta.
   - b) Si no lo tiene: botón "crear" → CSV solo con cabecera abierto en Excel, o editor de tablas vacío.
   - c) Para Cell/Reach/EG/Riparian/Wetland: marca la casilla sin texto que pone *-- Provided by TopAGNPS --*.
   - Alternativa: **Import from master file** si ya tiene un `annagnps_master.csv` de otro proyecto.
5. (Opcional) **Check paths** para ver qué rutas no existen.
6. Cierra el diálogo (no hay botón Aceptar: los valores quedan en los campos).
7. En *Processing*, marca **Execute AnnAGNPS** (y desmarca *Execute TopAGNPS* en *Preprocessing* si no quiere
   repetirlo; ambos OK llaman a la misma función `ejecuciones`) y pulsa **OK**.
8. El plugin copia los CSV a `Processing_inputs/<sección>`, escribe el master, ejecuta AnnAGNPS y STEAD y mueve
   resultados a `Processing_outputs`.
9. Si AnnAGNPS falla: ventana con **el primer error** del log; el usuario corrige el CSV y vuelve al paso 7.
10. Si va bien: *Processing executed successfully!* → botón *Outputs* de la barra para ver resultados.
11. (Opcional) **Save project** en *About* para guardar todo en `~/QAnnAGNPS_Projects`.

### 3.2 Diagrama del flujo actual

```mermaid
flowchart TD
    A[About: carpeta de trabajo + nombre de proyecto] --> B[Preprocessing: TopAGNPS<br/>+ capas de suelo y manejo]
    B --> C[Processing: Set AnnAGNPS Input Files]
    C --> D{¿Tiene master file?}
    D -- Sí --> E[Import from master file]
    D -- No --> F[Rellenar a mano hasta 67 huecos<br/>en 4 pestañas]
    F --> F1[Buscar CSV existente]
    F --> F2[Crear CSV vacío<br/>→ Excel / editor de tablas]
    F --> F3[Marcar 'Provided by TopAGNPS']
    E --> G[Check paths opcional:<br/>solo existencia de ruta]
    F1 --> G
    F2 --> G
    F3 --> G
    G --> H[Cerrar diálogo · marcar Execute AnnAGNPS · OK]
    H --> I[Copiar CSV a Processing_inputs<br/>+ escribir annagnps_master.csv]
    I --> J[Comprobar climas secundarios]
    J --> K[Ejecutar AnnAGNPS]
    K --> L{¿AnnAGNPS_LOG_Error.csv?}
    L -- Sí --> M[Ventana con el primer error] --> N[Corregir CSV a mano] --> H
    L -- No --> O[STEAD + mover outputs<br/>→ Outputs]
```

---

## 4. Problemas detectados

Ordenados por impacto aproximado sobre un usuario no experto.

### 4.1 Validación

| # | Problema | Dónde | Consecuencia |
|---|---|---|---|
| P1 | **No se comprueba antes de ejecutar que los ficheros obligatorios estén puestos.** Las `*` son solo decorativas. | `create_folder_processing_and_move_files` filtra los vacíos y sigue. | AnnAGNPS arranca y falla con un mensaje técnico. |
| P2 | **No se comprueban las cabeceras** aunque el plugin ya tiene la lista exacta de columnas de cada fichero (`dic_boton_columnas`). Una columna mal escrita, de más o de menos pasa sin aviso. | — | Error de AnnAGNPS o, peor, campo ignorado silenciosamente. |
| P3 | **No se comprueban tipos ni rangos.** `input_columns_help.json` ya tiene el dominio de 974 de 1135 campos (473 con rango numérico), pero solo se usa como ayuda. | `ayuda_tabla_columnas` | Valores fuera de rango (p.ej. `K_Factor` en unidades equivocadas) no se detectan. |
| P4 | **IDs cruzados sin comprobar**, salvo `Mgmt_Schd_ID` (y solo dentro del editor de tablas). Las relaciones críticas son `Cell.Soil_ID → soil.csv`, `Cell.Mgmt_Field_ID → manfield.Field_ID`, `manfield.Mgmt_Schd_ID → mansched`, `mansched.* → crop/non_crop/run_curve/manoper/fert_app…`, `soil_layer.Soil_ID → soil`, `Reach.Receiving_Reach → Reach`. | `REFERENCIAS_TABLAS` tiene una sola regla | Error típico: los nombres de suelo/manejo de las capas QGIS no coinciden con los `Soil_ID`/`Field_ID` de los CSV. Se descubre al ejecutar. |
| P5 | **Unidades sin coherencia comprobada.** `Input_Units_Code` está repetido en casi todos los ficheros y por fila; nada avisa de mezclas. Ejemplo real: en `Pitillas`, `soil.csv` usa `Input_Units_Code = 0` (inglesas) y el resto de ficheros `1` (SI). Puede ser intencionado, pero nadie lo avisa. | — | Resultados erróneos sin error visible. |
| P6 | **Coherencia temporal sin comprobar:** que el periodo de simulación (`sim_period.csv`) esté dentro del clima diario y de `Beginning/Ending_Climate_Date`; que no falten días; formatos de fecha (`mm/dd/aaaa` en la estación). | — | Error de AnnAGNPS o simulación truncada. |
| P7 | **CSV guardados con Excel en configuración española** (separador `;`, coma decimal) no se detectan. El plugin abre los CSV nuevos directamente en Excel (`os.startfile`). | `open_file`, `overwrite_file` | Fichero ilegible para AnnAGNPS; el error no explica la causa. |
| P8 | **Comprobación de rutas manual y binaria:** *Check paths* es un conmutador que hay que pulsar; no revisa los huecos *Provided by TopAGNPS* ni el contenido. | `path_exist` | Falsa sensación de que "está todo bien". |

### 4.2 Interfaz y flujo

| # | Problema | Dónde |
|---|---|---|
| P9 | 67 huecos al mismo nivel. Los ficheros opcionales avanzados (acuicultura, RiceWQ, 9 de opciones de salida, etc.) compiten visualmente con los imprescindibles. No se ve qué ficheros pasan a ser necesarios por depender de otros. | `annagnps_inputs.ui` |
| P10 | Rutas escritas como texto libre, con 4 carpetas base distintas (*Files directory*) que por defecto apuntan al **directorio de trabajo**, no a la carpeta del proyecto. El significado de un nombre relativo depende de la pestaña. | `files_directory`, `dic_folder` |
| P11 | El diálogo de búsqueda de fichero empieza siempre en `C/` (`search_document`), no en la carpeta de la sección. | `search_document` |
| P12 | Las casillas *Provided by TopAGNPS* **no tienen texto** (`<string/>` en el `.ui`); solo se entiende su efecto al marcarlas. | `annagnps_inputs.ui` (`checkBox`..`checkBox_5`) |
| P13 | "Crear CSV" genera un fichero **solo con la cabecera**: el usuario no sabe qué valores poner, ni en qué unidades, ni qué columnas puede dejar en blanco. | `open_file`, `table_inputs` |
| P14 | Las opciones de salida (9 ficheros con hasta 61 columnas, muchas `Reserved`) se rellenan escribiendo `T` en celdas. | `out_*.csv` |
| P15 | No hay botón Aceptar/estado global del diálogo: no se sabe si "está listo para ejecutar". | `annagnps_inputs.ui` |
| P16 | El OK de *Processing* y el de *Preprocessing* hacen lo mismo (`ejecuciones`): si *Execute TopAGNPS* sigue marcado, pulsar OK en *Processing* vuelve a ejecutar TopAGNPS (y sobreescribe Cell/Reach). | `initGui` líneas 1548-1549 |
| P17 | La configuración de la ejecución solo se guarda con *Save project* (proyecto completo). No hay forma ligera de exportar/importar la configuración de inputs, salvo reutilizar el master de otro proyecto. | `save_project` |

### 4.3 Mensajes de error

| # | Problema | Dónde |
|---|---|---|
| P18 | Solo se muestra el **primer** error de AnnAGNPS (`errores_annagnps`) y en su formato técnico (`Section = "CELL DATA:", ID = "21", Parameter = "Soil ID", Record # = "2"`), sin traducirlo a fichero/fila/columna del plugin. | `errores_annagnps` |
| P19 | Fallos silenciosos: `add_master` hace `except: return` si no puede leer el master (no avisa); las secciones del master con nombre desconocido se ignoran sin informe; `open_file` y `search_document` tienen `except: pass`. | `add_master`, `open_file`, `search_document` |
| P20 | Si el CSV está abierto en Excel al guardar desde el editor de tablas, el aviso va a la barra de mensajes de QGIS 10 s (fácil de no ver). Tampoco se comprueba si los ficheros de `Processing_inputs` están bloqueados antes de ejecutar AnnAGNPS (sí se hace para TopAGNPS). | `create_file_table`, `ejecuciones` |

### 4.4 Diferencias entre documentación y código

| # | Diferencia |
|---|---|
| D1 | **Climate Station y Climate Daily son obligatorios** según el manual (pág. 2: *"two entries are required"*), pero la interfaz no los marca con `*`. |
| D2 | **Management Operation** está marcado como obligatorio en la interfaz; el manual lo clasifica como *Optional / Dependent* (solo si `mansched.csv` usa `Mgmt_Operation_ID`). |
| D3 | **Soil Layer Data** está marcado como obligatorio; en la tabla de secciones del manual v5.51 no aparece como sección propia. No puedo confirmar con la documentación disponible si AnnAGNPS v6 lo exige. |
| D4 | **Climas secundarios:** el manual dice que los ficheros secundarios deben tener *la misma raíz que el fichero primario* + `_` + sufijo (p.ej. primario `climate_daily.csv` → `climate_daily_01`), y solo habla del fichero diario. El código busca nombres fijos `climate_station_{id}.csv` y `climate_daily_{id}.csv` y exige los dos. Solo coinciden si el primario se llama exactamente `climate_daily.csv`. |
| D5 | **Versión:** el manual es la v5.51 (2019); el ejecutable es `AnnAGNPS_v6.00.r.058`; los CSV de ejemplo llevan `Version = 5.51`. Las columnas del plugin incluyen campos que no están en el manual v5.51 (p.ej. `Width_Wells_Eq.8`, `RUSLE2_Flag`), por lo que la lista de columnas parece seguir una versión más nueva que el PDF. |
| D6 | **Storm Type RFD/UPDRC:** el manual las describe; el plugin no define sus columnas (`[""]`), así que no se pueden crear con plantilla ni editar con cabecera correcta. |
| D7 | El manual menciona **Landslide Data**; el plugin no tiene hueco para ella. |
| D8 | `input_columns_help.json` tiene 22 secciones sin identificar (`"?"`, `"? (26)"`…): la extracción del PDF no reconoció su título. La ayuda de esas tablas puede ser incompleta o asignarse a la sección equivocada. |

### 4.5 Riesgos técnicos que afectan a la entrada de datos

- **Editar una tabla *Provided by TopAGNPS* escribe directamente en `Preprocessing_outputs`** (`create_file_table`).
  Esos cambios se pierden si se vuelve a ejecutar TopAGNPS, sin aviso.
- **Diccionarios duplicados:** la relación hueco ↔ sección ↔ nombre de fichero ↔ columnas está repetida en al menos
  6 sitios (`master_dict` en `add_master`, `search_document`, `create_folder_processing_and_move_files`,
  `save_project`; `nombres_archivos`; listas de `l_*`; `check_if_input_present_in_master`). Cualquier mejora
  (p.ej. un validador) necesita una única fuente de verdad o multiplicará este problema.
- **Nombres relativos con subcarpeta** (`sub/fichero.csv`) se copian a `Processing_inputs/<sección>/sub/…` sin crear
  la subcarpeta → la copia falla.

---

## 5. Propuestas de mejora (priorizadas por beneficio/esfuerzo)

Criterios comunes a todas las propuestas:

- **Compatibilidad:** se mantienen el formato de `annagnps_master.csv`, la estructura
  `Processing_inputs/{watershed,general,climate,simulation}`, los `objectName` de `annagnps_inputs.ui` y la
  posibilidad de apuntar a cualquier CSV propio. Quien ya tiene sus CSV debe poder ejecutar igual que hoy.
- **El plugin no modifica los CSV del usuario sin confirmación.** Las correcciones automáticas (p.ej. convertir
  `;` a `,`) se ofrecen y se escriben en la copia de `Processing_inputs`, nunca en el original.
- **Los avisos no bloquean, los errores sí** (con opción "Run anyway" para usuarios avanzados, ver dudas).
- Los textos nuevos de interfaz, en inglés (convención actual del plugin).

### Fase 0 — Base técnica (requisito de casi todo lo demás)

#### M0. Registro único de ficheros de entrada
- **Problema que resuelve:** duplicación de diccionarios (4.5); hace posible validar de forma genérica.
- **Qué es:** un módulo nuevo (p.ej. `procesamiento_inputs.py`) con una tabla única: para cada uno de los 67
  ficheros, `Data Section ID`, etiqueta, nombre por defecto, pestaña/carpeta, `objectName` de su `QLineEdit` y
  botones, columnas esperadas, obligatoriedad, de qué ficheros depende y qué IDs referencia. El resto del código
  (`add_master`, `search_document`, `create_folder_processing_and_move_files`…) pasa a consultarla.
- **Archivos:** nuevo módulo; `qannagnps.py` (solo funciones del procesamiento listadas arriba).
- **Esfuerzo:** medio. **Riesgo:** refactor de código que funciona; hay que probar import de master, guardar/cargar
  proyecto y ejecución con un proyecto real (p.ej. `Pitillas`). `save_project` y
  `check_if_input_present_in_master` usan los mismos nombres: ver dependencias.

### Fase 1 — Mejoras rápidas (beneficio alto, esfuerzo bajo)

#### M1. Validación previa v1: "Check inputs" + validación automática al pulsar OK
- **Problema:** P1, P2, P7, P8, P19.
- **Qué comprueba:**
  1. Obligatorios rellenos (según el registro M0, corregido con D1-D3).
  2. El fichero existe, se puede leer y no está bloqueado por otro programa.
  3. Formato: separador (`,` vs `;`/tab), coma decimal, codificación, filas con distinto número de campos.
  4. Cabecera: columnas que faltan, columnas desconocidas (con sugerencia por parecido: *"`Soil_Id` → did you mean
     `Soil_ID`?"*), columnas duplicadas.
  5. Fichero vacío (solo cabecera) en un obligatorio.
  6. Tipo básico: texto en columnas numéricas.
- **Cómo se presenta:** ventana de informe con una tabla *Severidad · Fichero · Fila · Columna · Mensaje ·
  Sugerencia*, ordenable y exportable a CSV. Doble clic abre el editor de tablas en esa celda (el editor ya existe).
  Al pulsar OK con `Execute AnnAGNPS` se ejecuta la validación; con errores no se lanza AnnAGNPS.
- **Archivos:** módulo de validación nuevo; `ui/` nuevo `validation_report.ui` + wrapper; `annagnps_inputs.ui`
  (botón *Check inputs*, sustituye o complementa *Check paths*); `qannagnps.py` (`ejecuciones`, antes de
  `create_folder_processing_and_move_files`).
- **Esfuerzo:** bajo-medio. **Riesgos:** falsos positivos si la lista de columnas del plugin no coincide con la
  versión real de AnnAGNPS (D5) → empezar con columnas desconocidas como *aviso*, no error.

#### M2. Corregir marcas de obligatoriedad, textos y ayudas del diálogo
- **Problema:** P9, P12, D1-D3.
- **Qué:** marcar Climate Station/Daily como obligatorios; Management Operation (y otros dependientes) como
  "obligatorio si se usa en…"; poner texto a las casillas (*"Use TopAGNPS output"*); tooltip en cada hueco con la
  descripción de la sección del manual, el nombre de fichero por defecto y quién la referencia.
- **Archivos:** `annagnps_inputs.ui`, `qannagnps.py` (`add_tooltipts` o equivalente del procesamiento).
- **Esfuerzo:** bajo. **Riesgo:** depende de confirmar D2/D3 (ver dudas).

#### M3. Carpetas y selección de ficheros más sencillas
- **Problema:** P10, P11.
- **Qué:** carpeta por defecto de cada sección = `<proyecto>/Processing_inputs/<sección>` (o una única carpeta de
  inputs si se confirma que las 4 no aportan nada); el buscador empieza en esa carpeta; mostrar la ruta completa en
  el tooltip; aviso si el fichero elegido está fuera de la carpeta del proyecto.
- **Archivos:** `qannagnps.py` (`files_directory`, `search_document`, `change_directory_input`).
- **Esfuerzo:** bajo. **Riesgo:** proyectos guardados con rutas relativas al directorio de trabajo → mantener la
  lectura de la convención antigua al cargar.

#### M4. Mensajes de error más útiles
- **Problema:** P18, P19, P20.
- **Qué:** leer **todos** los errores y avisos de `AnnAGNPS_LOG_Error.csv` y mostrarlos en la misma ventana de
  informe de M1, traduciendo `Section`/`ID`/`Parameter`/`Record #` a fichero, fila y columna del plugin (con el
  registro M0). Informe al importar un master (secciones reconocidas, desconocidas, rutas que no existen). Sustituir
  los `except: pass/return` por mensajes. Comprobar ficheros bloqueados de `Processing_inputs` antes de ejecutar
  AnnAGNPS (igual que ya se hace con TopAGNPS).
- **Archivos:** `qannagnps.py` (`errores_annagnps`, `add_master`, `open_file`, `search_document`, `ejecuciones`).
- **Esfuerzo:** bajo. **Riesgo:** el formato del log de v6 puede variar; mantener el texto bruto como respaldo.

#### M5. Plantillas con contenido en vez de CSV vacíos
- **Problema:** P13, P7.
- **Qué:** "Create" abre por defecto el **editor de tablas** del plugin (no Excel) con una fila de ejemplo y la
  ayuda de columnas; los campos que pueden ir en blanco se indican en gris. Para ficheros de una sola fila
  (`annaid.csv`, `sim_period.csv`, `watershed_data.csv`, `glob_id.csv`) se precargan valores por defecto razonables
  (unidades SI, versión). Mantener "Open in Excel" como opción secundaria.
- **Archivos:** `qannagnps.py` (`open_file`, `table_inputs`), quizá `Documentation/` (plantillas de ejemplo).
- **Esfuerzo:** bajo. **Riesgo:** valores por defecto que no sean adecuados para un caso → mostrarlos claramente
  como ejemplo y validarlos (M1).

#### M6. Indicador de estado por fichero y global
- **Problema:** P8, P15.
- **Qué:** sustituir el verde/rojo "hay texto / no hay texto" por un icono de estado por hueco tras validar
  (OK / aviso / error / no usado) y un resumen arriba del diálogo (*"3 errors, 2 warnings — Check inputs"*).
- **Archivos:** `qannagnps.py` (`change_colors`, `change_icons`, `path_exist`), `annagnps_inputs.ui`.
- **Esfuerzo:** bajo (una vez hecho M1).

### Fase 2 — Validación de fondo (beneficio alto, esfuerzo medio)

#### M7. Comprobación de IDs cruzados entre ficheros
- **Problema:** P4 (el error más típico).
- **Qué:** generalizar `REFERENCIAS_TABLAS` a todas las relaciones del manual (tabla *Data Section
  Requirements* y descripciones de campos). Ejemplos: `Cell.Soil_ID → soil.Soil_ID`,
  `Cell.Mgmt_Field_ID → manfield.Field_ID`, `manfield.Mgmt_Schd_ID → mansched`,
  `mansched.New_Crop_ID → crop`, `…Curve_Number_ID → run_curve`, `…Mgmt_Operation_ID → manoper`,
  `soil_layer.Soil_ID → soil` (y número de capas = `Number_of_Soil_Layers`), `soil.Initial_Soil_Conditions_ID →
  soil_init`, `Reach.Receiving_Reach → Reach`, `fert_app.Name_ID → fert_ref`, etc. Se usa en el validador (M1) y
  en la línea de estado del editor de tablas (ya existe la UI con *Add missing*). Además: "este fichero es
  obligatorio porque X lo referencia" (dependencias dinámicas).
- **Archivos:** módulo de validación, `qannagnps.py` (`REFERENCIAS_TABLAS`, `preparar_referencias_tabla`).
- **Esfuerzo:** medio. **Riesgos:** algunas relaciones no están claras en el manual (ver dudas); IDs numéricos
  escritos como `1` / `1.0` / `1.00000` (el preprocesamiento escribe con `float_format='%.5f'`) → normalizar como ya
  hace `valor_id`.

#### M8. Esquema de dominio: tipos, rangos, códigos y unidades
- **Problema:** P3, P5.
- **Qué:** generar a partir de `input_columns_help.json` un **esquema revisado a mano**
  (p.ej. `Documentation/input_schema.json`) con, para cada columna: tipo (entero, real, texto, código, fecha), si
  puede ir en blanco, códigos permitidos (`A/B/C/D`, `0/1`, `T`) y rango en SI y en inglés. El validador usa el
  rango según el `Input_Units_Code` de cada fila. Aviso de mezcla de unidades entre ficheros y con
  `annaid.Input_Units`.
- **Archivos:** `Documentation/generar_ayuda_columnas.py` (o script hermano), nuevo JSON, módulo de validación.
- **Esfuerzo:** medio-alto (la parte cara es revisar el JSON: 473 rangos automáticos + 22 secciones sin nombre, D8).
- **Riesgos:** rangos del manual v5.51 que hayan cambiado en v6 (D5). Empezar con los ficheros obligatorios.

#### M9. Coherencia temporal y climática
- **Problema:** P6, D4.
- **Qué:** periodo de simulación ⊂ fechas de la estación ⊂ serie diaria; días que faltan o duplicados en
  `climate_daily.csv`; Tmin > Tmax; precipitación negativa; fechas de `mansched.csv` válidas (mes/día); climas
  secundarios con el patrón de nombre correcto (pendiente de aclarar D4).
- **Archivos:** módulo de validación; `qannagnps.py` (`secondary_climate_station_ids` y bloque de climas secundarios
  de `create_folder_processing_and_move_files`).
- **Esfuerzo:** medio. **Riesgo:** bajo.

#### M10. Editor de opciones de salida con casillas y presets
- **Problema:** P14.
- **Qué:** un diálogo con casillas agrupadas y legibles (sin columnas `Reserved`) que escribe los `out_*.csv`, con
  presets (*"Basic: water and sediment"*, *"Nutrients"*, *"All AA outputs"*). Los ficheros existentes se siguen
  pudiendo usar tal cual.
- **Archivos:** nuevo `.ui` + wrapper; `qannagnps.py`.
- **Esfuerzo:** medio. **Riesgo:** la calibración necesita salidas concretas → los presets deberían incluirlas,
  pero sin tocar la lógica de calibración (dependencia).

#### M11. Esqueletos de suelos y manejo a partir del preprocesamiento
- **Problema:** P4, P13 (paso manual que más errores produce).
- **Qué:** botón *"Create rows for the soils/managements used in the watershed"*: lee los `Soil_ID` y
  `Mgmt_Field_ID` del fichero de celdas (salida del preprocesamiento) y añade a `soil.csv` / `manfield.csv` una fila
  por cada ID que falte, para que el usuario solo complete parámetros. Es la misma idea que *Add missing* del editor.
- **Archivos:** `qannagnps.py` (editor de tablas). **Solo lee** salidas del preprocesamiento.
- **Esfuerzo:** bajo-medio. **Riesgo:** bajo.

#### M12. Guardar y cargar la configuración de inputs
- **Problema:** P17.
- **Qué:** *Export configuration* escribe un `annagnps_master.csv` (más una carpeta con copias de los CSV si se
  desea) sin ejecutar; *Import* ya existe (`add_master`) y se mejora con el informe de M4. Así el master pasa a ser
  el "fichero de configuración" de la ejecución, compatible con lo que ya usan los demás análisis.
- **Archivos:** `qannagnps.py` (`create_folder_processing_and_move_files` se divide en "escribir master" y
  "copiar"), `annagnps_inputs.ui`.
- **Esfuerzo:** bajo-medio.

#### M13. Proteger las salidas de TopAGNPS al editarlas
- **Problema:** 4.5 (ediciones que se pierden al re-ejecutar TopAGNPS).
- **Qué:** al editar una tabla *Provided by TopAGNPS*, avisar y guardar los cambios como un CSV del usuario en
  `Processing_inputs`, desmarcando la casilla (o al menos avisar de que se perderá).
- **Archivos:** `qannagnps.py` (`create_file_table`). **Dependencia:** cambia lo que el procesamiento hace con
  ficheros del preprocesamiento; ver sección 7.
- **Esfuerzo:** bajo. **Riesgo:** cambia un comportamiento al que el usuario puede estar acostumbrado.

### Fase 3 — Cambios de fondo (beneficio alto, esfuerzo alto)

#### M14. Asistente por pasos
- **Problema:** P9, P15, P16 y, en general, la curva de aprendizaje.
- **Qué:** un modo asistente (manteniendo el diálogo actual como *Advanced*):
  1. **Cuenca** — Cell, Reach, EG, Wetland, Riparian: por defecto *desde TopAGNPS*, con estado de si existen.
  2. **Suelos** — `soil.csv` + `soil_layer.csv` (+ `soil_init.csv`), con la comprobación de `Soil_ID` de las celdas.
  3. **Manejo** — `manfield` → `mansched` → (crop, non_crop, run_curve, manoper, fertilizantes…), mostrando solo
     los ficheros que realmente se referencian.
  4. **Clima** — estación + diario (+ secundarios), con gráfico y comprobación de periodo.
  5. **Simulación y salidas** — `annaid`, `sim_period`, `glob_id`, presets de salidas.
  6. **Revisión** — informe de validación y botón *Run AnnAGNPS*.
  Cada paso muestra semáforo de estado y no deja avanzar con errores bloqueantes (o deja avanzar avisando).
- **Archivos:** nuevo `.ui` + wrapper; `qannagnps.py`; reutiliza M0, M1, M7-M11.
- **Esfuerzo:** alto. **Riesgos:** duplicar caminos (asistente y diálogo avanzado) → ambos deben escribir el mismo
  estado (los `QLineEdit` actuales) para no romper `save_project` ni la ejecución.

#### M15. Importador de clima desde CSV genérico
- **Problema:** preparar `climate_daily.csv`/`climate_station.csv` con el formato exacto (columnas, unidades, fechas
  separadas en mes/día/año) es laborioso.
- **Qué:** asistente que lee un CSV cualquiera (una columna de fecha, otras de variables), deja mapear columnas y
  unidades (°C/°F, mm/in, MJ/m²/día ↔ W/m²…) y genera ambos ficheros; lat/long/altitud desde un punto en el mapa o
  una capa de estaciones.
- **Archivos:** nuevo `.ui` + `qannagnps.py`.
- **Esfuerzo:** medio-alto. **Riesgo:** depende de las fuentes de datos habituales de los usuarios (ver dudas).

#### M16. Integración con el framework *Processing* de QGIS
- **Problema:** automatización, ejecución por lotes, uso desde el *Model Builder* o scripts.
- **Qué:** un *provider* con dos algoritmos con parámetros tipados:
  *Validate AnnAGNPS inputs* (`QgsProcessingParameterFile` master + carpeta de proyecto → informe) y
  *Run AnnAGNPS* (master + carpeta de proyecto + carpeta de salida).
- **Valoración:** tiene sentido **solo después** de M0/M1, porque hoy la ejecución depende del estado de los
  widgets (`self.inputs.l_*`) y del controlador monolítico. Para el perfil de usuario descrito (técnicos no
  programadores) aporta poco frente al asistente; sí es útil para usuarios avanzados que lancen muchos escenarios.
- **Archivos:** nuevo módulo de provider, `__init__.py`/`initGui` para registrarlo, refactor de la ejecución.
- **Esfuerzo:** medio-alto. **Riesgos:** concurrencia con el `qgis_processing_lock` y con los `QgsTask` de
  sensibilidad/calibración; mantener dos interfaces.

### Resumen de prioridades

| Prioridad | Propuesta | Problemas | Esfuerzo | Beneficio |
|---|---|---|---|---|
| 0 | M0 Registro único | 4.5 | Medio | Habilitador |
| 1 | M1 Validación previa v1 | P1 P2 P7 P8 P19 | Bajo-medio | Muy alto |
| 2 | M2 Obligatoriedad, textos y ayudas | P9 P12 D1-D3 | Bajo | Alto |
| 3 | M4 Mensajes de error | P18-P20 | Bajo | Alto |
| 4 | M3 Carpetas y buscador | P10 P11 | Bajo | Medio |
| 5 | M5 Plantillas con contenido | P13 P7 | Bajo | Alto |
| 6 | M6 Estado por fichero | P8 P15 | Bajo | Medio |
| 7 | M7 IDs cruzados | P4 | Medio | Muy alto |
| 8 | M11 Esqueletos suelo/manejo | P4 P13 | Bajo-medio | Alto |
| 9 | M9 Coherencia temporal | P6 D4 | Medio | Alto |
| 10 | M12 Exportar/importar configuración | P17 | Bajo-medio | Medio |
| 11 | M13 Proteger salidas TopAGNPS | 4.5 | Bajo | Medio |
| 12 | M8 Esquema de rangos y unidades | P3 P5 | Medio-alto | Alto |
| 13 | M10 Editor de opciones de salida | P14 | Medio | Medio |
| 14 | M14 Asistente por pasos | P9 P15 P16 | Alto | Muy alto |
| 15 | M15 Importador de clima | — | Medio-alto | Alto (según usuarios) |
| 16 | M16 Framework Processing | — | Medio-alto | Bajo-medio para este perfil |

---

## 6. Flujo propuesto

```mermaid
flowchart TD
    A[About: proyecto] --> B[Preprocessing: TopAGNPS]
    B --> C[Processing: AnnAGNPS Inputs]
    C --> W{Modo}
    W -- Asistente --> S1[1 Cuenca<br/>desde TopAGNPS por defecto]
    S1 --> S2[2 Suelos<br/>filas creadas desde los Soil_ID de las celdas]
    S2 --> S3[3 Manejo<br/>solo ficheros referenciados]
    S3 --> S4[4 Clima<br/>importador + gráfico + periodo]
    S4 --> S5[5 Simulación y salidas<br/>valores por defecto + presets]
    W -- Avanzado / master existente --> X[Diálogo actual de 67 huecos<br/>o Import from master file]
    S5 --> V
    X --> V[Validación automática<br/>obligatorios · formato · cabeceras · tipos y rangos<br/>IDs cruzados · unidades · fechas]
    V --> R{¿Errores?}
    R -- Sí --> RP[Informe: fichero · fila · columna · sugerencia<br/>doble clic → editor de tablas en la celda]
    RP --> V
    R -- Solo avisos / ninguno --> E[Run AnnAGNPS<br/>copia + master + ejecución]
    E --> L{¿Error de AnnAGNPS?}
    L -- Sí --> RP2[Todos los errores traducidos<br/>a fichero/fila/columna] --> V
    L -- No --> O[Outputs]
    V -.-> CFG[Export configuration<br/>annagnps_master.csv]
```

Texto equivalente: el usuario elige asistente o modo avanzado; en ambos casos, antes de ejecutar, el plugin valida
todo y muestra un único informe navegable; AnnAGNPS solo se lanza cuando no hay errores, y si aun así falla, sus
errores se muestran con el mismo formato del informe.

---

## 7. Plan de implementación por fases

| Fase | Contenido | Entregable verificable | Esfuerzo orientativo |
|---|---|---|---|
| **0** | M0 (registro único) sin cambios visibles | El proyecto `Pitillas` (y otro con ficheros opcionales) produce exactamente el mismo `annagnps_master.csv` y los mismos resultados que antes; guardar/cargar proyecto e importar master siguen funcionando. | 2-4 días |
| **1** | M1, M2, M3, M4, M5, M6 | Botón *Check inputs* con informe; validación al pulsar OK; obligatoriedad corregida; errores de AnnAGNPS completos. Probar con CSV rotos a propósito (columna mal escrita, `;`, fichero vacío, obligatorio sin poner). | 1-2 semanas |
| **2** | M7, M11, M9, M12, M13 | IDs cruzados en informe y editor; filas de suelo/manejo creadas desde las celdas; coherencia de fechas; exportar configuración. | 1-2 semanas |
| **3** | M8, M10 | Esquema revisado de los ficheros obligatorios primero, luego el resto; editor de salidas con presets. | 2-3 semanas (dominada por revisar el esquema) |
| **4** | M14, M15 (y M16 si se decide) | Asistente completo reutilizando las fases anteriores; importador de clima. | 3-5 semanas |

Notas:
- Cada fase se puede publicar por separado y deja el plugin usable.
- Verificación: no hay batería de tests automáticos útil (ver `CLAUDE.md`). La lógica de validación debería
  escribirse **sin dependencias de Qt** (funciones que reciben rutas y devuelven una lista de problemas) para poder
  probarla con el Python de QGIS desde la línea de comandos con CSV de ejemplo; la interfaz se verifica recargando el
  plugin en QGIS.
- Las estimaciones son orientativas, para una persona que ya conoce el código.

---

## 8. Dependencias con otras partes del complemento (solo señaladas)

| Parte | Dependencia | Afecta a |
|---|---|---|
| **Preprocesamiento** | Cell, Reach, Ephemeral Gully, Wetland y Riparian Buffer se leen de `Preprocessing_outputs`; los nombres de fichero de cárcavas dependen de qué control files existan (`ephemeral_gully_file`). `Soil_ID`/`Mgmt_Field_ID` de las celdas son los **valores de las columnas de las capas** de suelo/manejo elegidas en *Preprocessing*. Las propuestas solo **leen** esto. Si se quisiera que el preprocesamiento validara los IDs contra `soil.csv`/`manfield.csv` en el momento de elegir la capa, sería un cambio en preprocesamiento (no propuesto). | M7, M11, M13, M14 |
| **Preprocesamiento** | M13 cambia qué hace el procesamiento al editar ficheros de `Preprocessing_outputs` (dejaría de escribir en ellos). No modifica el preprocesamiento, pero sí el contrato sobre esos ficheros. | M13 |
| **Sensibilidad, calibración, identificabilidad, OAT, escenarios** | Leen y modifican `annagnps_master.csv` y `Processing_inputs/<sección>` del proyecto guardado y de cada `Core_N` (`check_if_input_present_in_master`, `modify_input_sensitivity_match_output`, `change_inputs_sensitivity`…). **El formato del master y la estructura de carpetas deben mantenerse.** | M0, M3, M12 |
| **Calibración** | Necesita que estén activas ciertas opciones de salida (`check_calibration_output_prerequisites`). Los presets de M10 deberían incluirlas; adaptar la calibración para usar el registro M0 sería un cambio fuera de alcance. | M10 |
| **Guardar/cargar proyecto (pestaña *About*)** | `save_project`/`load_project` guardan las carpetas de sección, las casillas *Provided by TopAGNPS* y los huecos con su propio `master_dict`. Nuevos datos de configuración (modo asistente, presets) obligarían a ampliarlos. | M0, M3, M12, M14 |
| **Ejecución compartida** | El OK de *Preprocessing* y el de *Processing* llaman a `ejecuciones`. Separarlos (P16) toca el flujo de preprocesamiento. | M14 |
| **Documentación** | `Documentation/input_columns_help.json` y su generador son la base del esquema M8; si se actualiza el PDF a v6 habría que regenerarlos. | M2, M8 |

---

## 9. Dudas para ti

Cosas que no puedo deducir del código ni de la documentación disponible:

1. **Versión de referencia.** El manual es v5.51 y el ejecutable v6.00. ¿Tienes la especificación de entradas de
   v6? ¿De dónde salen las columnas del plugin que no están en el PDF (p.ej. `Width_Wells_Eq.8`, `RUSLE2_Flag`)?
2. **Obligatoriedad real.** La interfaz marca *Management Operation* y *Soil Layers* como obligatorios y no marca
   *Climate Station*/*Climate Daily*. ¿Es intencionado (por experiencia con v6) o hay que corregirlo según el manual?
   ¿*Global Error and Warning Limits* es obligatorio?
3. **Climas secundarios.** El código exige `climate_station_{id}.csv` y `climate_daily_{id}.csv`; el manual habla de
   "misma raíz que el primario + `_` + sufijo" y solo del fichero diario. ¿Qué exige realmente AnnAGNPS v6? ¿Se
   necesita también la estación secundaria?
4. **Unidades.** En `Pitillas`, `soil.csv` usa `Input_Units_Code = 0` y el resto `1`. ¿Es intencionado? ¿Quieres
   que el plugin trabaje solo en SI (y avise de cualquier `0`) o que acepte mezclas con un aviso?
5. **Herramienta de edición habitual.** ¿Tus usuarios editan los CSV con Excel (en configuración española, con `;`)
   o con el editor de tablas del plugin? Esto decide si "Create" abre Excel o el editor por defecto (M5) y cuánto
   invertir en convertir formatos (M1).
6. **Bloquear o no.** Cuando la validación encuentra errores, ¿se impide ejecutar o se permite *Run anyway*?
7. **Carpetas por sección.** ¿Hay algún caso real en el que se usen las cuatro carpetas *Files directory*
   distintas? Si no, se podría simplificar a una sola carpeta de inputs (M3).
8. **Asistente.** ¿Prefieres que el asistente (M14) sustituya al diálogo actual o que convivan (asistente para
   nuevos usuarios, diálogo actual como *Advanced*)?
9. **Framework Processing de QGIS (M16).** ¿Hay usuarios que necesiten lanzar AnnAGNPS por lotes o desde
   scripts/Model Builder? Si no, propongo dejarlo para el final o descartarlo.
10. **Fuentes de clima.** ¿De dónde suelen sacar los datos climáticos (AEMET, estaciones propias, reanálisis…)?
    Para diseñar el importador (M15).
11. **Relaciones de IDs dudosas.** ¿`fert_app.Name_ID` referencia a `fert_ref.Reference_ID`? ¿`Crop_Growth_ID`
    se referencia desde algún fichero? ¿`Landuse_Type_ID` tiene una lista cerrada de valores (Cropland, Forest…)?
12. **Secciones no soportadas.** ¿Hace falta *Landslide Data* (está en el manual y no en el plugin)? ¿Qué formato
    tienen *Storm Type RFD/UPDRC* (el plugin no define sus columnas)?
13. **Riparian Buffer** aparece en la pestaña *General* pero lo produce AgBuf y se puede marcar *Provided by
    TopAGNPS*. ¿Lo dejamos ahí o lo movemos con los demás ficheros de cuenca (solo cambio de interfaz)?
14. **Ediciones de ficheros de TopAGNPS.** ¿Los usuarios editan a propósito los ficheros *Provided by TopAGNPS*
    (p.ej. retocar celdas) y esperan que se mantengan? Esto decide el comportamiento de M13.
