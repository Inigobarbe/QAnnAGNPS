# -*- coding: utf-8 -*-
"""
Registro único de los ficheros de entrada de AnnAGNPS (pestaña Processing y diálogo "AnnAGNPS Inputs").

Para cada uno de los 67 huecos del diálogo de inputs (ui/annagnps_inputs.ui) se guarda en un solo sitio:
la sección del master file ("Data Section ID"), la etiqueta, los objectName de sus widgets (campo de texto,
botón de buscar, de abrir/crear y de tabla), la subcarpeta de Processing_inputs, el nombre por defecto del
fichero, sus columnas, si AnnAGNPS lo exige y en qué tarjeta de la pestaña Processing se enseña.

Los campos de texto self.inputs.l_* siguen siendo la fuente de verdad (los usan guardar/cargar proyecto,
sensibilidad, calibración y escenarios); este módulo solo describe qué es cada uno. No importa Qt: las
funciones de lectura de CSV de abajo se pueden probar con el Python de QGIS sin abrir QGIS.

Las listas xxx_col (columnas de cada fichero) las lee también Documentation/generar_ayuda_columnas.py.
"""

import csv
import datetime
import os
from collections import namedtuple

#COLUMNAS DE CADA FICHERO (las que se ponen al crear el fichero o la tabla)
apond_col = ["Pond_ID","Cell_ID", "Pond_Area", "Pond_Depth", "Seepage_Rate", "Sediment_Delivery_Ratio", "Relative_Rotation_Year", "Mgmt_Schd_ID", "OC_Calib_Fctr", "N_Calib_Fctr", "P_Calib_Fctr", "Erosion_Calib_Fctr", "Input_Units_Code"]
cell_col = ["Cell_ID", "Soil_ID", "Mgmt_Field_ID", "Reach_ID", "Reach_Location_Code", "Cell_Area", "Time_of_Conc", "Avg_Elevation", "RCN_Calib_ID", "Avg_Land_Slope", "Aspect", "RUSLE_ls_Fctr", "RCN_Rtn_Calib_Fctr", "Secondary_Climate_File_ID", "Sheet_Flow_Mannings_n", "Geology_ID", "Conc_Flow_Slope", "Conc_Flow_Length", "Hydraulic_Geom_ID", "Conc_Flow_Hydraulic_Depth", "Conc_Flow_Mannings_n", "Sheet_Flow_Slope", "Sheet_Flow_Length", "Shallow_Conc_Flow_Slope", "Shallow_Conc_Flow_Length", "Delivery_Ratio", "Constant_USLE_C_Fctr", "Constant_USLE_P_Fctr", "All_OC_Calib_Fctr", "All_N_Calib_Fctr", "All_P_Calib_Fctr", "Sheet_and_Rill_Erosion_Calib_Fctr", "Gullies_Erosion_Calib_Fctr", "Input_Units_Code"]
classic_gully_col = ["Gully_ID", "Cell_ID", "Reach_ID", "Soil_ID", "Cell_Drainage_Area", "Reach_Drainage_Area", "Headcut_Depth", "Erosion_Coef", "Erosion_exp", "Delivery_Ratio", "Mgmt_Field_ID", "Cell_Drainage_Subarea", "Load_Calib_Fctr", "Rainfall/Runoff_Indicator", "Units_Indicator", "Gully_Location_Code", "OC_Calib_Fctr", "N_Calib_Fctr", "P_Calib_Fctr", "Erosion_Calib_Fctr", "Input_Units_Code"]
eg_col = ["Gully_ID", "Cell_ID", "Reach_ID", "Soil_ID", "Drainage_Area_to_Mouth", "Local_Drainage_Area", "Gully_Slope", "Critical_Shear_Stress", "Gully_Location_Code", "Mgmt_Field_ID", "Erosion_Depth", "Cells_Drainage_Subcell", "Hydraulic_Geometry_ID", "Width_Nachtergaele", "Width_Hydraulic_Geometry", "Width_Non-submerging_Tailwater", "Width_Woodwards_Equilibrium", "Width_Woodwards_Ultimate", "Width_Wells_Eq.9", "Delivery_Ratio", "Mannings_n", "Replant_Period", "OC_Calib_Fctr", "N_Calib_Fctr", "P_Calib_Fctr", "Erosion_Calib_Fctr", "Headcut_Migration_Barrier", "Headcut_Dtach/Erod_Coef_a", "Headcut_Dtach/Erod_Exp_Coef_b", "Max_Trapping_Efficiency", "Width_Wells_Eq.8", "Width_reserved_i", "Width_reserved_j", "Width_reserved_k", "Input_Units_Code"]
feedlot_col = ["Feedlot_ID", "Feedlot_Mgmt_ID", "Open_Area", "Paved_Ratio", "Roof_Area", "Upslope_Area", "Initial_N", "Initial_P", "Initial_OC", "Delta_N", "Delta_P", "Delta_OC", "Max_N", "Max_P", "Max_OC", "Pack_N", "Pack_P", "Pack_OC", "OC_Calib_Fctr", "N_Calib_Fctr", "P_Calib_Fctr", "Erosion_Calib_Fctr", "Cell_ID", "Cell_Buffer_Length", "Input_Units_Code"]
field_pond_col = ["Pond_ID", "Cell_ID", "Pond_Area", "Number_of_Rotation_Years", "Number_of_Gate_Operations", "Delivery_Ratio", "Volume_of_Release_Water", "Drain_Time", "Release_Rate", "Sediment_Conc", "Clay_Content", "Silt_Content", "N_Conc", "P_Conc", "OC_Conc", "Pesticide_Reference_ID", "Pesticide_Conc", "OC_Calib_Fctr", "N_Calib_Fctr", "P_Calib_Fctr", "Erosion_Calib_Fctr", "Input_Units_Code"]
impoundment_col = ["Impoundment_ID", "Infiltration", "Seepage", "Permanent_Pool_Depth", "Volume_Coef", "Volume_Exp", "Discharge_Coef", "Discharge_Exp", "Sed_Clean_Out_Depth", "Sed_Clean_Out_Year", "Reach_ID", "Input_Units_Code"]
point_source_col = ["Point_Source_ID", "Cell_ID", "Point_Flow", "Point_N", "Point_P", "Point_OC", "OC_Calib_Fctr", "N_Calib_Fctr", "P_Calib_Fctr", "Erosion_Calib_Fctr", "Input_Units_Code"]
reach_col = ["Reach_ID", "Receiving_Reach", "Vegetation_Code", "Elevation", "Slope", "Mannings_n", "Infiltration_Rate", "Hydraulic_Geom_ID", "Length", "Top_Width", "Flow_Depth", "Valley_Width", "Valley_Mannings_n", "Start_Diversion", "Stop_Diversion", "Travel_Time", "Clay_Scour_Code", "Silt_Scour_Code", "Sand_Scour_Code", "Small_Agg_Scour_Code", "Large_Agg_Scour_Code", "Valley_Clay_Scour_Code", "Valley_Silt_Scour_Code", "Valley_Sand_Scour_Code", "Valley_Small_Agg_Scour_Code", "Valley_Large_Agg_Scour_Code", "Delivery_Ratio", "Input_Units_Code"]
rice_col = ["RiceWQ_ID", "Cell_ID", "Pesticide_Reference_ID", "Intersected_Area", "Suspended_Sediment_Concentration", "Organic_Carbon_Partition_Coef", "Treated_Area_Filename", "RiceWQ_Loadings_Filename", "Carbon_to_Clay_Ratio"]
watershed_col = ["Wshd_Name", "Wshd_Description", "Wshd_Location", "Latitude", "Longitude"]
wetland_col = ["Wetland_ID", "Reach_ID", "Wetland_Area", "Initial_Water_Depth", "Min_Water_Depth", "Max_Water_Depth", "Water_Temperature", "Potential_Daily_Infiltration", "Weir_Coef", "Weir_Width", "Weir_Height", "Soluble_N_Conc", "Nitrate-N_Loss_Rate", "Nitrate-N_Loss_Rate_Coef", "Temperature_Coef", "Weir_Exp", "Input_Units_Code"]
out_cell_col = ["Cell_ID"]
out_feedlot_col = ["Feedlot_ID"]
out_field_pond_col = ["Field_Pond_ID"]
out_classic_gullies_col = ["Classic_Gully_ID"]
out_eg_col = ["Ephemeral_Gully_ID"]
out_impoundment_col = ["Impoundment_ID"]
out_point_source_col = ["Point_Source_ID"]
out_reach_col = ["Reach_ID"]
out_wet_col = ["Wetland_ID"]
apond_schedule_col = ["Pond_Mgmt_Schd_ID", "Month", "Day", "Year", "Water_Operation_Code", "Aquaculture_ID", "Crop_ID", "Planting_Type_Code", "Gate_Status", "Max_Pool_Depth", "Min_Pool_Depth", "Fill/Release_Vol", "Fill/Drain_Time", "Fill/Release_Rate", "Fill/Drain_All_Code", "Total_Sed_Conc", "Clay_Content", "Silt_Content", "Total_N", "Dissolved_N", "Total_P", "Dissolved_P", "Num_Pest_Apps", "Season_Adjust_Conc", "Sed_Conc_Winter", "Total_N_Winter", "Dissolved_N_Winter", "Total_P_Winter", "Dissolved_P_Winter", "Sed_Conc_Spring", "Total_N_Spring", "Dissolved_N_Spring", "Total_P_Spring", "Dissolved_P_Spring", "Sed_Conc_Summer", "Total_N_Summer", "Dissolved_N_Summer", "Total_P_Summer", "Dissolved_P_Summer", "Sed_Conc_Autumn", "Total_N_Autumn", "Dissolved_N_Autumn", "Total_P_Autumn", "Dissolved_P_Autumn", "Input_Units_Code"]
contour_col = ["Contour_ID", "Ridge_Height_Code", "Furrow_Slope", "Disturbed_Cover", "Consolidated_Cover", "Input_Units_Code"]
crop_col = ["Crop_ID", "Yield_Units_Harvested", "Residue_Mass_Ratio", "Surface_Decomp", "Sub-surface_Decomp", "USLE_C_Fctr", "Moisture_Depletion", "Residue_Adjust_Amt", "Crop_Residue_30%", "Crop_Residue_60%", "Crop_Residue_90%", "Annual_Crop_Code", "Legume_Code", "Senescence_Code", "Yield_Unit_Name", "Yield_Unit_Mass", "Harvest_C-N_Ratio", "Pre-Harvest_C-N_Ratio", "Harvest_Water", "N_Uptake", "P_Uptake", "Harvest_C-P_Ratio", "Pre-Harvest_C-P_Ratio", "Growth_Time_Ini", "Growth_Time_Dev", "Growth_Time_Mat", "Growth_Time_Sen", "Growth_N_Uptake_Ini", "Growth_N_Uptake_Dev", "Growth_N_Uptake_Mat", "Growth_N_Uptake_Sen", "Growth_P_Uptake_Ini", "Growth_P_Uptake_Dev", "Growth_P_Uptake_Mat", "Growth_P_Uptake_Sen", "Basal_Crop_Coef_Ini", "Basal_Crop_Coef_Dev", "Basal_Crop_Coef_Mid", "Basal_Crop_Coef_End", "Basal_Crop_Coef_Climate_Adjust", "Input_Units_Code"]
crop_growth_col = ["Crop_Growth_ID", "Root_Mass", "Canopy_Cover", "Rain_Fall_Height", "Input_Units_Code"]
feedlot_man_col = ["Mgmt_ID", "Month", "Day", "Year", "Pack_Remove_Ratio", "Pack_Start_N", "Pack_Start_P", "Pack_Start_OC", "Pack_Change_N", "Pack_Change_P", "Pack_Change_OC", "Input_Units_Code"]
fert_app_col = ["Application_ID", "Name_ID", "Application_Rate", "Depth", "Mixing_Code", "Input_Units_Code"]
fert_ref_col = ["Reference_ID", "Nitrite", "Nitrate", "Inorganic_N", "Organic_N", "Ammonia", "Mineral_Ammonia", "Elemental_P", "Soluble_P", "Inorganic_P", "Organic_P", "Organic_Matter", "Consistency_Code"]
geology_col = ["Geology_ID", "Delay_Time", "Water_Table", "Aquifer_Sat_Hyd_Conduct", "Vadose_Sat_Hyd_Conduct", "Porosity", "Field_Capacity", "Specific_Yield", "Thickness", "Soluble_N", "Soluble_P", "Input_Units_Code"]
hydgeom_col = ["Hydraulic_Geom_ID", "Channel_Length_Coef", "Channel_Length_Exp", "Channel_Width_Coef", "Channel_Width_Exp", "Channel_Depth_Coef", "Channel_Depth_Exp", "Valley_Width_Coef", "Valley_Width_Exp"]
irr_app_col = ["Application_ID","Season_End_Month", "Season_End_Day", "Season_End_Year", "Method_Code", "Water_Source", "Cycle_Duration", "Amount_Lost", "Application_Rate", "Tailwater_Recovery", "Depletion_Lower_Limit", "Application_Amount", "Area_Fraction", "Interval_Number", "Interval_Days", "Chemical_Multiple", "Sediment_Rate", "Depletion_Upper_Limit", "Input_Units_Code"]
manfield_col = ["Field_ID", "Landuse_Type_ID", "Mgmt_Schd_ID", "Greg_Yr_for_1st_Yr_of_Rotation", "Percent_Rock_Cover", "Interrill_Erosion_Code", "Random_Roughness", "Terrace_Horizontal_Distance", "Terrace_Grade", "Tile_Drain_ID", "Input_Units_Code"]
manoper_col = ["Mgmt_Operation_ID", "Effect_Code_01", "Effect_Code_02", "Effect_Code_03", "Effect_Code_04", "Effect_Code_05", "Residue_Cover_Remaining", "Residue_Weight_Remaining", "Area_Disturbed", "Initial_Random_Roughness", "Final_Random_Roughness", "Operation_Tillage_Depth", "Added_Surface_Residue", "Surface_Decomp", "Subsurface_Decomp", "Surface_Residue_30%", "Surface_Residue_60%", "Surface_Residue_90%", "Input_Units_Code"]
mansched_col = ["Mgmt_Schd_ID", "Event_Month", "Event_Day", "Event_Year", "Contour_ID", "New_Crop_ID", "Strip_Crop_ID", "New_Non-Crop_ID", "Curve_Number_ID", "Post_Event_Mannings_n", "Post_Event_Surface_Constant", "Operation_Residue_Change", "Fertilizer_Application_ID", "Irrigation_Application_ID", "Mgmt_Operation_ID", "Tile_Drain_Controlled_Status", "Tile_Drain_Controlled_Depth", "Input_Units_Code", "Pest_App_ID_1", "Pest_App_ID_2", "Pest_App_ID_3", "Pest_App_ID_4", "Pest_App_ID_5"]
non_crop_col = ["Non-Crop_ID", "Non-Crop_Description", "Annual_Root_Mass", "Annual_Cover_Ratio", "Annual_Rain_Fall_Height", "Surface_Cover_Residue", "USLE_C-Fctr", "Basal_Crop_Coef_Mid", "Growing_Season_Start_Month", "Growing_Season_Start_Day", "Growing_Season_End_Month", "Growing_Season_End_Day", "Basal_Crop_Coef_Climate_Adjust", "Input_Units_Code"]
pestapp_col = ["Application_ID", "Reference_ID", "Application_Rate", "Depth", "Mixing_Code", "Foliage_Fraction", "Soil_Fraction", "Input_Units_Code"]
pest_ref_col = ["Pesticide_Reference_ID", "Solubility", "Partition", "Soil_Half-life", "Foliage_Half-life", "Washoff", "Metabolite_ID", "Metabolite_Transformation", "Reach_Half-life"]
reach_nutrient_col = ["N_Half-life", "P_Half-life", "OC_Half-life"]
rip_buff_col = ["Buffer_ID", "Location_ID", "Vegetative_Type", "Buffer_Slope", "Max_Trap_Efficiency", "Eff_Wdth_Thru_Buffer", "Eff_Wdth_Along_Buffer", "Buffer_Location_Code", "Drainage_Area_to_Buffer", "Actual_Trap_Efficiency_Clay", "Actual_Trap_Efficiency_Silt", "Actual_Trap_Efficiency_Sand", "Actual_Trap_Efficiency_Sm_Agg", "Actual_Trap_Efficiency_Lg_Agg", "Fraction_Trapped_Clay", "Fraction_Trapped_Silt", "Fraction_Trapped_Sand", "Fraction_Trapped_Sm_Agg", "Fraction_Trapped_Lg_Agg", "Input_Units_Code"]
run_curve_col = ["Curve_Number_ID", "CN_A", "CN_B", "CN_C", "CN_D"]
soil_col = ["Soil_ID", "Hydrologic_Soil_Group", "K_Factor", "Albedo", "Time_to_Consolidation", "Impervious_Depth", "Specific_Gravity", "Initial_Soil_Conditions_ID", "Soil_Name", "Soil_Texture", "Number_of_Soil_Layers", "Input_Units_Code"]
soil_layer_col = ["Soil_ID", "Layer_Number", "Layer_Depth", "Bulk_Density", "Clay_Ratio", "Silt_Ratio", "Sand_Ratio", "Rock_Ratio", "Very_Fine_Sand_Ratio", "CaCO3_Content", "Saturated_Conductivity", "Field_Capacity", "Wilting_Point", "Volcanic_Code", "Base_Saturation", "Unstable_Aggregate_Ratio", "pH", "Organic_Matter_Ratio", "Organic_N_Ratio", "Inorganic_N_Ratio", "Organic_P_Ratio", "Inorganic_P_Ratio", "Soil_Structure_Code", "Input_Units_Code"]
strip_crop_col = ["Strip_Crop_ID", "P_Factor", "Delivery_Ratio"]
tile_drain_col = ["Tile_Drain_ID", "Drain_Rate", "Invert_Depth", "Input_Units_Code"]
climate_station_col = ["Version", "Input_Units_Code", "Climate_Station_Name", "Beginning_Climate_Date", "Ending_Climate_Date", "Latitude", "Longitude", "Elevation", "Temperature_Lapse_Rate", "Precipitation_N", "Global_Storm_Type_ID", "1st_Elevation_Difference", "1st_Elevation_Rain_Factor", "2nd_Elevation_Difference", "2nd_Elevation_Rain_Factor", "2_Yr_24_hr_Precipitation", "Calibration_or_Areal_Correction_Coefficient", "Calibration_or_Areal_Correction_Exponent", "Minimum_Interception_Evaporation", "Maximum_Interception_Evaporation", "Winter_Storm_Type_ID", "Spring_Storm_Type_ID", "Summer_Storm_Type_ID", "Autumn_Storm_Type_ID"]
climate_daily_col = ["Month", "Day", "Year", "Max_Air_Temperature", "Min_Air_Temperature", "Precip", "Dew_Point", "Sky_Cover", "Wind_Speed", "Wind_Direction", "Solar_Radiation", "Storm_Type_ID", "Potential_ET", "Actual_ET", "Actual_EI", "Input_Units_Code"]
ei_per_col = ["EI_Pct_01", "EI_Pct_02", "EI_Pct_03", "EI_Pct_04", "EI_Pct_05", "EI_Pct_06", "EI_Pct_07", "EI_Pct_08", "EI_Pct_09", "EI_Pct_10", "EI_Pct_11", "EI_Pct_12", "EI_Pct_13", "EI_Pct_14", "EI_Pct_15", "EI_Pct_16", "EI_Pct_17", "EI_Pct_18", "EI_Pct_19", "EI_Pct_20", "EI_Pct_21", "EI_Pct_22", "EI_Pct_23", "EI_Pct_24"]
storm_type_rfd_col = [""]
storm_type_updrc_col = [""]
annaid_col = ["Version","Input_Units","Output_Units","CCHE1D_Output_Units","Screen_Output_Units"]
global_error_col = ["Keyword_ID", "Warning_Min", "Warning_Max"]
global_ids_col = ["Hdct_Detachment_Coef_a", "Hdct_Detachment_Exp_Coef_b", "Urban_Repair_Month", "Urban_Repair_Day", "Urban_Repair_Year", "Cropland_Repair_Month", "Cropland_Repair_Day", "Cropland_Repair_Year", "Forest_Repair_Month", "Forest_Repair_Day", "Forest_Repair_Year", "Pasture_Repair_Month", "Pasture_Repair_Day", "Pasture_Repair_Year", "Rangeland_Repair_Month", "Rangeland_Repair_Day", "Rangeland_Repair_Year", "Hdct_Erodibility_Coef_a", "Hdct_Erodibility_Exp_Coef_b", "Width_Nachtergaele", "Width_Hydraulic_Geometry", "Width_Non-submerging_Tailwater", "Width_Woodwards_Equilibrium", "Width_Woodwards_Ultimate", "Width_Wells_Eq.9", "Erosion_Vrfy", "Hydrograph_Vrfy", "Nickpoint_Vrfy", "Repair_Dates_Vrfy", "Sed_Yield_to_Gully_Mouth_Vrfy", "Sed_Yield_to_Rcvg_Reach_Vrfy", "Min_Interception_Evaporation", "Max_Interception_Evaporation", "Detention_Coef_a", "Detention_Coef_b", "RCN_Convergence_Tolerance", "RCN_Max_Iterations", "Avbl_Soil_Moist_Ratio_AMC_II", "Max_Avbl_Sed_Conc_for_Sht_Flw", "Max_Avbl_Sed_Conc_for_Conc_Flw", "AA_Unit_Area_Baseflow", "RCN_Calib_Only", "Calculate_Baseflow", "FAO_ET_Enhancement", "Basal_Crop_Coef_Climate_Adjust", "Wshd_Storm_Type_ID", "Dflt_Geology_ID", "Dflt_Hydraulic_Geom_ID", "Dflt_Init_Soil_Conditions_ID", "Dflt_Crop_RCN_ID", "Dflt_Non-Crop_RCN_ID", "Width_Wells_Eq.8", "Width_Reserved_i", "Width_Reserved_j", "Width_Reserved_k", "Critical_Shear_Stress", "RUSLE2_Flag", "Dflt_RUSLE2_ID", "Input_Units_Code"]
pesticide_initial_col = ["Initial_Pesticide_ID","Crop_Initial_Amount_1","Crop_Initial_Amount_2","Non-Crop_Initial_Amount_1", "Non-Crop_Initial_Amount_2"]
pl_calibration_col = ["OC_All_Sources", "OC_Sheet_and_Rill", "OC_Feedlot", "OC_Point_Source", "OC_Gully", "OC_Pond", "OC_Irrigation", "N_All_Sources", "N_Sheet_and_Rill", "N_Feedlot", "N_Point_Source", "N_Gully", "N_Pond", "N_Irrigation", "P_All_Sources", "P_Sheet_and_Rill", "P_Feedlot", "P_Point_Source", "P_Gully", "P_Pond", "P_Irrigation", "Sediment_All_Sources", "Sediment_Sheet_and_Rill", "Sediment_Feedlot", "Sediment_Point_Source", "Sediment_Gully", "Sediment_Pond", "Sediment_Irrigation"]
rcn_col = ["RCN_Calib_ID","Target_AA_Direct_Runoff_Load","RCN_Retention_Fctr","Reach_ID_Site","Reach_Ratio","Avbl_Soil_Moist_AMC_II","Input_Units_Code"]
sim_col = ["Simulation_Begin_Month", "Simulation_Begin_Day", "Simulation_Begin_Year", "Simulation_End_Month", "Simulation_End_Day", "Simulation_End_Year", "Rainfall_Fctr", "10-Year_EI", "EI_Number", "Irrigation_Climate_Code", "Soil_Moisture_Steps", "Annual_K_Fctr_Code", "Variable_K_Fctr_Code", "Number_Init_Years", "Init_Method_Code", "Winter_Bouts", "Input_Units_Code"]
soil_initial_col = ["Initial_Soil_Conditions_ID", "Inorganic_N_1" ,"Inorganic_N_2", "Inorganic_P_1","Inorganic_P_2", "Soil_Moisture_1","Soil_Moisture_2", "Organic_Matter_1","Organic_Matter_2","Organic_N_1","Organic_N_2", "Organic_P_1","Organic_P_2", "Surface_Residue", "Mannings_n", "Snow_Depth", "Snow_Density", "Surface_Constant", "Input_Units_Code"]
rusle2_col = ["RUSLE2_ID","RUSLE2_Filename","RUSLE2_Erosion_Flag"]
out_global_col = ["Glbl_All_V3_csv", "Glbl_All_V3_dpp", "Glbl_All_V3_npt", "Glbl_All_V3_sim", "Glbl_All_V3_txt", "Log_to_File", "Log_to_Screen", "Warning_File", "V1/2_Output_Files", "Reserved", "Glbl_All_Cells", "Glbl_All_Feedlots", "Glbl_All_Fld_Ponds", "Glbl_All_Gullies", "Glbl_All_Pt_Srcs", "Glbl_All_Reaches", "Glbl_All_Impound", "Glbl_All_Wetlands", "Glbl_All_AA_Nutr", "Glbl_All_AA_Pest", "Reserved", "Reserved", "Glbl_All_AA_Sed", "Glbl_All_AA_Wtr", "Glbl_All_EV_Nutr", "Glbl_All_EV_Pest", "Glbl_All_EV_Sed", "Glbl_All_EV_Wtr", "Reserved", "Reserved", "Glbl_All_V2/3_Mass", "Glbl_All_V2/3_Ratio", "Glbl_All_V2/3_UA", "Reserved", "V2_Concepts", "Reserved", "V2_AA", "V2_EV", "V1_AA", "V1_EV"]
out_csv_col = ["All_Evt_Lds_Cell_to_DS_Rchs", "All_AA", "All_Events", "All_N", "All_OC", "All_Pesticides", "All_P", "All_Sediment", "All_Water", "AA_N_Ld_Cel_to_DS_Rchs", "AA_N_Ld_in_Rchs", "AA_N_Yld_Cel_to_Rcv_Rch", "AA_OC_Ld_Cel_to_DS_Rchs", "AA_OC_Ld_in_Rchs", "AA_OC_Yld_Cel_to_Rc_v_Rch", "AA_Pest_Ld_Cel_to_DS_Rchs", "AA_Pest_Ld_in_Rchs", "AA_Pest_Yld_Cel_to_Rcv_Rch", "AA_P_Ld_Cel_to_DS_Rchs", "AA_P_Ld_in_Rchs", "AA_P_Yld_Cel_to_Rcv_Rch", "AA_BB_Eros_in_Rch", "AA_BB_Ld_in_DS_Rchs", "AA_Eros_in_Cels", "AA_Gly_Yld_Cel_to_Rcv_Rch", "AA_LS_Eros_in_Cels", "AA_LS_Ld_Cels_to_DS_Rchs", "AA_LS_Ld_in_DS_Rchs", "AA_LS_Yld_Cel_to_Rc_v_Rch", "AA_Rill_Eros_in_Cels", "AA_SR_Yld_Cel_to_Rc_v_Rch", "AA_Wtr_Ld_Cel_to_DS_Rchs", "AA_Wtr_Ld_in_DS_Rc_hs", "AA_Wtr_Yld_Cel_to_Rcv_Rch", "N_Evt_Ld_Cel_to_DS_Rchs", "N_Evt_Ld_in_Rchs", "N_Evt_Yld_Cel_to_Rcv_Rch", "OC_Evt_Ld_Cel_to_DS_Rchs", "OC_Evt_Ld_in_Rchs", "OC_Evt_Yld_Cel_to_Rc_v_Rch", "Pest_Evt_Ld_Cel_to_DS_Rchs", "Pest_Evt_Ld_in_Rchs", "Pest_Evt_Yld_Cel_to_Rcv_Rch", "P_Evt_Ld_Cel_to_DS_Rchs", "P_Evt_Ld_in_Rchs", "P_Evt_Yld_Cel_to_Rcv_Rch", "Sed_Evt_BB_Eros_in_Rch", "Sed_Evt_BB_Ld_in_DS_Rchs", "Sed_Evt_Gly_Eros_in_Cels", "Sed_Evt_Gly_Yld_Cel_to_Rcv_Rch", "Sed_Evt_LS_Eros_in_Cels", "Sed_Evt_LS_Ld_Cel_to_DS_Rchs", "Sed_Evt_LS_Ld_in_Rc_hs", "Sed_Evt_LS_Yld_Cel_to_Rcv_Rch", "Sed_Evt_SR_Eros_in_C_els", "Sed_Evt_SR_Yld_Cel_to_Rcv_Rch", "Wtr_Evt_Ld_Cel_to_DS_Rchs", "Wtr_Evt_Ld_in_DS_Rc_hs", "Wtr_Evt_Pk_Disch_in_DS_Rch", "Wtr_Evt_Yld_Cel_to_Rcv_Rch","Wtr_Evt_Baseflow"]
out_dpp_col = ["Acc_Setup", "Cell_Initial", "Cell_TOC", "Crp_Grwth", "Data_Prep_Pointers", "Weather", "Opr_Rotation", "Pest_Metabolite", "Process_Flag", "Quadrature", "Hydraulic_Geom", "Rch_Routing", "Rch_TOC", "RUSLE_C_Fctr", "RUSLE_C_Fctr_SC", "Canopy_Cover", "Crp_Residue", "Dead_Roots", "PreProc_C_Fctr", "Dom_Contour", "EI_Pcts", "RUSLE_Grwth_Days", "RUSLE_Init_Loc_Oprs", "RUSLE_K_Fctr", "Reserved", "RUSLE_Non-crp_C_Fctr", "RUSLE_Num_SLyr_SR es", "RUSLE_P_Fctr", "RUSLE_P_Fctr_Cntrs", "RUSLE_P_Fctr_Strp", "RUSLE_P_Fctr_Strp_R ot", "RUSLE_Prior_LU", "RUSLE_Res_Coef", "RUSLE_Seg_Res", "RUSLE_Setup_Prd_Seg", "RUSLE_Soil_Moisture", "RUSLE_Surf_Cover", "RUSLE_Surf_Rough", "RUSLE_Unique_Res", "Sed_Part_Distrib", "Seg_EI_Prcp", "Setup_Seg", "Soil_Comp_Surf", "Soil_Comp_Lyrs", "Storm_Types", "Climate_Daily_Wthr", "Eph_Gully_Info", "RUSLE2_Info"]
out_inver_col = ["AnnAGNPS_ID","Cell","Climate_Station","Contour","Crop","Feedlot","Fertilizer","Mgmt_Seq","Field_Pond","Glbl_Output_Opts","Gully","Hydraulic_Geom","Impoundment","Irrigation","Landuse_Ref","Reserved","Output_Options","Pesticide","Point_Source","Reach","Runoff_Curve_Num","Simulation_Period","Soil_Actual_Surface","Strip_Crop","Tile_Drain","Mgmt_Field","Mgmt_Sched","Mgmt_Opr","Soil_Actual_Layers","Aquaculture_Pond","Aquaculture_Pond_Mg mt_Schd_A","Glbl_Err/Wrn","Soil_Init_Cond","Pest_Init_Cond","Wetland","Riparian_Buffers","RUSLE2"]
out_sim_col = ["Cell_Components","Conversion_Units","Sht/Rill_Eros_Sed_Yld","Feedlots","Insitu_N_Inorg","Insitu_N_Org","Insitu_Residue","Insitu_OC","Insitu_P_Inorg","Insitu_P_Org","Insitu_Soil_Moist_Daily ","Irrigation","Pesticide_App","Pesticide_Insitu","Gully","Reach_Acc_Mass","Reach_Acc_Ratio","LS_Yld_All_Srcs","Reach_Ld_Nutr","Reserved","Reach_Ld_Sed","Reach_Ld_Wtr","Impound_Routing_A","Reserved","Reach_Routing_Pest","Reach_Routing","Reach_Routing_Wtr","Runoff_Curve_Num","Schd_Oprs","Soil_Part_Distrib","Pond_Release/Yield","Winter_Thermal","Reserved","USLE_Params","Baseflow","Insitu_Soil_Moist_Wsh d_Sum","Wetland_Effects","Pot_ET_Adjust","LS_Rnof_All_Srcs","Riparian_Buffers"]
out_aa_col = ["Reserved", "Reserved", "Reserved", "Reserved", "Reserved", "Reserved", "AA_Gullies(erosion)", "Reserved", "Reserved", "AA_N_Ld_Mass", "AA_N_Ld_Ratio", "AA_N_Ld_UA", "AA_N_Yld_Mass", "AA_N_Yld_Ratio", "AA_N_Yld_UA", "AA_OC_Ld_Mass", "AA_OC_Ld_Ratio", "AA_OC_Ld_UA", "AA_OC_Yld_Mass", "AA_OC_Yld_Ratio", "AA_OC_Yld_UA", "Reserved", "Reserved", "Reserved", "Reserved", "Reserved", "Reserved", "AA_P_Ld_Mass", "AA_P_Ld_Ratio", "AA_P_Ld_UA", "AA_P_Yld_Mass", "AA_P_Yld_Ratio", "AA_P_Yld_UA", "Reserved", "Reserved", "Reserved", "AA_Sed_Eros_Mass", "AA_Sed_Eros_Ratio", "AA_Sed_Eros_UA", "AA_Sed_Ld_Mass", "AA_Sed_Ld_Ratio", "AA_Sed_Ld_UA", "AA_Sed_Yld_Mass", "AA_Sed_Yld_Ratio", "AA_Sed_Yld_UA", "AA_Wtr_Ld_Mass", "AA_Wtr_Ld_Ratio", "AA_Wtr_Ld_UA", "AA_Wtr_Yld_Mass", "AA_Wtr_Yld_Ratio", "AA_Wtr_Yld_UA"]
out_ev_col = ["Reserved","Reserved","Reserved","Reserved","Reserved","Reserved","Reserved","Reserved","Reserved","EV_N_Ld_Mass","EV_N_Ld_Ratio","EV_N_Ld_UA","EV_N_Yld_Mass","EV_N_Yld_Ratio","EV_N_Yld_UA","EV_OC_Ld_Mass","EV_OC_Ld_Ratio","EV_OC_Ld_UA","EV_OC_Yld_Mass","EV_OC_Yld_Ratio","EV_OC_Yld_UA","Reserved","Reserved","Reserved","Reserved","Reserved","Reserved","EV_P_Ld_Mass","EV_P_Ld_Ratio","EV_P_Ld_UA","EV_P_Yld_Mass","EV_P_Yld_Ratio","EV_P_Yld_UA","Reserved","Reserved","Reserved","EV_Sed_Eros_Mass","EV_Sed_Eros_Ratio","EV_Sed_Eros_UA","EV_Sed_Ld_Mass","EV_Sed_Ld_Ratio","EV_Sed_Ld_UA","EV_Sed_Yld_Mass","EV_Sed_Yld_Ratio","EV_Sed_Yld_UA","EV_Wtr_Ld_Mass","EV_Wtr_Ld_Ratio","EV_Wtr_Ld_UA","EV_Wtr_Yld_Mass","EV_Wtr_Yld_Ratio","EV_Wtr_Yld_UA","EV_LS_Rnof_All_Srcs","EV_LS_Yld_All_Srcs","EV_Gullies_Erosion"]
out_tbl_col = ["CCHE1D", "CONCEPTS_XML", "Gaging_Station_Hyd", "REMM", "Gaging_Station_Evt"]
out_minmax_col = ["Min_Evt_Date","Max_Evt_Date","Max_Number_Evts","Min_Rnof_Evt","Min_Rnof_Cell","Min_Rnof_Outlet","Min_Subarea_ID","Max_Subarea_ID","Subarea_Units_Positn","Max_Vrfy_File_Access","Max_Vrfy_File_Bytes","Input_Units_Code"]


