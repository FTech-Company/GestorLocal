"""Apertura, movimientos de efectivo, conteo por denominación y cierre de caja (Arqueo Z)."""
from datetime import datetime
from tkinter import TclError

import customtkinter as ctk

from pdf_gen import abrir_archivo, generar_arqueo_z_pdf
from ui import theme as T
from ui.widgets import (
    Modal, Tabla, button, card, confirm, entry, label, segmented, toast,
)
from utils import (
    formatear_numero_comprobante,
    formato_moneda,
    numero_a_texto,
    parse_entero,
    parse_numero,
    recortar,
    redondear,
    registrar_error,
)

BILLETES_ARQUEO = (20000, 10000, 2000, 1000, 500, 200, 100, 50, 20, 10)

COLUMNAS_MOV_CAJA = [
    ("Fecha y hora", 142),
    ("Tipo", 88),
    ("Motivo", 290),
    ("Importe", 116),
]

COLUMNAS_ARQUEOS = [
    ("N°", 62),
    ("Apertura", 132),
    ("Cierre", 132),
    ("Fondo inic.", 96),
    ("Esperado", 104),
    ("Contado", 104),
    ("Diferencia", 104),
    ("Estado", 84),
]


def _fmt_fecha(iso: str) -> str:
    if not iso:
        return "—"
    try:
        return datetime.strptime(iso, "%Y-%m-%d %H:%M:%S").strftime("%d/%m/%Y %H:%M:%S")
    except (ValueError, TypeError):
        return str(iso)


def _config_pdf(db) -> dict:
    if hasattr(db, "config_comprobante"):
        return db.config_comprobante()
    return {
        "nombre_local": db.ajuste("nombre_local"),
        "moneda": db.ajuste("moneda"),
        "decimales": db.ajuste("decimales"),
        "local_direccion": db.ajuste("local_direccion"),
        "local_telefono": db.ajuste("local_telefono"),
        "local_cuit": db.ajuste("local_cuit"),
        "local_logo": db.ajuste("local_logo"),
        "punto_venta": db.ajuste("punto_venta"),
        "ticket_pie": db.ajuste("ticket_pie"),
    }


def _a_texto_input(valor: float, decimales: int) -> str:
    if decimales == 0:
        return str(int(round(valor)))
    return numero_a_texto(redondear(valor, decimales))


def _recuperar_grab(win):
    if getattr(win, "_modal_cerrado", False) or getattr(win, "_cerrado", False):
        return
    try:
        if win.winfo_exists():
            win.lift()
            win.grab_set()
            win.focus_force()
    except TclError:
        pass


def _abrir_pdf_arqueo(app, arqueo: dict, destino_toast=None) -> bool:
    toast_target = destino_toast if destino_toast is not None else app
    try:
        ruta = generar_arqueo_z_pdf(arqueo, _config_pdf(app.db))
    except PermissionError:
        toast(
            toast_target,
            "No se pudo escribir el PDF. Cerralo si está abierto en otro programa.",
            "error",
        )
        return False
    except Exception as err:
        registrar_error(repr(err))
        toast(toast_target, str(err), "error")
        return False
    try:
        abrir_archivo(ruta)
    except Exception as err:
        toast(
            toast_target,
            f"PDF generado ({ruta.name}), pero no se pudo abrir automáticamente: {err}",
            "warn",
        )
        return True
    toast(app, f"PDF Arqueo Z listo: {ruta.name}")
    return True


