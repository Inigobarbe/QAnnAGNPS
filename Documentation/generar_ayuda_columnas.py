# -*- coding: utf-8 -*-
"""
Genera input_columns_help.json (la ayuda de cada columna del diálogo de tablas de inputs de AnnAGNPS)
a partir de Input_Specifications.pdf. El plugin solo lee el JSON; este script no se carga en QGIS y solo
hace falta volver a ejecutarlo si se sustituye el PDF por una versión nueva del manual.

Uso (desde PowerShell, con el Python de QGIS, que trae PyPDF2):
    & "C:\\Program Files\\QGIS 3.32.2\\bin\\python-qgis.bat" generar_ayuda_columnas.py

Lee Input_Specifications.pdf y ../procesamiento_inputs.py (de donde saca los nombres de columna que usa el plugin),
escribe input_columns_help.json junto a este script y muestra, para cada tabla del plugin, cuántas de sus
columnas tienen descripción.

Formato del JSON: {sección del PDF: {nombre de columna normalizado: {header, title, description, domain}}}.
El plugin (ayuda_tabla_columnas) elige para cada tabla la sección que más columnas comparte con ella.
"""

import ast
import json
import os
import re
import sys
from collections import Counter

import PyPDF2

CARPETA = os.path.dirname(os.path.abspath(__file__))
PDF = os.path.join(CARPETA, "Input_Specifications.pdf")
PLUGIN = os.path.join(os.path.dirname(CARPETA), "procesamiento_inputs.py")
SALIDA = os.path.join(CARPETA, "input_columns_help.json")


def norm(nombre):
    #Igual que en ayuda_tabla_columnas de qannagnps.py
    return re.sub(r"[^a-z0-9%]", "", nombre.lower())


