Input files (CSV) of the AnnAGNPS example watershed (Ohio, USA; Grand Lake St. Marys, Celina weather station),
distributed by USDA-ARS with AnnAGNPS (OH_AGNPS_Example_Watershed/4_Editor_DataSets/CSV_Input_Files).
Only the input files are kept. Change: Output_Units = 1 (SI) in simulation/annaid.csv.
Used by the 'Start from example' button of the Processing tab.
Change: Fertilizer_Application_ID "NsprWht" written as "NSprWht" in general/mansched.csv, as in general/fertapp.csv.

preprocessing_inputs.zip: the inputs of the TopAGNPS example (OH_AGNPS_Example_Watershed/1_TopAGNPS_DataSets),
without any output: DEM (DEDNM.asc + .prj), buffer and vegetation rasters and the control files TOPAGNPS.csv,
AGBUF.csv, PEG.csv, AgWet.csv (+ AgWet_Barrier_Points.csv). Used by the 'Start from example' buttons of the
Preprocessing and About tabs (it is extracted to Preprocessing_inputs of the project; TopAGNPS creates the outputs).
Change: DEDNM.prj replaced by the .prj of the example's soils map (NAD_1983_UTM_Zone_16N, EPSG:26916): the original one
had datum "unknown" and QGIS did not recognise it as EPSG:26916. buffer.prj and vegetation.prj added (same CRS).

gis/: soils (OH_Example_Watershed_Soils, soil type in column MUSYM) and land use (OH_Example_Watershed_Landuse, column
Landuse_ID) shapefiles of OH_AGNPS_Example_Watershed/2_GIS_Datasets. Copied to Preprocessing_inputs and chosen as the
soil and management maps by the 'Start from example' buttons of the Preprocessing and About tabs.
