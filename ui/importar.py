"""Importar y exportar Excel / CSV."""
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

import importexport
from ui.widgets import button, card, confirm, info, label, toast
from utils import registrar_error

TIPOS = {".xlsx": ("Excel", "*.xlsx"), ".csv": ("CSV", "*.csv")}


def _normalizar_ext(extension: str) -> str:
    ext = (extension or ".xlsx").strip().lower()
    return ext if ext.startswith(".") else f".{ext}"


def _refrescar_pagina_actual(app):
    paginas = getattr(app, "paginas", None)
    actual = getattr(app, "actual", None)
    if isinstance(paginas, dict) and actual in paginas:
        pagina = paginas[actual]
        if hasattr(pagina, "refresh"):
            try:
                pagina.refresh()
            except Exception:
                pass


def guardar_con_dialogo(app, extension: str, nombre: str, accion):
    ext = _normalizar_ext(extension)
    if ext not in TIPOS:
        toast(app, f"Formato no soportado: {extension}", "error")
        return
    ruta = filedialog.asksaveasfilename(
        parent=app,
        defaultextension=ext,
        initialfile=f"{nombre}{ext}",
        filetypes=[TIPOS[ext]],
    )
    if not ruta:
        return
    destino = Path(ruta)
    if not destino.suffix:
        destino = destino.with_suffix(ext)
    try:
        accion(destino)
    except PermissionError:
        toast(
            app,
            "No se pudo escribir. Cerrá el archivo en Excel o elegí otra carpeta.",
            "error",
        )
        return
    except Exception as error:
        registrar_error(repr(error))
        toast(app, f"No se pudo guardar el archivo: {error}", "error")
        return
    toast(app, f"Archivo guardado: {destino.name}")


def exportar_con_dialogo(app, extension: str = ".xlsx"):
    guardar_con_dialogo(
        app, extension, "productos", lambda ruta: importexport.exportar(app.db, ruta)
    )


def _ejecutar_importacion(app):
    ruta = filedialog.askopenfilename(
        parent=app,
        filetypes=[
            ("Excel o CSV", "*.xlsx *.xlsm *.csv"),
            ("Excel", "*.xlsx *.xlsm"),
            ("CSV", "*.csv"),
        ],
    )
    if not ruta:
        return
    try:
        filas = importexport.leer_archivo(Path(ruta))
        nuevos, cambios, errores = importexport.planificar(app.db, filas)
    except Exception as error:  # archivo dañado, protegido o con otro formato
        registrar_error(repr(error))
        info(app, "No se pudo leer el archivo", str(error))
        return

    detalle = "\n".join(errores[:6])
    if len(errores) > 6:
        detalle += f"\n… y {len(errores) - 6} más."
    if not nuevos and not cambios:
        info(app, "Nada para importar", detalle or "El archivo no tiene productos.")
        return

    mensaje = (
        f"Productos nuevos: {len(nuevos)}\n"
        f"A actualizar: {len(cambios)}\n"
        f"Filas con error: {len(errores)}"
    )
    if errores:
        mensaje += f"\n\n{detalle}\n\nLas filas con error se ignoran."
    if not confirm(app, "Confirmar importación", mensaje, "Importar"):
        return

    try:
        app.db.crear_copia("antes_de_importar")
    except Exception as error:
        registrar_error(repr(error))
        info(
            app,
            "No se importó nada",
            f"No se pudo crear la copia de seguridad previa:\n{error}",
        )
        return

    try:
        app.db.importar(nuevos, cambios)
    except ValueError as error:
        info(app, "No se importó nada", str(error))
        return
    except Exception as error:
        registrar_error(repr(error))
        info(app, "No se pudo completar la importación", str(error))
        return

    _refrescar_pagina_actual(app)
    toast(
        app,
        f"Importación lista: {len(nuevos)} nuevos, {len(cambios)} actualizados",
    )


def importar_con_dialogo(app):
    con_dueno = getattr(app, "con_dueno", None)
    if callable(con_dueno):
        con_dueno("importar productos", lambda: _ejecutar_importacion(app))
    else:
        _ejecutar_importacion(app)


class ImportarPage(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        label(self, "Importar / Exportar", size=24, bold=True).pack(
            anchor="w", pady=(0, 12)
        )
        plantilla = lambda ext: guardar_con_dialogo(
            app, ext, "plantilla_productos", importexport.crear_plantilla
        )
        self._tarjeta(
            "1. Descargar la plantilla",
            "Completala con tus productos, una fila por cada uno.",
            [
                ("Plantilla Excel", lambda: plantilla(".xlsx"), "ghost"),
                ("Plantilla CSV", lambda: plantilla(".csv"), "ghost"),
            ],
        )
        self._tarjeta(
            "2. Importar Excel o CSV",
            "Agrega los nuevos y actualiza los que coincidan por código o nombre. "
            "Ves un resumen antes de confirmar.",
            [("Elegir archivo", lambda: importar_con_dialogo(app), "primary")],
        )
        self._tarjeta(
            "Exportar todo el catálogo",
            "Para imprimir, compartir o editar en una planilla.",
            [
                ("Exportar a Excel", lambda: exportar_con_dialogo(app, ".xlsx"), "primary"),
                ("Exportar a CSV", lambda: exportar_con_dialogo(app, ".csv"), "ghost"),
            ],
        )

    def _tarjeta(self, titulo, texto, acciones):
        caja = card(self)
        caja.pack(fill="x", pady=(0, 12))
        label(caja, titulo, size=16, bold=True).pack(
            anchor="w", padx=18, pady=(14, 2)
        )
        label(caja, texto, muted=True, wraplength=680, justify="left").pack(
            anchor="w", padx=18
        )
        botones = ctk.CTkFrame(caja, fg_color="transparent")
        botones.pack(anchor="w", padx=18, pady=(10, 16))
        for nombre, comando, estilo in acciones:
            button(botones, nombre, comando, estilo, width=170).pack(
                side="left", padx=(0, 10)
            )

    def refresh(self):
        pass