class AbrirCajaDialog(Modal):
    """Apertura de turno de caja con fondo inicial de cambio."""

    def __init__(self, app, al_abrir=None):
        super().__init__(app, "Abrir caja")
        self.app = app
        self._al_abrir = al_abrir

        label(self, "Apertura de caja", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 4)
        )
        label(
            self,
            "Ingresá el efectivo inicial (fondo de cambio) con el que arrancás el turno.",
            size=12, muted=True, wraplength=400,
        ).pack(anchor="w", padx=20, pady=(0, 12))

        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(0, 14))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=16, pady=14)

        label(cuerpo, "Fondo inicial de efectivo:", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.monto = entry(cuerpo, "0", width=360, height=36)
        self.monto.insert(0, "0")
        self.monto.pack(fill="x", pady=(0, 10))
        self.monto.bind("<Return>", lambda _e: self._guardar())
        self.monto.bind("<KP_Enter>", lambda _e: self._guardar())

        label(cuerpo, "Observaciones (opcional):", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.obs = entry(cuerpo, "Ej.: Turno mañana, cambio en caja…", width=360, height=34)
        self.obs.pack(fill="x")
        self.obs.bind("<Return>", lambda _e: self._guardar())
        self.obs.bind("<KP_Enter>", lambda _e: self._guardar())

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "Cancelar  (Esc)", self.destroy, "ghost").pack(side="right")
        button(pie, "🔓 Abrir caja", self._guardar, width=136).pack(side="right", padx=(0, 8))

    def al_mostrar(self):
        if self._modal_cerrado or self._cerrado:
            return
        try:
            self.focus_force()
            self.monto.focus_set()
            self.monto.select_range(0, "end")
            self.monto.icursor("end")
        except TclError:
            pass

    def _guardar(self):
        db = self.app.db
        simbolo = db.ajuste("moneda") or "$"
        decimales = int(db.ajuste("decimales") or 0)
        raw = self.monto.get().strip()
        try:
            monto = 0.0 if not raw else parse_numero(raw, simbolo)
            sesion = db.abrir_caja(monto, self.obs.get().strip())
        except ValueError as err:
            toast(self, str(err), "error")
            return
        cb = self._al_abrir
        self.destroy()
        toast(
            self.app,
            f"Caja abierta (#{sesion['id']}) · Fondo: {formato_moneda(sesion['monto_inicial'], simbolo, decimales)}",
        )
        if callable(cb):
            cb()


class MovimientoCajaDialog(Modal):
    """Registra un ingreso o retiro manual de efectivo en la caja abierta."""

    def __init__(self, app, tipo_inicial: str = "ingreso", al_guardar=None):
        super().__init__(app, "Movimiento de caja")
        self.app = app
        self._al_guardar = al_guardar

        label(self, "Movimiento de efectivo", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 4)
        )
        label(
            self,
            "Registrá ingresos de cambio o retiros / pagos en efectivo del turno actual.",
            size=12, muted=True, wraplength=400,
        ).pack(anchor="w", padx=20, pady=(0, 12))

        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(0, 14))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=16, pady=14)

        label(cuerpo, "Tipo de movimiento:", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.tipo = segmented(cuerpo, ["Ingreso (+)", "Retiro (−)"], width=360)
        self.tipo.set("Retiro (−)" if tipo_inicial == "retiro" else "Ingreso (+)")
        self.tipo.pack(fill="x", pady=(0, 10))

        label(cuerpo, "Importe:", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.monto = entry(cuerpo, "0", width=360, height=36)
        self.monto.pack(fill="x", pady=(0, 10))
        self.monto.bind("<Return>", lambda _e: self.motivo.focus_set())
        self.monto.bind("<KP_Enter>", lambda _e: self.motivo.focus_set())

        label(cuerpo, "Motivo:", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.motivo = entry(
            cuerpo, "Ej.: Cambio ingresado / Pago flete / Retiro parcial…", width=360, height=34
        )
        self.motivo.pack(fill="x")
        self.motivo.bind("<Return>", lambda _e: self._guardar())
        self.motivo.bind("<KP_Enter>", lambda _e: self._guardar())

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "Cancelar  (Esc)", self.destroy, "ghost").pack(side="right")
        button(pie, "Guardar movimiento", self._guardar, width=164).pack(
            side="right", padx=(0, 8)
        )

    def al_mostrar(self):
        if self._modal_cerrado or self._cerrado:
            return
        try:
            self.focus_force()
            self.monto.focus_set()
        except TclError:
            pass

    def _guardar(self):
        db = self.app.db
        simbolo = db.ajuste("moneda") or "$"
        decimales = int(db.ajuste("decimales") or 0)
        tipo_cod = "retiro" if "Retiro" in self.tipo.get() else "ingreso"
        raw = self.monto.get().strip()
        if not raw:
            toast(self, "Ingresá el importe del movimiento", "error")
            self.monto.focus_set()
            return
        try:
            monto = parse_numero(raw, simbolo)
            db.registrar_movimiento_caja(tipo_cod, monto, self.motivo.get().strip())
        except ValueError as err:
            toast(self, str(err), "error")
            return
        cb = self._al_guardar
        self.destroy()
        etq = "Ingreso" if tipo_cod == "ingreso" else "Retiro"
        toast(self.app, f"{etq} de caja registrado: {formato_moneda(monto, simbolo, decimales)}")
        if callable(cb):
            cb()


class CerrarCajaDialog(Modal):
    """Arqueo Z con conteo de billetes por denominación, diferencia y PDF."""

    def __init__(self, app, al_cerrar_caja=None):
        super().__init__(app, "Cerrar caja — Arqueo Z")
        self.app = app
        self._al_cerrar_caja = al_cerrar_caja
        self._invalido = False
        self.sesion = app.db.caja_abierta()
        if self.sesion is None:
            self._invalido = True
            toast(app, "No hay ninguna caja abierta para cerrar", "error")
            self.after(0, self.destroy)
            return

        db = app.db
        self._simbolo = db.ajuste("moneda") or "$"
        self._decimales = int(db.ajuste("decimales") or 0)
        self._entradas_billetes: list[tuple[int, ctk.CTkEntry, ctk.CTkLabel]] = []
        self._actualizando_auto = False

        label(self, f"Cierre de caja (Arqueo Z) — Turno #{self.sesion['id']}", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(14, 2)
        )
        label(
            self,
            f"Apertura: {_fmt_fecha(self.sesion['fecha_apertura'])}  ·  "
            f"{self.sesion['cantidad_ventas']} ventas ({formato_moneda(self.sesion['total_ventas'], self._simbolo, self._decimales)})",
            size=12, muted=True,
        ).pack(anchor="w", padx=20, pady=(0, 8))

        res_card = card(self, fg_color=T.CARD, corner_radius=10)
        res_card.pack(fill="x", padx=20, pady=(0, 8))
        res_grid = ctk.CTkFrame(res_card, fg_color="transparent")
        res_grid.pack(fill="x", padx=14, pady=8)
        for col in range(5):
            res_grid.grid_columnconfigure(col, weight=1, uniform="resz")

        def mini_dato(col, tit, val, dest=False):
            label(res_grid, tit, size=11, muted=True).grid(row=0, column=col, sticky="w")
            label(
                res_grid, val, size=14 if dest else 13, bold=True,
                text_color=T.ACCENT if dest else T.TEXT,
            ).grid(row=1, column=col, sticky="w", pady=(2, 0))

        mini_dato(0, "Fondo inicial", formato_moneda(self.sesion["monto_inicial"], self._simbolo, self._decimales))
        mini_dato(1, "+ Ventas efectivo", formato_moneda(self.sesion["ventas_efectivo"], self._simbolo, self._decimales))
        mini_dato(2, "+ Ingresos", formato_moneda(self.sesion["ingresos_efectivo"], self._simbolo, self._decimales))
        mini_dato(3, "− Retiros", formato_moneda(self.sesion["retiros_efectivo"], self._simbolo, self._decimales))
        mini_dato(4, "Efectivo esperado", formato_moneda(self.sesion["efectivo_esperado"], self._simbolo, self._decimales), dest=True)

        cuerpo = ctk.CTkFrame(self, fg_color="transparent")
        cuerpo.pack(fill="both", expand=True, padx=20, pady=(0, 8))
        cuerpo.grid_columnconfigure(0, weight=1)
        cuerpo.grid_columnconfigure(1, weight=1)

        izq = card(cuerpo, fg_color=T.CARD, corner_radius=10)
        izq.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        cab_izq = ctk.CTkFrame(izq, fg_color="transparent")
        cab_izq.pack(fill="x", padx=14, pady=(8, 4))
        label(cab_izq, "Conteo de billetes (opcional)", size=13, bold=True).pack(side="left")
        button(cab_izq, "Limpiar", self._limpiar_conteo, "ghost", height=26, width=74, font=T.font(11)).pack(side="right")

        grid_bil = ctk.CTkScrollableFrame(izq, fg_color=T.BG, width=320, height=210, corner_radius=8)
        grid_bil.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        grid_bil.grid_columnconfigure(2, weight=1)

        for idx, valor in enumerate(BILLETES_ARQUEO):
            label(grid_bil, formato_moneda(valor, self._simbolo, 0), size=12, bold=True, width=82).grid(
                row=idx, column=0, sticky="w", padx=(8, 6), pady=2
            )
            e_cant = entry(grid_bil, "0", width=66, height=26)
            e_cant.grid(row=idx, column=1, padx=4, pady=2)
            e_cant.bind("<KeyRelease>", lambda _e: self._recalcular_desde_billetes())
            lbl_sub = label(grid_bil, formato_moneda(0, self._simbolo, self._decimales), size=12, muted=True, anchor="e")
            lbl_sub.grid(row=idx, column=2, sticky="ew", padx=(6, 10), pady=2)
            self._entradas_billetes.append((valor, e_cant, lbl_sub))

        fila_mon = ctk.CTkFrame(izq, fg_color="transparent")
        fila_mon.pack(fill="x", padx=12, pady=(0, 8))
        label(fila_mon, "Monedas / otros ($):", size=12, muted=True).pack(side="left")
        self.monedas = entry(fila_mon, "0", width=110, height=28)
        self.monedas.pack(side="right")
        self.monedas.bind("<KeyRelease>", lambda _e: self._recalcular_desde_billetes())

        der = card(cuerpo, fg_color=T.CARD, corner_radius=10)
        der.grid(row=0, column=1, sticky="nsew")
        f_der = ctk.CTkFrame(der, fg_color="transparent")
        f_der.pack(fill="both", expand=True, padx=14, pady=10)

        label(f_der, "Efectivo contado en caja:", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.contado = entry(f_der, "0", width=290, height=38, font=T.font(16, True))
        self.contado.pack(fill="x", pady=(0, 10))
        self.contado.bind("<KeyRelease>", lambda _e: self._actualizar_diferencia())

        box_dif = card(f_der, fg_color=T.BG, corner_radius=8)
        box_dif.pack(fill="x", pady=(0, 10))
        label(box_dif, "RESULTADO DEL ARQUEO", size=11, bold=True, muted=True).pack(
            anchor="w", padx=12, pady=(8, 0)
        )
        self.lbl_dif = label(box_dif, "—", size=17, bold=True)
        self.lbl_dif.pack(anchor="w", padx=12, pady=(2, 8))

        label(f_der, "Observaciones de cierre (opcional):", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.obs = entry(f_der, "Ej.: Todo conforme / diferencia por…", width=290, height=34)
        self.obs.pack(fill="x", pady=(0, 10))

        self.generar_pdf = ctk.CTkCheckBox(
            f_der, text="Generar y abrir PDF de Arqueo Z al cerrar",
            font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT,
        )
        self.generar_pdf.select()
        self.generar_pdf.pack(anchor="w")

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 14))
        button(pie, "Cancelar  (Esc)", self.destroy, "ghost").pack(side="right")
        button(pie, "✓ Cerrar caja (Arqueo Z)", self._cerrar, width=196).pack(
            side="right", padx=(0, 8)
        )

        self._actualizar_diferencia()

    def al_mostrar(self):
        if self._invalido or self._modal_cerrado or self._cerrado:
            return
        try:
            self.focus_force()
            self.contado.focus_set()
        except TclError:
            pass

    def _limpiar_conteo(self):
        for _, e_cant, _ in self._entradas_billetes:
            e_cant.delete(0, "end")
        self.monedas.delete(0, "end")
        self._recalcular_desde_billetes()

    def _recalcular_desde_billetes(self):
        total = 0.0
        for valor, e_cant, lbl_sub in self._entradas_billetes:
            raw = e_cant.get().strip()
            try:
                cant = parse_entero(raw) if raw else 0
            except ValueError:
                cant = 0
            sub = redondear(valor * cant, self._decimales)
            lbl_sub.configure(text=formato_moneda(sub, self._simbolo, self._decimales))
            total = redondear(total + sub, self._decimales)

        raw_mon = self.monedas.get().strip()
        if raw_mon:
            try:
                mon = max(0.0, parse_numero(raw_mon, self._simbolo))
            except ValueError:
                mon = 0.0
            total = redondear(total + mon, self._decimales)

        self._actualizando_auto = True
        self.contado.delete(0, "end")
        if total > 0:
            self.contado.insert(0, _a_texto_input(total, self._decimales))
        self._actualizando_auto = False
        self._actualizar_diferencia()

    def _leer_contado(self, estricto: bool = False) -> float | None:
        raw = self.contado.get().strip()
        if not raw:
            if estricto:
                raise ValueError("Ingresá el efectivo contado o completá el conteo de billetes")
            return None
        try:
            val = parse_numero(raw, self._simbolo)
        except ValueError:
            if estricto:
                raise ValueError("El efectivo contado no es un número válido") from None
            return None
        if val < 0:
            if estricto:
                raise ValueError("El efectivo contado no puede ser negativo")
            return None
        return redondear(val, self._decimales)

    def _actualizar_diferencia(self):
        contado = self._leer_contado(estricto=False)
        if contado is None:
            self.lbl_dif.configure(text="Ingresá el efectivo contado", text_color=T.MUTED)
            return
        esperado = float(self.sesion["efectivo_esperado"])
        dif = redondear(contado - esperado, self._decimales)
        if dif == 0:
            self.lbl_dif.configure(
                text=f"✓ Caja cuadrada ({formato_moneda(0, self._simbolo, self._decimales)})",
                text_color=T.ESTADOS["ok"][2],
            )
        elif dif > 0:
            self.lbl_dif.configure(
                text=f"▲ Sobrante: +{formato_moneda(dif, self._simbolo, self._decimales)}",
                text_color=T.ACCENT,
            )
        else:
            self.lbl_dif.configure(
                text=f"▼ Faltante: −{formato_moneda(abs(dif), self._simbolo, self._decimales)}",
                text_color=T.ESTADOS["sin"][2],
            )

    def _cerrar(self):
        if self.sesion is None:
            return
        try:
            contado = self._leer_contado(estricto=True)
            denoms = []
            for valor, e_cant, _ in self._entradas_billetes:
                raw = e_cant.get().strip()
                if not raw:
                    continue
                cant = parse_entero(raw)
                if cant > 0:
                    denoms.append({"valor": valor, "cantidad": cant})
        except ValueError as err:
            toast(self, str(err), "error")
            return

        esperado = float(self.sesion["efectivo_esperado"])
        dif = redondear((contado or 0.0) - esperado, self._decimales)
        if dif != 0:
            tipo_d = "sobrante" if dif > 0 else "faltante"
            dif_txt = formato_moneda(abs(dif), self._simbolo, self._decimales)
            if not confirm(
                self,
                "Confirmar cierre con diferencia",
                f"Hay un {tipo_d} de {dif_txt} respecto al efectivo esperado.\n"
                "¿Confirmás cerrar la caja igualmente?",
                "Cerrar caja",
                peligro=(dif < 0),
            ):
                _recuperar_grab(self)
                return

        try:
            cerrado = self.app.db.cerrar_caja(
                efectivo_contado=contado,
                denominaciones=denoms,
                observaciones=self.obs.get().strip(),
            )
        except ValueError as err:
            toast(self, str(err), "error")
            return

        abrir_pdf = bool(self.generar_pdf.get())
        cb = self._al_cerrar_caja
        self.destroy()
        toast(self.app, f"Caja cerrada — Arqueo Z #{cerrado['id']}")
        if abrir_pdf:
            _abrir_pdf_arqueo(self.app, cerrado)
        if callable(cb):
            cb()


class ArqueoDetalleDialog(Modal):
    """Muestra el detalle completo de un turno o cierre Z y permite exportar su PDF."""

    def __init__(self, app, sesion_id: int):
        super().__init__(app, f"Detalle Arqueo Z — Turno #{sesion_id}")
        self.app = app
        self._invalido = False
        self.arqueo = app.db.arqueo_detalle(sesion_id)
        if self.arqueo is None:
            self._invalido = True
            toast(app, f"No se encontró el turno #{sesion_id}", "error")
            self.after(0, self.destroy)
            return

        db = app.db
        simbolo = db.ajuste("moneda") or "$"
        decimales = int(db.ajuste("decimales") or 0)
        nro = formatear_numero_comprobante(sesion_id, db.ajuste("punto_venta"))
        es_abierta = self.arqueo["estado"] == "abierta"

        cab = ctk.CTkFrame(self, fg_color="transparent")
        cab.pack(fill="x", padx=20, pady=(16, 4))
        label(cab, f"Arqueo Z {nro}", size=18, bold=True).pack(side="left")
        label(
            cab,
            "ABIERTA" if es_abierta else "CERRADA",
            size=13, bold=True,
            text_color=T.ESTADOS["ok"][2] if es_abierta else T.MUTED,
        ).pack(side="right")

        label(
            self,
            f"Apertura: {_fmt_fecha(self.arqueo['fecha_apertura'])}   ·   "
            f"Cierre: {_fmt_fecha(self.arqueo['fecha_cierre'])}",
            size=12, muted=True,
        ).pack(anchor="w", padx=20, pady=(0, 10))

        caja_res = card(self, fg_color=T.CARD, corner_radius=10)
        caja_res.pack(fill="x", padx=20, pady=(0, 10))
        grid_r = ctk.CTkFrame(caja_res, fg_color="transparent")
        grid_r.pack(fill="x", padx=14, pady=10)
        grid_r.grid_columnconfigure(1, weight=1)
        grid_r.grid_columnconfigure(3, weight=1)

        def item_res(fila_n, col_base, tit, val):
            label(grid_r, tit, size=12, muted=True).grid(
                row=fila_n, column=col_base, sticky="w", padx=(0, 10), pady=2
            )
            label(grid_r, val, size=12, bold=True, anchor="e").grid(
                row=fila_n, column=col_base + 1, sticky="e", padx=(0, 20 if col_base == 0 else 0), pady=2
            )

        item_res(0, 0, "Fondo inicial:", formato_moneda(self.arqueo["monto_inicial"], simbolo, decimales))
        item_res(1, 0, "Ventas efectivo:", formato_moneda(self.arqueo["ventas_efectivo"], simbolo, decimales))
        item_res(2, 0, "Ingresos caja:", formato_moneda(self.arqueo["ingresos_efectivo"], simbolo, decimales))
        item_res(3, 0, "Retiros caja:", formato_moneda(self.arqueo["retiros_efectivo"], simbolo, decimales))

        item_res(0, 2, "Total ventas turno:", formato_moneda(self.arqueo["total_ventas"], simbolo, decimales))
        item_res(1, 2, "Efectivo esperado:", formato_moneda(self.arqueo["efectivo_esperado"], simbolo, decimales))
        item_res(
            2, 2, "Efectivo contado:",
            "—" if es_abierta else formato_moneda(self.arqueo["efectivo_contado"], simbolo, decimales),
        )
        item_res(
            3, 2, "Diferencia:",
            "—" if es_abierta else formato_moneda(self.arqueo["diferencia"], simbolo, decimales),
        )

        por_medio = self.arqueo.get("por_medio") or {}
        if por_medio:
            partes = [
                f"{m}: {formato_moneda(d['total'], simbolo, decimales)} ({d['cantidad']})"
                for m, d in sorted(por_medio.items(), key=lambda x: x[1]["total"], reverse=True)
            ]
            label(
                self,
                "Medios de pago: " + "  ·  ".join(partes),
                size=12, muted=True, wraplength=660, justify="left",
            ).pack(anchor="w", padx=20, pady=(0, 8))

        movs = self.arqueo.get("movimientos") or []
        if movs:
            label(self, "Movimientos de efectivo del turno", size=12, bold=True, muted=True).pack(
                anchor="w", padx=20, pady=(0, 4)
            )
            t_mov = Tabla(self, COLUMNAS_MOV_CAJA, alto=min(5, max(2, len(movs))))
            t_mov.pack(fill="both", expand=True, padx=20, pady=(0, 8))
            t_mov.cargar([
                (
                    _fmt_fecha(m["fecha"]),
                    "Ingreso" if m["tipo"] == "ingreso" else "Retiro",
                    m["motivo"] or "—",
                    formato_moneda(m["monto"], simbolo, decimales),
                )
                for m in movs
            ])

        denoms = self.arqueo.get("denominaciones") or []
        if denoms:
            res_den = "  ·  ".join(
                f"{d['cantidad']}×{formato_moneda(d['valor'], simbolo, 0)}"
                for d in denoms
            )
            label(
                self,
                f"Conteo de billetes: {res_den}",
                size=11, muted=True, wraplength=660, justify="left",
            ).pack(anchor="w", padx=20, pady=(0, 6))

        if self.arqueo.get("observaciones"):
            label(
                self,
                f"Observaciones: {self.arqueo['observaciones']}",
                size=12, muted=True, wraplength=660,
            ).pack(anchor="w", padx=20, pady=(0, 8))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(4, 16))
        button(
            pie, "📄 PDF Arqueo Z",
            lambda: _abrir_pdf_arqueo(self.app, self.arqueo, destino_toast=self),
            width=150,
        ).pack(side="left")
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")


class ArqueoPage(ctk.CTkFrame):
    """Pantalla principal de Apertura, Movimientos de Caja y Cierres Z."""

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._historial: list[dict] = []

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        cab = ctk.CTkFrame(self, fg_color="transparent")
        cab.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        label(cab, "Arqueo de caja (Z)", size=24, bold=True).pack(side="left")

        self.barra_acciones = ctk.CTkFrame(cab, fg_color="transparent")
        self.barra_acciones.pack(side="right")
        self.btn_abrir = button(self.barra_acciones, "🔓 Abrir caja", self._abrir_caja, width=132)
        self.btn_ingreso = button(
            self.barra_acciones, "＋ Ingreso", lambda: self._nuevo_mov("ingreso"), "ghost", width=106
        )
        self.btn_retiro = button(
            self.barra_acciones, "− Retiro", lambda: self._nuevo_mov("retiro"), "ghost", width=98
        )
        self.btn_cerrar = button(
            self.barra_acciones, "🧾 Cerrar caja (Arqueo Z)", self._cerrar_caja, "danger", width=192
        )

        self.card_turno = card(self, fg_color=T.CARD, corner_radius=12)
        self.card_turno.grid(row=1, column=0, sticky="ew", pady=(0, 12))

        hist_card = card(self, fg_color=T.CARD, corner_radius=12)
        hist_card.grid(row=2, column=0, sticky="nsew")
        hist_card.grid_columnconfigure(0, weight=1)
        hist_card.grid_rowconfigure(1, weight=1)

        cab_hist = ctk.CTkFrame(hist_card, fg_color="transparent")
        cab_hist.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 6))
        label(cab_hist, "Historial de turnos y cierres Z", size=15, bold=True).pack(side="left")
        button(cab_hist, "📄 PDF Arqueo Z", self._pdf_seleccionado, "ghost", width=130, height=30).pack(side="right")
        button(cab_hist, "Ver detalle", self._detalle_seleccionado, "ghost", width=102, height=30).pack(
            side="right", padx=(0, 8)
        )

        self.tabla_arqueos = Tabla(hist_card, COLUMNAS_ARQUEOS, alto=8)
        self.tabla_arqueos.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self.tabla_arqueos.tree.bind("<Double-1>", lambda _e: self._detalle_seleccionado())

    def _abrir_caja(self):
        AbrirCajaDialog(self.app, al_abrir=self.refresh)

    def _nuevo_mov(self, tipo: str):
        MovimientoCajaDialog(self.app, tipo_inicial=tipo, al_guardar=self.refresh)

    def _cerrar_caja(self):
        CerrarCajaDialog(self.app, al_cerrar_caja=self.refresh)

    def _arqueo_seleccionado_id(self) -> int | None:
        sel = self.tabla_arqueos.tree.selection()
        if not sel:
            toast(self.app, "Seleccioná un turno de la lista", "error")
            return None
        idx = self.tabla_arqueos.tree.index(sel[0])
        if 0 <= idx < len(self._historial):
            return int(self._historial[idx]["id"])
        return None

    def _detalle_seleccionado(self):
        sid = self._arqueo_seleccionado_id()
        if sid is not None:
            ArqueoDetalleDialog(self.app, sid)

    def _pdf_seleccionado(self):
        sid = self._arqueo_seleccionado_id()
        if sid is None:
            return
        arq = self.app.db.arqueo_detalle(sid)
        if arq is None:
            toast(self.app, "No se encontró ese turno", "error")
            return
        _abrir_pdf_arqueo(self.app, arq)

    def _pintar_turno_actual(self, sesion: dict | None, simbolo: str, decimales: int):
        for w in self.card_turno.winfo_children():
            w.destroy()

        for b in (self.btn_abrir, self.btn_ingreso, self.btn_retiro, self.btn_cerrar):
            b.pack_forget()

        cuerpo = ctk.CTkFrame(self.card_turno, fg_color="transparent")
        cuerpo.pack(fill="both", expand=True, padx=16, pady=14)

        if sesion is None:
            self.btn_abrir.pack(side="right")
            label(cuerpo, "⚪  No hay una caja abierta", size=16, bold=True).pack(anchor="w")
            label(
                cuerpo,
                "Podés abrir la caja indicando el fondo inicial de cambio para llevar el control "
                "de ingresos, retiros y cierre Z al finalizar la jornada.",
                size=13, muted=True, wraplength=760, justify="left",
            ).pack(anchor="w", pady=(4, 10))
            button(cuerpo, "🔓 Abrir caja ahora", self._abrir_caja, width=164).pack(anchor="w")
            return

        self.btn_cerrar.pack(side="right")
        self.btn_retiro.pack(side="right", padx=(0, 8))
        self.btn_ingreso.pack(side="right", padx=(0, 8))

        cab = ctk.CTkFrame(cuerpo, fg_color="transparent")
        cab.pack(fill="x", pady=(0, 10))
        label(
            cab, f"🟢  Caja abierta — Turno #{sesion['id']}", size=16, bold=True,
            text_color=T.ESTADOS["ok"][2],
        ).pack(side="left")
        label(
            cab,
            f"Apertura: {_fmt_fecha(sesion['fecha_apertura'])}  ·  "
            f"{sesion['cantidad_ventas']} ventas ({formato_moneda(sesion['total_ventas'], simbolo, decimales)})",
            size=12, muted=True,
        ).pack(side="right")

        kpis = ctk.CTkFrame(cuerpo, fg_color="transparent")
        kpis.pack(fill="x", pady=(0, 8))
        for n in range(4):
            kpis.grid_columnconfigure(n, weight=1, uniform="kpicaja")

        def kpi(col, titulo, valor, sub=""):
            bx = card(kpis, fg_color=T.BG, corner_radius=10)
            bx.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 4, 0 if col == 3 else 4))
            label(bx, titulo, size=11, muted=True).pack(anchor="w", padx=12, pady=(8, 0))
            label(bx, valor, size=18, bold=True).pack(anchor="w", padx=12, pady=(2, 0))
            label(bx, sub, size=11, muted=True).pack(anchor="w", padx=12, pady=(0, 8))

        kpi(0, "Fondo inicial", formato_moneda(sesion["monto_inicial"], simbolo, decimales), "Cambio al abrir")
        kpi(1, "Ventas en efectivo", formato_moneda(sesion["ventas_efectivo"], simbolo, decimales), "Neto en cajón")
        kpi(
            2,
            "Ingresos / Retiros",
            f"+{formato_moneda(sesion['ingresos_efectivo'], simbolo, decimales)} / −{formato_moneda(sesion['retiros_efectivo'], simbolo, decimales)}",
            f"{len(sesion['movimientos'])} movimientos",
        )
        kpi(3, "Efectivo esperado", formato_moneda(sesion["efectivo_esperado"], simbolo, decimales), "Debería haber en caja")

        por_medio = sesion.get("por_medio") or {}
        if por_medio:
            partes = [
                f"{m}: {formato_moneda(d['total'], simbolo, decimales)} ({d['cantidad']})"
                for m, d in sorted(por_medio.items(), key=lambda x: x[1]["total"], reverse=True)
            ]
            label(
                cuerpo, "Ventas del turno por medio:  " + "   ·   ".join(partes),
                size=12, muted=True, wraplength=860, justify="left",
            ).pack(anchor="w", pady=(2, 6))

        movs = sesion.get("movimientos") or []
        if movs:
            label(cuerpo, "Últimos movimientos de efectivo del turno", size=12, bold=True, muted=True).pack(
                anchor="w", pady=(4, 4)
            )
            t_mov = Tabla(cuerpo, COLUMNAS_MOV_CAJA, alto=min(4, max(2, len(movs))))
            t_mov.pack(fill="x")
            t_mov.cargar([
                (
                    _fmt_fecha(m["fecha"]),
                    "Ingreso (+)" if m["tipo"] == "ingreso" else "Retiro (−)",
                    recortar(m["motivo"] or "—", 48),
                    formato_moneda(m["monto"], simbolo, decimales),
                )
                for m in movs
            ])

    def refresh(self):
        db = self.app.db
        simbolo = db.ajuste("moneda") or "$"
        decimales = int(db.ajuste("decimales") or 0)
        sesion = db.caja_abierta()
        self._pintar_turno_actual(sesion, simbolo, decimales)

        self._historial = db.arqueos(limite=120)
        filas = []
        for a in self._historial:
            es_ab = a["estado"] == "abierta"
            dif_txt = "—" if es_ab else formato_moneda(a["diferencia"], simbolo, decimales)
            if not es_ab and a["diferencia"] > 0:
                dif_txt = f"+{dif_txt}"
            filas.append((
                f"#{a['id']}",
                _fmt_fecha(a["fecha_apertura"]),
                "—" if es_ab else _fmt_fecha(a["fecha_cierre"]),
                formato_moneda(a["monto_inicial"], simbolo, decimales),
                formato_moneda(a["efectivo_esperado"], simbolo, decimales),
                "—" if es_ab else formato_moneda(a["efectivo_contado"], simbolo, decimales),
                dif_txt,
                "Abierta" if es_ab else "Cerrada",
            ))
        self.tabla_arqueos.cargar(filas)