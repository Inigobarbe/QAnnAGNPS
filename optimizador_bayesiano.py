# -*- coding: utf-8 -*-
"""Optimizador bayesiano de la calibración, solo con numpy y scipy (que vienen con cualquier QGIS).

Antes se usaba skopt (libraries/skopt), que depende de scikit-learn, joblib y threadpoolctl: no vienen con QGIS 4 y
había que instalarlos a mano (OSGeo4W Shell + pip), y cada versión nueva de scikit-learn podía romperlo (p. ej.
"Invalid parameter 'n_jobs' for estimator GaussianProcessRegressor"). Este módulo hace lo mismo que se usaba de skopt,
con la misma interfaz:

    opt = Optimizer(dimensions=[(0.0, 1.0), Categorical(["a", "b"]), ...], base_estimator="GP")
    puntos = opt.ask(n_points=4)          # lista de puntos ([valor de cada dimensión])
    opt.tell(puntos, valores)             # valores a MINIMIZAR, uno por punto

Método (el mismo que skopt con base_estimator="GP"):
- Primeros n_initial_points puntos (10) repartidos por el espacio con un hipercubo latino.
- Después, un proceso gaussiano (kernel constante × Matérn 5/2 con una longitud de escala por dimensión + ruido),
  con los hiperparámetros ajustados por máxima verosimilitud (L-BFGS-B con gradiente analítico y varios arranques),
  sobre las variables escaladas a [0, 1] (las categóricas, en one-hot) y los valores normalizados.
- El siguiente punto es el que maximiza la mejora esperada (Expected Improvement): se evalúa en muchos puntos al azar
  y los mejores se afinan con L-BFGS-B.
- Para pedir varios puntos a la vez (una ronda en paralelo, uno por núcleo) se usa el "constant liar" (cl_min, como
  skopt): tras elegir un punto se finge que ya dio el mejor valor visto, para que el siguiente se vaya a otra zona.
- Las ejecuciones fallidas llegan con una penalización enorme (CALIBRATION_FAILURE_PENALTY = 1e6): para ajustar el
  proceso gaussiano se recortan al peor valor real, así marcan la zona como mala sin aplastar al resto de valores.
"""

import numpy as np
from scipy.linalg import cho_factor, cho_solve, solve_triangular
from scipy.optimize import minimize
from scipy.stats import norm

#Valores a partir de los cuales se consideran ejecuciones fallidas (penalización de qannagnps.py)
UMBRAL_FALLO = 1e5


class Categorical:
    """Dimensión con varias opciones (p. ej. la ecuación de anchura de las cárcavas efímeras)"""

    def __init__(self, categories):
        self.categories = list(categories)
        if not self.categories:
            raise ValueError("A categorical dimension needs at least one option.")


class _Continua:
    def __init__(self, bajo, alto, entero=False):
        bajo, alto = float(bajo), float(alto)
        if not np.isfinite(bajo) or not np.isfinite(alto):
            raise ValueError(f"Invalid range ({bajo}, {alto}).")
        if alto < bajo:
            bajo, alto = alto, bajo
        self.bajo, self.alto, self.entero = bajo, alto, entero


def _dimension(d):
    if isinstance(d, (Categorical, _Continua)):
        return d
    if isinstance(d, (list, tuple)) and len(d) == 2 and all(isinstance(v, (int, float, np.integer, np.floating))
                                                            and not isinstance(v, bool) for v in d):
        entero = all(isinstance(v, (int, np.integer)) for v in d)
        return _Continua(d[0], d[1], entero)
    if isinstance(d, (list, tuple)):
        return Categorical(d)
    raise ValueError(f"Invalid dimension: {d!r}")


