"""Genera plugins.xml (repositorio de complementos de QGIS) a partir de metadata.txt.

Lo usa .github/workflows/release.yml en cada versión: el plugins.xml se adjunta a la Release junto a qannagnps.zip,
y https://github.com/Inigobarbe/QAnnAGNPS/releases/latest/download/plugins.xml apunta siempre a la última.

Uso: python plugins_xml.py <etiqueta vX.Y.Z> <salida plugins.xml>   (con metadata.txt en el directorio actual)
"""
import configparser
import sys
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

REPOSITORIO = "https://github.com/Inigobarbe/QAnnAGNPS"
ZIP = "qannagnps.zip"


def main():
    etiqueta, salida = sys.argv[1], sys.argv[2]
    lector = configparser.ConfigParser(interpolation=None)
    lector.read("metadata.txt", encoding="utf-8")
    m = lector["general"]

    version = m["version"].strip()
    if f"v{version}" != etiqueta:
        sys.exit(f"Tag {etiqueta} does not match version={version} in metadata.txt")

    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    raw = f"https://raw.githubusercontent.com/Inigobarbe/QAnnAGNPS/{etiqueta}"
    campos = [
        ("description", m.get("description", "")),
        ("about", m.get("about", "")),
        ("version", version),
        ("trusted", "False"),
        ("qgis_minimum_version", m.get("qgisMinimumVersion", "")),
        ("qgis_maximum_version", m.get("qgisMaximumVersion", "")),
        ("homepage", m.get("homepage", "")),
        ("file_name", ZIP),
        ("icon", f"{raw}/{m.get('icon', '').strip()}" if m.get("icon") else ""),
        ("author_name", m.get("author", "")),
        ("author_email", m.get("email", "")),
        ("download_url", f"{REPOSITORIO}/releases/download/{etiqueta}/{ZIP}"),
        ("uploaded_by", m.get("author", "")),
        ("create_date", ahora),
        ("update_date", ahora),
        ("experimental", m.get("experimental", "False")),
        ("deprecated", m.get("deprecated", "False")),
        ("tracker", m.get("tracker", "")),
        ("repository", m.get("repository", "")),
        ("tags", m.get("tags", "")),
        ("category", m.get("category", "")),
        ("changelog", m.get("changelog", "")),
        ("server", m.get("server", "False")),
        ("downloads", "0"),
        ("average_vote", "0"),
        ("rating_votes", "0"),
        ("external_dependencies", ""),
        ("plugin_dependencies", m.get("plugin_dependencies", "")),
    ]
    for obligatorio in ("description", "qgis_minimum_version", "author_name"):
        if not dict(campos)[obligatorio].strip():
            sys.exit(f"metadata.txt has no value for {obligatorio}")

    raiz = ET.Element("plugins")
    plugin = ET.SubElement(raiz, "pyqgis_plugin", name=m["name"].strip(), version=version)
    for etiqueta_xml, valor in campos:
        ET.SubElement(plugin, etiqueta_xml).text = valor.strip()
    ET.indent(raiz)
    ET.ElementTree(raiz).write(salida, encoding="UTF-8", xml_declaration=True)
    print(f"{salida}: {m['name'].strip()} {version}")


if __name__ == "__main__":
    main()
