# Historial de rotaciones de cultivos por parcela: fuentes de datos

Investigación del 23/11/2026, previa a cualquier cambio de código. Todo lo marcado como **[probado]** se ha comprobado con
peticiones reales desde este equipo. Lo marcado como **[documentación]** sale de documentación oficial o de artículos, y
no se ha podido comprobar con datos. Lo marcado como **[sin verificar]** es una pista que habría que confirmar.

Zona de prueba: Olite (Navarra), recuadro `-1.68, 42.46, -1.64, 42.50` (EPSG:4258), unas 800 líneas de declaración.

---

## 1. Resumen

| | FEGA (cultivos declarados) | Copernicus HRL Croplands | IDENA MCA |
|---|---|---|---|
| Tipo de dato | **Declarado** por el agricultor | **Clasificado por satélite** | **Ocupación del suelo** (fotointerpretación) |
| Años | 2 campañas: **2025** (GeoPackage) y la **campaña en uso** (API, casi seguro 2026) | **2017–2024** | 1956, 2000, 2007–2012, 2019, 2021, 2023 |
| Detalle de cultivo | 889 códigos de producto (especie/variedad) | 19 clases en 7 grupos | Grupos ("Cultivos herbáceos", viña, olivo…) |
| Fechas de emergencia y cosecha | No | **Sí** (día del año, por píxel) | No |
| Cultivo secundario | Sí (`cultsecun_producto`) | Sí (capa *Secondary Crop Types*) | No |
| Barbecho | Sí (códigos de barbecho) | Sí (*Fallow Land Presence/Duration*) | No |
| Acceso | OGC API sin registro + GeoPackage | STAC público; **descarga con cuenta gratuita** de Copernicus Data Space | WFS sin registro |
| Estado de la prueba | **Funciona** [probado] | Catálogo **funciona** [probado]; **píxeles sin probar** (falta cuenta) | **Funciona** [probado] |

**Conclusión:** ninguna fuente da por sí sola varios años de cultivos declarados. La estrategia más fiable es combinar:
1. **FEGA** para las campañas recientes, con el dato más fiable (el declarado), guardándolo cada año en una caché local para que
   el historial crezca con el tiempo.
2. **HRL Croplands** para reconstruir 2017–2024 y para obtener las **fechas de emergencia y cosecha**, que ninguna otra fuente da.
3. **MCA de IDENA** solo como complemento: cultivos leñosos, secano/regadío y años anteriores a 2017.

---

## 2. FEGA / SIGPAC: cultivos declarados de la PAC

### Accesos [probado]

- OGC API Features: `https://sigpac-hubcloud.es/ogcapi`
  - Colecciones: `cultivo_declarado`, `recintos`, `elementos_paisaje_area`, `elementos_paisaje_linea`, `elementos_paisaje_punto`.
  - Conforme a OGC API Features Partes 1, 2 (CRS), 3 (queryables) y 4.
- Descarga masiva (GeoPackage por provincia): `https://sigpac-hubcloud.es/geopackages/{año}/cultivo_declarado/`
  - Solo existe `2025/cultivo_declarado/`. La carpeta `2026/` solo tiene `recintos` y `elementos_del_paisaje`.
  - Navarra: `31_NAVARRA_cd_2025_20250110_gpkg.zip`, 200 MB, 365.229 líneas, `exp_ano = 2025`.
- ATOM INSPIRE: `https://www.fega.gob.es/atom/es.fega.sigpac.xml`. Ofrece "Cultivo declarado SIGC de 2025" y los recintos de 2025 y 2026.
- Documentación: `https://sigpac-hubcloud.es/html/sdsigpac/modelos/cultivos-declarados-SIGPAC.html`

### Ejemplos de consultas reales [probado]

```text
# Por recuadro (lon/lat ETRS89)
https://sigpac-hubcloud.es/ogcapi/collections/cultivo_declarado/items?f=json&bbox=-1.68,42.46,-1.64,42.50&limit=250&offset=0
# Por referencia SIGPAC
https://sigpac-hubcloud.es/ogcapi/collections/cultivo_declarado/items?f=json&provincia=31&municipio=109&poligono=2&parcela=642
# Campos filtrables
https://sigpac-hubcloud.es/ogcapi/collections/cultivo_declarado/queryables?f=json
```

- **Paginación:** como máximo 250 registros por página, aunque se pida `limit=50000`. Se avanza con `offset`, siguiendo el enlace `next`.
- **Rendimiento:** las 803 líneas de la zona de prueba (4 páginas) se descargan en 1,9 s.
- **Sin autenticación.** No he visto cabeceras de límite de peticiones.
- **Filtros:** recuadro, más `provincia`, `municipio`, `agregado`, `zona`, `poligono`, `parcela`, `recinto`, `parc_producto`, `parc_sistexp`, entre otros.