class _ProcesoGaussiano:
    """Proceso gaussiano: amplitud × Matérn 5/2 con longitud de escala por dimensión + ruido blanco"""

    def __init__(self, n_dims, aleatorio):
        self.n_dims = n_dims
        self.aleatorio = aleatorio
        #log(amplitud), log(longitudes), log(ruido) - límites como los de skopt
        self.limites = ([(np.log(0.01), np.log(1000.0))] + [(np.log(0.01), np.log(100.0))] * n_dims
                        + [(np.log(1e-6), np.log(1.0))])
        self.theta = np.r_[0.0, np.zeros(n_dims), np.log(1e-2)]

    @staticmethod
    def _matern(X1, X2, longitudes):
        diferencias = (X1[:, None, :] - X2[None, :, :]) / longitudes
        r = np.sqrt(np.maximum(np.sum(diferencias ** 2, axis=2), 0.0))
        s5r = np.sqrt(5.0) * r
        return (1.0 + s5r + 5.0 / 3.0 * r ** 2) * np.exp(-s5r), diferencias, r

    def _nll(self, theta, X, y):
        """Menos el logaritmo de la verosimilitud marginal y su gradiente respecto a theta"""
        amplitud, longitudes, ruido = np.exp(theta[0]), np.exp(theta[1:-1]), np.exp(theta[-1])
        M, diferencias, r = self._matern(X, X, longitudes)
        n = len(X)
        K = amplitud * M + (ruido + 1e-8) * np.eye(n)
        try:
            factor = cho_factor(K, lower=True, check_finite=False)
        except np.linalg.LinAlgError:
            return 1e25, np.zeros_like(theta)
        alfa = cho_solve(factor, y, check_finite=False)
        nll = 0.5 * y @ alfa + np.sum(np.log(np.diag(factor[0]))) + 0.5 * n * np.log(2 * np.pi)
        W = np.outer(alfa, alfa) - cho_solve(factor, np.eye(n), check_finite=False)
        gradiente = np.empty_like(theta)
        gradiente[0] = -0.5 * np.sum(W * (amplitud * M))
        comun = amplitud * 5.0 / 3.0 * (1.0 + np.sqrt(5.0) * r) * np.exp(-np.sqrt(5.0) * r)
        for d in range(self.n_dims):
            gradiente[1 + d] = -0.5 * np.sum(W * (comun * diferencias[:, :, d] ** 2))
        gradiente[-1] = -0.5 * ruido * np.trace(W)
        return nll, gradiente

    def ajustar(self, X, y, reinicios=2):
        """Ajusta los hiperparámetros (desde los anteriores y desde puntos al azar) y deja listo para predecir"""
        self.media_y, self.escala_y = float(np.mean(y)), float(np.std(y)) or 1.0
        yn = (y - self.media_y) / self.escala_y
        inicios = [self.theta] + [np.array([self.aleatorio.uniform(a, b) for a, b in self.limites])
                                  for _ in range(reinicios)]
        mejor = None
        for inicio in inicios:
            try:
                res = minimize(self._nll, np.clip(inicio, [a for a, _ in self.limites], [b for _, b in self.limites]),
                               args=(X, yn), jac=True, method="L-BFGS-B", bounds=self.limites)
            except (ValueError, np.linalg.LinAlgError):
                continue
            if np.isfinite(res.fun) and (mejor is None or res.fun < mejor.fun):
                mejor = res
        if mejor is not None:
            self.theta = mejor.x
        self.condicionar(X, y)

    def condicionar(self, X, y):
        """Con los hiperparámetros fijos, prepara la predicción para estos datos (para el constant liar)"""
        self.X = X
        self.media_y, self.escala_y = float(np.mean(y)), float(np.std(y)) or 1.0
        yn = (y - self.media_y) / self.escala_y
        amplitud, longitudes, ruido = np.exp(self.theta[0]), np.exp(self.theta[1:-1]), np.exp(self.theta[-1])
        K = amplitud * self._matern(X, X, longitudes)[0] + (ruido + 1e-8) * np.eye(len(X))
        jitter = 1e-8
        while True:
            try:
                self.L = np.linalg.cholesky(K + jitter * np.eye(len(X)))
                break
            except np.linalg.LinAlgError:
                jitter *= 10
                if jitter > 1:
                    raise
        self.alfa = cho_solve((self.L, True), yn, check_finite=False)

    def predecir(self, Xn):
        """Media y desviación típica (en las unidades de y) en los puntos Xn"""
        amplitud, longitudes = np.exp(self.theta[0]), np.exp(self.theta[1:-1])
        Ks = amplitud * self._matern(Xn, self.X, longitudes)[0]
        media = Ks @ self.alfa
        v = solve_triangular(self.L, Ks.T, lower=True, check_finite=False)
        varianza = np.maximum(amplitud - np.sum(v ** 2, axis=0), 1e-12)
        return media * self.escala_y + self.media_y, np.sqrt(varianza) * self.escala_y


