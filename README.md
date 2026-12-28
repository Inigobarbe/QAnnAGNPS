<p align="center">
  <img src="images/logo.png" alt="QAnnAGNPS" width="420">
</p>

<p align="center">
  <b>The AnnAGNPS watershed model inside QGIS</b><br>
  Build, run, calibrate and compare models of runoff, soil erosion and diffuse pollution.
</p>

<p align="center">
  <a href="#installation"><img src="https://img.shields.io/badge/Install_in_QGIS-automatic_updates-589632?style=for-the-badge&logo=qgis&logoColor=white" alt="Install in QGIS with automatic updates"></a>
  &nbsp;
  <a href="https://github.com/Inigobarbe/QAnnAGNPS/releases/latest"><img src="https://img.shields.io/badge/Releases-download_qannagnps.zip-2b6cb0?style=for-the-badge&logo=github&logoColor=white" alt="Releases: download qannagnps.zip"></a>
</p>

> [!TIP]
> **Two ways to install.** Recommended: connect QGIS once to the QAnnAGNPS repository
> (`https://github.com/Inigobarbe/QAnnAGNPS/releases/latest/download/plugins.xml`) and every new version appears in
> **Plugins › Manage and Install Plugins › Upgradeable**. Or download `qannagnps.zip` from
> **[Releases](https://github.com/Inigobarbe/QAnnAGNPS/releases/latest)** each time.
> [Step by step](#installation) · [Pasos en español](#instalación)

<p align="center">
  <a href="https://github.com/Inigobarbe/QAnnAGNPS/releases/latest"><img src="https://img.shields.io/github/v/release/Inigobarbe/QAnnAGNPS?label=latest%20version" alt="Latest version"></a>
  <img src="https://img.shields.io/badge/QGIS-3.28%2B%20%7C%204.x-589632?logo=qgis&logoColor=white" alt="QGIS 3.28+ and 4">
  <img src="https://img.shields.io/badge/platform-Windows-0078d6" alt="Windows">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-CC%20BY--ND%204.0-lightgrey" alt="License CC BY-ND 4.0"></a>
</p>

---

QAnnAGNPS brings the USDA **AnnAGNPS** model (Annualized Agricultural Non-Point Source pollution model) and its terrain
processor **TopAGNPS** into QGIS, so the whole workflow of a watershed study is done from one place, without editing
the model input files by hand. AnnAGNPS is a continuous, daily simulation model that estimates how much runoff,
sediment, nitrogen, phosphorus, organic carbon and pesticides leave agricultural watersheds, where they come from and
how they respond to management.

<p align="center">
  <img src=".github/images/about.png" alt="QAnnAGNPS main window" width="760">
</p>

## Installation

You need **Windows** and **QGIS 3.28 or later** (QGIS 4 also works). The AnnAGNPS and TopAGNPS programs are
included in the plugin, so there is nothing else to install.

The easiest way is to add the QAnnAGNPS repository to QGIS once. QGIS then installs the plugin and tells you about
every new version, which you can install with one click.

1. In QGIS, open **Plugins › Manage and Install Plugins…** and go to **Settings**.
2. Under **Plugin repositories**, press **Add…** and fill in:
   - **Name:** `QAnnAGNPS`
   - **URL:** `https://github.com/Inigobarbe/QAnnAGNPS/releases/latest/download/plugins.xml`

   Press **OK**. The repository appears in the list as connected.
3. Go to the **All** tab, search for **QAnnAGNPS** and press **Install Plugin**.
4. Open QAnnAGNPS with its button in the toolbar, or from the **Vector › QAnnAGNPS** menu.

**Updating:** when a new version is published, QGIS shows it in the **Upgradeable** tab of the same window (and
QAnnAGNPS also shows a small message at the top of the map). Press **Upgrade Plugin**. Your projects are kept.

<details>
<summary>Without the repository: install from ZIP</summary>

1. **Download [qannagnps.zip](https://github.com/Inigobarbe/QAnnAGNPS/releases/latest/download/qannagnps.zip)**.
   Do not unzip it.
2. In QGIS, open **Plugins › Manage and Install Plugins… › Install from ZIP**, choose `qannagnps.zip` and press
   **Install Plugin**. QGIS may warn you that the plugin comes from outside its official repository: press **Yes**.
3. To update, do the same with the new `qannagnps.zip`: it replaces the old version.

Don't use the green **Code › Download ZIP** button of this page: that zip is the source code with a folder called
`QAnnAGNPS-master`, and QGIS can't load a plugin with that name.
</details>

The plugin checks for new versions at most once a day. It only asks GitHub which is the latest version and sends no
information about you or your projects.

## Instalación

Necesitas **Windows** y **QGIS 3.28 o posterior** (también funciona con QGIS 4). Los programas AnnAGNPS y TopAGNPS
vienen dentro del complemento, así que no hay que instalar nada más.

Lo más cómodo es añadir una vez el repositorio de QAnnAGNPS a QGIS. Así QGIS instala el complemento y te avisa de
cada versión nueva, que se instala con un clic.

1. En QGIS, abre **Complementos › Administrar e instalar complementos…** y ve a **Configuración**.
2. En **Repositorios de complementos**, pulsa **Añadir…** y rellena:
   - **Nombre:** `QAnnAGNPS`
   - **URL:** `https://github.com/Inigobarbe/QAnnAGNPS/releases/latest/download/plugins.xml`

   Pulsa **Aceptar**. El repositorio aparece en la lista como conectado.
3. Ve a la pestaña **Todos**, busca **QAnnAGNPS** y pulsa **Instalar complemento**.
4. Abre QAnnAGNPS con su botón de la barra de herramientas o desde el menú **Vectorial › QAnnAGNPS**.

**Actualizar:** cuando sale una versión nueva, QGIS la muestra en la pestaña **Actualizables** de la misma ventana (y
QAnnAGNPS también muestra un pequeño aviso encima del mapa). Pulsa **Actualizar complemento**. Tus proyectos se
conservan.

<details>
<summary>Sin el repositorio: instalar desde ZIP</summary>

1. **Descarga [qannagnps.zip](https://github.com/Inigobarbe/QAnnAGNPS/releases/latest/download/qannagnps.zip)**.
   No lo descomprimas.
2. En QGIS, abre **Complementos › Administrar e instalar complementos… › Instalar a partir de ZIP**, elige
   `qannagnps.zip` y pulsa **Instalar complemento**. Si QGIS avisa de que el complemento no viene del repositorio
   oficial, pulsa **Sí**.
3. Para actualizar, haz lo mismo con el `qannagnps.zip` nuevo: sustituye a la versión anterior.

No uses el botón verde **Code › Download ZIP** de esta página: ese zip es el código fuente, con una carpeta llamada
`QAnnAGNPS-master`, y QGIS no puede cargar un complemento con ese nombre.
</details>

## Getting started

In the **About** tab:

- **Getting Started** explains the workflow in a few steps.
- **Guided tour** walks you through every window of the plugin. Each window also has its own **Tour** button.
- **Start from example** fills a project with an example watershed that is ready to run, so you can see the whole
  workflow before using your own data.

## What it does

- **Preprocessing:** watershed delineation, drainage network and cells with TopAGNPS from a DEM, and the soil and
  management maps of each cell.
- **Automatic data download, with no registration:**
  - DEM: IGN for Spain, USGS 3DEP for the USA, and Copernicus GLO-30 worldwide.
  - Daily climate: NASA POWER and Open-Meteo and, in Navarra (Spain), the data measured by the weather stations of
    Meteo Navarra (Government of Navarra).
  - Land cover: ESA WorldCover.
  - Soils: ISRIC SoilGrids and, in Navarra (Spain), the 1:25,000 soil map of IDENA with the lab analyses of the
    Government of Navarra (soil database of ITACyL).
  - In Spain, the crops declared to the CAP (FEGA SIGPAC), to build crop rotations field by field.
- **Processing:** a guided editor for the AnnAGNPS input data, with sensible defaults and checks before running the
  model.
- **Results:** maps and graphs of runoff, erosion and nutrient losses by cell and over time, and ephemeral gully
  erosion.
- **Sensitivity and uncertainty analysis:** Sobol and Morris methods, run in parallel on all CPU cores.
- **Automatic calibration** against observed data, using Bayesian optimisation with NSE, KGE, RMSE or PBIAS. Part of the
  series can be kept as a test period, to check the calibrated model with data it has not seen.
- **Scenario analysis:** compare management practices, crops or climate against a baseline, with annual averages,
  percentage changes, seasonality, exceedance curves and a summary of every pollutant.

## Problems and suggestions

If something doesn't work or you have an idea, please
[open an issue](https://github.com/Inigobarbe/QAnnAGNPS/issues). Include the QGIS version, what you were doing,
and the message that appeared, if there was one.

## Citation

If you use QAnnAGNPS in your work, please cite the
[article that describes it](https://www.sciencedirect.com/science/article/pii/S136481522400029X).

## Authors and license

© 2026 Iñigo Barberena Ruiz, [Public University of Navarre (UPNA)](https://www.unavarra.es), Spain.

QAnnAGNPS is licensed under [Creative Commons Attribution-NoDerivatives 4.0 International (CC BY-ND 4.0)](LICENSE).
You can use it and share it as it is, also for commercial purposes, as long as you credit the author. You can't
distribute modified versions.

AnnAGNPS and TopAGNPS are developed by the USDA Agricultural Research Service.
