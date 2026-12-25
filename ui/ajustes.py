"""Datos del local, apariencia, sonido, respaldo, ejemplos y actualizaciones."""
import os
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

import actualizador
from database import MAX_COPIAS_AUTO
from ui.importar import exportar_con_dialogo
from ui.widgets import button, card, confirm, entry, info, label, option_menu, segmented, toast
from utils import APP_VERSION, GITHUB_RELEASES_URL, parse_entero, reproducir_sonido

DECIMALES = {"Sin decimales": "0", "2 decimales": "2"}
TEMAS = {"Oscuro": "dark", "Claro": "light"}

PREFIJOS_COPIA = (
    ("antes_de_restaurar_", "Pre-restauración"),
    ("antes_de_precios_", "Pre-precios"),
    ("antes_de_importar_", "Pre-importación"),
    ("auto_", "Auto"),
    ("copia_", "Manual"),
)


def _etiqueta_copia(ruta: Path) -> str:
    nombre = ruta.stem
    etiqueta, resto = None, ""
    for prefijo, texto in PREFIJOS_COPIA:
        if nombre.startswith(prefijo):
            etiqueta, resto = texto, nombre[len(prefijo):]
            break
    fecha_txt = ""
    if resto:
        try:
            fecha_txt = datetime.strptime(resto[:15], "%Y%m%d_%H%M%S").strftime("%d/%m/%Y %H:%M:%S")
        except ValueError:
            fecha_txt = ""
    if not fecha_txt:
        fecha_txt = datetime.fromtimestamp(ruta.stat().st_mtime).strftime("%d/%m/%Y %H:%M:%S")
    kb = max(1, round(ruta.stat().st_size / 1024))
    if etiqueta:
        return f"{etiqueta} — {fecha_txt} ({kb} KB)"
    return f"{ruta.name} — {fecha_txt} ({kb} KB)"