### Atributos útiles

| Campo | Significado (documentación del FEGA) |
|---|---|
| `provincia, municipio, agregado, zona, poligono, parcela, recinto` | Referencia SIGPAC del recinto |
| `parc_producto` | Código del producto declarado (tabla `cod_producto`) |
| `parc_sistexp` | `S` secano / `R` regadío |
| `parc_supcult` | Superficie declarada (m²) |
| `cultsecun_producto` | Cultivo secundario (tabla `cod_producto`) |
| `tipo_aprovecha` | Tipo de aprovechamiento (tabla `cod_aprovechamiento`) |
| `exp_ano` | Año del expediente. **Solo está en el GeoPackage, no en la API** |
| `exp_num` | Número de expediente del agricultor. **No conviene guardarlo**: identifica al declarante |

- **Códigos de cultivo:** el GeoPackage trae la tabla oficial `cod_producto`, con 889 códigos, que he extraído a CSV.
  - Ejemplos: 1 TRIGO BLANDO, 4 MAÍZ, 5 CEBADA, 13 TRITICALE, 20 BARBECHO TRADICIONAL, 33 GIRASOL, 35 COLZA, 40 GUISANTE,
    62 PASTOS PERMANENTES DE 5 O MÁS AÑOS, 101 OLIVO, 102 VIÑA, 154 BRÓCOLI, 326 MAÍZ DULCE.
  - Se puede incluir en el complemento como tabla fija.
- **Cultivos secundarios:** 32 de las 803 líneas de la zona de prueba tienen uno; los más frecuentes son brócoli, maíz dulce y maíz.
- **Licencia:** CC BY 4.0, citando al FEGA como autor (dicho en el ATOM y en la descripción del servicio).

### ¿Qué campaña sirve la API? [probado]

La descripción dice "campaña en uso" y la API no trae `exp_ano`. Lo he comprobado comparando con el GeoPackage de 2025:

- **Las Palmas:** de 10 recintos de 2025 tomados al azar, 6 no están en la API y 2 tienen otro cultivo.
- **Olite:** de 776 recintos comunes a las dos fuentes, **345 (44 %) cambian de cultivo**. Los cambios son los típicos de una
  rotación: trigo → cebada (53), cebada → trigo (28), cebada → guisante (25), guisante → trigo (20)…
- **Conclusión:** la API sirve la campaña siguiente a 2025, es decir, **2026**. No hay ningún campo que lo diga explícitamente.

### Limitaciones

- **Solo hay dos campañas.** El FEGA solo publica la campaña en curso y la anterior, y las antiguas desaparecen. Para tener
  historial hay que **guardar cada año** lo que se descarga.
- No hay fechas de siembra ni de cosecha.
- Una línea de declaración no es siempre un recinto entero: en la zona de prueba, 17 recintos tienen más de una línea.
- Sin `exp_ano` en la API, el año de la campaña hay que deducirlo.

---

## 3. Copernicus HRL Croplands

### Colecciones STAC (identificadores exactos) [probado]

Catálogo: `https://stac.dataspace.copernicus.eu/v1`. Todas existen y empiezan en 2017:

```text
clms_vlcc_crop-types_europe_10m_yearly_v1
clms_vlcc_crop-types-confidence-layer_europe_10m_yearly_v1
clms_vlcc_main-crop-emergence_europe_10m_yearly_v1
clms_vlcc_main-crop-emergence-confidence-layer_europe_10m_yearly_v1
clms_vlcc_main-crop-harvest_europe_10m_yearly_v1
clms_vlcc_main-crop-harvest-confidence-layer_europe_10m_yearly_v1
clms_vlcc_main-crop-duration_europe_10m_yearly_v1
clms_vlcc_main-crop-duration-confidence-layer_europe_10m_yearly_v1
clms_vlcc_secondary-crop-types_europe_10m_yearly_v1
clms_vlcc_secondary-crop-emergence_europe_10m_yearly_v1        (no existe su capa de confianza)
clms_vlcc_secondary-crop-duration_europe_10m_yearly_v1
clms_vlcc_secondary-crop-duration-confidence-layer_europe_10m_yearly_v1
clms_vlcc_cropping-seasons_europe_10m_yearly_v1
clms_vlcc_cropping-seasons-types_europe_10m_yearly_v1
clms_vlcc_fallow-land-presence_europe_10m_yearly_v1
clms_vlcc_fallow-land-presence-confidence-layer_europe_10m_yearly_v1
clms_vlcc_fallow-land-duration_europe_10m_yearly_v1
clms_vlcc_fallow-land-duration-confidence-layer_europe_10m_yearly_v1
clms_vlcc_ploughing-indicator_europe_10m_yearly_v1              (además: bare-soil-before / bare-soil-after)
```

