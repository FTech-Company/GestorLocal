"""Respaldo automático en carpeta elegible y restauración de copias de seguridad."""
from datetime import datetime
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from pdf_gen import abrir_archivo
from ui import theme as T
from ui.widgets import (
    Modal, Tabla, button, card, confirm, entry, label, option_menu, toast,
)


def _fmt_fecha_archivo(ruta: Path) -> str:
    try:
        return datetime.fromtimestamp(ruta.stat().st_mtime).strftime("%d/%m/%Y %H:%M")
    except OSError:
        return "—"


def _fmt_tamano(ruta: Path) -> str:
    try:
        n = ruta.stat().st_size
    except OSError:
        return "—"
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def _fmt_iso(iso: str) -> str:
    try:
        return datetime.strptime(iso, "%Y-%m-%d %H:%M:%S").strftime("%d/%m/%Y %H:%M:%S")
    except (ValueError, TypeError):
        return iso or "—"


def detectar_carpetas_nube() -> list[tuple[str, Path]]:
    """Detecta carpetas habituales de OneDrive y Google Drive en Windows."""
    home = Path.home()
    candidatos = [
        ("OneDrive", home / "OneDrive"),
        ("Google Drive", home / "Google Drive"),
        ("Google Drive", home / "My Drive"),
        ("Google Drive", home / "Mi unidad"),
        ("Google Drive", Path("G:/Mi unidad")),
        ("Google Drive", Path("G:/My Drive")),
    ]
    encontradas: list[tuple[str, Path]] = []
    vistos: set[str] = set()
    for nombre, ruta in candidatos:
        try:
            if ruta.is_dir():
                clave = str(ruta.resolve()).casefold()
                if clave not in vistos:
                    vistos.add(clave)
                    encontradas.append((nombre, ruta / "GestorLocal_Respaldos"))
        except OSError:
            continue
    return encontradas


