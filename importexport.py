"""Excel, CSV y pegado masivo."""
import csv
import io
import math
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from database import Database, estado
from utils import normalizar, numero_a_texto, parse_entero, parse_numero

NOMBRES_ESTADO = {"ok": "Disponible", "bajo": "Stock bajo", "sin": "Sin stock"}
SI = {"si", "1", "true", "verdadero", "x", "ok", "disponible"}
NO = {"no", "0", "false", "falso", "no disponible", "pausado"}

COLUMNAS = [
    ("Código", "codigo"), ("Nombre", "nombre"), ("Categoría", "categoria"),
    ("Precio", "precio"), ("Costo", "costo"), ("Stock", "stock"),
    ("Stock mínimo", "stock_min"), ("Disponible", "disponible"), ("Nota", "nota"),
]

ALIAS = {
    "codigo": "codigo", "sku": "codigo", "codigo/sku": "codigo",
    "nombre": "nombre", "producto": "nombre",
    "categoria": "categoria", "rubro": "categoria",
    "precio": "precio", "precio de venta": "precio", "precio venta": "precio",
    "costo": "costo", "precio de costo": "costo", "precio costo": "costo",
    "stock": "stock", "cantidad": "stock",
    "stock minimo": "stock_min", "minimo": "stock_min",
    "disponible": "disponible", "nota": "nota", "notas": "nota",
}


# ---------- exportar ----------
def filas_exportacion(db: Database) -> list[list]:
    umbral = db.umbral
    filas = []
    for p in db.productos():
        fila = [p[campo] for _, campo in COLUMNAS]
        if not p["costo"]:
            fila[4] = None
        fila[7] = "Sí" if p["disponible"] else "No"
        fila.append(NOMBRES_ESTADO[estado(p, umbral)])
        filas.append(fila)
    return filas


def _guardar_xlsx(ruta: Path, encabezados: list[str], filas: list[list],
                  ayuda: list[str] | None = None) -> None:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Productos"
    hoja.append(encabezados)
    for fila in filas:
        hoja.append(fila)
    for celda in hoja[1]:
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor="1E293B")
        celda.alignment = Alignment(vertical="center")
    for fila in hoja.iter_rows(min_row=2):
        for celda in fila:
            if isinstance(celda.value, str):
                celda.data_type = "s"
        fila[3].number_format = "#,##0.00"
        fila[4].number_format = "#,##0.00"
    for letra, ancho in zip("ABCDEFGHIJ", (14, 38, 18, 14, 14, 10, 14, 12, 34, 14)):
        hoja.column_dimensions[letra].width = ancho
    hoja.freeze_panes = "A2"
    hoja.auto_filter.ref = hoja.dimensions
    if ayuda:
        instrucciones = libro.create_sheet("Instrucciones")
        for linea in ayuda:
            instrucciones.append([linea])
        instrucciones.column_dimensions["A"].width = 90
    temporal = ruta.with_name(f"{ruta.name}.part")
    try:
        libro.save(temporal)
        temporal.replace(ruta)
    except Exception:
        temporal.unlink(missing_ok=True)
        raise


def _guardar_csv(ruta: Path, encabezados: list[str], filas: list[list]) -> None:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(f"{ruta.name}.part")
    try:
        with open(temporal, "w", newline="", encoding="utf-8-sig") as archivo:
            escritor = csv.writer(archivo, delimiter=";")
            escritor.writerow(encabezados)
            for fila in filas:
                escritor.writerow(
                    [numero_a_texto(v) if isinstance(v, float) else ("" if v is None else v) for v in fila]
                )
        temporal.replace(ruta)
    except Exception:
        temporal.unlink(missing_ok=True)
        raise


def exportar(db: Database, ruta: Path) -> None:
    encabezados = [titulo for titulo, _ in COLUMNAS] + ["Estado"]
    guardar = _guardar_csv if Path(ruta).suffix.lower() == ".csv" else _guardar_xlsx
    guardar(ruta, encabezados, filas_exportacion(db))


def crear_plantilla(ruta: Path) -> None:
    encabezados = [titulo for titulo, _ in COLUMNAS]
    if Path(ruta).suffix.lower() == ".csv":
        _guardar_csv(ruta, encabezados, [])
        return
    _guardar_xlsx(ruta, encabezados, [], ayuda=[
        "Completá la hoja 'Productos', una fila por producto.",
        "Obligatorios para productos nuevos: Nombre y Precio.",
        "Stock vacío: no se cuentan unidades (solo disponible / no disponible).",
        "Stock mínimo vacío: se usa el umbral general de Ajustes.",
        "Disponible: Sí o No.",
        "Si el Código (o el Nombre, cuando no hay código) ya existe, el producto se actualiza.",
        "Al actualizar, las celdas vacías conservan el valor que ya estaba.",
    ])