No hay una colección "secondary crop harvest".

### Búsqueda real [probado]

```text
POST https://stac.dataspace.copernicus.eu/v1/search
{"collections": ["clms_vlcc_crop-types_europe_10m_yearly_v1"],
 "intersects": {"type": "Point", "coordinates": [-1.66, 42.48]}, "limit": 50}
```

- **Años en el punto de prueba:** 8 elementos por colección, **2017 a 2024**, para Crop Types, Emergence, Harvest y Secondary Crop Types.
- **Ejemplo de elemento:** `CLMS_HRLVLCC_CTY_S2024_R10m_E33N22_03035_V01_R00`
  - Tesela de 100 × 100 km (E33N22), EPSG:3035, 10 m.
  - COG `uint16` de unos 11 MB por tesela, año y capa.
- **Ficheros (assets):** `data` (S3 `s3://eodata/CLMS/...`, con alternativa HTTPS por OData), `product` (zip) y `metadata` (XML).
- **Autenticación:** el catálogo es público, pero los ficheros no.
  - La descarga por OData sin token devuelve **401**; el S3 público, **403**.
  - Hace falta una **cuenta gratuita de Copernicus Data Space Ecosystem (CDSE)**: token OIDC de
    `identity.dataspace.copernicus.eu`, o claves S3 de CDSE.
- **Límite de peticiones:** a la sexta búsqueda seguida el catálogo respondió **429 Too Many Requests**. Hay que espaciar las búsquedas o
  agruparlas en una sola.
- **Licencia:** el STAC pone `"license": "proprietary"`. Los productos CLMS se distribuyen bajo la política de datos libre de Copernicus,
  pero **no he podido leer la licencia oficial** [sin verificar].

### Codificación y precisión [documentación]

La guía de usuario oficial (`library.land.copernicus.eu`) y el catálogo de la EEA **rechazan la conexión desde esta red**, así que lo
que sigue viene de fragmentos de esa guía y de artículos:

- **Crop Types:** 19 clases (nivel 2) en 7 grupos (nivel 1), solo para la campaña principal.
  - Códigos confirmados: 1110 trigo, 1120 cebada, 1130 maíz, 1140 arroz, 2100 viñedo.
  - La tabla completa está en la guía de usuario y hay que leerla antes de implementar [sin verificar].
- **Emergencia (CPMCE):** formato `YYDOY`; por ejemplo, 19100 = día 100 de 2019. Valores especiales 0 y 65526–65535 (sin dato,
  fuera de máscara…). La capa de confianza da la incertidumbre en días. Cosecha y duración se codifican de forma análoga [sin verificar].
- **Precisión:**
  - Objetivos de F-score: >85 % por grupo de cultivo y >80 % por clase.
  - Cereales y maíz superan el 80 %; girasol y colza, según el año.
  - Copernicus reconoce peor calidad en la zona mediterránea.
  - No he encontrado cifras concretas de España.

### Limitaciones

- Es una **clasificación por satélite**: puede confundir cultivos parecidos (trigo/cebada/triticale) y tiene menos clases que el FEGA.
- Los píxeles de 10 m en los bordes de parcela mezclan usos: hay que usar la clase mayoritaria de la parcela con un margen hacia dentro.
- **No he podido comprobar valores de píxel** sin cuenta CDSE. Es la primera prueba pendiente.

---

## 4. IDENA: Mapa de Cultivos y Aprovechamientos (MCA) [probado]

- **WFS:** `https://idena.navarra.es/ogc/wfs`
  - Capas `IDENA:OCUPAC_Pol_MCA_VE1956`, `VE2000`, `VE2007` … `VE2012`, `VE2019`, `VE2021`, `VE2023`, y `OCUPAC_Pol_MCACambio_F56T08`.
- **Ejemplo:**
  `...?service=WFS&version=2.0.0&request=GetFeature&typeNames=IDENA:OCUPAC_Pol_MCA_VE2023&outputFormat=application/json&bbox=609500,4703500,610500,4704500,EPSG:25830`
