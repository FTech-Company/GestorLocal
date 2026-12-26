"""Modal 'Acerca de', actualización rápida y exportación de diagnóstico (ZIP sin datos privados)."""
import platform
import sys
import webbrowser
import zipfile
from datetime import datetime
from pathlib import Path
from tkinter import TclError, filedialog

import customtkinter as ctk

import actualizador
from ui import theme as T
from ui.widgets import Modal, button, card, confirm, label, toast
from utils import (
    APP_NAME,
    APP_VERSION,
    GITHUB_RELEASES_URL,
    GITHUB_REPO,
    abrir_carpeta,
    data_dir,
    leer_ultimos_errores,
    ruta_log_errores,
    rutas_logs_errores,
    sanitizar_ruta_usuario,
)

_MAX_BYTES_LOG_ZIP = 512 * 1024
_AJUSTES_SEGUROS = (
    "tema",
    "moneda",
    "decimales",
    "umbral",
    "ticket_formato",
    "respaldo_activo",
    "respaldo_max",
    "respaldo_ultimo",
    "asistente_completado",
)


def _tam_legible(n_bytes: int) -> str:
    if n_bytes < 1024:
        return f"{n_bytes} B"
    if n_bytes < 1024 * 1024:
        return f"{n_bytes / 1024:.1f} KB"
    return f"{n_bytes / (1024 * 1024):.2f} MB"


def _leer_cola_archivo(ruta: Path, max_bytes: int = _MAX_BYTES_LOG_ZIP) -> bytes:
    tam = ruta.stat().st_size
    with ruta.open("rb") as fh:
        if tam > max_bytes:
            fh.seek(tam - max_bytes)
            prefijo = b"[...inicio omitido por tamano...]\n"
            return prefijo + fh.read()
        return fh.read()


def _construir_reporte_sistema(app) -> str:
    """Resumen técnico sanitizado: conteos y estado de integridad, nunca nombres ni precios."""
    db = getattr(app, "db", None)
    modo = "Ejecutable (.exe)" if getattr(sys, "frozen", False) else "Código fuente"
    carpeta = data_dir()
    db_ruta = getattr(db, "ruta", carpeta / "gestor.db")
    db_tam = "No encontrada"
    try:
        if Path(db_ruta).is_file():
            db_tam = _tam_legible(Path(db_ruta).stat().st_size)
    except OSError:
        db_tam = "No legible"

    lineas = [
        f"Aplicación : {APP_NAME} v{APP_VERSION}",
        f"Repositorio: {GITHUB_REPO}",
        f"Fecha      : {datetime.now():%Y-%m-%d %H:%M:%S}",
        f"Modo       : {modo}",
        f"Python     : {platform.python_version()}",
        f"Sistema    : {platform.platform()}",
        f"Arquitectura: {platform.machine() or 'desconocida'}",
        f"Datos      : {sanitizar_ruta_usuario(str(carpeta))}",
        f"Base SQLite: {sanitizar_ruta_usuario(str(db_ruta))} ({db_tam})",
    ]

    if db is not None:
        lineas.append("")
        lineas.append("[Ajustes no sensibles]")
        for clave in _AJUSTES_SEGUROS:
            try:
                lineas.append(f"{clave} = {db.ajuste(clave)}")
            except Exception as err:
                lineas.append(f"{clave} = <error: {err}>")

        lineas.append("")
        lineas.append("[Estado SQLite (solo conteos)]")
        try:
            chk = db.conn.execute("PRAGMA quick_check").fetchone()
            lineas.append(f"quick_check = {chk[0] if chk else 'desconocido'}")
        except Exception as err:
            lineas.append(f"quick_check = <error: {err}>")
        for tabla in ("productos", "ventas", "venta_items", "venta_pagos", "movimientos", "promos", "combos"):
            try:
                cnt = db.conn.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0]
                lineas.append(f"{tabla} = {cnt}")
            except Exception as err:
                lineas.append(f"{tabla} = <error: {err}>")

    logs = rutas_logs_errores()
    lineas.append("")
    lineas.append("[Logs detectados]")
    if logs:
        for lg in logs:
            try:
                tam = _tam_legible(lg.stat().st_size)
            except OSError:
                tam = "?"
            lineas.append(f"- {sanitizar_ruta_usuario(str(lg))} ({tam})")
    else:
        lineas.append("- Ninguno")

    return "\n".join(lineas) + "\n"