#SUBCARPETA DE Processing_inputs DE CADA SECCIÓN Y SU CAMPO "Files directory" EN EL DIÁLOGO DE INPUTS
CARPETAS_SECCION = {"watershed":"l_1","general":"l_23","climate":"l_47","simulation":"l_53"}

#Valor que se escribe en el campo de los ficheros que salen de TopAGNPS (Preprocessing_outputs)
#Texto que se pone en el campo de un fichero que se toma de lo que ha creado TopAGNPS en Preprocessing (casilla
#"TopAGNPS"). Antes era "-- Provided by TopAGNPS --", que no se entendía bien; los proyectos guardados con ese texto
#se cargan con el nuevo (TEXTOS_TOPAGNPS_ANTIGUOS)
TEXTO_TOPAGNPS = "Created by TopAGNPS"
TEXTOS_TOPAGNPS_ANTIGUOS = ("-- Provided by TopAGNPS --",)

#seccion: "Data Section ID" del master file. linea/buscar/abrir/tabla: objectName en annagnps_inputs.ui.
#carpeta: subcarpeta de Processing_inputs. fichero: nombre por defecto. obligatorio: AnnAGNPS lo exige siempre
#(los que solo hacen falta si otro fichero usa sus IDs están en DEPENDENCIAS). tarjeta: tarjeta de la pestaña
#Processing donde se enseña (None: solo en el diálogo avanzado). topagnps: casilla "Provided by TopAGNPS".
Entrada = namedtuple("Entrada", "seccion etiqueta linea buscar abrir tabla carpeta fichero columnas obligatorio tarjeta topagnps")

