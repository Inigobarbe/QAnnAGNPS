# -*- coding: utf-8 -*-
"""Conexión a internet de las descargas (DEM, clima, suelos, usos, cultivos, FEGA) con el proxy de QGIS.

Las descargas usan urllib y GDAL (/vsicurl/), que no saben nada de lo que se pone en QGIS en Settings > Options >
Network: sin esto, en una red que obliga a salir por un proxy (universidades, empresas) las descargas fallaban
aunque QGIS (mapas base, instalador de complementos...) sí conectara. Si en QGIS el proxy es el del sistema o no
hay proxy, no se cambia nada: urllib ya usa el proxy de Windows y GDAL el de las variables de entorno."""

import urllib.request
from urllib.parse import quote, urlsplit

try:
    from qgis.core import QgsNetworkAccessManager
    from qgis.PyQt.QtNetwork import QNetworkProxy
except ImportError: #fuera de QGIS (pruebas)
    QgsNetworkAccessManager = None


def proxy_qgis(url=""):
    """URL del proxy puesto a mano en las opciones de red de QGIS ("http://usuario:clave@host:puerto"), o None si no
    hay, si es el del sistema, o si url está en su lista de excepciones"""
    if QgsNetworkAccessManager is None:
        return None
    try:
        gestor = QgsNetworkAccessManager.instance()
        proxy = gestor.fallbackProxy()
        tipo = proxy.type()
        if tipo in (QNetworkProxy.ProxyType.HttpProxy, QNetworkProxy.ProxyType.HttpCachingProxy):
            esquema = "http"
        elif tipo == QNetworkProxy.ProxyType.Socks5Proxy:
            esquema = "socks5h"
        else: #sin proxy, el del sistema (DefaultProxy) u otro tipo
            return None
        if not proxy.hostName():
            return None
        excepciones = list(gestor.excludeList()) + list(getattr(gestor, "noProxyList", lambda: [])())
        if url and any(e.strip() and url.startswith(e.strip()) for e in excepciones):
            return None
        usuario = ""
        if proxy.user():
            usuario = quote(proxy.user(), safe="") + (":" + quote(proxy.password(), safe="") if proxy.password() else "") + "@"
        return f"{esquema}://{usuario}{proxy.hostName()}:{proxy.port()}"
    except Exception:
        return None


def abrir(peticion, timeout=60, context=None, proxy=""):
    """urllib.request.urlopen, pero por el proxy de QGIS si lo hay (urllib no admite SOCKS: en ese caso se conecta
    como hasta ahora). proxy: el que ya dio proxy_qgis (también None), para no preguntar a QGIS desde otros hilos"""
    url = peticion.full_url if isinstance(peticion, urllib.request.Request) else str(peticion)
    if proxy == "":
        proxy = proxy_qgis(url)
    if not proxy or proxy.startswith("socks"):
        return urllib.request.urlopen(peticion, timeout=timeout, context=context)
    manejadores = [urllib.request.ProxyHandler({"http": proxy, "https": proxy})]
    if context is not None:
        manejadores.append(urllib.request.HTTPSHandler(context=context))
    return urllib.request.build_opener(*manejadores).open(peticion, timeout=timeout)


#Lo que puso configurar_gdal la última vez: si luego se cambia o se quita el proxy en QGIS, se actualiza; lo que haya
#puesto otro (variable de entorno GDAL_HTTP_PROXY, otro complemento) no se toca
_puesto_gdal = None


def configurar_gdal():
    """Pone en GDAL (lecturas /vsicurl/) el proxy de QGIS, si lo hay y GDAL no tiene ya uno propio"""
    global _puesto_gdal
    try:
        from osgeo import gdal
        from urllib.parse import unquote
        actual = gdal.GetConfigOption("GDAL_HTTP_PROXY")
        if actual and actual != _puesto_gdal:
            return
        proxy = proxy_qgis()
        if not proxy:
            if _puesto_gdal:
                gdal.SetConfigOption("GDAL_HTTP_PROXY", None)
                gdal.SetConfigOption("GDAL_HTTP_PROXYUSERPWD", None)
                _puesto_gdal = None
            return
        partes = urlsplit(proxy)
        valor = (f"{partes.scheme}://{partes.hostname}:{partes.port}" if partes.scheme.startswith("socks")
                 else f"{partes.hostname}:{partes.port}")
        gdal.SetConfigOption("GDAL_HTTP_PROXY", valor)
        gdal.SetConfigOption("GDAL_HTTP_PROXYUSERPWD",
                             unquote(partes.username) + ":" + unquote(partes.password or "") if partes.username else None)
        _puesto_gdal = valor
    except Exception:
        pass
