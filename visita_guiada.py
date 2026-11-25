# -*- coding: utf-8 -*-
"""Visita guiada (guided tour) de las ventanas del plugin.

Una capa semitransparente encima de la ventana oscurece todo menos el elemento del paso actual, que queda
recuadrado, y un globo con el texto del paso, una flecha hacia el elemento y los botones Back / Next / Close tour.
Los pasos de cada ventana están en visitas_pasos.py; aquí solo está el motor, que no sabe nada del plugin.

Cada paso (Paso) tiene:
- objetivo: None -> globo en el centro de la ventana, sin recuadro (introducciones). Si no, una función que devuelve
  un QWidget, un QLayout, una Zona (widget + rectángulo dentro de él, p. ej. una pestaña de un QTabBar) o una lista
  de ellos (se recuadra lo que ocupan juntos). Si devuelve None o nada visible, el paso se salta (p. ej. campos que
  ahora están ocultos).
- antes: función opcional que se llama antes de mostrar el paso (cambiar de pestaña...).
"""

from collections import namedtuple

from qgis.PyQt.QtCore import Qt, QEvent, QPoint, QPointF, QRect, QRectF, QTimer
from qgis.PyQt.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from qgis.PyQt.QtWidgets import (QAbstractScrollArea, QApplication, QFrame, QGraphicsDropShadowEffect, QHBoxLayout,
                                 QLabel, QLayout, QPushButton, QScrollArea, QStackedWidget, QTabWidget, QVBoxLayout,
                                 QWidget)

Paso = namedtuple("Paso", "titulo texto objetivo antes")
Zona = namedtuple("Zona", "widget rect")


def paso(titulo, texto, objetivo=None, antes=None):
    return Paso(titulo, texto, objetivo, antes)


COLOR_FONDO = QColor(16, 26, 40, 150)
COLOR_RESALTE = QColor(240, 180, 41)
MARGEN_RESALTE = 6
ANCHO_GLOBO = 380
SEPARACION = 22

ESTILO_GLOBO = """
QFrame#globo_visita { background-color: #ffffff; border: 1px solid #c9d3df; border-radius: 10px; }
QFrame#globo_visita QLabel { background: transparent; border: none; color: #2b3440; }
QLabel#paso_visita { color: #7a8796; font-size: 9pt; }
QLabel#titulo_visita { color: #1f3b5c; font-size: 13pt; font-weight: bold; }
QLabel#texto_visita { font-size: 10pt; }
QPushButton#siguiente_visita { background-color: #3f6ea5; color: white; border: 1px solid #3f6ea5; border-radius: 6px;
                               padding: 4px 14px; font-weight: bold; }
QPushButton#siguiente_visita:hover { background-color: #345d8c; }
QPushButton#atras_visita { background-color: #ffffff; color: #3f6ea5; border: 1px solid #a9c0da; border-radius: 6px;
                           padding: 4px 12px; }
QPushButton#atras_visita:hover { background-color: #eef3f9; }
QPushButton#atras_visita:disabled { color: #b6c1cd; border-color: #dde3ea; }
QPushButton#cerrar_visita { background: transparent; color: #7a8796; border: none; padding: 4px 2px;
                            text-decoration: underline; }
QPushButton#cerrar_visita:hover { color: #c0392b; }
"""