def _e(seccion, etiqueta, n_linea, prefijo, n_buscar, n_abrir, n_tabla, carpeta, fichero, columnas,
       obligatorio=False, tarjeta=None, topagnps=None):
    return Entrada(seccion, etiqueta, f"l_{n_linea}", f"{prefijo}{n_buscar}", f"{prefijo}{n_abrir}",
                   f"{prefijo}t{n_tabla}", carpeta, fichero, columnas, obligatorio, tarjeta, topagnps)

#El orden es el de los huecos del diálogo de inputs (y el de las listas que se construyen en initGui): no cambiarlo
ENTRADAS = [
    #WATERSHED
    _e("Aquaculture Pond Data","Aquaculture pond",2,"w",1,22,1,"watershed","aqua_pond.csv",apond_col),
    _e("Cell Data","Cells",3,"w",2,23,2,"watershed","AnnAGNPS_Cell_Data_Section.csv",cell_col,True,"watershed","checkBox"),
    _e("Classic Gully Data","Classic gullies",4,"w",3,24,3,"watershed","classic_gully.csv",classic_gully_col),
    _e("Ephemeral Gully Data","Ephemeral gullies",5,"w",4,25,4,"watershed","AnnAGNPS_Ephemeral_Gully_Data_Section.csv",eg_col,False,"watershed","checkBox_2"),
    _e("Feedlot Data","Feedlots",6,"w",5,26,5,"watershed","feedlot.csv",feedlot_col),
    _e("Field Pond Data","Field ponds",7,"w",6,27,6,"watershed","field_pond.csv",field_pond_col),
    _e("Impoundment Data","Impoundments",8,"w",7,28,7,"watershed","impoundment.csv",impoundment_col),
    _e("Point Source Data","Point sources",9,"w",8,29,8,"watershed","point_source.csv",point_source_col),
    _e("Reach Data","Reaches",10,"w",9,30,9,"watershed","AnnAGNPS_Reach_Data_Section.csv",reach_col,True,"watershed","checkBox_3"),
    _e("RiceWQ Data","RiceWQ",11,"w",10,31,10,"watershed","rice.csv",rice_col),
    _e("Watershed Data","Watershed data",12,"w",11,32,11,"watershed","watershed_data.csv",watershed_col,True,"simulation"),
    _e("Wetland Data","Wetlands",13,"w",12,33,12,"watershed","wetland.csv",wetland_col,False,"watershed","checkBox_5"),
    _e("Output Options - Cell","Output options - cells",14,"w",13,34,13,"watershed","out_cells.csv",out_cell_col),
    _e("Output Options - Feedlot","Output options - feedlots",15,"w",14,35,14,"watershed","out_feedlots.csv",out_feedlot_col),
    _e("Output Options - Field Pond","Output options - field ponds",16,"w",15,36,15,"watershed","out_field_ponds.csv",out_field_pond_col),
    _e("Output Options - Classic Gully","Output options - classic gullies",17,"w",16,37,16,"watershed","out_classic_gullies.csv",out_classic_gullies_col),
    _e("Output Options - Ephemeral Gully","Output options - ephemeral gullies",18,"w",17,38,17,"watershed","out_eg.csv",out_eg_col),
    _e("Output Options - Impoundment","Output options - impoundments",19,"w",18,39,18,"watershed","out_impoundments.csv",out_impoundment_col),
    _e("Output Options - Point Source","Output options - point sources",20,"w",19,40,19,"watershed","out_point_sources.csv",out_point_source_col),
    _e("Output Options - Reach","Output options - reaches",21,"w",20,41,20,"watershed","out_reaches.csv",out_reach_col),
    _e("Output Options - Wetland","Output options - wetlands",22,"w",21,42,21,"watershed","out_wetlands.csv",out_wet_col),
    #GENERAL
    _e("Aquaculture Schedule Data","Aquaculture pond schedule",24,"g",1,24,1,"general","aq_pond_schedule.csv",apond_schedule_col),
    _e("Contour Data","Contour",25,"g",2,25,2,"general","contour.csv",contour_col,False,"management"),
    _e("Crop Data","Crop",26,"g",3,26,3,"general","crop.csv",crop_col,False,"management"),
    _e("Crop Growth Data","Crop growth",27,"g",4,27,4,"general","crop_growth.csv",crop_growth_col,False,"management"),
    _e("Feedlot Management Data","Feedlot management",28,"g",5,28,5,"general","feedlot_man.csv",feedlot_man_col),
    _e("Fertilizer Application Data","Fertilizer application",29,"g",6,29,6,"general","fert_app.csv",fert_app_col,False,"management"),
    _e("Fertilizer Reference Data","Fertilizer reference",30,"g",7,30,7,"general","fert_ref.csv",fert_ref_col,False,"management"),
    _e("Geology Data","Geology",31,"g",8,31,8,"general","geology.csv",geology_col),
    _e("Hydraulic Geometry Data","Hydraulic geometry",32,"g",9,32,9,"general","hyd_geom.csv",hydgeom_col),
    _e("Irrigation Application Data","Irrigation application",33,"g",10,33,10,"general","irr_app.csv",irr_app_col,False,"management"),
    _e("Management Field Data","Management field",34,"g",11,34,11,"general","manfield.csv",manfield_col,True,"management"),
    _e("Management Operation Data","Management operation",35,"g",12,35,12,"general","manoper.csv",manoper_col,False,"management"),
    _e("Management Schedule Data","Management schedule",36,"g",13,36,13,"general","mansched.csv",mansched_col,True,"management"),
    _e("Non-Crop Data","Non-crop",37,"g",14,37,14,"general","non_crop.csv",non_crop_col,False,"management"),
    _e("Pesticide Application Data","Pesticide application",38,"g",15,38,15,"general","pest_app.csv",pestapp_col,False,"management"),
    _e("Pesticide Reference Data","Pesticide reference",39,"g",16,39,16,"general","pest_ref.csv",pest_ref_col,False,"management"),
    _e("Reach Nutrient Half-life Data","Reach nutrient half-life",40,"g",17,40,17,"general","reach_nutr.csv",reach_nutrient_col),
    _e("Riparian Buffer Data","Riparian buffers",41,"g",18,41,18,"general","rip_buff.csv",rip_buff_col,False,"watershed","checkBox_4"),
    _e("Runoff Curve Number Data","Runoff curve number",42,"g",19,42,19,"general","run_curve.csv",run_curve_col,True,"management"),
    _e("Soil Data","Soil",43,"g",20,43,20,"general","soil.csv",soil_col,True,"soils"),
    _e("Soil Layer Data","Soil layers",44,"g",21,44,21,"general","soil_layer.csv",soil_layer_col,True,"soils"),
    _e("Strip Crop Data","Strip crop",45,"g",22,45,22,"general","strip_crop.csv",strip_crop_col,False,"management"),
    _e("Tile Drain Data","Tile drain",46,"g",23,46,23,"general","tile_drain.csv",tile_drain_col,False,"management"),
    #CLIMATE
    _e("CLIMATE DATA - STATION","Climate station",48,"c",1,6,1,"climate","climate_station.csv",climate_station_col,True,"climate"),
    _e("CLIMATE DATA - DAILY","Daily climate",49,"c",2,7,2,"climate","climate_daily.csv",climate_daily_col,True,"climate"),
    _e("EI Pct Data","EI percentage",50,"c",3,8,3,"climate","ei_percentage.csv",ei_per_col),
    _e("STORM TYPE DATA - RFD","Storm type RFD",51,"c",4,9,4,"climate","storm_type_rfd.csv",storm_type_rfd_col),
    _e("STORM TYPE DATA - UPDRC","Storm type UPDRC",52,"c",5,10,5,"climate","storm_type_updrc.csv",storm_type_updrc_col),
    #SIMULATION
    _e("AnnAGNPS ID","AnnAGNPS ID",54,"s",1,19,1,"simulation","annaid.csv",annaid_col,True,"simulation"),
    _e("Global Error and Warning Limits Data","Global error and warning limits",55,"s",2,20,2,"simulation","glob_error.csv",global_error_col),
    _e("Global IDs Factors and Flags Data","Global IDs, factors and flags",56,"s",3,21,3,"simulation","glob_id.csv",global_ids_col,False,"simulation"),
    _e("Pesticide Initial Conditions Data","Pesticide initial conditions",57,"s",4,22,4,"simulation","pest_init.csv",pesticide_initial_col),
    _e("PL Calibration Data","PL calibration",58,"s",5,23,5,"simulation","pl_cal.csv",pl_calibration_col),
    _e("RCN Calibration Data","RCN calibration",59,"s",6,24,6,"simulation","rcn_cal.csv",rcn_col),
    _e("Simulation Period Data","Simulation period",60,"s",7,25,7,"simulation","sim_period.csv",sim_col,True,"simulation"),
    _e("Soil Initial Conditions Data","Soil initial conditions",61,"s",8,26,8,"simulation","soil_init.csv",soil_initial_col,False,"soils"),
    _e("RUSLE2 Data","RUSLE2",62,"s",9,27,9,"simulation","rusle2.csv",rusle2_col),
    _e("Output Options - Global","Output options - global",63,"s",10,28,10,"simulation","out_glob.csv",out_global_col),
    _e("Output Options - CSV","Output options - CSV",64,"s",11,29,11,"simulation","out_csv.csv",out_csv_col),
    _e("Output Options - DPP","Output options - data preparation",65,"s",12,30,12,"simulation","out_dp.csv",out_dpp_col),
    _e("Output Options - NPT","Output options - input verification",66,"s",13,31,13,"simulation","out_input.csv",out_inver_col),
    _e("Output Options - SIM","Output options - simulation",67,"s",14,32,14,"simulation","out_sim.csv",out_sim_col),
    _e("Output Options - AA","Output options - AA",68,"s",15,33,15,"simulation","out_aa.csv",out_aa_col),
    _e("Output Options - EV","Output options - EV",69,"s",16,34,16,"simulation","out_ev.csv",out_ev_col),
    _e("Output Options - TBL","Output options - TBL",70,"s",17,35,17,"simulation","out_tbl.csv",out_tbl_col),
    _e("Output Options - MN/MX","Output options - min/max",71,"s",18,36,18,"simulation","out_minmax.csv",out_minmax_col),
]

