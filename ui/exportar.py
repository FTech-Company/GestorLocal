"""Ventana para exportar ventas (con ítems y pagos) e historial a Excel o CSV."""
from datetime import datetime
from pathlib import Path
from tkinter import TclError, filedialog

import customtkinter as ctk

from export_reportes import (
    carpeta_exportaciones,
    exportar_historial_csv,
    exportar_historial_xlsx,
    exportar_ventas_csv,
    exportar_ventas_csv_lote,
    exportar_ventas_xlsx,
    rango_periodo,
)
from pdf_gen import abrir_archivo
from ui import theme as T
from ui.widgets import (
    Modal, button, card, entry, label, option_menu, segmented, toast,
)
from utils import registrar_error

PERIODOS_UI = {
    "Hoy": "dia",
    "Últimos 7 días": "7d",
    "Últimos 30 días": "30d",
    "Este mes": "mes",
    "Todo": "todo",
    "Personalizado": "custom",
}

FORMATOS_UI = {
    "Excel (.xlsx)": "xlsx",
    "CSV (.csv)": "csv",
}

CSV_PARTES = {
    "Resumen de ventas": "ventas",
    "Detalle de ítems": "items",
    "Medios de pago": "pagos",
    "Los 3 archivos CSV": "todos",
}

TIPOS_MOV_UI = {
    "Todos": None,
    "Precio": "precio",
    "Costo": "costo",
    "Stock": "stock",
    "Venta": "venta",
    "Ajuste": "ajuste",
}