class VisitaGuiada(QWidget):
    """Guided tour over the window ventana with the steps pasos (list of Paso). nombre goes in the step counter."""
    activa = None

    def __init__(self, ventana, pasos, nombre=""):
        super().__init__(ventana)
        self.ventana = ventana
        self.pasos = list(pasos)
        self.nombre = nombre
        self.indice = 0
        self.objetivo = None
        self.rect_objetivo = None
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)

        self.globo = QFrame(self)
        self.globo.setObjectName("globo_visita")
        self.globo.setStyleSheet(ESTILO_GLOBO)
        sombra = QGraphicsDropShadowEffect(self.globo)
        sombra.setBlurRadius(24)
        sombra.setOffset(0, 4)
        sombra.setColor(QColor(0, 0, 0, 110))
        self.globo.setGraphicsEffect(sombra)
        caja = QVBoxLayout(self.globo)
        caja.setContentsMargins(16, 12, 16, 12)
        caja.setSpacing(6)
        self.lbl_paso = QLabel(objectName="paso_visita")
        self.lbl_titulo = QLabel(objectName="titulo_visita")
        self.lbl_titulo.setWordWrap(True)
        self.lbl_titulo.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_texto = QLabel(objectName="texto_visita")
        self.lbl_texto.setWordWrap(True)
        self.lbl_texto.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_texto.setOpenExternalLinks(True)
        caja.addWidget(self.lbl_paso)
        caja.addWidget(self.lbl_titulo)
        caja.addWidget(self.lbl_texto)
        fila = QHBoxLayout()
        fila.setSpacing(6)
        self.boton_cerrar = QPushButton("Close tour", objectName="cerrar_visita")
        self.boton_atras = QPushButton("‹ Back", objectName="atras_visita")
        self.boton_siguiente = QPushButton("Next ›", objectName="siguiente_visita")
        for boton in (self.boton_cerrar, self.boton_atras, self.boton_siguiente):
            boton.setCursor(Qt.CursorShape.PointingHandCursor)
            boton.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.boton_cerrar.setToolTip("Close the tour (Esc)")
        self.boton_atras.setToolTip("Previous step (left arrow)")
        self.boton_siguiente.setToolTip("Next step (right arrow or Enter)")
        fila.addWidget(self.boton_cerrar)
        fila.addStretch(1)
        fila.addWidget(self.boton_atras)
        fila.addWidget(self.boton_siguiente)
        caja.addSpacing(4)
        caja.addLayout(fila)
        self.boton_cerrar.clicked.connect(self.close)
        self.boton_atras.clicked.connect(lambda: self.ir(self.indice - 1, -1))
        self.boton_siguiente.clicked.connect(self.siguiente)
        ventana.installEventFilter(self)

    #----------------------------------------------------------------------------------------------- navegación
    def empezar(self, indice=0):
        if VisitaGuiada.activa is not None:
            try:
                VisitaGuiada.activa.close()
            except RuntimeError:
                pass
        VisitaGuiada.activa = self
        self.setGeometry(self.ventana.rect())
        self.show()
        self.raise_()
        self.setFocus()
        self.ir(indice, 1)

    def siguiente(self):
        if self.indice >= len(self.pasos) - 1:
            self.close()
        else:
            self.ir(self.indice + 1, 1)

    def ir(self, indice, direccion):
        """Shows step indice; if its target is not visible now, the next one in that direction"""
        while 0 <= indice < len(self.pasos):
            paso_actual = self.pasos[indice]
            if paso_actual.antes is not None:
                try:
                    paso_actual.antes()
                except Exception:
                    pass
            QApplication.processEvents()
            if paso_actual.objetivo is None:
                objetivo = None
                break
            try:
                objetivo = paso_actual.objetivo()
            except Exception:
                objetivo = None
            if objetivo is not None:
                self.hacer_visible(objetivo)
                QApplication.processEvents()
                if self.rectangulo(objetivo) is not None:
                    break
            indice += direccion
        else:
            if direccion > 0:
                self.close()
            return
        self.indice = indice
        self.objetivo = objetivo
        paso_actual = self.pasos[indice]
        total = len(self.pasos)
        self.lbl_paso.setText((f"{self.nombre} · " if self.nombre else "") + f"Step {indice + 1} of {total}")
        self.lbl_titulo.setText(paso_actual.titulo)
        self.lbl_texto.setText(paso_actual.texto)
        self.boton_atras.setEnabled(indice > 0)
        self.boton_siguiente.setText("Finish" if indice == total - 1 else "Next ›")
        self.recolocar()

    #----------------------------------------------------------------------------------------------- geometría
    @staticmethod
    def piezas(objetivo):
        return objetivo if isinstance(objetivo, (list, tuple)) and not isinstance(objetivo, Zona) else [objetivo]

    def hacer_visible(self, objetivo):
        """Selects the tab and scrolls the scroll area that contain the target"""
        for pieza in self.piezas(objetivo):
            if pieza is None:
                continue
            if isinstance(pieza, Zona):
                widget, rect = pieza.widget, pieza.rect
            elif isinstance(pieza, QLayout):
                widget, rect = pieza.parentWidget(), pieza.geometry()
            else:
                widget, rect = pieza, None
            if widget is None:
                continue
            #Pestañas: de dentro afuera, que cada QTabWidget enseñe la página que lo contiene
            hijo, padre = widget, widget.parentWidget()
            while padre is not None and hijo is not self.ventana:
                if isinstance(padre, QStackedWidget) and isinstance(padre.parentWidget(), QTabWidget):
                    pestanas = padre.parentWidget()
                    if pestanas.indexOf(hijo) >= 0 and pestanas.currentWidget() is not hijo:
                        pestanas.setCurrentWidget(hijo)
                hijo, padre = padre, padre.parentWidget()
            QApplication.processEvents()
            #Scroll: centrar el objetivo en cada QScrollArea que lo contenga
            ancestro = widget
            while ancestro is not None and ancestro is not self.ventana:
                if isinstance(ancestro, QScrollArea) and ancestro.widget() is not None and \
                        (ancestro.widget() is widget or ancestro.widget().isAncestorOf(widget)):
                    contenido = ancestro.widget()
                    r = rect if rect is not None else widget.rect()
                    esquina = widget.mapTo(contenido, r.topLeft()) if widget is not contenido else r.topLeft()
                    ancestro.ensureVisible(esquina.x() + r.width() // 2, esquina.y() + r.height() // 2,
                                           min(r.width() // 2 + 30, ancestro.viewport().width() // 2),
                                           min(r.height() // 2 + 30, ancestro.viewport().height() // 2))
                ancestro = ancestro.parentWidget()

    def rectangulo(self, objetivo):
        """Rectangle (in coordinates of the window) of the visible part of the target, or None"""
        total = QRect()
        for pieza in self.piezas(objetivo):
            if pieza is None:
                continue
            if isinstance(pieza, Zona):
                widget, rect = pieza.widget, QRect(pieza.rect)
            elif isinstance(pieza, QLayout):
                widget, rect = pieza.parentWidget(), QRect(pieza.geometry())
            else:
                widget, rect = pieza, None
            try:
                if widget is None or not widget.isVisibleTo(self.ventana) or not widget.isVisible():
                    continue
            except RuntimeError:
                continue
            if rect is None:
                rect = widget.rect()
            if rect.isEmpty():
                continue
            #Recortado por cada antepasado (lo que queda fuera de un scroll no se ve)
            r = QRect(widget.mapTo(self.ventana, rect.topLeft()), rect.size())
            ancestro = widget.parentWidget()
            while ancestro is not None and ancestro is not self.ventana:
                r = r.intersected(QRect(ancestro.mapTo(self.ventana, QPoint(0, 0)), ancestro.size()))
                ancestro = ancestro.parentWidget()
            r = r.intersected(self.ventana.rect())
            if r.width() > 2 and r.height() > 2:
                total = total.united(r)
        return None if total.isEmpty() else total

    def recolocar(self):
        self.setGeometry(self.ventana.rect())
        self.raise_()
        self.rect_objetivo = self.rectangulo(self.objetivo) if self.objetivo is not None else None
        ancho = min(ANCHO_GLOBO, max(220, self.width() - 40))
        self.globo.setFixedWidth(ancho)
        self.globo.adjustSize()
        alto = self.globo.heightForWidth(ancho) if self.globo.hasHeightForWidth() else self.globo.sizeHint().height()
        alto = max(alto, self.globo.sizeHint().height())
        self.globo.setFixedHeight(alto)
        area = self.rect().adjusted(10, 10, -10, -10)
        if self.rect_objetivo is None:
            posicion = QPoint(area.center().x() - ancho // 2, area.center().y() - alto // 2)
        else:
            r = self.rect_objetivo.adjusted(-MARGEN_RESALTE, -MARGEN_RESALTE, MARGEN_RESALTE, MARGEN_RESALTE)
            candidatas = [
                QPoint(r.right() + SEPARACION, r.center().y() - alto // 2),    #derecha
                QPoint(r.left() - SEPARACION - ancho, r.center().y() - alto // 2),  #izquierda
                QPoint(r.center().x() - ancho // 2, r.bottom() + SEPARACION),  #debajo
                QPoint(r.center().x() - ancho // 2, r.top() - SEPARACION - alto),  #encima
            ]
            posicion = None
            for candidata in candidatas:
                ajustada = self.dentro(candidata, ancho, alto, area)
                globo = QRect(ajustada, self.globo.size())
                if not globo.intersects(r):
                    posicion = ajustada
                    break
            if posicion is None:
                #Objetivo muy grande (casi toda la ventana): el globo dentro, en la esquina inferior derecha
                posicion = self.dentro(QPoint(r.right() - ancho - 16, r.bottom() - alto - 16), ancho, alto, area)
        self.globo.move(posicion)
        self.globo.show()
        self.globo.raise_()
        self.update()

    @staticmethod
    def dentro(punto, ancho, alto, area):
        x = min(max(punto.x(), area.left()), area.right() - ancho)
        y = min(max(punto.y(), area.top()), area.bottom() - alto)
        return QPoint(x, y)

    #----------------------------------------------------------------------------------------------- dibujo
    def paintEvent(self, evento):
        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
        fondo = QPainterPath()
        fondo.addRect(QRectF(self.rect()))
        if self.rect_objetivo is not None:
            hueco = QRectF(self.rect_objetivo.adjusted(-MARGEN_RESALTE, -MARGEN_RESALTE, MARGEN_RESALTE, MARGEN_RESALTE))
            camino_hueco = QPainterPath()
            camino_hueco.addRoundedRect(hueco, 8, 8)
            fondo = fondo.subtracted(camino_hueco)
        pintor.fillPath(fondo, COLOR_FONDO)
        if self.rect_objetivo is None:
            return
        pintor.setPen(QPen(COLOR_RESALTE, 3))
        pintor.setBrush(Qt.BrushStyle.NoBrush)
        pintor.drawRoundedRect(hueco, 8, 8)
        #Flecha del globo al recuadro (si están separados)
        globo = QRectF(self.globo.geometry())
        if globo.intersects(hueco):
            return
        inicio = self.punto_borde(globo, hueco.center())
        fin = self.punto_borde(hueco, globo.center())
        linea = fin - inicio
        largo = (linea.x() ** 2 + linea.y() ** 2) ** 0.5
        if largo < 8:
            return
        unidad = QPointF(linea.x() / largo, linea.y() / largo)
        normal = QPointF(-unidad.y(), unidad.x())
        punta = fin - unidad * 2
        base = punta - unidad * 12
        pintor.setPen(QPen(COLOR_RESALTE, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        pintor.drawLine(inicio, base)
        pintor.setPen(Qt.PenStyle.NoPen)
        pintor.setBrush(COLOR_RESALTE)
        pintor.drawPolygon(QPolygonF([punta, base + normal * 7, base - normal * 7]))

    @staticmethod
    def punto_borde(rect, hacia):
        """Point of the border of rect in the direction of the point hacia (from its centre)"""
        centro = rect.center()
        dx, dy = hacia.x() - centro.x(), hacia.y() - centro.y()
        if dx == 0 and dy == 0:
            return centro
        escalas = []
        if dx:
            escalas.append(abs(rect.width() / 2 / dx))
        if dy:
            escalas.append(abs(rect.height() / 2 / dy))
        escala = min(escalas)
        return QPointF(centro.x() + dx * escala, centro.y() + dy * escala)

    #----------------------------------------------------------------------------------------------- eventos
    def eventFilter(self, objeto, evento):
        if objeto is self.ventana:
            if evento.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
                QTimer.singleShot(0, self.recolocar_seguro)
            elif evento.type() in (QEvent.Type.Hide, QEvent.Type.Close):
                self.close()
            elif evento.type() == QEvent.Type.ChildAdded:
                QTimer.singleShot(0, self.recolocar_seguro)
        return False

    def recolocar_seguro(self):
        try:
            if self.isVisible():
                self.recolocar()
        except RuntimeError:
            pass

    def keyPressEvent(self, evento):
        tecla = evento.key()
        if tecla == Qt.Key.Key_Escape:
            self.close()
        elif tecla in (Qt.Key.Key_Right, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_PageDown):
            self.siguiente()
        elif tecla in (Qt.Key.Key_Left, Qt.Key.Key_Backspace, Qt.Key.Key_PageUp):
            if self.indice > 0:
                self.ir(self.indice - 1, -1)
        evento.accept()

    def mousePressEvent(self, evento):
        #Los clics fuera del globo no llegan a la ventana de debajo durante la visita
        self.setFocus()
        evento.accept()

    def wheelEvent(self, evento):
        evento.accept()

    def closeEvent(self, evento):
        try:
            self.ventana.removeEventFilter(self)
        except RuntimeError:
            pass
        if VisitaGuiada.activa is self:
            VisitaGuiada.activa = None
        super().closeEvent(evento)