class Optimizer:
    """Optimizador bayesiano (minimiza). Misma interfaz que se usaba de skopt.Optimizer"""

    def __init__(self, dimensions, base_estimator="GP", n_initial_points=10, random_state=None, xi=0.01,
                 n_candidates=4000):
        if str(base_estimator).upper() != "GP":
            raise ValueError("Only base_estimator='GP' is available.")
        self.dimensiones = [_dimension(d) for d in dimensions]
        if not self.dimensiones:
            raise ValueError("At least one dimension is needed.")
        self.aleatorio = np.random.default_rng(random_state)
        self.n_initial_points = max(1, int(n_initial_points))
        self.xi = xi
        self.n_candidatos = n_candidates
        self.Xi, self.yi = [], []
        self.n_transformado = sum(len(d.categories) if isinstance(d, Categorical) else 1 for d in self.dimensiones)
        self.gp = _ProcesoGaussiano(self.n_transformado, self.aleatorio)
        self.iniciales = self._hipercubo_latino(self.n_initial_points)
        self.iniciales_dados = 0

    #---------------------------------------------------------------------------------------- espacio
    def _transformar(self, punto):
        """Punto (valores reales) -> vector en [0, 1] (one-hot para las categóricas)"""
        vector = []
        for d, valor in zip(self.dimensiones, punto):
            if isinstance(d, Categorical):
                uno = [0.0] * len(d.categories)
                uno[d.categories.index(valor)] = 1.0
                vector.extend(uno)
            else:
                vector.append(0.0 if d.alto == d.bajo else (float(valor) - d.bajo) / (d.alto - d.bajo))
        return np.array(vector)

    def _destransformar(self, vector):
        punto, i = [], 0
        for d in self.dimensiones:
            if isinstance(d, Categorical):
                n = len(d.categories)
                punto.append(d.categories[int(np.argmax(vector[i:i + n]))])
                i += n
            else:
                valor = d.bajo + float(np.clip(vector[i], 0.0, 1.0)) * (d.alto - d.bajo)
                punto.append(int(round(valor)) if d.entero else valor)
                i += 1
        return punto

    def _al_azar(self, n):
        """n puntos al azar, ya transformados"""
        return np.array([self._transformar(self._punto_al_azar()) for _ in range(n)])

    def _punto_al_azar(self):
        return [d.categories[self.aleatorio.integers(len(d.categories))] if isinstance(d, Categorical)
                else (int(self.aleatorio.integers(int(d.bajo), int(d.alto) + 1)) if d.entero
                      else float(self.aleatorio.uniform(d.bajo, d.alto)))
                for d in self.dimensiones]

    def _hipercubo_latino(self, n):
        """n puntos que reparten cada dimensión continua en n franjas (una por punto) y las categorías por igual"""
        columnas = []
        for d in self.dimensiones:
            if isinstance(d, Categorical):
                valores = [d.categories[i % len(d.categories)] for i in range(n)]
                columnas.append([valores[i] for i in self.aleatorio.permutation(n)])
            else:
                franjas = (self.aleatorio.permutation(n) + self.aleatorio.uniform(size=n)) / n
                valores = d.bajo + franjas * (d.alto - d.bajo)
                columnas.append([int(round(v)) for v in valores] if d.entero else [float(v) for v in valores])
        return [list(fila) for fila in zip(*columnas)]

    #---------------------------------------------------------------------------------------- ask / tell
    def tell(self, x, y):
        """Resultado de uno o varios puntos (valor a minimizar; NaN/inf cuentan como ejecución fallida)"""
        if len(x) and isinstance(x[0], (list, tuple, np.ndarray)):
            puntos, valores = list(x), list(y)
        else:
            puntos, valores = [x], [y]
        if len(puntos) != len(valores):
            raise ValueError("tell needs one value per point.")
        for punto, valor in zip(puntos, valores):
            valor = float(valor) if valor is not None else np.inf
            self.Xi.append(list(punto))
            self.yi.append(valor if np.isfinite(valor) else np.inf)

    def ask(self, n_points=None):
        """Siguiente punto (n_points=None) o lista de n_points puntos para evaluar a la vez"""
        n = 1 if n_points is None else int(n_points)
        puntos = []
        pendientes_X, pendientes_y = [], []
        modelo_listo = False
        for _ in range(n):
            if self.iniciales_dados < len(self.iniciales) and len(self.Xi) + len(puntos) < self.n_initial_points:
                punto = self.iniciales[self.iniciales_dados]
                self.iniciales_dados += 1
            elif len(self.Xi) + len(puntos) < self.n_initial_points or not self._hay_datos():
                punto = self._punto_al_azar()
            else:
                X, yv = self._datos_ajuste()
                if not modelo_listo:
                    self.gp.ajustar(X, yv)
                    modelo_listo = True
                    mentira = float(np.min(yv))
                if pendientes_X:
                    self.gp.condicionar(np.vstack([X] + pendientes_X), np.r_[yv, pendientes_y])
                punto = self._siguiente_punto(float(np.min(yv)), np.vstack([X] + pendientes_X) if pendientes_X else X)
                pendientes_X.append(self._transformar(punto)[None, :])
                pendientes_y.append(mentira)
            puntos.append(punto)
        return puntos[0] if n_points is None else puntos

    def _hay_datos(self):
        return any(np.isfinite(v) and v < UMBRAL_FALLO for v in self.yi)

    def _datos_ajuste(self):
        """Puntos ya evaluados (transformados) y sus valores, con las ejecuciones fallidas recortadas al peor real"""
        X = np.array([self._transformar(p) for p in self.Xi])
        y = np.array(self.yi, dtype=float)
        reales = np.isfinite(y) & (y < UMBRAL_FALLO)
        peor = np.max(y[reales])
        mejor = np.min(y[reales])
        y = np.where(reales, y, peor + 0.25 * max(peor - mejor, abs(peor) * 0.1, 1e-9))
        return X, y

    def _mejora_esperada(self, Xn, mejor):
        media, desviacion = self.gp.predecir(Xn)
        mejora = mejor - media - self.xi
        z = mejora / desviacion
        return mejora * norm.cdf(z) + desviacion * norm.pdf(z)

    def _siguiente_punto(self, mejor, X_usados):
        candidatos = self._al_azar(self.n_candidatos)
        ei = self._mejora_esperada(candidatos, mejor)
        #Afinar los mejores candidatos en las variables continuas (las categóricas se dejan como están)
        continuas = []
        i = 0
        for d in self.dimensiones:
            if isinstance(d, Categorical):
                i += len(d.categories)
            else:
                continuas.append(i)
                i += 1
        mejor_vector, mejor_ei = candidatos[int(np.argmax(ei))], float(np.max(ei))
        if continuas:
            for indice in np.argsort(ei)[-5:]:
                base = candidatos[indice].copy()

                def objetivo(z, base=base):
                    v = base.copy()
                    v[continuas] = z
                    return -float(self._mejora_esperada(v[None, :], mejor)[0])
                try:
                    res = minimize(objetivo, base[continuas], method="L-BFGS-B",
                                   bounds=[(0.0, 1.0)] * len(continuas), options={"maxiter": 60})
                except ValueError:
                    continue
                if np.isfinite(res.fun) and -res.fun > mejor_ei:
                    mejor_ei = -res.fun
                    mejor_vector = base.copy()
                    mejor_vector[continuas] = res.x
        punto = self._destransformar(mejor_vector)
        #Si coincide con uno ya evaluado o pedido (EI ≈ 0 en todas partes), uno al azar para seguir explorando
        if np.min(np.sum((X_usados - self._transformar(punto)) ** 2, axis=1)) < 1e-12:
            punto = self._punto_al_azar()
        return punto
