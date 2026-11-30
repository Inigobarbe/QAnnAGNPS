"""Aviso de nueva versión de QAnnAGNPS.

Unos segundos después de cargar el complemento, y como mucho una vez al día, se pregunta en segundo plano a GitHub por
la última versión publicada (Releases de Inigobarbe/QAnnAGNPS). Si es mayor que la de metadata.txt, sale una barra
informativa en la barra de mensajes de QGIS, que se va sola, con "Download" (página de la versión) y "Don't remind me
for this version". Sin internet o si GitHub no responde no se dice nada. No se envía ningún dato del usuario.
"""
import configparser
import json
import os
import re
from datetime import date

from qgis.PyQt.QtCore import QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest
from qgis.PyQt.QtWidgets import QPushButton
from qgis.core import Qgis, QgsNetworkAccessManager, QgsSettings

REPOSITORIO = "Inigobarbe/QAnnAGNPS"
URL_REPOSITORIO = f"https://github.com/{REPOSITORIO}"
URL_ULTIMA_VERSION = f"https://api.github.com/repos/{REPOSITORIO}/releases/latest"
URL_DESCARGA = f"{URL_REPOSITORIO}/releases/latest"
CLAVE = "QAnnAGNPS/updates/"
#Segundos tras cargar el complemento (para no competir con el arranque de QGIS) y duración del aviso
ESPERA_MS = 10000
DURACION_AVISO_S = 20


def version_instalada(carpeta_plugin):
    """Versión de metadata.txt ("2.0.0"), o None si no se puede leer"""
    lector = configparser.ConfigParser(interpolation=None)
    try:
        lector.read(os.path.join(carpeta_plugin, "metadata.txt"), encoding="utf-8")
        return lector.get("general", "version").strip()
    except Exception:
        return None


def numeros_version(texto):
    """"v2.0.1" -> (2, 0, 1); None si no tiene forma de versión"""
    numeros = re.findall(r"\d+", texto or "")
    return tuple(int(n) for n in numeros[:4]) if numeros else None


def es_mas_nueva(publicada, instalada):
    a, b = numeros_version(publicada), numeros_version(instalada)
    if a is None or b is None:
        return False
    largo = max(len(a), len(b))
    return a + (0,) * (largo - len(a)) > b + (0,) * (largo - len(b))


class ComprobadorVersion:
    """Pregunta a GitHub por la última versión y avisa si hay una más nueva"""

    def __init__(self, iface, carpeta_plugin):
        self.iface = iface
        self.carpeta_plugin = carpeta_plugin
        self.respuesta = None
        self.aviso = None
        self.temporizador = QTimer()
        self.temporizador.setSingleShot(True)
        self.temporizador.timeout.connect(self.comprobar)

    def iniciar(self):
        """Programa la comprobación unos segundos después del arranque, si hoy no se ha hecho ya"""
        if QgsSettings().value(CLAVE + "last_check", "") == date.today().isoformat():
            return
        self.temporizador.start(ESPERA_MS)

    def comprobar(self, forzar=False):
        """Pide a GitHub la última versión publicada (en segundo plano: no bloquea QGIS)"""
        if self.respuesta is not None:
            return
        self.forzar = forzar
        peticion = QNetworkRequest(QUrl(URL_ULTIMA_VERSION))
        peticion.setRawHeader(b"Accept", b"application/vnd.github+json")
        peticion.setRawHeader(b"User-Agent", b"QAnnAGNPS-QGIS-plugin")
        try:
            peticion.setTransferTimeout(15000)
        except AttributeError:
            pass
        self.respuesta = QgsNetworkAccessManager.instance().get(peticion)
        self.respuesta.finished.connect(self.respuesta_recibida)

    def respuesta_recibida(self):
        respuesta, self.respuesta = self.respuesta, None
        if respuesta is None:
            return
        try:
            if respuesta.error() != QNetworkReply.NetworkError.NoError:
                return
            datos = json.loads(bytes(respuesta.readAll()).decode("utf-8"))
            QgsSettings().setValue(CLAVE + "last_check", date.today().isoformat())
            publicada = str(datos.get("tag_name", "")).lstrip("vV")
            instalada = version_instalada(self.carpeta_plugin)
            if not es_mas_nueva(publicada, instalada):
                return
            if not self.forzar and QgsSettings().value(CLAVE + "ignored_version", "") == publicada:
                return
            self.mostrar_aviso(publicada, instalada, datos.get("html_url") or URL_DESCARGA)
        except Exception:
            #El aviso nunca debe molestar: cualquier problema se calla
            pass
        finally:
            respuesta.deleteLater()

    def mostrar_aviso(self, publicada, instalada, url_version):
        barra = self.iface.messageBar()
        mensaje = barra.createMessage("QAnnAGNPS",
                                      f"Version {publicada} is available (you have {instalada}).")
        descargar = QPushButton("Download")
        descargar.setToolTip("Open the page of the new version. If you added the QAnnAGNPS repository, update it "
                             "instead from Plugins > Manage and Install Plugins > Upgradeable. Otherwise, download "
                             "qannagnps.zip and install it with Plugins > Manage and Install Plugins > Install from ZIP")
        descargar.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url_version)))
        ignorar = QPushButton("Don't remind me for this version")
        ignorar.clicked.connect(lambda: self.ignorar_version(publicada))
        mensaje.layout().addWidget(descargar)
        mensaje.layout().addWidget(ignorar)
        nivel = getattr(getattr(Qgis, "MessageLevel", Qgis), "Info")
        self.aviso = barra.pushWidget(mensaje, nivel, DURACION_AVISO_S)

    def ignorar_version(self, version):
        QgsSettings().setValue(CLAVE + "ignored_version", version)
        self.cerrar_aviso()

    def cerrar_aviso(self):
        if self.aviso is not None:
            try:
                self.iface.messageBar().popWidget(self.aviso)
            except (RuntimeError, TypeError):
                pass
            self.aviso = None

    def detener(self):
        """Al descargar el complemento: sin temporizador, petición ni aviso del objeto viejo"""
        self.temporizador.stop()
        if self.respuesta is not None:
            try:
                self.respuesta.finished.disconnect(self.respuesta_recibida)
                self.respuesta.abort()
            except (RuntimeError, TypeError):
                pass
            self.respuesta = None
        self.cerrar_aviso()
