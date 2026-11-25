# -*- coding: utf-8 -*-
"""Botón de minimizar en todos los diálogos del plugin.

Un filtro de eventos instalado en la QApplication intercepta el evento Polish (que Qt envía
justo antes de mostrar una ventana por primera vez, cuando aún no es visible) y añade
WindowMinimizeButtonHint a cualquier QDialog que pertenezca al plugin: los definidos en sus
módulos (ui/*.py, descarga_*.py, ...) y los QDialog genéricos cuyo padre sea un diálogo del plugin.

Además, al cerrar (ocultar) una ventana del plugin se destruye su ventana nativa de Windows. Cerrar un
QDialog solo lo oculta, y Windows sigue tomándolo como la "última ventana emergente" de su ventana
dueña: al pasar el ratón por el botón de la barra de tareas del diálogo principal salía la miniatura
del diálogo ya cerrado (p. ej. el de manejo de la PAC). El objeto Qt se conserva (con sus datos y
su posición) y Qt vuelve a crear la ventana nativa al mostrarlo de nuevo.
"""

from qgis.PyQt.QtCore import QObject, QEvent, Qt, QTimer
from qgis.PyQt import QtWidgets
from qgis.PyQt import sip

PAQUETE = __name__.rsplit(".", 1)[0]

#Diálogos estándar que no deben llevar minimizar (avisos, selectores de archivo, etc.)
_EXCLUIDOS = (QtWidgets.QMessageBox, QtWidgets.QFileDialog, QtWidgets.QInputDialog,
              QtWidgets.QProgressDialog, QtWidgets.QColorDialog, QtWidgets.QFontDialog)


def _es_del_plugin(widget):
    w = widget
    while w is not None:
        if type(w).__module__.startswith(PAQUETE):
            return True
        w = w.parentWidget()
    return False


def anadir_minimizar(dialogo):
    flags = dialogo.windowFlags()
    if flags & Qt.WindowType.WindowMinimizeButtonHint:
        return
    visible = dialogo.isVisible()
    dialogo.setWindowFlags(flags | Qt.WindowType.WindowMinimizeButtonHint
                           | Qt.WindowType.WindowSystemMenuHint | Qt.WindowType.WindowTitleHint
                           | Qt.WindowType.WindowCloseButtonHint)
    if visible:
        dialogo.show()


def _destruir_si_oculta(dialogo):
    """Destruye la ventana nativa si el diálogo sigue oculto (no si se ha vuelto a mostrar o está minimizado, que
    para Qt sigue visible)"""
    try:
        if sip.isdeleted(dialogo) or dialogo.isVisible() or not dialogo.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
            return
        dialogo.destroy(True, True)
    except Exception:
        pass


class FiltroMinimizar(QObject):
    def eventFilter(self, obj, event):
        try:
            tipo = event.type()
            if tipo == QEvent.Type.Polish:
                if isinstance(obj, QtWidgets.QDialog) and not isinstance(obj, _EXCLUIDOS) and _es_del_plugin(obj):
                    anadir_minimizar(obj)
            elif tipo == QEvent.Type.Hide and not event.spontaneous():
                if (isinstance(obj, QtWidgets.QDialog) and obj.isWindow() and not isinstance(obj, _EXCLUIDOS)
                        and _es_del_plugin(obj)):
                    #Después del cierre (exec() ya ha vuelto, closeEvent ha terminado)
                    QTimer.singleShot(0, lambda d=obj: _destruir_si_oculta(d))
        except Exception:
            pass
        return False


_filtro = None


def instalar():
    global _filtro
    app = QtWidgets.QApplication.instance()
    if app is None or _filtro is not None:
        return
    _filtro = FiltroMinimizar()
    app.installEventFilter(_filtro)
    #Diálogos ya pulidos antes de instalar el filtro (p. ej. creados en initGui y ya mostrados)
    for w in app.topLevelWidgets():
        if isinstance(w, QtWidgets.QDialog) and not isinstance(w, _EXCLUIDOS) and _es_del_plugin(w):
            anadir_minimizar(w)


def desinstalar():
    global _filtro
    app = QtWidgets.QApplication.instance()
    if app is not None and _filtro is not None:
        app.removeEventFilter(_filtro)
    _filtro = None