class SeguridadDialog(Modal):
    """Administración de copias de seguridad automáticas, manuales y restauración."""

    def __init__(self, app, tab_inicial: str = "respaldos"):
        super().__init__(app, "Copias de seguridad")
        self.app = app
        self._copias: list[tuple[str, Path]] = []

        label(self, "Copias de seguridad", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 8)
        )

        self.contenedor = card(self, fg_color=T.CARD, corner_radius=10)
        self.contenedor.pack(fill="both", expand=True, padx=20, pady=(0, 10))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 14))
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")

        self._pintar_respaldos()

    def _limpiar(self, contenedor):
        for w in contenedor.winfo_children():
            w.destroy()

    def _pintar_respaldos(self):
        self._limpiar(self.contenedor)
        db = self.app.db

        cuerpo = ctk.CTkFrame(self.contenedor, fg_color="transparent")
        cuerpo.pack(fill="both", expand=True, padx=12, pady=10)

        caja = card(cuerpo, fg_color=T.BG, corner_radius=10)
        caja.pack(fill="x", pady=(0, 10))
        f = ctk.CTkFrame(caja, fg_color="transparent")
        f.pack(fill="x", padx=14, pady=10)

        self.chk_ext = ctk.CTkCheckBox(
            f, text="Copiar respaldo automático también a una carpeta externa (Google Drive / OneDrive)",
            font=T.font(12, True), text_color=T.TEXT, fg_color=T.ACCENT,
        )
        if db.ajuste("respaldo_activo") == "1":
            self.chk_ext.select()
        self.chk_ext.pack(anchor="w", pady=(0, 8))

        fila_ruta = ctk.CTkFrame(f, fg_color="transparent")
        fila_ruta.pack(fill="x", pady=(0, 6))
        self.ext_dir = entry(fila_ruta, "Ej.: C:\\Users\\...\\Google Drive\\GestorLocal_Respaldos", height=32)
        self.ext_dir.pack(side="left", fill="x", expand=True, padx=(0, 6))
        actual_dir = db.ajuste("respaldo_dir")
        if actual_dir:
            self.ext_dir.insert(0, actual_dir)
        self.btn_elegir = button(fila_ruta, "Elegir…", self._elegir_carpeta, "ghost", width=80, height=32)
        self.btn_elegir.pack(side="left", padx=(0, 4))
        self.btn_abrir_ext = button(fila_ruta, "Abrir", self._abrir_carpeta_ext, "ghost", width=66, height=32)
        self.btn_abrir_ext.pack(side="left")

        nube = detectar_carpetas_nube()
        if nube:
            fila_nube = ctk.CTkFrame(f, fg_color="transparent")
            fila_nube.pack(fill="x", pady=(0, 6))
            label(fila_nube, "Detectadas:", size=11, muted=True).pack(side="left", padx=(0, 6))
            for nom, ruta in nube[:3]:
                button(
                    fila_nube, f"Usar {nom}",
                    lambda r=ruta: self._asignar_carpeta(r),
                    "ghost", height=24, width=116, font=T.font(11),
                ).pack(side="left", padx=(0, 6))

        fila_opts = ctk.CTkFrame(f, fg_color="transparent")
        fila_opts.pack(fill="x", pady=(2, 4))
        label(fila_opts, "Conservar últimas copias externas:", size=12, muted=True).pack(side="left", padx=(0, 6))
        self.ext_max = option_menu(fila_opts, ["5", "10", "20", "30"], lambda _v: None, width=74)
        cur_max = db.ajuste("respaldo_max") or "10"
        self.ext_max.set(cur_max if cur_max in ("5", "10", "20", "30") else "10")
        self.ext_max.pack(side="left")

        self.btn_guardar_resp = button(
            fila_opts, "Guardar configuración", self._guardar_respaldo, width=158, height=30
        )
        self.btn_guardar_resp.pack(side="right")
        self.btn_probar_resp = button(
            fila_opts, "Probar copia ahora", self._probar_externo, "ghost", width=136, height=30
        )
        self.btn_probar_resp.pack(side="right", padx=(0, 6))

        ultimo = db.ajuste("respaldo_ultimo")
        err_ult = db.ajuste("respaldo_ultimo_error")
        if err_ult:
            estado_txt = f"⚠ Último error en copia externa: {err_ult}"
            col_est = T.ESTADOS["sin"][2]
        elif ultimo:
            estado_txt = f"✓ Última copia externa: {_fmt_iso(ultimo)}"
            col_est = T.ESTADOS["ok"][2]
        else:
            estado_txt = "Copias locales activas en cada inicio/cierre. Configurá una carpeta externa para respaldo en la nube."
            col_est = T.MUTED
        self.lbl_estado_resp = label(f, estado_txt, size=11, text_color=col_est, wraplength=570, justify="left")
        self.lbl_estado_resp.pack(anchor="w", pady=(4, 0))

        # Tabla de copias disponibles
        label(cuerpo, "Copias disponibles (locales y externas)", size=12, bold=True, muted=True).pack(
            anchor="w", pady=(2, 4)
        )
        self.tabla_copias = Tabla(
            cuerpo, [("Origen", 72), ("Archivo", 268), ("Fecha", 136), ("Tamaño", 72)], alto=8
        )
        self.tabla_copias.pack(fill="both", expand=True)

        fila_acc = ctk.CTkFrame(cuerpo, fg_color="transparent")
        fila_acc.pack(fill="x", pady=(8, 0))
        button(fila_acc, "＋ Crear copia manual", self._crear_manual, "ghost", width=154, height=32).pack(side="left")
        self.btn_restaurar = button(
            fila_acc, "Restaurar seleccionada…", self._restaurar_seleccionada, "danger", width=172, height=32
        )
        self.btn_restaurar.pack(side="right")
        self.btn_restaurar_arch = button(
            fila_acc, "Restaurar archivo…", self._restaurar_archivo, "ghost", width=136, height=32
        )
        self.btn_restaurar_arch.pack(side="right", padx=(0, 6))

        self._cargar_copias()

    def _asignar_carpeta(self, ruta: Path):
        self.ext_dir.delete(0, "end")
        self.ext_dir.insert(0, str(ruta))
        self.chk_ext.select()

    def _elegir_carpeta(self):
        inicial = self.ext_dir.get().strip() or str(Path.home())
        carpeta = filedialog.askdirectory(
            parent=self, title="Elegí la carpeta de respaldo automático", initialdir=inicial
        )
        if carpeta:
            self.ext_dir.delete(0, "end")
            self.ext_dir.insert(0, carpeta)
            self.chk_ext.select()
        self.grab_set()

    def _abrir_carpeta_ext(self):
        raw = self.ext_dir.get().strip()
        destino = Path(raw).expanduser() if raw else self.app.db.carpeta_copias()
        if not destino.exists():
            toast(self, "Esa carpeta todavía no existe (usá 'Probar copia ahora')", "error")
            return
        abrir_archivo(destino)

    def _guardar_respaldo(self):
        activo = bool(self.chk_ext.get())
        ruta_txt = self.ext_dir.get().strip()
        if activo and not ruta_txt:
            toast(self, "Elegí una carpeta externa o desactivá la casilla", "error")
            return
        self.app.db.guardar_ajustes(
            respaldo_activo="1" if activo else "0",
            respaldo_dir=ruta_txt,
            respaldo_max=self.ext_max.get(),
        )
        self._pintar_respaldos()
        toast(self, "Configuración de respaldos guardada")

    def _probar_externo(self):
        ruta_txt = self.ext_dir.get().strip()
        if not ruta_txt:
            toast(self, "Elegí primero una carpeta externa", "error")
            return
        self.app.db.guardar_ajustes(
            respaldo_activo="1" if self.chk_ext.get() else "0",
            respaldo_dir=ruta_txt,
            respaldo_max=self.ext_max.get(),
        )
        try:
            dest = self.app.db.copiar_respaldo_externo()
        except ValueError as err:
            self.app.db.guardar_ajustes(respaldo_ultimo_error=str(err)[:240])
            self._pintar_respaldos()
            toast(self, str(err), "error")
            return
        self._pintar_respaldos()
        toast(self, f"Copia externa creada: {dest.name}")

    def _cargar_copias(self):
        self._copias = self.app.db.listar_copias_todas()
        self.tabla_copias.cargar([
            (origen, ruta.name, _fmt_fecha_archivo(ruta), _fmt_tamano(ruta))
            for origen, ruta in self._copias
        ])

    def _crear_manual(self):
        try:
            dest = self.app.db.crear_copia("manual")
            if self.app.db.ajuste("respaldo_activo") == "1" and self.app.db.ajuste("respaldo_dir").strip():
                try:
                    self.app.db.copiar_respaldo_externo(dest)
                except Exception:
                    pass
        except Exception as err:
            toast(self, f"No se pudo crear la copia: {err}", "error")
            return
        self._cargar_copias()
        toast(self, f"Copia creada: {dest.name}")

    def _ejecutar_restauracion(self, ruta: Path):
        if not confirm(
            self,
            "Restaurar copia de seguridad",
            f"Se reemplazará la base actual por:\n{ruta.name}\n\n"
            "Antes de restaurar se guarda una copia automática del estado actual.",
            "Restaurar",
            True,
        ):
            self.grab_set()
            return
        try:
            self.app.db.restaurar_copia(ruta)
        except ValueError as err:
            toast(self, str(err), "error")
            self.grab_set()
            return
        self.app.actualizar_nombre()
        self._pintar_respaldos()
        self.grab_set()
        toast(self.app, f"Base restaurada desde {ruta.name}")

    def _restaurar_seleccionada(self):
        sel = self.tabla_copias.tree.selection()
        if not sel:
            toast(self, "Seleccioná una copia de la lista", "error")
            return
        idx = self.tabla_copias.tree.index(sel[0])
        if 0 <= idx < len(self._copias):
            self._ejecutar_restauracion(self._copias[idx][1])

    def _restaurar_archivo(self):
        elegido = filedialog.askopenfilename(
            parent=self,
            title="Elegir copia de seguridad (.db)",
            initialdir=str(self.app.db.carpeta_copias()),
            filetypes=[("Base SQLite", "*.db")],
        )
        if not elegido:
            self.grab_set()
            return
        self._ejecutar_restauracion(Path(elegido))