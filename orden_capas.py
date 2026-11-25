# -*- coding: utf-8 -*-
"""Orden de las capas que el plugin añade al panel de capas.

Antes cada capa nueva se insertaba arriba del todo, así que la última descargada tapaba a las demás (p. ej. el mapa
de manejo, opaco, encima de la vegetación de los buffers). Ahora cada capa lleva un tipo, y se coloca respecto a las
otras capas del plugin según ese tipo, de abajo arriba:

    DEM  <  suelos  <  manejo / usos / parcelas  <  buffer  <  vegetación  <  salidas de TopAGNPS  <  resultados  <
    capas temporales (red de cauces para elegir el outlet, cuenca del outlet)

Criterio: lo continuo y que cubre todo (DEM) abajo, como fondo; los polígonos que cubren toda la cuenca (suelos,
manejo) encima; los rasters que solo tienen datos en una franja (buffer y vegetación de los cauces) encima de los
polígonos, para que se vean; y lo que se está mirando o hay que clicar, arriba del todo. Las capas del usuario (mapas
base, ortofotos...) no se mueven nunca, y las del plugin solo se colocan al añadirlas: si el usuario las reordena
después, se respeta.

El tipo se guarda como propiedad de la capa (se guarda con el proyecto de QGIS). Para capas sin la propiedad (de
proyectos anteriores, o añadidas por el usuario) se puede pasar una función que deduzca el tipo, p. ej. por el
desplegable de Preprocessing en el que está elegida.
"""

from qgis.core import QgsProject

PROPIEDAD = "qannagnps/tipo_capa"

#Cuanto mayor, más arriba en el panel de capas
RANGO = {
    "dem": 10,
    "soil": 30,
    "management": 40,
    "buffer": 55,
    "vegetation": 60,
    "topagnps": 80,
    "resultado": 85,
    "temporal": 100,
}


def marcar(objeto, tipo):
    """Guarda el tipo en una capa o en un nodo (grupo) del panel de capas"""
    objeto.setCustomProperty(PROPIEDAD, tipo)


def tipo_de(objeto):
    """Tipo guardado en una capa o nodo, o None"""
    try:
        tipo = objeto.customProperty(PROPIEDAD)
    except Exception:
        return None
    return tipo if tipo in RANGO else None


def _unidad(nodo, raiz):
    """Nodo que se mueve como un bloque: el grupo con tipo más alto que contiene a la capa (p. ej. el grupo
    "TopAGNPS watershed" entero), o la propia capa"""
    unidad = nodo
    padre = nodo.parent()
    while padre is not None and padre is not raiz:
        if tipo_de(padre) is not None:
            unidad = padre
        padre = padre.parent()
    return unidad


def _rango_nodo(nodo, raiz, inferir):
    unidad = _unidad(nodo, raiz)
    if unidad is not nodo:
        return unidad, RANGO[tipo_de(unidad)]
    capa = nodo.layer()
    tipo = tipo_de(capa) if capa is not None else None
    if tipo is None and inferir is not None and capa is not None:
        try:
            tipo = inferir(capa)
        except Exception:
            tipo = None
    return unidad, RANGO.get(tipo)


def posicion(rango, inferir=None, excluir=None):
    """(grupo padre, índice) en el que insertar un nodo de ese rango: encima de la primera capa del plugin (de arriba
    abajo) con rango menor o igual, o justo debajo de la última si todas son mayores, o arriba del todo si no hay
    ninguna"""
    raiz = QgsProject.instance().layerTreeRoot()
    ultima = None
    vistas = set()
    for nodo in raiz.findLayers():
        if excluir is not None and nodo.layerId() in excluir:
            continue
        unidad, rango_nodo = _rango_nodo(nodo, raiz, inferir)
        if rango_nodo is None or id(unidad) in vistas:
            continue
        vistas.add(id(unidad))
        padre = unidad.parent()
        if padre is None:
            continue
        if rango_nodo <= rango:
            return padre, padre.children().index(unidad)
        ultima = unidad
    if ultima is not None:
        padre = ultima.parent()
        return padre, padre.children().index(ultima) + 1
    return raiz, 0


def anadir_capa(capa, tipo, visible=True, inferir=None):
    """Añade la capa al proyecto en su sitio según su tipo (ver RANGO) y la marca con él. Devuelve el nodo"""
    marcar(capa, tipo)
    if tipo == "temporal":
        #Lo que hay que mirar o clicar ahora: encima de todo, también de las capas del usuario
        padre, indice = QgsProject.instance().layerTreeRoot(), 0
    else:
        padre, indice = posicion(RANGO[tipo], inferir, excluir={capa.id()})
    QgsProject.instance().addMapLayer(capa, False)
    nodo = padre.insertLayer(indice, capa)
    if nodo is not None and not visible:
        nodo.setItemVisibilityChecked(False)
    return nodo


def insertar_grupo(nombre, tipo, inferir=None):
    """Crea un grupo en su sitio según su tipo; el grupo se mueve como un bloque al colocar otras capas"""
    padre, indice = posicion(RANGO[tipo], inferir)
    grupo = padre.insertGroup(indice, nombre)
    marcar(grupo, tipo)
    return grupo