def _exportar_zip_diagnostico(app, destino: Path) -> Path:
    destino_path = Path(destino)
    temporal = destino_path.with_name(f"{destino_path.name}.part")
    reporte = _construir_reporte_sistema(app)
    try:
        with zipfile.ZipFile(temporal, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("sistema.txt", reporte.encode("utf-8"))
            nombres_usados: set[str] = set()
            for ruta in rutas_logs_errores():
                try:
                    raw = _leer_cola_archivo(ruta)
                    texto = sanitizar_ruta_usuario(raw.decode("utf-8", errors="replace"))
                    nombre = ruta.name
                    if nombre in nombres_usados:
                        nombre = f"temp_{nombre}"
                    nombres_usados.add(nombre)
                    zf.writestr(nombre, texto.encode("utf-8"))
                except OSError:
                    continue
        temporal.replace(destino_path)
    except Exception:
        try:
            temporal.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return destino_path


class AcercaDialog(Modal):
    """Ventana modal 'Acerca de', actualización rápida y herramientas de diagnóstico."""

    def __init__(self, app):
        super().__init__(app, f"Acerca de {APP_NAME}")
        self.app = app
        self._info_update: dict | None = None
        self._buscando = False
        self._descargando = False
        self._armar()

    def _vivo(self) -> bool:
        if self._cerrado:
            return False
        try:
            return bool(self.winfo_exists())
        except TclError:
            return False

    def _armar(self):
        # Cabecera fija
        cab = ctk.CTkFrame(self, fg_color="transparent")
        cab.pack(fill="x", padx=22, pady=(18, 10))
        badge = ctk.CTkFrame(cab, width=44, height=44, corner_radius=10, fg_color=T.ACCENT)
        badge.pack(side="left", padx=(0, 12))
        badge.pack_propagate(False)
        ctk.CTkLabel(badge, text="GL", font=T.font(17, True), text_color="#FFFFFF").pack(expand=True)

        titulos = ctk.CTkFrame(cab, fg_color="transparent")
        titulos.pack(side="left", fill="x", expand=True)
        label(titulos, f"{APP_NAME}  v{APP_VERSION}", size=19, bold=True).pack(anchor="w")
        label(
            titulos,
            "Gestión de productos, stock y caja  ·  F&Tech",
            size=12,
            muted=True,
        ).pack(anchor="w")

        # Pestañas compactas (entran cómodo en 1080×600)
        self.tabs = ctk.CTkTabview(
            self,
            width=580,
            height=340,
            corner_radius=10,
            fg_color=T.CARD,
            segmented_button_fg_color=T.SIDEBAR,
            segmented_button_selected_color=T.SELECTED,
            segmented_button_selected_hover_color=T.SELECTED_HOVER,
            segmented_button_unselected_color=T.SIDEBAR,
            segmented_button_unselected_hover_color=T.HOVER,
            text_color=T.TEXT,
        )
        self.tabs.pack(fill="both", expand=True, padx=22, pady=(0, 10))
        tab_gen = self.tabs.add("General")
        tab_diag = self.tabs.add("Diagnóstico")
        self._armar_general(tab_gen)
        self._armar_diagnostico(tab_diag)

        # Pie
        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=22, pady=(0, 16))
        button(
            pie, "Abrir GitHub", lambda: webbrowser.open(GITHUB_RELEASES_URL), "ghost", height=32
        ).pack(side="left")
        button(
            pie, "Cerrar  (Esc)", self.destroy, "primary", height=32
        ).pack(side="right")

    def _armar_general(self, parent):
        info_card = card(parent, fg_color=T.BG, corner_radius=8)
        info_card.pack(fill="x", padx=10, pady=(10, 10))
        grilla = ctk.CTkFrame(info_card, fg_color="transparent")
        grilla.pack(fill="x", padx=14, pady=10)
        grilla.grid_columnconfigure(1, weight=1)

        modo = "Ejecutable (.exe)" if getattr(sys, "frozen", False) else "Código fuente"
        carpeta = data_dir()
        filas = [
            ("Versión", f"v{APP_VERSION}"),
            ("Ejecución", modo),
            ("Entorno", f"Python {platform.python_version()} · {platform.system()} {platform.release()}"),
            ("Repositorio", GITHUB_REPO),
            ("Carpeta de datos", str(carpeta)),
        ]
        for idx, (clave, valor) in enumerate(filas):
            label(grilla, clave, size=12, bold=True, muted=True).grid(
                row=idx, column=0, sticky="w", padx=(0, 14), pady=3
            )
            label(grilla, valor, size=12, wraplength=390, justify="left").grid(
                row=idx, column=1, sticky="w", pady=3
            )

        # Bloque de actualización
        upd_card = card(parent, fg_color=T.BG, corner_radius=8)
        upd_card.pack(fill="x", padx=10, pady=(0, 8))
        cuerpo = ctk.CTkFrame(upd_card, fg_color="transparent")
        cuerpo.pack(fill="x", padx=14, pady=12)

        fila_top = ctk.CTkFrame(cuerpo, fg_color="transparent")
        fila_top.pack(fill="x")
        label(fila_top, "Actualizaciones", size=13, bold=True).pack(side="left")
        self.btn_buscar = button(
            fila_top, "Buscar actualizaciones", self._buscar_update, "ghost", height=30
        )
        self.btn_buscar.pack(side="right")

        self.lbl_update = label(
            cuerpo,
            "Verificá si hay una versión más nueva publicada en GitHub Releases.",
            size=12,
            muted=True,
            wraplength=500,
            justify="left",
        )
        self.lbl_update.pack(anchor="w", pady=(8, 0))

        self.barra_update = ctk.CTkProgressBar(cuerpo, height=8, progress_color=T.ACCENT)
        self.barra_update.set(0)

        self.fila_accion_upd = ctk.CTkFrame(cuerpo, fg_color="transparent")
        self.btn_instalar = button(
            self.fila_accion_upd, "Descargar e instalar", self._instalar_update, "success", height=30
        )
        self.btn_ver_release = button(
            self.fila_accion_upd, "Ver en GitHub", self._abrir_release, "ghost", height=30
        )

    def _armar_diagnostico(self, parent):
        label(
            parent,
            "Últimas líneas de errores.log (el ZIP solo incluye datos técnicos y logs, nunca tu base de datos):",
            size=11,
            muted=True,
            wraplength=540,
            justify="left",
        ).pack(anchor="w", padx=10, pady=(8, 6))

        self.txt_log = ctk.CTkTextbox(
            parent,
            height=190,
            corner_radius=8,
            border_width=1,
            border_color=T.BORDER,
            fg_color=T.INPUT,
            text_color=T.TEXT,
            font=T.font_mono(11),
            wrap="none",
        )
        self.txt_log.pack(fill="both", expand=True, padx=10, pady=(0, 8))

        self.lbl_ruta_log = label(parent, "", size=11, muted=True, wraplength=540)
        self.lbl_ruta_log.pack(anchor="w", padx=10, pady=(0, 8))

        acciones = ctk.CTkFrame(parent, fg_color="transparent")
        acciones.pack(fill="x", padx=10, pady=(0, 8))
        button(
            acciones, "Exportar ZIP", self._exportar_zip, "primary", height=32
        ).pack(side="left")
        button(
            acciones, "Copiar resumen", self._copiar_resumen, "ghost", height=32
        ).pack(side="left", padx=(8, 0))
        button(
            acciones, "Abrir carpeta", self._abrir_datos, "ghost", height=32
        ).pack(side="left", padx=(8, 0))
        button(
            acciones, "Recargar", self._cargar_log, "ghost", height=32
        ).pack(side="right")

        self._cargar_log()

    # ---------- actualizaciones ----------
    def _buscar_update(self):
        if self._buscando or self._descargando:
            return
        self._buscando = True
        self.btn_buscar.configure(state="disabled", text="Buscando…")
        self.fila_accion_upd.pack_forget()
        self.barra_update.pack_forget()
        self.lbl_update.configure(text="Consultando GitHub Releases…", text_color=T.MUTED)
        actualizador.buscar_actualizacion_async(self, self._al_buscar_update)

    def _al_buscar_update(self, res: dict):
        if not self._vivo():
            return
        self._buscando = False
        self.btn_buscar.configure(state="normal", text="Buscar actualizaciones")
        if not res.get("ok"):
            self._info_update = None
            self.lbl_update.configure(
                text=res.get("error") or "No se pudo consultar actualizaciones.",
                text_color=T.DANGER,
            )
            return

        self._info_update = res
        if not res.get("hay_actualizacion"):
            self.lbl_update.configure(
                text=f"Tenés la última versión instalada (v{APP_VERSION}).",
                text_color=T.TEXT,
            )
            return

        ver = res.get("version_remota") or ""
        exe_url = res.get("exe_url") or ""
        self.lbl_update.configure(
            text=f"Hay una nueva versión disponible: v{ver} (actual: v{APP_VERSION}).",
            text_color=T.TEXT,
        )
        self.btn_instalar.pack_forget()
        self.btn_ver_release.pack_forget()
        if exe_url and actualizador.puede_auto_instalar() and actualizador.carpeta_exe_escribible():
            self.btn_instalar.pack(side="left", padx=(0, 8))
        self.btn_ver_release.pack(side="left")
        self.fila_accion_upd.pack(anchor="w", pady=(8, 0))

    def _abrir_release(self):
        url = (self._info_update or {}).get("url_pagina") or GITHUB_RELEASES_URL
        webbrowser.open(url)

    def _instalar_update(self):
        if self._descargando or not self._info_update:
            return
        exe_url = self._info_update.get("exe_url") or ""
        if not exe_url:
            self._abrir_release()
            return
        self._descargando = True
        self.btn_buscar.configure(state="disabled")
        self.btn_instalar.configure(state="disabled", text="Descargando…")
        self.barra_update.set(0)
        self.barra_update.pack(fill="x", pady=(8, 0))
        self.lbl_update.configure(text="Descargando actualización… 0%", text_color=T.MUTED)
        actualizador.descargar_e_instalar_async(
            exe_url,
            self,
            self._al_progreso_update,
            self._al_descarga_ok,
            self._al_descarga_error,
            sha256_esperado=self._info_update.get("exe_sha256") or "",
        )

    def _al_progreso_update(self, pct: int):
        if not self._vivo():
            return
        self.barra_update.set(max(0.0, min(1.0, pct / 100.0)))
        self.lbl_update.configure(text=f"Descargando actualización… {pct}%", text_color=T.MUTED)

    def _al_descarga_ok(self, ruta_exe: Path):
        if not self._vivo():
            return
        self._descargando = False
        self.barra_update.set(1.0)
        self.btn_buscar.configure(state="normal")
        self.btn_instalar.configure(state="normal", text="Descargar e instalar")
        self.lbl_update.configure(
            text="Descarga verificada. Lista para instalar y reiniciar.",
            text_color=T.TEXT,
        )
        ver = (self._info_update or {}).get("version_remota") or ""
        if not confirm(
            self,
            "Instalar actualización",
            f"La versión v{ver} ya está descargada y verificada.\n\n"
            "¿Querés cerrar GestorLocal, actualizar el ejecutable y volver a abrirlo ahora?",
            si="Instalar y reiniciar",
        ):
            return
        if not self._vivo():
            return
        try:
            actualizador.lanzar_reemplazo_exe(ruta_exe)
        except Exception as err:
            try:
                Path(ruta_exe).unlink(missing_ok=True)
            except OSError:
                pass
            toast(self, f"No se pudo iniciar la actualización: {err}", "error")
            return
        self.destroy()
        self.app._salir()

    def _al_descarga_error(self, mensaje: str):
        if not self._vivo():
            return
        self._descargando = False
        self.barra_update.pack_forget()
        self.btn_buscar.configure(state="normal")
        self.btn_instalar.configure(state="normal", text="Descargar e instalar")
        self.lbl_update.configure(text=f"Error al descargar: {mensaje}", text_color=T.DANGER)

    # ---------- diagnóstico ----------
    def _cargar_log(self):
        ruta, texto = leer_ultimos_errores(max_lineas=30)
        self.txt_log.configure(state="normal")
        self.txt_log.delete("1.0", "end")
        if texto:
            self.txt_log.insert("1.0", texto)
        else:
            self.txt_log.insert("1.0", "Sin errores registrados.")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")
        try:
            existe = ruta.is_file()
        except OSError:
            existe = False
        if existe:
            self.lbl_ruta_log.configure(text=f"Archivo: {ruta}")
        else:
            self.lbl_ruta_log.configure(text=f"Ubicación prevista: {ruta_log_errores()}")

    def _copiar_resumen(self):
        try:
            texto = _construir_reporte_sistema(self.app)
            self.clipboard_clear()
            self.clipboard_append(texto)
            self.update_idletasks()
            toast(self, "Resumen técnico copiado al portapapeles", "ok")
        except Exception as err:
            toast(self, f"No se pudo copiar: {err}", "error")

    def _abrir_datos(self):
        if not abrir_carpeta(data_dir()):
            toast(self, "No se pudo abrir la carpeta de datos", "error")

    def _exportar_zip(self):
        sugerido = f"diagnostico_gestorlocal_v{APP_VERSION}_{datetime.now():%Y%m%d_%H%M%S}.zip"
        try:
            elegido = filedialog.asksaveasfilename(
                parent=self,
                title="Guardar diagnóstico ZIP",
                defaultextension=".zip",
                initialfile=sugerido,
                filetypes=[("Archivo ZIP", "*.zip")],
            )
        except Exception as err:
            toast(self, f"No se pudo abrir el selector: {err}", "error")
            return
        if not elegido or not self._vivo():
            return
        try:
            ruta = _exportar_zip_diagnostico(self.app, Path(elegido))
            toast(self, f"Diagnóstico guardado en {ruta.name}", "ok")
        except Exception as err:
            toast(self, f"No se pudo crear el ZIP: {err}", "error")