ENTRADA_POR_SECCION = {e.seccion: e for e in ENTRADAS}

#Orden de las filas de annagnps_master.csv (el que tenía antes el plugin, para que el master no cambie)
ORDEN_MASTER = ["AnnAGNPS ID","Aquaculture Pond Data","Aquaculture Schedule Data","Cell Data","Classic Gully Data",
    "Contour Data","Crop Data","Crop Growth Data","Ephemeral Gully Data","Feedlot Data","Feedlot Management Data",
    "Fertilizer Application Data","Fertilizer Reference Data","Field Pond Data","Geology Data",
    "Global Error and Warning Limits Data","Global IDs Factors and Flags Data","Hydraulic Geometry Data","Impoundment Data",
    "Irrigation Application Data","Management Field Data","Management Operation Data","Management Schedule Data",
    "Non-Crop Data","Pesticide Application Data","Pesticide Initial Conditions Data","Pesticide Reference Data",
    "PL Calibration Data","Point Source Data","RCN Calibration Data","Reach Data","Reach Nutrient Half-life Data",
    "Runoff Curve Number Data","Simulation Period Data","Soil Data","Soil Layer Data","Soil Initial Conditions Data",
    "Strip Crop Data","Tile Drain Data","Watershed Data","EI Pct Data","STORM TYPE DATA - RFD","STORM TYPE DATA - UPDRC",
    "Output Options - Global","Output Options - AA","Output Options - EV","Output Options - CSV","Output Options - DPP",
    "Output Options - NPT","Output Options - SIM","Output Options - TBL","Output Options - MN/MX","Output Options - Cell",
    "Output Options - Feedlot","Output Options - Field Pond","Output Options - Classic Gully",
    "Output Options - Ephemeral Gully","Output Options - Impoundment","Output Options - Point Source",
    "Output Options - Reach","Output Options - Wetland","CLIMATE DATA - STATION","CLIMATE DATA - DAILY","Wetland Data",
    "Riparian Buffer Data","RUSLE2 Data","RiceWQ Data"]