def _parse_fecha_ui(texto: str) -> str:
    t = (texto or "").strip()
    if not t:
        return ""
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(t, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    raise ValueError(f"Fecha inválida: «{t}». Usá formato DD/MM/AAAA.")


def _asegurar_extension(ruta_str: str, ext: str) -> Path:
    destino = Path(ruta_str)
    if not destino.suffix:
        destino = destino.with_suffix(ext)
    return destino


class ExportarReportesDialog(Modal):
    """Exportación de ventas, ítems, pagos e historial de movimientos."""

    def __init__(self, app, modo_inicial: str = "ventas", al_cerrar=None):
        super().__init__(app, "Exportar ventas e historial")
        self.app = app
        self._al_cerrar = al_cerrar
        self._cerrado = False
        self._espera_preview = None

        label(self, "Exportar ventas e historial", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 8)
        )

        # Tipo de reporte (Ventas / Historial)
        self.modo = segmented(
            self, ["Ventas", "Historial"], lambda _v: self._cambiar_modo(), width=440
        )
        self.modo.set("Historial" if modo_inicial == "historial" else "Ventas")
        self.modo.pack(fill="x", padx=20, pady=(0, 10))

        # Bloque común de filtros
        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(0, 10))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=16, pady=12)

        fila_per = ctk.CTkFrame(cuerpo, fg_color="transparent")
        fila_per.pack(fill="x", pady=(0, 8))
        label(fila_per, "Período:", size=12, muted=True, width=82, anchor="w").pack(side="left")
        self.periodo = option_menu(
            fila_per, list(PERIODOS_UI), lambda _v: self._al_cambiar_periodo(), width=210
        )
        self.periodo.set("Este mes")
        self.periodo.pack(side="left")

        self.custom_frame = ctk.CTkFrame(cuerpo, fg_color="transparent")
        label(self.custom_frame, "Desde:", size=12, muted=True).pack(side="left", padx=(82, 4))
        self.desde = entry(self.custom_frame, "DD/MM/AAAA", width=116, height=30)
        self.desde.pack(side="left", padx=(0, 10))
        label(self.custom_frame, "Hasta:", size=12, muted=True).pack(side="left", padx=(0, 4))
        self.hasta = entry(self.custom_frame, "DD/MM/AAAA", width=116, height=30)
        self.hasta.pack(side="left")
        for campo in (self.desde, self.hasta):
            campo.bind("<KeyRelease>", lambda _e: self._programar_preview())

        fila_fmt = ctk.CTkFrame(cuerpo, fg_color="transparent")
        fila_fmt.pack(fill="x", pady=(0, 8))
        label(fila_fmt, "Formato:", size=12, muted=True, width=82, anchor="w").pack(side="left")
        self.formato = segmented(
            fila_fmt, list(FORMATOS_UI), lambda _v: self._actualizar_opciones(), width=260
        )
        self.formato.set("Excel (.xlsx)")
        self.formato.pack(side="left")

        # Opciones dinámicas según modo
        self.extra_ventas = ctk.CTkFrame(cuerpo, fg_color="transparent")
        self.inc_anuladas = ctk.CTkCheckBox(
            self.extra_ventas, text="Incluir ventas anuladas",
            font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT,
            command=self._actualizar_preview,
        )
        self.inc_anuladas.select()
        self.inc_anuladas.pack(anchor="w", pady=(0, 6))

        self.csv_parte_frame = ctk.CTkFrame(self.extra_ventas, fg_color="transparent")
        label(self.csv_parte_frame, "Exportar:", size=12, muted=True, width=82, anchor="w").pack(side="left")
        self.csv_parte = option_menu(
            self.csv_parte_frame, list(CSV_PARTES), lambda _v: self._actualizar_preview(), width=210
        )
        self.csv_parte.set("Los 3 archivos CSV")
        self.csv_parte.pack(side="left")

        self.extra_hist = ctk.CTkFrame(cuerpo, fg_color="transparent")
        fila_tipo = ctk.CTkFrame(self.extra_hist, fg_color="transparent")
        fila_tipo.pack(fill="x")
        label(fila_tipo, "Tipo mov.:", size=12, muted=True, width=82, anchor="w").pack(side="left")
        self.tipo_mov = option_menu(
            fila_tipo, list(TIPOS_MOV_UI), lambda _v: self._actualizar_preview(), width=210
        )
        self.tipo_mov.set("Todos")
        self.tipo_mov.pack(side="left")

        self.lbl_info = label(cuerpo, "", size=12, muted=True, wraplength=410, justify="left")
        self.lbl_info.pack(anchor="w", pady=(8, 4))

        self.abrir_al_terminar = ctk.CTkCheckBox(
            cuerpo, text="Abrir archivo / carpeta al terminar",
            font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT,
        )
        self.abrir_al_terminar.select()
        self.abrir_al_terminar.pack(anchor="w", pady=(2, 0))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "📤 Exportar…", self._exportar, width=136).pack(side="left")
        button(pie, "Abrir carpeta", self._abrir_carpeta, "ghost", width=116).pack(
            side="left", padx=8
        )
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")

        self._cambiar_modo()

    def _recuperar_grab(self):
        if self._cerrado:
            return
        try:
            if self.winfo_exists():
                self.lift()
                self.grab_set()
        except TclError:
            pass

    def _cancelar_preview(self):
        if self._espera_preview is not None:
            try:
                self.after_cancel(self._espera_preview)
            except TclError:
                pass
            self._espera_preview = None

    def _programar_preview(self):
        self._cancelar_preview()
        if self._cerrado:
            return
        try:
            self._espera_preview = self.after(180, self._actualizar_preview)
        except TclError:
            self._espera_preview = None

    def _abrir_carpeta(self):
        try:
            abrir_archivo(carpeta_exportaciones())
        except Exception as err:
            toast(self, f"No se pudo abrir la carpeta: {err}", "error")

    def _abrir_resultado(self, destino: Path, mensaje_ok: str, abrir: bool):
        if abrir:
            try:
                abrir_archivo(destino)
            except Exception as err:
                toast(
                    self.app,
                    f"{mensaje_ok}, pero no se pudo abrir automáticamente: {err}",
                    "warn",
                )
                return
        toast(self.app, mensaje_ok)

    def _rango_actual(self, estricto: bool = False) -> tuple[str, str]:
        cod = PERIODOS_UI.get(self.periodo.get(), "mes")
        if cod != "custom":
            return rango_periodo(cod)
        try:
            d = _parse_fecha_ui(self.desde.get())
            h = _parse_fecha_ui(self.hasta.get())
        except ValueError:
            if estricto:
                raise
            return "", ""
        if d and h and d > h:
            if estricto:
                raise ValueError("La fecha 'Desde' no puede ser posterior a 'Hasta'")
            return "", ""
        return d, h

    def _al_cambiar_periodo(self):
        if PERIODOS_UI.get(self.periodo.get(), "mes") == "custom":
            target = self.extra_ventas if self.modo.get() == "Ventas" else self.extra_hist
            ref = target if target.winfo_manager() else self.lbl_info
            self.custom_frame.pack(fill="x", pady=(0, 8), before=ref)
            self.desde.focus_set()
        else:
            self.custom_frame.pack_forget()
        self._actualizar_preview()

    def _cambiar_modo(self):
        self.extra_ventas.pack_forget()
        self.extra_hist.pack_forget()
        if self.modo.get() == "Ventas":
            self.extra_ventas.pack(fill="x", before=self.lbl_info)
        else:
            self.extra_hist.pack(fill="x", before=self.lbl_info)
        self._actualizar_opciones()

    def _actualizar_opciones(self):
        es_csv = FORMATOS_UI.get(self.formato.get(), "xlsx") == "csv"
        if self.modo.get() == "Ventas" and es_csv:
            self.csv_parte_frame.pack(fill="x", pady=(0, 4))
        else:
            self.csv_parte_frame.pack_forget()
        self._actualizar_preview()

    def _actualizar_preview(self):
        self._cancelar_preview()
        if self._cerrado:
            return
        try:
            if not self.winfo_exists():
                return
        except TclError:
            return

        cod = PERIODOS_UI.get(self.periodo.get(), "mes")
        if cod == "custom":
            try:
                desde, hasta = self._rango_actual(estricto=True)
            except ValueError as err:
                self.lbl_info.configure(text=str(err), text_color=T.ESTADOS["sin"][2])
                return
        else:
            desde, hasta = self._rango_actual(estricto=False)

        db = self.app.db
        try:
            if self.modo.get() == "Ventas":
                anul = bool(self.inc_anuladas.get())
                ventas = db.ventas_para_exportar(
                    desde=desde, hasta=hasta, incluir_anuladas=anul
                )
                items = db.venta_items_para_exportar(
                    desde=desde, hasta=hasta, incluir_anuladas=anul
                )
                n_anu = sum(1 for v in ventas if v.get("anulada"))
                ext = FORMATOS_UI.get(self.formato.get(), "xlsx")
                if ext == "xlsx":
                    detalle_fmt = "Excel incluirá 3 hojas: Ventas, Detalle ítems y Pagos."
                elif CSV_PARTES.get(self.csv_parte.get(), "todos") == "todos":
                    detalle_fmt = "Se guardarán 3 archivos CSV (ventas, ítems y pagos) en la carpeta elegida."
                else:
                    detalle_fmt = "CSV usa codificación UTF-8 con separador ';' para Excel."
                extra = f" ({n_anu} anuladas)" if n_anu else ""
                self.lbl_info.configure(
                    text=f"Listo para exportar: {len(ventas)} ventas{extra} · {len(items)} ítems.\n{detalle_fmt}",
                    text_color=T.MUTED,
                )
            else:
                tipo = TIPOS_MOV_UI.get(self.tipo_mov.get())
                movs = db.movimientos_para_exportar(desde=desde, hasta=hasta, tipo=tipo)
                self.lbl_info.configure(
                    text=f"Listo para exportar: {len(movs)} movimiento(s) del historial.",
                    text_color=T.MUTED,
                )
        except Exception as err:
            registrar_error(repr(err))
            self.lbl_info.configure(
                text=f"No se pudo calcular la vista previa: {err}",
                text_color=T.ESTADOS["sin"][2],
            )

    def _exportar(self):
        try:
            desde, hasta = self._rango_actual(estricto=True)
        except ValueError as err:
            toast(self, str(err), "error")
            return

        db = self.app.db
        sello = datetime.now().strftime("%Y%m%d_%H%M%S")
        ext = FORMATOS_UI.get(self.formato.get(), "xlsx")
        es_ventas = self.modo.get() == "Ventas"
        abrir = bool(self.abrir_al_terminar.get())
        base_dir = carpeta_exportaciones()

        ruta_abrir: Path | None = None
        mensaje_ok = ""

        try:
            if es_ventas:
                anul = bool(self.inc_anuladas.get())
                if ext == "xlsx":
                    elegido = filedialog.asksaveasfilename(
                        parent=self,
                        title="Guardar ventas en Excel",
                        initialdir=str(base_dir),
                        initialfile=f"ventas_{sello}.xlsx",
                        defaultextension=".xlsx",
                        filetypes=[("Excel", "*.xlsx")],
                    )
                    if not elegido:
                        self._recuperar_grab()
                        return
                    destino = _asegurar_extension(elegido, ".xlsx")
                    ruta, info_exp = exportar_ventas_xlsx(
                        db, destino, desde=desde, hasta=hasta, incluir_anuladas=anul
                    )
                    cant_v = info_exp.get("ventas", 0) if isinstance(info_exp, dict) else 0
                    ruta_abrir = ruta
                    mensaje_ok = f"Exportado: {cant_v} ventas en {ruta.name}"
                else:
                    parte = CSV_PARTES.get(self.csv_parte.get(), "todos")
                    if parte == "todos":
                        carpeta = filedialog.askdirectory(
                            parent=self,
                            title="Elegí la carpeta donde guardar los 3 CSV",
                            initialdir=str(base_dir),
                        )
                        if not carpeta:
                            self._recuperar_grab()
                            return
                        carpeta_path = Path(carpeta)
                        rutas = exportar_ventas_csv_lote(
                            db, carpeta_path, desde=desde, hasta=hasta, incluir_anuladas=anul
                        )
                        ruta_abrir = carpeta_path
                        mensaje_ok = f"Exportados {len(rutas)} archivos CSV"
                    else:
                        elegido = filedialog.asksaveasfilename(
                            parent=self,
                            title="Guardar CSV",
                            initialdir=str(base_dir),
                            initialfile=f"ventas_{parte}_{sello}.csv",
                            defaultextension=".csv",
                            filetypes=[("CSV", "*.csv")],
                        )
                        if not elegido:
                            self._recuperar_grab()
                            return
                        destino = _asegurar_extension(elegido, ".csv")
                        ruta, n = exportar_ventas_csv(
                            db, destino, parte=parte,
                            desde=desde, hasta=hasta, incluir_anuladas=anul,
                        )
                        ruta_abrir = ruta
                        mensaje_ok = f"Exportadas {n} filas en {ruta.name}"
            else:
                tipo = TIPOS_MOV_UI.get(self.tipo_mov.get())
                if ext == "xlsx":
                    elegido = filedialog.asksaveasfilename(
                        parent=self,
                        title="Guardar historial en Excel",
                        initialdir=str(base_dir),
                        initialfile=f"historial_{sello}.xlsx",
                        defaultextension=".xlsx",
                        filetypes=[("Excel", "*.xlsx")],
                    )
                    if not elegido:
                        self._recuperar_grab()
                        return
                    destino = _asegurar_extension(elegido, ".xlsx")
                    ruta, n = exportar_historial_xlsx(
                        db, destino, desde=desde, hasta=hasta, tipo=tipo
                    )
                else:
                    elegido = filedialog.asksaveasfilename(
                        parent=self,
                        title="Guardar historial en CSV",
                        initialdir=str(base_dir),
                        initialfile=f"historial_{sello}.csv",
                        defaultextension=".csv",
                        filetypes=[("CSV", "*.csv")],
                    )
                    if not elegido:
                        self._recuperar_grab()
                        return
                    destino = _asegurar_extension(elegido, ".csv")
                    ruta, n = exportar_historial_csv(
                        db, destino, desde=desde, hasta=hasta, tipo=tipo
                    )
                ruta_abrir = ruta
                mensaje_ok = f"Exportados {n} movimientos en {ruta.name}"
        except PermissionError:
            toast(
                self,
                "No se pudo escribir el archivo. Cerralo en Excel o elegí otra carpeta.",
                "error",
            )
            self._recuperar_grab()
            return
        except Exception as err:
            registrar_error(repr(err))
            toast(self, f"No se pudo exportar: {err}", "error")
            self._recuperar_grab()
            return

        if ruta_abrir is not None:
            self._abrir_resultado(ruta_abrir, mensaje_ok, abrir)
        self.destroy()

    def destroy(self):
        self._cerrado = True
        self._cancelar_preview()
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        if cb:
            try:
                cb()
            except Exception:
                pass