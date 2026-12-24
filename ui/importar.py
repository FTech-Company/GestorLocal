"""Importar y exportar Excel / CSV."""
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

import importexport
from ui.widgets import button, card, confirm, info, label, toast
from utils import registrar_error

TIPOS = {".xlsx": ("Excel", "*.xlsx"), ".csv": ("CSV", "*.csv")}


def guardar_con_dialogo(app, extension: str, nombre: str, accion):
    ruta = filedialog.asksaveasfilename(
        parent=app, defaultextension=extension, initialfile=f"{nombre}{extension}",
        filetypes=[TIPOS[extension]])
    if not ruta:
        return
    try:
        accion(Path(ruta))
    except PermissionError:
        toast(app, "No se pudo escribir. Cerrá el archivo en Excel o elegí otra carpeta.", "error")
        return
    toast(app, f"Archivo guardado: {Path(ruta).name}")


def exportar_con_dialogo(app, extension: str):
    guardar_con_dialogo(app, extension, "productos", lambda ruta: importexport.exportar(app.db, ruta))


def importar_con_dialogo(app):
    ruta = filedialog.askopenfilename(parent=app, filetypes=[("Excel o CSV", "*.xlsx *.xlsm *.csv")])
    if not ruta:
        return
    try:
        filas = importexport.leer_archivo(Path(ruta))
        nuevos, cambios, errores = importexport.planificar(app.db, filas)
    except Exception as error:  # archivo dañado, protegido o con otro formato
        registrar_error(repr(error))
        info(app, "No se pudo leer el archivo", str(error))
        return
    detalle = "\n".join(errores[:6]) + ("\n…" if len(errores) > 6 else "")
    if not nuevos and not cambios:
        info(app, "Nada para importar", detalle or "El archivo no tiene productos.")
        return
    mensaje = f"Productos nuevos: {len(nuevos)}\nA actualizar: {len(cambios)}\nFilas con error: {len(errores)}"
    if errores:
        mensaje += f"\n\n{detalle}\n\nLas filas con error se ignoran."
    if not confirm(app, "Confirmar importación", mensaje, "Importar"):
        return
    app.db.crear_copia("antes_de_importar")
    try:
        app.db.importar(nuevos, cambios)
    except ValueError as error:
        info(app, "No se importó nada", str(error))
        return
    toast(app, f"Importación lista: {len(nuevos)} nuevos, {len(cambios)} actualizados")


class ImportarPage(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        label(self, "Importar / Exportar", size=24, bold=True).pack(anchor="w", pady=(0, 12))
        plantilla = lambda ext: guardar_con_dialogo(app, ext, "plantilla_productos",
                                                    importexport.crear_plantilla)
        self._tarjeta("1. Descargar la plantilla", "Completala con tus productos, una fila por cada uno.", [
            ("Plantilla Excel", lambda: plantilla(".xlsx"), "ghost"),
            ("Plantilla CSV", lambda: plantilla(".csv"), "ghost")])
        self._tarjeta("2. Importar Excel o CSV",
                      "Agrega los nuevos y actualiza los que coincidan por código o nombre. "
                      "Ves un resumen antes de confirmar.",
                      [("Elegir archivo", lambda: importar_con_dialogo(app), "primary")])
        self._tarjeta("Exportar todo el catálogo", "Para imprimir, compartir o editar en una planilla.", [
            ("Exportar a Excel", lambda: exportar_con_dialogo(app, ".xlsx"), "primary"),
            ("Exportar a CSV", lambda: exportar_con_dialogo(app, ".csv"), "ghost")])

    def _tarjeta(self, titulo, texto, acciones):
        caja = card(self)
        caja.pack(fill="x", pady=(0, 12))
        label(caja, titulo, size=16, bold=True).pack(anchor="w", padx=18, pady=(14, 2))
        label(caja, texto, muted=True).pack(anchor="w", padx=18)
        botones = ctk.CTkFrame(caja, fg_color="transparent")
        botones.pack(anchor="w", padx=18, pady=(10, 16))
        for nombre, comando, estilo in acciones:
            button(botones, nombre, comando, estilo, width=170).pack(side="left", padx=(0, 10))

    def refresh(self):
        pass