#Ficheros que solo hacen falta si otro usa sus IDs (columna "Dependent" de la tabla de secciones de
#Input_Specifications.pdf): (sección que los usa, columnas donde los usa, sección que tiene que estar puesta)
DEPENDENCIAS = [
    ("Management Schedule Data",["New_Crop_ID"],"Crop Data"),
    ("Management Schedule Data",["New_Non-Crop_ID"],"Non-Crop Data"),
    ("Management Schedule Data",["Mgmt_Operation_ID"],"Management Operation Data"),
    ("Management Schedule Data",["Curve_Number_ID"],"Runoff Curve Number Data"),
    ("Management Schedule Data",["Contour_ID"],"Contour Data"),
    ("Management Schedule Data",["Strip_Crop_ID"],"Strip Crop Data"),
    ("Management Schedule Data",["Fertilizer_Application_ID"],"Fertilizer Application Data"),
    ("Management Schedule Data",["Irrigation_Application_ID"],"Irrigation Application Data"),
    ("Management Schedule Data",[f"Pest_App_ID_{i}" for i in range(1,6)],"Pesticide Application Data"),
    ("Fertilizer Application Data",["Name_ID"],"Fertilizer Reference Data"),
    ("Pesticide Application Data",["Reference_ID"],"Pesticide Reference Data"),
    ("Management Field Data",["Tile_Drain_ID"],"Tile Drain Data"),
    ("Soil Data",["Initial_Soil_Conditions_ID"],"Soil Initial Conditions Data"),
]

