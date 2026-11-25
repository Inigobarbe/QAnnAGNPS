# -*- coding: utf-8 -*-
"""Live progress dialog for the calibration run: shows how many parallel executions have
finished out of how many are planned, the objective metric of the last finished execution and
the best one found so far, and a button to stop the calibration early."""

from qgis.PyQt import QtWidgets
from qgis.PyQt.QtCore import Qt, pyqtSignal


class CalibrationProgressDialog(QtWidgets.QDialog):

    stop_requested = pyqtSignal()

    def __init__(self, parent=None, title="Calibrating…", window_title="Calibration progress",
                 show_best=True, show_last=True, metric_label_prefix="Objective metric",
                 stop_button_text="Stop calibration"):
        super(CalibrationProgressDialog, self).__init__(parent)
        self.show_best = show_best
        self.show_last = show_last
        self.metric_label_prefix = metric_label_prefix
        self.setWindowTitle(window_title)
        self.setMinimumWidth(420)
        self.setWindowModality(Qt.WindowModality.NonModal)
        #Each parallel AnnAGNPS/TopAGNPS execution opens its own console window, which can end up
        #covering this dialog after it's shown. Keep it on top of every other window (including
        #those native console windows) so it stays visible for the whole calibration run.
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        self.setStyleSheet("""
            QDialog {
                background-color: #eef1f4;
            }
            QLabel {
                color: #2c3e50;
            }
            QLabel#status {
                color: #55606b;
                font-style: italic;
            }
            QProgressBar {
                background-color: #ffffff;
                border: 1px solid #d8dee4;
                border-radius: 6px;
                text-align: center;
                height: 20px;
            }
            QProgressBar::chunk {
                background-color: #3f6ea5;
                border-radius: 6px;
            }
            QPushButton {
                background-color: #c0392b;
                color: #ffffff;
                border: none;
                border-radius: 6px;
                padding: 6px 14px;
            }
            QPushButton:hover {
                background-color: #a5301f;
            }
        """)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(8)

        title = QtWidgets.QLabel(title, self)
        bold_font = title.font()
        bold_font.setBold(True)
        bold_font.setPointSize(bold_font.pointSize()+1)
        title.setFont(bold_font)
        layout.addWidget(title)

        self.status_label = QtWidgets.QLabel("Starting calibration...", self)
        self.status_label.setObjectName("status")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.progress_bar = QtWidgets.QProgressBar(self)
        self.progress_bar.setMinimum(0)
        self.progress_bar.setMaximum(1)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

        self.executions_label = QtWidgets.QLabel("Execution 0 / 0", self)
        layout.addWidget(self.executions_label)

        self.running_label = QtWidgets.QLabel("Running now: 0", self)
        layout.addWidget(self.running_label)

        separator = QtWidgets.QFrame(self)
        separator.setFrameShape(QtWidgets.QFrame.Shape.HLine)
        separator.setStyleSheet("color: #d8dee4;")
        layout.addWidget(separator)

        self.metric_label = QtWidgets.QLabel(f"{metric_label_prefix}: -", self)
        layout.addWidget(self.metric_label)

        if show_last:
            self.last_label = QtWidgets.QLabel("Last result: -", self)
            layout.addWidget(self.last_label)
        else:
            self.last_label = None

        if show_best:
            self.best_label = QtWidgets.QLabel("Best result so far: -", self)
            best_font = self.best_label.font()
            best_font.setBold(True)
            self.best_label.setFont(best_font)
            layout.addWidget(self.best_label)
        else:
            self.best_label = None

        self.stop_button = QtWidgets.QPushButton(stop_button_text, self)
        self.stop_button.clicked.connect(self.stop_requested.emit)
        layout.addWidget(self.stop_button, alignment=Qt.AlignmentFlag.AlignRight)


    def set_status(self,text):
        """Update the free-text status line (e.g. "Moving files to the working directory...")"""
        self.status_label.setText(text)


    def update_progress(self,completed,total,active,metric_name,last_value,best_value=None):
        """Update the progress bar and the execution/metric labels"""
        self.status_label.setText("Running AnnAGNPS executions...")
        self.progress_bar.setMaximum(max(total,1))
        self.progress_bar.setValue(min(completed,total))
        self.executions_label.setText(f"Execution {completed} / {total}")
        self.running_label.setText(f"Running now: {active}")
        self.metric_label.setText(f"{self.metric_label_prefix}: {metric_name}")
        if self.show_last:
            self.last_label.setText(f"Last result: {last_value:.4f}" if last_value is not None else "Last result: -")
        if self.show_best:
            self.best_label.setText(f"Best result so far: {best_value:.4f}" if best_value is not None else "Best result so far: -")


    def disable_stop(self):
        """Disable the stop button (e.g. once the calibration is already finishing up)"""
        self.stop_button.setEnabled(False)


class ModelProgressDialog(CalibrationProgressDialog):
    """Progress window for one execution of TopAGNPS, AnnAGNPS or STEAD launched from the main window (OK of
    Preprocessing/Processing, scenario executions). Same look as the analysis progress windows: busy bar,
    elapsed time and a Stop button (asks for confirmation). It is modal, so nothing else of the plugin can be
    pressed while the model runs, but QGIS keeps responding (before, QGIS froze until the model finished)."""

    def __init__(self, nombre_modelo, parent=None):
        super(ModelProgressDialog, self).__init__(parent, title=f"Running {nombre_modelo}…",
                                                  window_title="QAnnAGNPS - execution", show_best=False,
                                                  show_last=False, stop_button_text="Stop execution")
        self.nombre_modelo = nombre_modelo
        self.parada_confirmada = False
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        #Solo hacen falta el título, el estado, la barra y el botón
        for etiqueta in (self.executions_label, self.running_label, self.metric_label):
            etiqueta.hide()
        for separador in self.findChildren(QtWidgets.QFrame):
            if not isinstance(separador, QtWidgets.QLabel) and separador.frameShape() == QtWidgets.QFrame.Shape.HLine:
                separador.hide()
        self.progress_bar.setRange(0, 0) #barra "ocupado": no se sabe cuánto falta
        self.progress_bar.setTextVisible(False)
        self.stop_requested.connect(self.confirmar_parada)
        self.set_elapsed(0)

    def set_elapsed(self, segundos):
        minutos, segundos = divmod(int(segundos), 60)
        self.status_label.setText(f"Elapsed time: {minutos}:{segundos:02d}\n"
                                  f"The {self.nombre_modelo} window shows the details of its progress.")

    def confirmar_parada(self):
        respuesta = QtWidgets.QMessageBox.question(
            self, "Stop execution",
            f"Stop {self.nombre_modelo}?\n\nThe results of this execution will be incomplete and the next steps won't run.",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No)
        if respuesta == QtWidgets.QMessageBox.StandardButton.Yes:
            self.parada_confirmada = True
            self.stop_button.setEnabled(False)
            self.status_label.setText(f"Stopping {self.nombre_modelo}...")

    def closeEvent(self, event):
        #La X de la ventana hace lo mismo que el botón (con confirmación); se cierra sola al terminar el modelo
        if getattr(self, "cerrar_permitido", False):
            event.accept()
        else:
            event.ignore()
            self.confirmar_parada()

    def keyPressEvent(self, event):
        #Esc no cierra la ventana (sería parar el modelo sin querer)
        if event.key() == Qt.Key.Key_Escape:
            event.ignore()
            return
        super(ModelProgressDialog, self).keyPressEvent(event)
