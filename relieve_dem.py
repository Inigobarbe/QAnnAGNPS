# -*- coding: utf-8 -*-
"""Estilo de relieve para un DEM recién descargado: colores hipsométricos (verde en los valles, ocre y marrón en las
laderas, casi blanco en las cumbres) y, encima, un sombreado multidireccional en modo multiplicar. Con solo el DEM se
distinguen así los valles, las divisorias y la posible cuenca antes de ejecutar TopAGNPS.

Son dos capas del mismo fichero dentro de un grupo: la de colores (la que se elige como DEM raster) y la de sombras.
"""

from qgis.core import (Qgis, QgsRasterLayer, QgsColorRampShader, QgsRasterShader, QgsSingleBandPseudoColorRenderer,
                       QgsHillshadeRenderer, QgsRasterDataProvider)
from qgis.PyQt.QtGui import QColor, QPainter

#Rampa hipsométrica suave: (posición entre el mínimo y el máximo, color)
RAMPA = [(0.00, "#2f6b4f"), (0.15, "#5f9a5c"), (0.35, "#a9c27a"), (0.55, "#e6d9a2"),
         (0.75, "#c49a66"), (0.90, "#9a7356"), (1.00, "#f3efe8")]
OPACIDAD_SOMBRA = 0.55
#Exageración vertical del sombreado: en zonas suaves las divisorias apenas se ven con 1
EXAGERACION = 2.0


def _rango(capa, z_min=None, z_max=None):
    """Mínimo y máximo para los colores: corte acumulado del 1-99 % (que unos pocos picos o huecos no se coman la
    rampa); si falla, los valores dados o las estadísticas"""
    try:
        minimo, maximo = capa.dataProvider().cumulativeCut(1, 0.01, 0.99)
        if maximo > minimo:
            return minimo, maximo
    except Exception:
        pass
    if z_min is not None and z_max is not None and z_max > z_min:
        return z_min, z_max
    estadisticas = capa.dataProvider().bandStatistics(1)
    return estadisticas.minimumValue, max(estadisticas.maximumValue, estadisticas.minimumValue + 1)


def _suavizar(capa, temprano=False):
    #Remuestreo bilineal al acercarse (sin escalones de píxel) y medio al alejarse
    try:
        proveedor = capa.dataProvider()
        proveedor.setZoomedInResamplingMethod(QgsRasterDataProvider.ResamplingMethod.Bilinear)
        proveedor.setZoomedOutResamplingMethod(QgsRasterDataProvider.ResamplingMethod.Average)
        if temprano:
            capa.setResamplingStage(Qgis.RasterResamplingStage.Provider)
    except Exception:
        pass


def colorear(capa, z_min=None, z_max=None):
    """Colores hipsométricos en la capa del DEM"""
    minimo, maximo = _rango(capa, z_min, z_max)
    funcion = QgsColorRampShader(minimo, maximo)
    funcion.setColorRampItemList([
        QgsColorRampShader.ColorRampItem(minimo + (maximo - minimo) * pos, QColor(color),
                                         f"{minimo + (maximo - minimo) * pos:.0f} m")
        for pos, color in RAMPA])
    funcion.setClip(False)
    sombreador = QgsRasterShader()
    sombreador.setRasterShaderFunction(funcion)
    renderer = QgsSingleBandPseudoColorRenderer(capa.dataProvider(), 1, sombreador)
    renderer.setClassificationMin(minimo)
    renderer.setClassificationMax(maximo)
    capa.setRenderer(renderer)
    _suavizar(capa)
    capa.triggerRepaint()


def capa_sombreado(capa, nombre=None):
    """Capa de sombras del mismo fichero que el DEM, para poner encima de él"""
    sombra = QgsRasterLayer(capa.source(), nombre or f"{capa.name()} (relief shading)")
    if not sombra.isValid():
        return None
    renderer = QgsHillshadeRenderer(sombra.dataProvider(), 1, 315, 40)
    renderer.setMultiDirectional(True)
    renderer.setZFactor(EXAGERACION)
    sombra.setRenderer(renderer)
    sombra.setOpacity(OPACIDAD_SOMBRA)
    sombra.setBlendMode(QPainter.CompositionMode.CompositionMode_Multiply)
    #Remuestreo antes de calcular las sombras (en el proveedor): si no, al ver el DEM alejado las sombras salen de
    #celdas sueltas y aparece una rejilla fina (aliasing)
    _suavizar(sombra, temprano=True)
    return sombra