- **Campos (2023):**
  - `ETIQUETA` (p. ej. `V<80+Al<20`), `TIPO` (Secano / R. sin limites…), `CGRUPO`/`GRUPO` (p. ej. "Cultivos herbáceos regadío").
  - `COBERTURAP`, y `MOSAICO1..7` con `COBERTURA1..7` (mezclas con su porcentaje), `HECTAREAS`, `FECHADATOS`.
- **Utilidad:**
  - Distingue leñosos (viña, olivo, almendro), secano/regadío, pastos, forestal e improductivo.
  - **No identifica el cultivo herbáceo**: en la prueba, todas las parcelas de cereal y leguminosas son `Ch`/`RCh` en 2019, 2021 y 2023.
    No sirve para rotaciones anuales; sí para años antiguos y para usos permanentes.
- **Problemas:**
  - La versión 2012 trae textos mal codificados ("Vi±a").
  - Los polígonos son de fotointerpretación y no coinciden con los recintos SIGPAC.
  - La escala no la he verificado.
- **Además:** hay recintos SIGPAC de Navarra de cada año desde 2005 (`filescartografia.navarra.es/2_CARTOGRAFIA_TEMATICA/2_6_SIGPAC/`,
  unos 440 MB por año), pero **solo traen el uso SIGPAC** (tierra arable, pastos…), no el cultivo.

---

## 5. Otras fuentes

| Fuente | Qué aporta | Uso recomendado |
|---|---|---|
| **EUCROPMAP (JRC)** 2018 y 2022 | Clasificación por satélite de 19 cultivos a 10 m. FTP abierto sin registro (`jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/EUCROPMAP/`). Precisión del 76–80 % en 2018 [documentación] | Complementaria sin registro para esos dos años |
| **ESA WorldCereal** | 2021: maíz, cereal de invierno y de primavera a 10 m. Serie 2024 con más cultivos anunciada, 2025 sin confirmar [documentación] | Validación y apoyo de clasificación |
| **ESA WorldCover** 2020/2021 | Solo la clase "cropland" | Ya lo usa el complemento; no aporta rotación |
| **CORINE Land Cover** 2000/06/12/18 (2024 previsto en 2026) | 44 clases, unidad mínima de 25 ha | Contexto; no aporta rotación |
| **LUCAS** (2009, 2012, 2015, 2018, 2022) | Puntos de campo con cultivo observado | **Validación** de clasificaciones; no cubre cada parcela |
| **NASTAT** | Estadística agraria (agregados) | Validación de superficies por zona; no he encontrado datos por parcela |
| **EuroCrops v2** | Declaraciones de España 2021–2023 | **Descartada**: solo en ficheros nacionales de 5–11 GB sin índice espacial (decisión del usuario) |

---

## 6. Prueba de concepto (Olite) [probado]

Cuatro recintos de cultivo herbáceo, cruzados por referencia SIGPAC y por geometría:

| Recinto (prov, mun, pol, par, rec) | ha | FEGA 2025 | FEGA API (2026) | MCA 2019 / 2021 / 2023 |
|---|---|---|---|---|
| 31-191-11-20-1 | 4,33 | Trigo blando (R) | **Colza** (R) | RCh / RCh / RCh |
| 31-191-14-1138-1 | 7,54 | Trigo blando (S) | **Guisante** (S) | Ch / Ch / Ch |
| 31-191-14-909-1 | 2,13 | Cebada (S) | **Triticale** (S) | Ch / Ch / Ch |
| 31-191-11-61-1 | 10,91 | Guisante (R) + 2º **Brócoli** | **Cebada** (R) | RCh / RCh / RCh |

- **Cruce de las dos campañas:** 756 de 803 líneas coinciden geométricamente en más del 95 % con una línea de 2025 del mismo recinto.
  27 líneas no tienen recinto en 2025: recintos nuevos o redefinidos.
- **Años recuperados:** 2025 y 2026 con el cultivo declarado; 2019, 2021 y 2023 solo como "cultivo herbáceo secano/regadío".
  2017–2024 por satélite quedan pendientes de la cuenta CDSE.
- **Fechas:** ninguna fuente abierta sin registro las da. Solo HRL Croplands.
- **Problemas al combinar:**
  - Cada fuente tiene su geometría: líneas de declaración, píxeles de 10 m, polígonos MCA.
  - Clasificaciones distintas: 889 códigos frente a 19 clases frente a grupos.
  - El año de la API no viene en los datos.
  - Recintos que cambian de un año a otro.

---

## 7. Arquitectura propuesta (sin implementar)

Pensada para el complemento, que corre dentro de QGIS:

- **Solo usaría lo que QGIS ya trae:** GDAL/OGR (lee COG remotos con `/vsicurl/` y `/vsis3/`, y WFS/OGC API), `urllib` o
  `QgsNetworkAccessManager`, y `numpy`.
- `geopandas`, `rasterio`, `rioxarray`, `xarray` y `pystac-client` **no vienen con QGIS** y obligarían al usuario a instalarlos. Lo
  mismo se hace con GDAL y unas pocas peticiones JSON (la búsqueda STAC es un único POST).

```text
rotaciones/
  fuentes/
    fega.py      API (campaña en uso) + GeoPackage (campaña anterior); tabla cod_producto incluida; caché anual
    hrl.py       búsqueda STAC + lectura por ventana de COG (token CDSE) -> clase mayoritaria, emergencia, cosecha,
                 secundario, barbecho y confianza por parcela
    mca.py       WFS IDENA -> grupo, secano/regadío, leñosos (años anteriores a 2017 y comprobación)
    eucropmap.py opcional, 2018 y 2022 sin registro
  combinar.py    une todo por parcela y año, y asigna fuente y confianza
  exportar.py    GPKG (un polígono por parcela) + CSV largo + entrada para manejo_pac.construir()
```

### Cómo se combina

- **Unidad espacial:** las líneas de declaración de la última campaña del FEGA. Cada una es una parcela con su nombre único, como ya
  hace `manejo_pac.py`.
- **Prioridad por año:**
  1. Declarado FEGA (confianza alta).
  2. HRL Crop Types: confianza media, ajustada con su capa de confianza y con el porcentaje de píxeles de la clase mayoritaria.
  3. MCA o cobertura del suelo: confianza baja, solo grupo.
- **Comprobación cruzada:** en los años con FEGA y HRL a la vez se comparan. Las discrepancias se marcan y sirven para medir la
  fiabilidad de HRL en la zona.
- **Fechas:** si hay emergencia y cosecha de HRL para la parcela y el año, se usan; si no, el calendario típico de `cultivos.py`.
  El calendario de manejo de AnnAGNPS pasaría a tener fechas reales de cada año.
- **Caché:** se guarda cada campaña del FEGA descargada (recortada al área, pocos MB), para que el historial crezca año a año sin
  depender de que el FEGA mantenga los datos antiguos.

### Salida (tabla larga)

```text
parcela, año, fuente, codigo_original, cultivo, tipo_AnnAGNPS, secano_regadio, secundario, barbecho,
emergencia, cosecha, confianza
```

---

## 8. Recomendación

1. **Fuente principal:** **FEGA** para las campañas que publica (2025 y 2026), con caché anual. Es el dato más fiable y el más detallado.
2. **Fuente principal para el historial y las fechas:** **HRL Croplands 2017–2024**. Requiere una cuenta gratuita de CDSE.
3. **Complementarias:** MCA de IDENA (leñosos, regadío, años antiguos) y EUCROPMAP 2018/2022 (sin registro).
4. **Solo validación:** LUCAS, NASTAT, WorldCereal, CORINE, WorldCover.

**Siguiente paso:** con una cuenta CDSE, leer de verdad los píxeles de HRL de las cuatro parcelas de la prueba:
- comprobar las clases y la codificación `YYDOY`;
- comparar 2024 de HRL con la tendencia del FEGA;
- medir cuánto tarda leer solo la ventana de una parcela.

### Fuentes

- FEGA OGC API: https://sigpac-hubcloud.es/ogcapi
- FEGA, descripción de los cultivos declarados: https://sigpac-hubcloud.es/html/sdsigpac/modelos/cultivos-declarados-SIGPAC.html
- FEGA ATOM: https://www.fega.gob.es/atom/es.fega.sigpac.xml
- STAC CDSE: https://stac.dataspace.copernicus.eu/v1
- Guía de usuario de HRL Croplands: https://library.land.copernicus.eu/products/High_Resolution_Layer_Croplands_2017-present_PUM_v2.html
- Informe de validación de HRL Croplands: https://land.copernicus.eu/en/technical-library/validation-report-croplands-2017-2021/@@download/file
- IDENA WFS: https://idena.navarra.es/ogc/wfs
- EUCROPMAP 2022: https://www.nature.com/articles/s41597-024-03884-y
- WorldCereal: https://esa-worldcereal.org/
- CORINE: https://land.copernicus.eu/en/products/corine-land-cover
- LUCAS: https://ec.europa.eu/eurostat/web/lucas
- EuroCrops v2 (descartada): https://data.jrc.ec.europa.eu/dataset/b9fb9e67-78a9-4327-9d59-39a928d812d3