#Campos sencillos de la tarjeta Simulation que van a una columna de un fichero de una sola fila. Se escriben en
#el fichero al ejecutar (no al editarlos), como CAMPOS_PREPROCESAMIENTO con los control files:
#(objectName en dialog_base.ui, sección del fichero, columnas, tipo)
CAMPOS_PROCESAMIENTO = [
    ("date_sim_start","Simulation Period Data",["Simulation_Begin_Month","Simulation_Begin_Day","Simulation_Begin_Year"],"fecha"),
    ("date_sim_end","Simulation Period Data",["Simulation_End_Month","Simulation_End_Day","Simulation_End_Year"],"fecha"),
    ("combo_output_units","AnnAGNPS ID",["Output_Units"],"unidades"),
    ("line_watershed_name","Watershed Data",["Wshd_Name"],"texto"),
]
#Valores que se ponen en los ficheros de una fila que se crean nuevos desde la pestaña (además de los campos)
VALORES_FICHERO_NUEVO = {
    "AnnAGNPS ID": {"Version":"5.51","Input_Units":"1","Output_Units":"1"},
    "Simulation Period Data": {"Input_Units_Code":"1"},
}

assert len(ENTRADAS) == 67 and sorted(ORDEN_MASTER) == sorted(ENTRADA_POR_SECCION)


#LECTURA DE CSV (sin Qt)

#Caché de lectura de CSV: {ruta: (firma, resultado)}. Las tarjetas de Processing leen el mismo fichero decenas de veces
#cada vez que se actualizan (formato, IDs de cada columna...): con un fichero de manejo de decenas de miles de filas
#(p. ej. un calendario por parcela de la PAC) eran varios segundos. La firma (fecha y tamaño) hace que un fichero
#cambiado se lea otra vez
_CACHE_CSV = {}
_CACHE_IDS = {}
_MAX_CACHE = 24


def _firma(ruta):
    try:
        estado = os.stat(ruta)
    except OSError:
        return None
    return estado.st_mtime_ns, estado.st_size


def _guardar_cache(cache, clave, valor):
    if len(cache) >= _MAX_CACHE:
        cache.pop(next(iter(cache)))
    cache[clave] = valor


def leer_filas_csv(ruta):
    """Header and rows of a CSV as text, or None if it can't be read. Encoding: UTF-8 (with or without BOM) if
    it is valid UTF-8, otherwise ISO-8859-1 (how the rest of the plugin reads the AnnAGNPS CSV files).
    Cached while the file doesn't change; the caller gets its own copy of the rows (some callers change them)."""
    clave = os.path.normcase(os.path.abspath(ruta))
    firma = _firma(ruta)
    guardado = _CACHE_CSV.get(clave)
    if firma is not None and guardado is not None and guardado[0] == firma:
        cabecera, filas = guardado[1]
        return list(cabecera), [list(f) for f in filas]
    try:
        with open(ruta, "rb") as fichero:
            contenido = fichero.read()
    except OSError:
        return None
    try:
        texto = contenido.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = contenido.decode("ISO-8859-1")
    filas = [fila for fila in csv.reader(texto.splitlines()) if any(c.strip() for c in fila)]
    resultado = ([c.strip() for c in filas[0]], filas[1:]) if filas else ([], [])
    if firma is not None:
        _guardar_cache(_CACHE_CSV, clave, (firma, resultado))
    return list(resultado[0]), [list(f) for f in resultado[1]]