def columnas_plugin():
    #Listas xxx_col = [...] de procesamiento_inputs.py: {nombre de la lista: [columnas]}
    listas = {}
    with open(PLUGIN, encoding="utf-8") as archivo:
        arbol = ast.parse(archivo.read())
    for nodo in ast.walk(arbol):
        if (isinstance(nodo, ast.Assign) and isinstance(nodo.targets[0], ast.Name)
                and nodo.targets[0].id.endswith("_col") and isinstance(nodo.value, ast.List)):
            columnas = [e.value for e in nodo.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            if columnas and columnas != [""]:
                listas[nodo.targets[0].id] = columnas
    return listas


def texto_pdf():
    lector = PyPDF2.PdfReader(PDF)
    return "".join(f"\n=====PAGE {i+1}=====\n" + (pagina.extract_text() or "") for i, pagina in enumerate(lector.pages))


def generar():
    txt = texto_pdf()
    #Quita las cabeceras de página y la cabecera de tabla que se repite en cada página
    txt = re.sub(r"=====PAGE \d+=====\nAnnAGNPS Input File Specifications.*?Print Time:[^\n]*?(AM|PM)\s*", "\n", txt, flags=re.S)
    txt = re.sub(r"Description\s+Field\s+Header for\s+Record #1.*?Field\s+No\.\s*", "\n", txt, flags=re.S)
    txt = txt.replace("Go to Layout Matrix  Go to Table of Contents", "")
    lineas = txt.split("\n")
    #Cada sección de datos empieza con la fila "Field Header — Required unique field header..."
    inicios = [i for i, linea in enumerate(lineas) if linea.startswith("Field Header — Required")]

    vocabulario = Counter(p.lower() for p in re.findall(r"[A-Za-z]+", txt))

    def unir_palabras(x):
        #PyPDF2 parte palabras con un espacio ("t he", "id entifying"): se unen si la unión es una palabra que
        #aparece entera en el documento más veces que alguna de las dos mitades (y esa mitad es poco frecuente)
        salida = []
        for t in x.split(" "):
            b = re.match(r"[a-z]+", t)
            if salida and b and re.fullmatch(r"[A-Za-z]+", salida[-1]):
                a = salida[-1]
                va, vb, vm = vocabulario[a.lower()], vocabulario[b.group(0)], vocabulario[(a + b.group(0)).lower()]
                if vm >= 2 and min(va, vb) < vm and min(va, vb) < 30:
                    salida[-1] = a + t
                    continue
            salida.append(t)
        return " ".join(salida)

    def limpio(x):
        x = re.sub(r"\s*\n\s*(?=\d+ = |[A-Z]\) |[a-z]\) )", "\n", x)  #mantiene los saltos de las listas de códigos
        x = re.sub(r"(?<!\n)\n(?!\d+ = |[A-Z]\) |[a-z]\) )", " ", x)
        x = unir_palabras(re.sub(r"[ \t]+", " ", x).strip())
        return x.replace("Ann AGNPS", "AnnAGNPS").replace("A nnAGNPS", "AnnAGNPS")

    #Fin de cada campo: formato, nº de registro y nº de campo (p.ej. "F10 2 3", "2F10 2 3-4")
    separador = re.compile(r"(?<![\w.])\d*[AFI]\d+(?:\.\d+)?\s+\d+\s+\d+(?:\s*-\s*\d+)?\.?[ \t]*(?:\n|$)")
    conocidas_plugin = {norm(c) for columnas in columnas_plugin().values() for c in columnas}

    secciones = {}
    for k, inicio in enumerate(inicios):
        fin = inicios[k+1] if k+1 < len(inicios) else len(lineas)
        #Nombre de la sección: la última línea en mayúsculas antes de su inicio (solo informativo)
        nombre = "?"
        for j in range(inicio-1, max(inicio-25, 0), -1):
            if re.fullmatch(r"[A-Z][A-Z0-9 ,\-/&()'.]{5,}", lineas[j].strip()) and not re.search(r"\d", lineas[j]):
                nombre = lineas[j].strip()
                break
        campos = {}
        for bloque in separador.split("\n".join(lineas[inicio:fin])):
            #Las cabeceras de columna van entre comillas “...” (a veces partidas en varias líneas)
            cabeceras = []
            for comillas in re.finditer(r"“([^”]*)”", bloque):
                h = re.sub(r"\s*\n\s*", "", comillas.group(1)).strip()
                if h and " " not in h and re.fullmatch(r"[A-Za-z0-9_%\-/().]+", h):
                    cabeceras.append((h, comillas))
            if not cabeceras:
                continue
            #Las comillas que son columnas conocidas del plugin son las cabeceras; las anteriores
            #(p.ej. “WATER”) son valores citados en la descripción
            conocidas = [x for x in cabeceras if norm(x[0]) in conocidas_plugin]
            if conocidas:
                cabeceras = [x for x in cabeceras if x[1].start() >= conocidas[0][1].start()]
            primera, ultima = cabeceras[0][1], cabeceras[-1][1]
            nombres = [h for h, _ in cabeceras]
            cola = bloque[ultima.end():]
            #Varias columnas en un mismo campo sin comillas: “Crop_Residue_30%”, Crop_Residue_60%, ...
            while True:
                m = re.match(r"\s*,\s*([A-Za-z0-9_%\-]*[_%][A-Za-z0-9_%\-]*(?:\n[A-Za-z0-9_%\-]+)?)", cola)
                if not m:
                    break
                nombres.append(m.group(1).replace("\n", ""))
                cola = cola[m.end():]
            desc = bloque[:primera.start()]
            #Quita la fila "Field Header" que precede al primer campo de cada sección
            desc = re.sub(r"^.*?Field Header\s*—.*?A\s?1\s+1\s*-\s*\d*[ \t]*\n?", "", desc, flags=re.S)
            #El título va desde el principio de la línea del primer "—" hasta él; lo de antes son notas de la sección
            m = re.search(r"(?m)^([^\n—–]{1,90}?)\s?[—–]\s?", desc)
            if m:
                titulo, descripcion = limpio(m.group(1)), limpio(desc[m.end():])
            else:
                titulo, descripcion = "", limpio(re.sub(r"^(\s*The following (record|line)[^\n]*\n)+", "", desc))
            #La descripción se guarda entera (antes se recortaba a 900 caracteres): en el diálogo de tablas se recorta
            #y el enlace "Show more" la despliega
            #Lo que queda tras las cabeceras son las unidades y los valores permitidos
            dominio = limpio(re.sub(r"^\s*\d+\.\s", "", re.sub(r"“[^”]*”|for layer \d+ and", " ", cola)))
            dominio = re.sub(r"(\s*\d*[AFI]\d+(\.\d+)?,)+\s*$", "", dominio).strip(" ,")
            for h in nombres:
                if norm(h) and norm(h) not in campos:
                    campos[norm(h)] = {"header": h, "title": titulo, "description": descripcion, "domain": dominio}
        if campos:
            secciones[nombre + ("" if nombre not in secciones else f" ({k})")] = campos
    return secciones


def informe(secciones):
    #Cuántas columnas de cada tabla del plugin tienen descripción
    total = encontradas = 0
    for lista, columnas in columnas_plugin().items():
        claves = [norm(c) for c in columnas]
        seccion = max(secciones, key=lambda s: sum(c in secciones[s] for c in claves))
        faltan = [c for c, clave in zip(columnas, claves) if clave not in secciones[seccion]]
        total += len(columnas)
        encontradas += len(columnas) - len(faltan)
        print(f"{lista:24s} {len(columnas)-len(faltan):3d}/{len(columnas):3d}  {seccion[:40]:40s}"
              + (f"  sin descripción: {faltan}" if faltan else ""))
    print(f"\nColumnas con descripción: {encontradas} de {total}")


if __name__ == "__main__":
    secciones = generar()
    with open(SALIDA, "w", encoding="utf-8") as archivo:
        json.dump(secciones, archivo, ensure_ascii=False, separators=(",", ":"))
    informe(secciones)
    print(f"Escrito {SALIDA}")
    sys.exit(0)