class AjustesPage(ctk.CTkFrame):
    SIN_COPIAS = "Todavía no hay copias guardadas"

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._mapa_copias: dict[str, Path] = {}
        self._update_info: dict | None = None
        label(self, "Ajustes", size=24, bold=True).pack(anchor="w", pady=(0, 12))
        zona = ctk.CTkScrollableFrame(self, fg_color="transparent")
        zona.pack(fill="both", expand=True)

        local = self._seccion(zona, "Datos del local")
        local.grid_columnconfigure(1, weight=1)
        self.nombre = entry(local, width=320)
        self.moneda = entry(local, width=100)
        self.decimales = segmented(local, list(DECIMALES))
        self.umbral = entry(local, width=100)
        for n, (titulo, widget) in enumerate([
                ("Nombre del local", self.nombre), ("Símbolo de moneda", self.moneda),
                ("Formato de precios", self.decimales), ("Stock bajo cuando quedan (o menos)", self.umbral)]):
            label(local, titulo).grid(row=n, column=0, sticky="w", pady=5, padx=(0, 20))
            widget.grid(row=n, column=1, sticky="w", pady=5)
        button(local, "Guardar ajustes", self.guardar).grid(row=4, column=1, sticky="w", pady=(10, 0))

        apariencia = self._seccion(zona, "Apariencia y pantalla")
        fila_ap = ctk.CTkFrame(apariencia, fg_color="transparent")
        fila_ap.pack(anchor="w", fill="x")
        self.tema = segmented(fila_ap, list(TEMAS), lambda v: app.cambiar_tema(TEMAS[v]))
        self.tema.pack(side="left", padx=(0, 16))
        button(
            fila_ap, "Pantalla completa (F11)",
            lambda: getattr(app, "_alternar_pantalla_completa", lambda _e=None: None)(),
            "ghost",
        ).pack(side="left")

        sonido = self._seccion(zona, "Escáner y sonido")
        fila_son = ctk.CTkFrame(sonido, fg_color="transparent")
        fila_son.pack(anchor="w")
        self.switch_sonido = ctk.CTkSwitch(
            fila_son, text="Sonido al escanear (beep de confirmación y error)",
            font=("Segoe UI", 13), command=self._guardar_sonido,
        )
        self.switch_sonido.pack(side="left", padx=(0, 16))
        button(
            fila_son, "Probar beep", lambda: reproducir_sonido("ok"), "ghost", width=110
        ).pack(side="left")

        respaldo = self._seccion(zona, "Respaldo y exportación")
        botones = ctk.CTkFrame(respaldo, fg_color="transparent")
        botones.pack(anchor="w")
        for texto, comando, estilo in [
                ("Crear copia manual", self.copiar, "primary"),
                ("Exportar a Excel", lambda: exportar_con_dialogo(app, ".xlsx"), "ghost"),
                ("Exportar a CSV", lambda: exportar_con_dialogo(app, ".csv"), "ghost")]:
            button(botones, texto, comando, estilo).pack(side="left", padx=(0, 10))

        label(respaldo, "Restaurar una copia anterior:", size=12, muted=True).pack(
            anchor="w", pady=(12, 4))
        fila_restaurar = ctk.CTkFrame(respaldo, fg_color="transparent")
        fila_restaurar.pack(anchor="w")
        self.selector_copia = option_menu(fila_restaurar, [self.SIN_COPIAS], width=320)
        self.selector_copia.pack(side="left", padx=(0, 10))
        self.btn_restaurar_sel = button(
            fila_restaurar, "Restaurar seleccionada", self.restaurar_seleccionada, "ghost")
        self.btn_restaurar_sel.pack(side="left", padx=(0, 10))
        button(fila_restaurar, "Elegir archivo...", self.restaurar, "ghost").pack(side="left")

        self.info_copias = label(respaldo, "", size=12, muted=True)
        self.info_copias.pack(anchor="w", pady=(10, 2))
        label(respaldo, f"Tus datos están en: {app.db.ruta}", size=12, muted=True,
              wraplength=760, justify="left").pack(anchor="w", pady=(0, 8))
        carpetas = ctk.CTkFrame(respaldo, fg_color="transparent")
        carpetas.pack(anchor="w")
        button(carpetas, "Abrir carpeta de datos", self.abrir_carpeta, "ghost").pack(
            side="left", padx=(0, 10))
        button(carpetas, "Abrir carpeta de copias", self.abrir_carpeta_copias, "ghost").pack(
            side="left")

        ejemplos = self._seccion(zona, "Productos de ejemplo")
        self.vaciar_boton = button(ejemplos, "Vaciar ejemplos", self.vaciar, "danger")
        self.vaciar_boton.pack(anchor="w")

        acerca = self._seccion(zona, "Versión y actualizaciones")
        label(acerca, f"GestorLocal — Versión {APP_VERSION}", size=14, bold=True).pack(anchor="w")
        self.lbl_estado_update = label(
            acerca,
            "Comprobá si hay una versión nueva disponible en GitHub.",
            size=12, muted=True, wraplength=740, justify="left",
        )
        self.lbl_estado_update.pack(anchor="w", pady=(4, 10))
        fila_upd = ctk.CTkFrame(acerca, fg_color="transparent")
        fila_upd.pack(anchor="w")
        self.btn_buscar_upd = button(
            fila_upd, "Buscar actualizaciones", self.buscar_actualizacion, "primary"
        )
        self.btn_buscar_upd.pack(side="left", padx=(0, 10))
        self.btn_instalar_upd = button(
            fila_upd, "Actualizar ahora", self.instalar_actualizacion, "ghost"
        )
        button(
            fila_upd, "Ver en GitHub",
            lambda: webbrowser.open(GITHUB_RELEASES_URL), "ghost"
        ).pack(side="left")

    @staticmethod
    def _seccion(master, titulo):
        caja = card(master)
        caja.pack(fill="x", pady=(0, 12), padx=(0, 6))
        label(caja, titulo, size=16, bold=True).pack(anchor="w", padx=18, pady=(14, 8))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=18, pady=(0, 16))
        return cuerpo

    def _guardar_sonido(self):
        activo = "1" if self.switch_sonido.get() else "0"
        self.app.db.guardar_ajustes(sonido_escaneo=activo)
        if activo == "1":
            reproducir_sonido("ok")

    def buscar_actualizacion(self):
        self.btn_buscar_upd.configure(state="disabled", text="Buscando...")
        self.btn_instalar_upd.pack_forget()
        self.lbl_estado_update.configure(text="Consultando GitHub Releases...")
        actualizador.buscar_actualizacion_async(self, self._al_recibir_update)

    def _al_recibir_update(self, res: dict):
        self.btn_buscar_upd.configure(state="normal", text="Buscar actualizaciones")
        if not res.get("ok"):
            self.lbl_estado_update.configure(text=res.get("error", "No se pudo verificar."))
            toast(self.app, res.get("error", "No se pudo verificar"), "error")
            return
        self._update_info = res
        if res.get("hay_actualizacion"):
            remota = res["version_remota"]
            if actualizador.puede_auto_instalar() and res.get("exe_url"):
                texto_btn = f"Descargar e instalar v{remota}"
            else:
                texto_btn = f"Abrir descarga v{remota}"
            self.lbl_estado_update.configure(
                text=f"¡Hay una nueva versión disponible: v{remota}! (Tenés v{APP_VERSION})."
            )
            self.btn_instalar_upd.configure(text=texto_btn, state="normal")
            self.btn_instalar_upd.pack(side="left", padx=(0, 10))
            toast(self.app, f"Nueva versión disponible: v{remota}")
        else:
            self.lbl_estado_update.configure(
                text=f"Tenés la última versión (v{APP_VERSION})."
            )
            toast(self.app, "GestorLocal está actualizado")

    def instalar_actualizacion(self):
        info_upd = self._update_info or {}
        url_exe = info_upd.get("exe_url") or ""
        url_pagina = info_upd.get("url_pagina") or GITHUB_RELEASES_URL
        if not actualizador.puede_auto_instalar() or not url_exe:
            webbrowser.open(url_pagina)
            return
        if not confirm(
            self.app,
            "Actualizar GestorLocal",
            f"Se va a descargar la versión v{info_upd.get('version_remota')} y la app se reiniciará sola para instalarla.",
            "Actualizar ahora",
        ):
            return
        self.btn_instalar_upd.configure(state="disabled", text="Descargando 0%...")
        self.btn_buscar_upd.configure(state="disabled")
        actualizador.descargar_e_instalar_async(
            url_exe,
            self,
            al_progreso=lambda p: self.btn_instalar_upd.configure(text=f"Descargando {p}%..."),
            al_terminar=self._al_terminar_descarga,
            al_error=self._al_fallar_descarga,
        )

    def _al_terminar_descarga(self, ruta_exe: Path):
        self.lbl_estado_update.configure(text="Descarga completa. Reiniciando para actualizar...")
        actualizador.lanzar_reemplazo_exe(ruta_exe)
        self.app._salir()

    def _al_fallar_descarga(self, err: str):
        self.btn_buscar_upd.configure(state="normal")
        self.btn_instalar_upd.configure(state="normal", text="Reintentar descarga")
        self.lbl_estado_update.configure(text=f"No se pudo descargar: {err}")
        toast(self.app, "Error al descargar la actualización", "error")

    def _actualizar_copias(self):
        copias = self.app.db.listar_copias()
        self._mapa_copias = {}
        for ruta in copias:
            texto = _etiqueta_copia(ruta)
            if texto in self._mapa_copias:
                texto = f"{texto} [{ruta.stem[-6:]}]"
            base, contador = texto, 2
            while texto in self._mapa_copias:
                texto = f"{base} ({contador})"
                contador += 1
            self._mapa_copias[texto] = ruta

        if self._mapa_copias:
            etiquetas = list(self._mapa_copias.keys())
            actual = self.selector_copia.get()
            self.selector_copia.configure(values=etiquetas, state="normal")
            self.selector_copia.set(actual if actual in self._mapa_copias else etiquetas[0])
            self.btn_restaurar_sel.configure(state="normal")
        else:
            self.selector_copia.configure(values=[self.SIN_COPIAS], state="disabled")
            self.selector_copia.set(self.SIN_COPIAS)
            self.btn_restaurar_sel.configure(state="disabled")

        auto = sum(1 for c in copias if c.name.startswith("auto_"))
        self.info_copias.configure(
            text=f"Respaldos automáticos: {auto} (se conservan los últimos {MAX_COPIAS_AUTO}) "
                 f"· Total en copias/: {len(copias)}"
        )

    def refresh(self):
        db = self.app.db
        for campo, clave in ((self.nombre, "nombre_local"), (self.moneda, "moneda"), (self.umbral, "umbral")):
            campo.delete(0, "end")
            campo.insert(0, db.ajuste(clave))
        self.decimales.set(next((k for k, v in DECIMALES.items() if v == db.ajuste("decimales")), "Sin decimales"))
        self.tema.set(next((k for k, v in TEMAS.items() if v == db.ajuste("tema")), "Oscuro"))
        if db.ajuste("sonido_escaneo") != "0":
            self.switch_sonido.select()
        else:
            self.switch_sonido.deselect()
        self.vaciar_boton.configure(state="normal" if db.cantidad_ejemplos() else "disabled")
        self._actualizar_copias()

    def guardar(self):
        try:
            umbral = parse_entero(self.umbral.get())
        except ValueError:
            toast(self.app, "El umbral debe ser un número entero, 0 o mayor", "error")
            return
        self.app.db.guardar_ajustes(
            nombre_local=self.nombre.get().strip() or "Mi Local",
            moneda=self.moneda.get().strip() or "$",
            decimales=DECIMALES[self.decimales.get()], umbral=umbral)
        self.app.actualizar_nombre()
        toast(self.app, "Ajustes guardados")

    def on_submit(self, _evento):
        self.guardar()

    def copiar(self):
        destino = self.app.db.crear_copia()
        self._actualizar_copias()
        toast(self.app, f"Copia creada: copias/{destino.name}")

    def restaurar_seleccionada(self):
        ruta = self._mapa_copias.get(self.selector_copia.get())
        if not ruta:
            toast(self.app, "No hay una copia válida seleccionada", "error")
            return
        self._restaurar_ruta(ruta)

    def restaurar(self):
        ruta = filedialog.askopenfilename(
            parent=self.app, initialdir=self.app.db.carpeta_copias(),
            filetypes=[("Copia de GestorLocal", "*.db")])
        if not ruta:
            return
        self._restaurar_ruta(Path(ruta))

    def _restaurar_ruta(self, ruta: Path):
        if not confirm(
                self.app, "Restaurar copia",
                f"Los datos actuales se reemplazan por los de:\n{ruta.name}\n\n"
                "Antes se guarda un respaldo de lo que tenés ahora.", "Restaurar", True):
            return
        try:
            previa = self.app.db.restaurar_copia(ruta)
        except ValueError as error:
            info(self.app, "No se pudo restaurar", str(error))
            return
        self.app.actualizar_nombre()
        self.app.cambiar_tema(self.app.db.ajuste("tema"))
        self.refresh()
        toast(self.app, f"Copia restaurada (respaldo previo: {previa.name})")

    def abrir_carpeta(self):
        if hasattr(os, "startfile"):
            os.startfile(self.app.db.ruta.parent)

    def abrir_carpeta_copias(self):
        carpeta = self.app.db.carpeta_copias()
        if hasattr(os, "startfile"):
            os.startfile(carpeta)

    def vaciar(self):
        if confirm(self.app, "Vaciar ejemplos",
                   "Se borran los productos de ejemplo que no hayas modificado.", "Vaciar", True):
            self.app.db.vaciar_ejemplos()
            self.refresh()
            toast(self.app, "Ejemplos eliminados")