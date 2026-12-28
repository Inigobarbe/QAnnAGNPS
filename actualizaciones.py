"""Aviso de nueva versión de QAnnAGNPS.

Unos segundos después de cargar el complemento, y como mucho una vez al día, se pregunta en segundo plano a GitHub por
la última versión publicada (Releases de Inigobarbe/QAnnAGNPS). Si es mayor que la de metadata.txt, sale una barra
informativa en la barra de mensajes de QGIS, que se va sola, con "Download" (página de la versión) y "Don't remind me
for this version". Sin internet o si GitHub no responde no se dice nada. No se envía ningún dato del usuario.

Además, mientras la versión instalada sea anterior a la última conocida (se guarda en los ajustes), la ventana principal
tiene un botón pequeño encima de las pestañas (crear_boton_version): la barra dura unos segundos y es fácil no verla.
"""
import configparser
import json
import os
import re
from datetime import date

from qgis.PyQt.QtCore import Qt, QTimer, QUrl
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
#Pestaña "Upgradeable" del gestor de complementos de QGIS
PESTANA_ACTUALIZABLES = 3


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


def repositorio_en_qgis():
    """True si el usuario tiene el repositorio de QAnnAGNPS añadido (y activo) en el gestor de complementos de QGIS"""
    ajustes = QgsSettings()
    ajustes.beginGroup("app/plugin_repositories")
    try:
        return any(REPOSITORIO.lower() in str(ajustes.value(f"{nombre}/url", "")).lower()
                   and str(ajustes.value(f"{nombre}/enabled", True)).lower() != "false"
                   for nombre in ajustes.childGroups())
    finally:
        ajustes.endGroup()


def crear_boton_version():
    """Botón pequeño "Update available" de la ventana principal, oculto hasta que haya una versión más nueva"""
    boton = QPushButton()
    boton.setObjectName("boton_nueva_version")
    boton.setCursor(Qt.CursorShape.PointingHandCursor)
    boton.setAutoDefault(False)
    boton.setStyleSheet(
        "QPushButton { background-color: #fff4d6; color: #7a5200; border: 1px solid #e5b94e; border-radius: 6px; "
        "padding: 4px 10px; font-weight: bold; } QPushButton:hover { background-color: #ffe9b0; }")
    boton.hide()
    return boton


class ComprobadorVersion:
    """Pregunta a GitHub por la última versión y avisa si hay una más nueva"""

    def __init__(self, iface, carpeta_plugin, boton=None):
        self.iface = iface
        self.boton = boton
        if boton is not None:
            boton.clicked.connect(lambda _=False: self.actualizar())
        self.carpeta_plugin = carpeta_plugin
        self.respuesta = None
        self.aviso = None
        self.temporizador = QTimer()
        self.temporizador.setSingleShot(True)
        self.temporizador.timeout.connect(self.comprobar)

    def iniciar(self):
        """Programa la comprobación unos segundos después del arranque, si hoy no se ha hecho ya. El botón de la
        ventana sale ya con la última versión conocida, sin esperar a GitHub"""
        self.actualizar_boton()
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
            QgsSettings().setValue(CLAVE + "latest_version", publicada)
            self.actualizar_boton()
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

    def actualizar_boton(self):
        """Enseña el botón de la ventana principal solo si la última versión conocida es mayor que la instalada"""
        if self.boton is None:
            return
        publicada = str(QgsSettings().value(CLAVE + "latest_version", "") or "")
        instalada = version_instalada(self.carpeta_plugin)
        hay = es_mas_nueva(publicada, instalada)
        if hay:
            self.boton.setText(f"↑ Update available: {publicada}")
            self.boton.setToolTip(f"QAnnAGNPS {publicada} is available (you have {instalada}).\n"
                                  + ("Click to open the QGIS plugin manager and update it. Save your project first."
                                     if self.se_actualiza_en_qgis() else
                                     "Click to open its page: what is new, and qannagnps.zip to install it with "
                                     "Plugins > Manage and Install Plugins > Install from ZIP."))
        self.boton.setVisible(hay)

    def se_actualiza_en_qgis(self):
        """Con el repositorio añadido, desde el gestor de complementos. En la carpeta de desarrollo (con .git) nunca:
        QGIS la borra entera al actualizar"""
        return repositorio_en_qgis() and not os.path.exists(os.path.join(self.carpeta_plugin, ".git"))

    def actualizar(self):
        """Clic en el botón: gestor de complementos en "Upgradeable" o, si no se puede, la página de la versión"""
        if self.se_actualiza_en_qgis():
            try:
                import pyplugin_installer
                instalador = pyplugin_installer.instance()
                #Se vuelve a leer el repositorio: QGIS pudo leerlo antes de que saliera la versión
                instalador.fetchAvailablePlugins(reloadMode=True)
                instalador.showPluginManagerWhenReady(PESTANA_ACTUALIZABLES)
                return
            except Exception:
                pass
        QDesktopServices.openUrl(QUrl(URL_DESCARGA))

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