# ---------- importar ----------
def leer_archivo(ruta: Path) -> list[tuple[int, dict]]:
    ruta = Path(ruta)
    if ruta.suffix.lower() in (".xlsx", ".xlsm"):
        libro = load_workbook(ruta, read_only=True, data_only=True)
        try:
            filas = [list(f) for f in libro.worksheets[0].iter_rows(values_only=True)]
        finally:
            libro.close()
    elif ruta.suffix.lower() == ".csv":
        contenido = ruta.read_bytes()
        try:
            texto = contenido.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = contenido.decode("cp1252")
        primera = texto.split("\n", 1)[0]
        separador = max((";", "\t", ","), key=primera.count)
        filas = list(csv.reader(io.StringIO(texto, newline=""), delimiter=separador))
    else:
        raise ValueError("Elegí un archivo .xlsx o .csv")

    if not filas:
        raise ValueError("El archivo está vacío")
    campos = [ALIAS.get(normalizar(celda)) for celda in filas[0]]
    if "nombre" not in campos:
        raise ValueError("Falta la columna 'Nombre'. Usá la plantilla.")

    resultado = []
    for numero, fila in enumerate(filas[1:], start=2):
        datos = {c: v for c, v in zip(campos, fila) if c and v is not None and str(v).strip() != ""}
        if datos:
            resultado.append((numero, datos))
    return resultado


def _convertir(datos: dict, simbolo: str) -> dict:
    salida = dict(datos)
    for campo in ("codigo", "nombre", "categoria", "nota"):
        if campo in salida:
            valor = salida[campo]
            if isinstance(valor, float) and valor.is_integer():
                valor = int(valor)
            salida[campo] = str(valor).strip()
    if "precio" in salida:
        precio = parse_numero(salida["precio"], simbolo)
        if not math.isfinite(precio) or precio < 0:
            raise ValueError("El precio no puede ser negativo")
        salida["precio"] = precio
    if "costo" in salida:
        costo = parse_numero(salida["costo"], simbolo) if str(salida["costo"]).strip() else 0.0
        if not math.isfinite(costo) or costo < 0:
            raise ValueError("El costo no puede ser negativo")
        salida["costo"] = costo
    for campo in ("stock", "stock_min"):
        if campo in salida:
            salida[campo] = parse_entero(salida[campo])
    if "disponible" in salida:
        texto = normalizar(salida["disponible"])
        if texto not in SI | NO:
            raise ValueError("'Disponible' debe ser Sí o No")
        salida["disponible"] = int(texto in SI)
    return salida


def planificar(db: Database, filas: list[tuple[int, dict]]):
    """Decide qué filas son altas y cuáles actualizaciones, sin tocar la base."""
    por_codigo, por_nombre = {}, {}
    for p in db.productos():
        if p["codigo"]:
            por_codigo[p["codigo"].casefold()] = p
        por_nombre.setdefault(normalizar(p["nombre"]), []).append(p)

    nuevos, cambios, errores = [], [], []
    vistos: set[tuple[str, str]] = set()
    vistos_ids: set[int] = set()
    for numero, crudo in filas:
        try:
            datos = _convertir(crudo, db.ajuste("moneda"))
            if not datos.get("nombre"):
                raise ValueError("Falta el nombre")
            codigo = datos.get("codigo", "").casefold()
            clave = ("c", codigo) if codigo else ("n", normalizar(datos["nombre"]))
            if clave in vistos:
                raise ValueError("Producto repetido dentro del archivo")
            existente = por_codigo.get(codigo) if codigo else None
            if existente is None:
                iguales = por_nombre.get(normalizar(datos["nombre"]), [])
                if codigo:
                    iguales = [p for p in iguales if not p["codigo"]]
                if len(iguales) > 1:
                    raise ValueError("Hay varios productos con ese nombre: agregá el código")
                existente = iguales[0] if iguales else None
            if existente:
                pid_ex = int(existente["id"])
                if pid_ex in vistos_ids:
                    raise ValueError("Este producto ya está siendo actualizado por otra fila del archivo")
                vistos_ids.add(pid_ex)
                cambios.append((pid_ex, datos))
            elif "precio" not in datos:
                raise ValueError("Falta el precio")
            else:
                nuevos.append(datos)
            vistos.add(clave)
        except ValueError as error:
            errores.append(f"Fila {numero}: {error}")
    return nuevos, cambios, errores


# ---------- pegado masivo ----------
def parsear_pegado(texto: str, simbolo: str = "$") -> list[dict]:
    """Una entrada por línea: Nombre, Precio, Stock, Categoría (separadas por , ; o tabulación)."""
    resultado = []
    for numero, linea in enumerate(texto.splitlines(), start=1):
        if not linea.strip():
            continue
        separador = "\t" if "\t" in linea else ";" if ";" in linea else ","
        partes = [p.strip() for p in next(csv.reader([linea], delimiter=separador, skipinitialspace=True))]
        while len(partes) > 4 and not partes[-1]:
            partes.pop()
        if not resultado and [normalizar(p) for p in partes[:2]] == ["nombre", "precio"]:
            continue
        item = {"linea": numero, "texto": linea, "datos": None, "error": ""}
        try:
            if len(partes) > 4:
                raise ValueError("Sobran campos: si hay comas en el nombre o el precio, separá con ;")
            nombre, precio, stock, categoria = partes + [""] * (4 - len(partes))
            if not nombre:
                raise ValueError("Falta el nombre")
            if not precio:
                raise ValueError("Falta el precio")
            precio_val = parse_numero(precio, simbolo)
            if not math.isfinite(precio_val) or precio_val < 0:
                raise ValueError("El precio no puede ser negativo")
            datos = {"nombre": nombre, "precio": precio_val,
                     "stock": None, "categoria": categoria, "disponible": 1}
            if normalizar(stock) in ("si", "no"):
                datos["disponible"] = int(normalizar(stock) == "si")
            elif stock:
                datos["stock"] = parse_entero(stock)
            item["datos"] = datos
        except ValueError as error:
            item["error"] = str(error)
        resultado.append(item)
    return resultado