def problema_formato_csv(ruta, columnas_esperadas=None):
    """(level, message) if a CSV that can be read is not in the format AnnAGNPS needs, else None. The usual cases:
    an empty file, a file saved from Excel in Spanish (";" between columns and decimal comma: AnnAGNPS only reads
    commas), or a file that has nothing to do with this input (most of its columns are missing)."""
    leido = leer_filas_csv(ruta)
    if leido is None:
        return None
    cabecera, filas = leido
    if not cabecera:
        return "error", "the file is empty."
    if len(cabecera) == 1 and ";" in cabecera[0]:
        return "error", ("its columns are separated by \";\" (Excel in Spanish saves CSV files like this) but AnnAGNPS "
                         "needs commas. Open it in Excel and save it as \"CSV UTF-8 (comma delimited)\", with a point "
                         "for decimals, or edit it with the table button.")
    if columnas_esperadas:
        normalizar = lambda c: "".join(ch for ch in c.lower() if ch.isalnum())
        presentes = {normalizar(c) for c in cabecera}
        esperadas = [c for c in columnas_esperadas if normalizar(c)]
        encontradas = [c for c in esperadas if normalizar(c) in presentes]
        if esperadas and len(encontradas) < max(1, len(esperadas) // 2):
            faltan = [c for c in esperadas if normalizar(c) not in presentes]
            return "warning", ("it doesn't look like the right file: it doesn't have most of the columns of this input "
                               f"(missing {', '.join(faltan[:5])}{'...' if len(faltan) > 5 else ''}).")
    comas = campos_con_coma(ruta, maximo=1)
    if comas:
        fila, columna, valor = comas[0]
        return "info", (f"a value has a comma inside (row {fila}, {columna}: \"{valor[:60]}\"). AnnAGNPS splits every "
                        "line at the commas and would stop, so before running it the plugin replaces the commas inside "
                        "the values by \";\" in this file.")
    return None


def normalizar_id(valor):
    """ID as text, comparable between files: "1.00000" (how the plugin writes the cell file) -> "1"."""
    valor = str(valor).strip()
    if valor.lower() in ("", "nan", "none", "null"):
        return ""
    try:
        numero = float(valor)
        if numero.is_integer():
            return str(int(numero))
    except ValueError:
        pass
    return valor


def ids_columnas(ruta, columnas):
    """Distinct, non-empty IDs of the given columns of a CSV (normalized with normalizar_id). None if the file
    can't be read; columns that don't exist are ignored (the column names are compared ignoring case).
    Cached while the file doesn't change."""
    clave = (os.path.normcase(os.path.abspath(ruta)), tuple(c.lower() for c in columnas))
    firma = _firma(ruta)
    guardado = _CACHE_IDS.get(clave)
    if firma is not None and guardado is not None and guardado[0] == firma:
        return set(guardado[1])
    leido = leer_filas_csv(ruta)
    if leido is None:
        return None
    cabecera, filas = leido
    cabecera = [c.lower() for c in cabecera]
    indices = [cabecera.index(c.lower()) for c in columnas if c.lower() in cabecera]
    ids = set()
    #normalizar_id una sola vez por valor distinto: en un calendario por parcela se repiten mucho
    vistos = {}
    for fila in filas:
        for i in indices:
            if i < len(fila):
                texto = fila[i]
                valor = vistos.get(texto)
                if valor is None:
                    valor = vistos[texto] = normalizar_id(texto)
                if valor:
                    ids.add(valor)
    if firma is not None:
        _guardar_cache(_CACHE_IDS, clave, (firma, frozenset(ids)))
    return ids


def problemas_crecimiento(ruta, maximo=24):
    """Problems of the crop growth file (Input_Specifications, CROP GROWTH DATA): each crop has 1 to 24 records
    (one per 15 days from planting) and the records of a crop must be contiguous. List of texts, empty if none."""
    leido = leer_filas_csv(ruta)
    if not leido or not leido[0]:
        return []
    cabecera, filas = leido
    cabecera = [c.lower() for c in cabecera]
    if "crop_growth_id" not in cabecera:
        return []
    col = cabecera.index("crop_growth_id")
    orden, cuenta, separados = [], {}, set()
    for fila in filas:
        cultivo = normalizar_id(fila[col]) if col < len(fila) else ""
        if not cultivo:
            continue
        if cultivo in cuenta and orden[-1] != cultivo:
            separados.add(cultivo)
        cuenta[cultivo] = cuenta.get(cultivo, 0) + 1
        orden.append(cultivo)
    problemas = []
    muchos = sorted(c for c, n in cuenta.items() if n > maximo)
    if muchos:
        problemas.append(f"Crops with more than {maximo} growth records (AnnAGNPS reads at most {maximo}, one per 15 days): "
                         + ", ".join(f"{c} ({cuenta[c]})" for c in muchos) + ".")
    if separados:
        problemas.append("The growth records of these crops are not all together (they must be in consecutive rows): "
                         + ", ".join(sorted(separados)) + ".")
    return problemas


def numero_filas(ruta):
    #Filas de datos (sin la cabecera) de un CSV, o None si no se puede leer
    leido = leer_filas_csv(ruta)
    return None if leido is None else len(leido[1])


def valores_primera_fila(ruta):
    #{columna: valor} de la primera fila de datos de un CSV de una sola fila ({} si no tiene filas, None si no se lee)
    leido = leer_filas_csv(ruta)
    if leido is None:
        return None
    cabecera, filas = leido
    if not filas:
        return {}
    fila = filas[0] + [""] * (len(cabecera) - len(filas[0]))
    return {columna: fila[i].strip() for i, columna in enumerate(cabecera)}


def fecha_de_valores(valores, columnas):
    """datetime.date from the month/day/year columns of a row ({column: text}), or None if any is empty or wrong."""
    try:
        mes, dia, anio = (int(float(valores.get(c, ""))) for c in columnas)
        return datetime.date(anio, mes, dia)
    except (TypeError, ValueError):
        return None


def periodo_clima_diario(ruta):
    """(first date, last date, number of days) of a daily climate CSV (columns Month, Day, Year), as
    datetime.date, or None if it can't be read or has no valid dates."""
    leido = leer_filas_csv(ruta)
    if leido is None:
        return None
    cabecera, filas = leido
    cabecera = [c.lower() for c in cabecera]
    if not all(c in cabecera for c in ("month", "day", "year")):
        return None
    im, idia, ia = cabecera.index("month"), cabecera.index("day"), cabecera.index("year")
    fechas = []
    for fila in filas:
        try:
            fechas.append(datetime.date(int(float(fila[ia])), int(float(fila[im])), int(float(fila[idia]))))
        except (ValueError, IndexError):
            continue
    if not fechas:
        return None
    return min(fechas), max(fechas), len(fechas)


#Factor entre las unidades inglesas de RUSLE (100 ft·tonf·in/(acre·h·año)) y las del SI (MJ·mm/(ha·h·año))
R_INGLES_A_SI = 17.02
#EI_Number para una distribución de EI propia, en el fichero EI PERCENTAGE DATA: los 1-149 son curvas de EEUU
#incluidas en AnnAGNPS y los > 400 son para suelo helado (Input_Specifications.pdf, SIMULATION PERIOD DATA)
EI_NUMBER_PROPIO = 150


def lluvia_diaria(ruta):
    """[(datetime.date, precipitation in mm)] of a daily climate CSV (Month, Day, Year, Precip; inches if most of its
    rows have Input_Units_Code 0), or None if it can't be read"""
    leido = leer_filas_csv(ruta)
    if leido is None:
        return None
    cabecera, filas = leido
    columnas = {c.lower(): i for i, c in enumerate(cabecera)}
    if not all(c in columnas for c in ("month", "day", "year", "precip")):
        return None
    codigo = columnas.get("input_units_code")
    codigos = [f[codigo].strip() for f in filas if codigo is not None and codigo < len(f)]
    pulgadas = codigos.count("0") > codigos.count("1")
    datos = []
    for f in filas:
        try:
            fecha = datetime.date(int(float(f[columnas["year"]])), int(float(f[columnas["month"]])),
                                  int(float(f[columnas["day"]])))
            lluvia = float(f[columnas["precip"]])
        except (ValueError, IndexError):
            continue
        datos.append((fecha, max(lluvia, 0.0) * (25.4 if pulgadas else 1.0)))
    return datos


def rusle_desde_clima(ruta):
    """RUSLE climate values of the SIMULATION PERIOD DATA estimated from the daily rainfall of a climate CSV, in SI
    units, or None if it has less than a year of data: {"R", "EI10", "pct" (24 cumulative EI percentages, for EI
    PERCENTAGE DATA), "P" (mean annual precipitation, mm), "anios"}.
    - R (Rainfall_Fctr, MJ·mm/(ha·h·yr)): Renard & Freimund (1994), from the mean annual precipitation P:
      R = 0.0483·P^1.61 (P <= 850 mm), R = 587.8 - 1.219·P + 0.004105·P² (P > 850 mm).
    - Daily erosivity: EI = a·Pd^1.81 (Richardson et al., 1983) for the erosive days (>= 12.7 mm, Wischmeier &
      Smith; all rainy days if there are none), with a such that it adds up to R per year on average.
    - EI percentages: cumulative share of that erosivity at the end of each of the 24 periods of RUSLE (days 1-15
      and 16-end of each month).
    - 10-Year_EI: EI of the 10-year return period, Gumbel fit (method of moments) to the largest daily EI of each
      year; with less than 3 years, the largest daily EI."""
    datos = lluvia_diaria(ruta)
    if not datos:
        return None
    datos.sort()
    dias = len(datos)
    anios_completos = {}
    for fecha, _ in datos:
        anios_completos[fecha.year] = anios_completos.get(fecha.year, 0) + 1
    completos = [a for a, n in anios_completos.items() if n >= 330]
    if completos:
        lluvias = [sum(p for f, p in datos if f.year == a) for a in completos]
        p_anual = sum(lluvias) / len(lluvias)
        anios = len(completos)
    else:
        anios = dias / 365.25
        if anios < 1:
            return None
        p_anual = sum(p for _, p in datos) / anios
    if p_anual <= 0:
        return None
    r = 0.0483 * p_anual ** 1.61 if p_anual <= 850 else 587.8 - 1.219 * p_anual + 0.004105 * p_anual ** 2
    r = min(max(r, 0.0), 34100.0)
    erosivos = [(f, p) for f, p in datos if p >= 12.7] or [(f, p) for f, p in datos if p > 0]
    if not erosivos or r <= 0:
        return None
    total = sum(p ** 1.81 for _, p in erosivos)
    a = r * (dias / 365.25) / total
    #Distribución en los 24 periodos (1-15 y 16-fin de cada mes)
    periodos = [0.0] * 24
    maximos = {}
    for f, p in erosivos:
        ei = a * p ** 1.81
        periodos[(f.month - 1) * 2 + (0 if f.day <= 15 else 1)] += ei
        maximos[f.year] = max(maximos.get(f.year, 0.0), ei)
    suma = sum(periodos)
    acumulado, pct = 0.0, []
    for valor in periodos:
        acumulado += valor
        pct.append(round(100.0 * acumulado / suma, 2))
    pct[-1] = 100.0
    #EI de 10 años: Gumbel por momentos con los máximos anuales (solo los años completos, si los hay)
    serie = [maximos.get(y, 0.0) for y in completos] if len(completos) >= 3 else list(maximos.values())
    if len(serie) >= 3:
        media = sum(serie) / len(serie)
        desviacion = (sum((x - media) ** 2 for x in serie) / (len(serie) - 1)) ** 0.5
        ei10 = media + 1.3046 * desviacion  #K de Gumbel para T = 10 años
    else:
        ei10 = max(serie)
    ei10 = min(max(ei10, 0.0001), 34100.0)
    return {"R": r, "EI10": ei10, "pct": pct, "P": p_anual, "anios": anios}


def texto_annagnps(valor):
    """A value as AnnAGNPS can read it in its CSV input files: AnnAGNPS splits each line at every comma and doesn't
    understand quotes, so a text with a comma (written by csv between quotes, e.g. a description "buildings, roads")
    was read as several fields and stopped it ("The number of parameters specified in the header record is (14) but
    the number found for this data record is (17)"). Commas become ";", quotes and line breaks are taken out"""
    if valor is None:
        return ""
    if not isinstance(valor, str):
        return valor
    return valor.replace(",", ";").replace('"', "").replace("\r", " ").replace("\n", " ")


def fila_annagnps(fila):
    """texto_annagnps for every value of a row (dict or list)"""
    if isinstance(fila, dict):
        return {k: texto_annagnps(v) for k, v in fila.items()}
    return [texto_annagnps(v) for v in fila]


def campos_con_coma(ruta, maximo=3):
    """Values of a CSV that have a comma inside (between quotes): AnnAGNPS doesn't read them (see texto_annagnps).
    [(row number, column, value)], at most maximo"""
    leido = leer_filas_csv(ruta)
    if leido is None:
        return []
    cabecera, filas = leido
    encontrados = []
    for n, fila in enumerate(filas, start=2):
        for i, valor in enumerate(fila):
            if "," in valor:
                encontrados.append((n, cabecera[i] if i < len(cabecera) else f"column {i + 1}", valor))
                if len(encontrados) >= maximo:
                    return encontrados
    return encontrados


def quitar_comas_csv(ruta):
    """Rewrites a CSV whose values have commas inside (between quotes) with texto_annagnps in every value, keeping
    its encoding (and BOM). Returns the number of values changed (0: the file is not touched)"""
    if not campos_con_coma(ruta, maximo=1):
        return 0
    with open(ruta, "rb") as fichero:
        contenido = fichero.read()
    try:
        texto = contenido.decode("utf-8-sig")
        codificacion = "utf-8-sig" if contenido.startswith(b"\xef\xbb\xbf") else "utf-8"
    except UnicodeDecodeError:
        texto, codificacion = contenido.decode("ISO-8859-1"), "ISO-8859-1"
    cambiados = 0
    lineas = []
    for fila in csv.reader(texto.splitlines()):
        nueva = [texto_annagnps(v) for v in fila]
        cambiados += sum(1 for a, b in zip(fila, nueva) if a != b)
        lineas.append(",".join(nueva))
    with open(ruta, "w", encoding=codificacion, newline="") as fichero:
        fichero.write("\n".join(lineas) + "\n")
    return cambiados


def quitar_comas_inputs(carpeta):
    """Before every AnnAGNPS execution in carpeta (a Processing_inputs folder): the input files listed in its
    annagnps_master.csv that have commas inside a value are fixed (quitar_comas_csv), so AnnAGNPS never stops with
    "The number of parameters specified in the header record is (14) but the number found for this data record is
    (17)", also with files written before the plugin replaced those commas. [(file, values changed)]"""
    leido = leer_filas_csv(os.path.join(carpeta, "annagnps_master.csv"))
    if not leido:
        return []
    arreglados = []
    for fila in leido[1]:
        if len(fila) < 2 or not fila[1].strip():
            continue
        nombre = fila[1].strip()
        ruta = nombre if os.path.isabs(nombre) else os.path.normpath(os.path.join(carpeta, nombre))
        if not ruta.lower().endswith(".csv") or not os.path.isfile(ruta):
            continue
        try:
            cambiados = quitar_comas_csv(ruta)
        except (OSError, csv.Error):
            continue
        if cambiados:
            arreglados.append((ruta, cambiados))
    return arreglados


def escribir_valores_fila(ruta, columnas_nuevas, valores):
    """Writes valores ({column: text}) in the first row of a one-row CSV, keeping the rest of the file as it is
    (as text, so e.g. "2" isn't rewritten as "2.00000"). If the file doesn't exist it's created with the columns
    columnas_nuevas. Columns that don't exist are added at the end."""
    leido = leer_filas_csv(ruta) if os.path.exists(ruta) else None
    codificacion = "utf-8"
    if leido is None:
        #Sin espacios sobrantes, como queda al volver a escribirlo (leer_filas_csv los quita): out_sim_col tiene
        #"Insitu_Soil_Moist_Daily ", así que un out_sim.csv nuevo salía con esa columna repetida al final (la de
        #valores, sin espacio) y cambiaba al reescribirlo en la siguiente ejecución o al guardar el proyecto, que
        #entonces avisaba de que "The Processing inputs have changed since the last execution of AnnAGNPS"
        cabecera, filas = [c.strip() for c in columnas_nuevas], []
    else:
        cabecera, filas = leido
        #Se reescribe con la misma codificación que tenía (con BOM si lo tenía)
        with open(ruta, "rb") as fichero:
            contenido = fichero.read()
        try:
            contenido.decode("utf-8")
            codificacion = "utf-8-sig" if contenido.startswith(b"\xef\xbb\xbf") else "utf-8"
        except UnicodeDecodeError:
            codificacion = "ISO-8859-1"
    for columna in valores:
        if columna not in cabecera:
            cabecera.append(columna)
    if not filas:
        filas = [[""] * len(cabecera)]
    fila = filas[0] + [""] * (len(cabecera) - len(filas[0]))
    for columna, valor in valores.items():
        fila[cabecera.index(columna)] = texto_annagnps(valor)
    filas[0] = fila
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", newline="", encoding=codificacion) as fichero:
        escritor = csv.writer(fichero)
        escritor.writerow(cabecera)
        escritor.writerows(filas)


#Columnas de Output Options - Global sin las que AnnAGNPS no escribe AnnAGNPS_AA.csv, o lo escribe sin los valores por
#celda. Comprobado con AnnAGNPS v6.00.r.058 y el ejemplo de Ohio: vacías (el valor por defecto) sale entero aunque
#las demás sean F; con F en las tres unidades, o en V2_AA y las Glbl_All_AA_*, no sale, y el modelo acaba sin errores.
#Se vacían y no se ponen a T: con T escriben además el detalle de cada elemento (1445 ficheros y 43 MB en vez de 77 y 4).
#Solo V2_AA va a T, que no añade nada: una fila de datos toda vacía para a AnnAGNPS con un error
COLUMNAS_RESUMEN_AA = ("V2_AA", "Glbl_All_V2/3_Mass", "Glbl_All_V2/3_Ratio", "Glbl_All_V2/3_UA", "Glbl_All_Cells",
                       "Glbl_All_Feedlots", "Glbl_All_Fld_Ponds", "Glbl_All_Gullies", "Glbl_All_Pt_Srcs",
                       "Glbl_All_Reaches", "Glbl_All_Impound", "Glbl_All_Wetlands")


def asegurar_resumen_aa(carpeta_processing):
    """Before running AnnAGNPS: empties (default value) the COLUMNAS_RESUMEN_AA that are F in the Output Options -
    Global file of the annagnps_master.csv of carpeta_processing, so that AnnAGNPS_AA.csv is always written. The rest of the
    options aren't changed. Returns the columns that were F"""
    leido = leer_filas_csv(os.path.join(carpeta_processing, "annagnps_master.csv"))
    if leido is None:
        return []
    activadas = []
    for fila in leido[1]:
        if len(fila) < 2 or fila[0].strip().lower() != "output options - global" or not fila[1].strip():
            continue
        ruta = os.path.join(carpeta_processing, fila[1].strip().lstrip(".\\/"))
        valores = (valores_primera_fila(ruta) if os.path.isfile(ruta) else None) or {}
        cambios = {c: "" for c, v in valores.items()
                   if c.strip() in COLUMNAS_RESUMEN_AA and v and not v.upper().startswith("T")}
        if cambios:
            activadas += [c.strip() for c in cambios]
            cambios["V2_AA"] = "T"
            escribir_valores_fila(ruta, out_global_col, cambios)
    return activadas
