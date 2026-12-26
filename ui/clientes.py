"""Clientes y Cuenta Corriente ('fiado' ordenado): fichas, cobros, recibos PDF y WhatsApp."""
from datetime import datetime
from tkinter import TclError

import customtkinter as ctk

from database import MEDIOS_PAGO
from pdf_gen import abrir_archivo, generar_recibo_cc_pdf
from ui import theme as T
from ui.widgets import (
    Modal, Tabla, button, card, confirm, entry, label, option_menu, segmented, toast,
)
from utils import (
    abrir_whatsapp,
    formato_moneda,
    normalizar,
    numero_a_texto,
    parse_numero,
    recortar,
    redondear,
    registrar_error,
    resumen_saldo_whatsapp,
)

COLUMNAS_CLIENTES = [
    ("Nombre", 220),
    ("Teléfono", 136),
    ("DNI / CUIT", 118),
    ("Límite", 104),
    ("Saldo adeudado", 124),
    ("Estado", 84),
]

COLUMNAS_MOV_CLI = [
    ("N°", 50),
    ("Fecha y hora", 136),
    ("Tipo", 76),
    ("Venta", 62),
    ("Medio", 112),
    ("Importe", 96),
    ("Saldo ant.", 92),
    ("Saldo nvo.", 92),
    ("Nota", 140),
]

TIPOS_MOV_CLI = {
    "compra": "Compra",
    "pago": "Pago",
    "ajuste": "Ajuste",
}


def _fmt_fecha(iso: str) -> str:
    try:
        return datetime.strptime(iso, "%Y-%m-%d %H:%M:%S").strftime("%d/%m/%Y %H:%M:%S")
    except (ValueError, TypeError):
        return str(iso or "")


def _a_texto_input(valor: float, decimales: int) -> str:
    if decimales == 0:
        return str(int(round(valor)))
    return numero_a_texto(redondear(valor, decimales))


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


def _restaurar_grab(cb):
    if cb:
        try:
            cb()
        except Exception:
            pass


def _abrir_recibo_pdf(app, recibo: dict, destino_toast=None) -> bool:
    toast_target = destino_toast if destino_toast is not None else app
    try:
        ruta = generar_recibo_cc_pdf(recibo, _config_pdf(app.db))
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
            f"Recibo generado ({ruta.name}), pero no se pudo abrir automáticamente: {err}",
            "warn",
        )
        return True
    toast(app, f"Recibo PDF listo: {ruta.name}")
    return True


class ClienteDialog(Modal):
    """Alta o edición de la ficha básica de un cliente."""

    def __init__(self, app, cliente_id: int | None = None, al_guardar=None, al_cerrar=None):
        super().__init__(app, "Editar cliente" if cliente_id else "Nuevo cliente")
        self.app = app
        self.cliente_id = cliente_id
        self._al_guardar = al_guardar
        self._al_cerrar = al_cerrar
        self._invalido = False

        cli = app.db.cliente(cliente_id) if cliente_id else None
        if cliente_id and cli is None:
            self._invalido = True
            toast(app, "El cliente ya no existe", "error")
            self.after(0, self.destroy)
            return

        label(self, "Editar cliente" if cli else "Nuevo cliente", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 10)
        )
        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(0, 12))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=16, pady=14)
        cuerpo.grid_columnconfigure(1, weight=1)

        def campo(fila, etq, valor="", placeholder=""):
            label(cuerpo, etq, size=12, muted=True).grid(
                row=fila, column=0, sticky="w", padx=(0, 12), pady=5
            )
            e = entry(cuerpo, placeholder, width=310, height=34)
            e.grid(row=fila, column=1, sticky="ew", pady=5)
            if valor not in (None, ""):
                e.insert(0, str(valor))
            return e

        decimales = int(app.db.ajuste("decimales") or 0)
        lim_txt = (
            _a_texto_input(float(cli["limite"]), decimales)
            if (cli and cli.get("limite") is not None) else ""
        )

        self.nombre = campo(0, "Nombre y apellido *", cli["nombre"] if cli else "", "Ej.: Juan Pérez")
        self.telefono = campo(1, "Teléfono / WhatsApp", cli["telefono"] if cli else "", "Ej.: 341 555-0123")
        self.documento = campo(2, "DNI / CUIT", cli["documento"] if cli else "", "Opcional")
        self.direccion = campo(3, "Dirección", cli["direccion"] if cli else "", "Opcional")
        self.limite = campo(4, "Límite de crédito", lim_txt, "Vacío = sin límite")
        self.nota = campo(5, "Nota / referencia", cli["nota"] if cli else "", "Opcional")

        self.chk_activo = None
        if cli is not None:
            self.chk_activo = ctk.CTkCheckBox(
                cuerpo, text="Cliente activo (habilitado para Cuenta Corriente)",
                font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT,
            )
            if cli.get("activo", 1):
                self.chk_activo.select()
            self.chk_activo.grid(row=6, column=0, columnspan=2, sticky="w", pady=(8, 2))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "Cancelar  (Esc)", self.destroy, "ghost").pack(side="right")
        button(pie, "Guardar cliente", self._guardar, width=148).pack(side="right", padx=(0, 8))
        for tecla in ("<Return>", "<KP_Enter>"):
            self.bind(tecla, lambda _e: self._guardar())

    def al_mostrar(self):
        if self._invalido or self._modal_cerrado:
            return
        try:
            self.focus_force()
            self.nombre.focus_set()
        except TclError:
            pass

    def _guardar(self):
        db = self.app.db
        simbolo = db.ajuste("moneda") or "$"
        raw_lim = self.limite.get().strip()
        try:
            limite = None if not raw_lim else parse_numero(raw_lim, simbolo)
            datos = {
                "nombre": self.nombre.get().strip(),
                "telefono": self.telefono.get().strip(),
                "documento": self.documento.get().strip(),
                "direccion": self.direccion.get().strip(),
                "limite": limite,
                "nota": self.nota.get().strip(),
            }
            if self.chk_activo is not None:
                datos["activo"] = 1 if self.chk_activo.get() else 0
            if self.cliente_id:
                db.actualizar_cliente(self.cliente_id, datos)
                cid = self.cliente_id
                msg = f"Cliente actualizado: {datos['nombre']}"
            else:
                cid = db.agregar_cliente(datos)
                msg = f"Cliente agregado: {datos['nombre']}"
        except ValueError as err:
            toast(self, str(err), "error")
            return

        cb_guardar = self._al_guardar
        self.destroy()
        toast(self.app, msg)
        if callable(cb_guardar):
            cb_guardar(cid)

    def destroy(self):
        if self._modal_cerrado:
            return
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        _restaurar_grab(cb)


class CobroClienteDialog(Modal):
    """Registra un cobro parcial o total sobre el saldo de Cuenta Corriente."""

    def __init__(self, app, cliente_id: int, al_cobrar=None, al_cerrar=None):
        super().__init__(app, "Registrar cobro — Cuenta Corriente")
        self.app = app
        self.cliente_id = cliente_id
        self._al_cobrar = al_cobrar
        self._al_cerrar = al_cerrar
        self._invalido = False
        self.cliente = app.db.cliente(cliente_id)
        if self.cliente is None:
            self._invalido = True
            toast(app, "El cliente ya no existe", "error")
            self.after(0, self.destroy)
            return
        if float(self.cliente["saldo"] or 0) <= 0:
            self._invalido = True
            toast(app, f"«{self.cliente['nombre']}» no tiene saldo adeudado", "info")
            self.after(0, self.destroy)
            return

        db = app.db
        self._simbolo = db.ajuste("moneda") or "$"
        self._decimales = int(db.ajuste("decimales") or 0)
        saldo_txt = formato_moneda(self.cliente["saldo"], self._simbolo, self._decimales)

        label(self, f"Cobrar a {self.cliente['nombre']}", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 2)
        )
        label(
            self,
            f"Saldo adeudado actual: {saldo_txt}",
            size=14, bold=True, text_color=T.ESTADOS["sin"][2],
        ).pack(anchor="w", padx=20, pady=(0, 12))

        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(0, 12))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=16, pady=14)

        label(cuerpo, "Importe a cobrar:", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        fila_m = ctk.CTkFrame(cuerpo, fg_color="transparent")
        fila_m.pack(fill="x", pady=(0, 10))
        self.monto = entry(fila_m, "0", width=230, height=36, font=T.font(15, True))
        self.monto.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.monto.insert(0, _a_texto_input(float(self.cliente["saldo"]), self._decimales))
        self.monto.bind("<Return>", lambda _e: self._guardar())
        self.monto.bind("<KP_Enter>", lambda _e: self._guardar())
        button(fila_m, "Saldo total", self._poner_total, "ghost", width=106, height=36).pack(side="right")

        label(cuerpo, "Medio de cobro:", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.medio = option_menu(
            cuerpo, list(MEDIOS_PAGO), lambda _v: self._actualizar_aviso_caja(), width=340
        )
        self.medio.set("Efectivo")
        self.medio.pack(fill="x", pady=(0, 10))

        label(cuerpo, "Nota (opcional):", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.nota = entry(cuerpo, "Ej.: Entrega a cuenta / Transferencia comprobante…", width=340, height=34)
        self.nota.pack(fill="x", pady=(0, 10))
        self.nota.bind("<Return>", lambda _e: self._guardar())
        self.nota.bind("<KP_Enter>", lambda _e: self._guardar())

        self.generar_pdf = ctk.CTkCheckBox(
            cuerpo, text="Generar y abrir recibo PDF al guardar",
            font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT,
        )
        self.generar_pdf.select()
        self.generar_pdf.pack(anchor="w", pady=(0, 4))

        self.lbl_aviso_caja = label(cuerpo, "", size=11, muted=True, wraplength=350)
        self.lbl_aviso_caja.pack(anchor="w")
        self._actualizar_aviso_caja()

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "Cancelar  (Esc)", self.destroy, "ghost").pack(side="right")
        button(pie, "💵 Registrar cobro", self._guardar, width=164).pack(
            side="right", padx=(0, 8)
        )

    def _poner_total(self):
        self.monto.delete(0, "end")
        self.monto.insert(0, _a_texto_input(float(self.cliente["saldo"]), self._decimales))

    def _actualizar_aviso_caja(self):
        if self.medio.get() == "Efectivo":
            if self.app.db.caja_abierta() is not None:
                self.lbl_aviso_caja.configure(
                    text="✓ Se sumará automáticamente como ingreso en el Arqueo Z del turno abierto."
                )
            else:
                self.lbl_aviso_caja.configure(
                    text="ℹ No hay una caja abierta en este momento (solo se registra en la cuenta del cliente)."
                )
        else:
            self.lbl_aviso_caja.configure(text="")

    def al_mostrar(self):
        if self._invalido or self._modal_cerrado:
            return
        try:
            self.focus_force()
            self.monto.focus_set()
            self.monto.select_range(0, "end")
        except TclError:
            pass

    def _guardar(self):
        raw = self.monto.get().strip()
        if not raw:
            toast(self, "Ingresá el importe a cobrar", "error")
            self.monto.focus_set()
            return
        try:
            monto = parse_numero(raw, self._simbolo)
            recibo = self.app.db.registrar_pago_cliente(
                cliente_id=self.cliente_id,
                monto=monto,
                medio_pago=self.medio.get(),
                nota=self.nota.get().strip(),
            )
        except ValueError as err:
            toast(self, str(err), "error")
            return

        abrir_pdf = bool(self.generar_pdf.get())
        cb = self._al_cobrar
        self.destroy()
        toast(
            self.app,
            f"Cobro registrado ({formato_moneda(recibo['monto'], self._simbolo, self._decimales)}) · "
            f"Nuevo saldo: {formato_moneda(recibo['saldo_actual'], self._simbolo, self._decimales)}",
        )
        for clave in ("arqueo", "caja"):
            pag = self.app.paginas.get(clave)
            if pag is not None and hasattr(pag, "refresh"):
                pag.refresh()
        if abrir_pdf:
            _abrir_recibo_pdf(self.app, recibo)
        if callable(cb):
            cb()

    def destroy(self):
        if self._modal_cerrado:
            return
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        _restaurar_grab(cb)


class WhatsAppSaldoDialog(Modal):
    """Envía o copia el resumen del saldo adeudado de un cliente por WhatsApp."""

    def __init__(self, app, cliente_id: int, al_cerrar=None):
        super().__init__(app, "Enviar saldo por WhatsApp")
        self.app = app
        self._al_cerrar = al_cerrar
        self._invalido = False
        cli = app.db.cliente(cliente_id)
        if cli is None:
            self._invalido = True
            toast(app, "El cliente ya no existe", "error")
            self.after(0, self.destroy)
            return

        movs = app.db.cliente_movimientos(cliente_id, limite=6)
        cfg = _config_pdf(app.db)

        label(self, f"WhatsApp — {cli['nombre']}", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 4)
        )
        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(0, 12))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=16, pady=14)

        label(cuerpo, "Teléfono del cliente:", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.telefono = entry(
            cuerpo, "Ej.: 341 555-0123 (vacío = elegís el contacto en WhatsApp)",
            width=470, height=34,
        )
        if cli.get("telefono"):
            self.telefono.insert(0, cli["telefono"])
        self.telefono.pack(fill="x", pady=(0, 10))
        self.telefono.bind("<Return>", lambda _e: self._enviar())
        self.telefono.bind("<KP_Enter>", lambda _e: self._enviar())

        label(cuerpo, "Mensaje (podés editarlo):", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.mensaje = ctk.CTkTextbox(
            cuerpo, width=470, height=190,
            fg_color=T.BG, text_color=T.TEXT,
            border_color=T.BORDER, border_width=1,
            corner_radius=8, font=T.font(12),
        )
        self.mensaje.pack(fill="both", expand=True)
        self.mensaje.insert("1.0", resumen_saldo_whatsapp(cli, movs, cfg))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "💬 Abrir WhatsApp", self._enviar, width=148).pack(side="left")
        button(pie, "📋 Copiar texto", self._copiar, "ghost", width=120).pack(
            side="left", padx=(8, 0)
        )
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")

    def al_mostrar(self):
        if self._invalido or self._modal_cerrado:
            return
        try:
            self.focus_force()
            self.telefono.focus_set()
        except TclError:
            pass

    def _texto(self) -> str:
        return self.mensaje.get("1.0", "end-1c").strip()

    def _enviar(self):
        msg = self._texto()
        if not msg:
            toast(self, "El mensaje no puede estar vacío", "error")
            return
        if abrir_whatsapp(self.telefono.get().strip(), msg):
            toast(self.app, "Abriendo WhatsApp…")
            self.destroy()
        else:
            toast(self, "No se pudo abrir WhatsApp", "error")

    def _copiar(self):
        msg = self._texto()
        if not msg:
            toast(self, "No hay texto para copiar", "error")
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(msg)
            self.update_idletasks()
            toast(self, "Mensaje copiado al portapapeles")
        except TclError as err:
            toast(self, f"No se pudo copiar: {err}", "error")

    def destroy(self):
        if self._modal_cerrado:
            return
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        _restaurar_grab(cb)


class ClienteDetalleDialog(Modal):
    """Estado de cuenta corriente completo de un cliente con cobro, WhatsApp y recibo PDF."""

    def __init__(self, app, cliente_id: int, al_cambiar=None):
        super().__init__(app, "Cuenta corriente del cliente")
        self.app = app
        self.cliente_id = cliente_id
        self._al_cambiar = al_cambiar
        self._movs: list[dict] = []
        self._invalido = False

        if app.db.cliente(cliente_id) is None:
            self._invalido = True
            toast(app, "El cliente ya no existe", "error")
            self.after(0, self.destroy)
            return

        self.cab = ctk.CTkFrame(self, fg_color="transparent")
        self.cab.pack(fill="x", padx=20, pady=(16, 4))
        self.lbl_nombre = label(self.cab, "", size=18, bold=True)
        self.lbl_nombre.pack(side="left")
        self.lbl_estado = label(self.cab, "", size=12, bold=True)
        self.lbl_estado.pack(side="right")

        self.lbl_datos = label(self, "", size=12, muted=True, wraplength=780)
        self.lbl_datos.pack(anchor="w", padx=20, pady=(0, 8))

        kpis = ctk.CTkFrame(self, fg_color="transparent")
        kpis.pack(fill="x", padx=20, pady=(0, 10))
        for col in range(3):
            kpis.grid_columnconfigure(col, weight=1, uniform="clicard")

        def kpi(col, titulo):
            bx = card(kpis, fg_color=T.CARD, corner_radius=10)
            bx.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 4, 0 if col == 2 else 4))
            label(bx, titulo, size=11, muted=True).pack(anchor="w", padx=12, pady=(8, 0))
            v = label(bx, "—", size=17, bold=True)
            v.pack(anchor="w", padx=12, pady=(2, 8))
            return v

        self.lbl_saldo = kpi(0, "Saldo adeudado")
        self.lbl_limite = kpi(1, "Límite de crédito")
        self.lbl_disp = kpi(2, "Disponible")

        label(self, "Movimientos de cuenta corriente", size=12, bold=True, muted=True).pack(
            anchor="w", padx=20, pady=(0, 4)
        )
        self.tabla = Tabla(self, COLUMNAS_MOV_CLI, alto=9)
        self.tabla.pack(fill="both", expand=True, padx=20, pady=(0, 10))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        self.btn_cobrar = button(pie, "💵 Registrar cobro", self._cobrar, width=152)
        self.btn_cobrar.pack(side="left", padx=(0, 8))
        button(pie, "💬 WhatsApp saldo", self._whatsapp, "ghost", width=140).pack(
            side="left", padx=(0, 8)
        )
        button(pie, "📄 Recibo PDF", self._recibo_seleccionado, "ghost", width=120).pack(
            side="left", padx=(0, 8)
        )
        button(pie, "Editar ficha", self._editar, "ghost", width=106).pack(side="left")
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")

        self._cargar()

    def _cargar(self):
        if self._invalido or self._modal_cerrado:
            return
        db = self.app.db
        cli = db.cliente(self.cliente_id)
        if cli is None:
            self.destroy()
            return
        simbolo = db.ajuste("moneda") or "$"
        decimales = int(db.ajuste("decimales") or 0)
        self.lbl_nombre.configure(text=cli["nombre"])
        activo = bool(cli.get("activo", 1))
        self.lbl_estado.configure(
            text="ACTIVO" if activo else "INACTIVO",
            text_color=T.ESTADOS["ok"][2] if activo else T.MUTED,
        )
        det = []
        if cli.get("telefono"):
            det.append(f"Tel: {cli['telefono']}")
        if cli.get("documento"):
            det.append(f"DNI/CUIT: {cli['documento']}")
        if cli.get("direccion"):
            det.append(cli["direccion"])
        if cli.get("nota"):
            det.append(f"Nota: {cli['nota']}")
        self.lbl_datos.configure(text="  ·  ".join(det) if det else "Sin datos adicionales cargados.")

        saldo = float(cli.get("saldo") or 0)
        self.lbl_saldo.configure(
            text=formato_moneda(saldo, simbolo, decimales),
            text_color=T.ESTADOS["sin"][2] if saldo > 0 else T.ESTADOS["ok"][2],
        )
        if cli.get("limite") is None:
            self.lbl_limite.configure(text="Sin límite")
            self.lbl_disp.configure(text="Ilimitado")
        else:
            lim = float(cli["limite"])
            disp = max(0.0, lim - saldo)
            self.lbl_limite.configure(text=formato_moneda(lim, simbolo, decimales))
            self.lbl_disp.configure(text=formato_moneda(disp, simbolo, decimales))

        self.btn_cobrar.configure(state="normal" if saldo > 0 else "disabled")

        self._movs = db.cliente_movimientos(self.cliente_id)
        self.tabla.cargar([
            (
                f"#{m['id']}",
                _fmt_fecha(m["fecha"]),
                TIPOS_MOV_CLI.get(m["tipo"], m["tipo"]),
                f"#{m['venta_id']}" if m.get("venta_id") else "—",
                m.get("medio_pago") or "—",
                formato_moneda(m["monto"], simbolo, decimales),
                formato_moneda(m["saldo_ant"], simbolo, decimales),
                formato_moneda(m["saldo_nvo"], simbolo, decimales),
                recortar(m.get("nota") or "—", 24),
            )
            for m in self._movs
        ])

    def _refrescar_todo(self):
        self._cargar()
        if callable(self._al_cambiar):
            self._al_cambiar()

    def _cobrar(self):
        CobroClienteDialog(
            self.app,
            self.cliente_id,
            al_cobrar=self._refrescar_todo,
            al_cerrar=lambda: _recuperar_grab(self),
        )

    def _whatsapp(self):
        WhatsAppSaldoDialog(
            self.app,
            self.cliente_id,
            al_cerrar=lambda: _recuperar_grab(self),
        )

    def _editar(self):
        ClienteDialog(
            self.app,
            cliente_id=self.cliente_id,
            al_guardar=lambda _cid: self._refrescar_todo(),
            al_cerrar=lambda: _recuperar_grab(self),
        )

    def _recibo_seleccionado(self):
        sel = self.tabla.tree.selection()
        if not sel:
            toast(self, "Seleccioná un movimiento de tipo «Pago» para imprimir su recibo", "error")
            return
        idx = self.tabla.tree.index(sel[0])
        if not (0 <= idx < len(self._movs)):
            return
        mov = self._movs[idx]
        if mov["tipo"] != "pago":
            toast(self, "Solo los movimientos de tipo «Pago» generan recibo PDF", "warn")
            return
        detalle = self.app.db.cliente_movimiento_detalle(mov["id"])
        if detalle is not None:
            _abrir_recibo_pdf(self.app, detalle, destino_toast=self)


class ClientesPage(ctk.CTkFrame):
    """Sección principal de Clientes y Cuenta Corriente."""

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._lista: list[dict] = []
        self._espera = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        cab = ctk.CTkFrame(self, fg_color="transparent")
        cab.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        label(cab, "Clientes y Cuenta Corriente", size=24, bold=True).pack(side="left")
        button(cab, "＋ Nuevo cliente", self._nuevo, width=152).pack(side="right")

        kpis = ctk.CTkFrame(self, fg_color="transparent")
        kpis.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        for col in range(3):
            kpis.grid_columnconfigure(col, weight=1, uniform="kpicli")

        def kpi(col, titulo):
            bx = card(kpis, fg_color=T.CARD, corner_radius=10)
            bx.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 4, 0 if col == 2 else 4))
            label(bx, titulo, size=11, muted=True).pack(anchor="w", padx=14, pady=(10, 0))
            v = label(bx, "—", size=20, bold=True)
            v.pack(anchor="w", padx=14, pady=(2, 10))
            return v

        self.kpi_total = kpi(0, "Clientes registrados")
        self.kpi_deudores = kpi(1, "Con saldo adeudado")
        self.kpi_deuda = kpi(2, "Total por cobrar")

        self.busqueda = entry(self, "Buscar por nombre, teléfono o DNI/CUIT...")
        self.busqueda.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        self.busqueda.bind("<KeyRelease>", self._programar_filtro)

        barra = ctk.CTkFrame(self, fg_color="transparent")
        barra.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        self.filtro = segmented(
            barra, ["Todos", "Con saldo", "Sin saldo", "Inactivos"], lambda _v: self._filtrar()
        )
        self.filtro.set("Todos")
        self.filtro.pack(side="left")

        button(barra, "Eliminar", self._eliminar, "danger", width=86).pack(side="right")
        button(barra, "Editar", self._editar, "ghost", width=78).pack(side="right", padx=(6, 6))
        button(barra, "Ver cuenta", self._ver_detalle, "ghost", width=102).pack(side="right")
        button(barra, "💬 WhatsApp", self._whatsapp, "ghost", width=108).pack(side="right", padx=(6, 6))
        button(barra, "💵 Cobrar", self._cobrar, "primary", width=98).pack(side="right")

        self.tabla = Tabla(self, COLUMNAS_CLIENTES, alto=12)
        self.tabla.grid(row=4, column=0, sticky="nsew")
        self.tabla.tree.bind("<Double-1>", lambda _e: self._ver_detalle())

    def _programar_filtro(self, _e=None):
        if self._espera is not None:
            try:
                self.after_cancel(self._espera)
            except TclError:
                pass
        self._espera = self.after(150, self._filtrar)

    def _seleccionado(self) -> dict | None:
        sel = self.tabla.tree.selection()
        if not sel:
            toast(self.app, "Seleccioná un cliente de la lista", "error")
            return None
        idx = self.tabla.tree.index(sel[0])
        if 0 <= idx < len(self._lista):
            return self._lista[idx]
        return None

    def _nuevo(self):
        ClienteDialog(self.app, al_guardar=lambda _cid: self.refresh())

    def _editar(self):
        cli = self._seleccionado()
        if cli is not None:
            ClienteDialog(self.app, cliente_id=cli["id"], al_guardar=lambda _cid: self.refresh())

    def _ver_detalle(self):
        cli = self._seleccionado()
        if cli is not None:
            ClienteDetalleDialog(self.app, cli["id"], al_cambiar=self.refresh)

    def _cobrar(self):
        cli = self._seleccionado()
        if cli is not None:
            CobroClienteDialog(self.app, cli["id"], al_cobrar=self.refresh)

    def _whatsapp(self):
        cli = self._seleccionado()
        if cli is not None:
            WhatsAppSaldoDialog(self.app, cli["id"])

    def _eliminar(self):
        cli = self._seleccionado()
        if cli is None:
            return
        if not confirm(
            self.app,
            "Eliminar cliente",
            f"¿Eliminar la ficha de «{cli['nombre']}»?\n"
            "También se borrará su historial de cuenta corriente (solo si tiene saldo $ 0).",
            "Eliminar",
            True,
        ):
            return
        try:
            self.app.db.eliminar_cliente(cli["id"])
        except ValueError as err:
            toast(self.app, str(err), "error")
            return
        self.refresh()
        toast(self.app, f"Cliente eliminado: {cli['nombre']}")

    def _filtrar(self):
        self._espera = None
        if not self.winfo_exists():
            return
        db = self.app.db
        simbolo = db.ajuste("moneda") or "$"
        decimales = int(db.ajuste("decimales") or 0)
        tokens = normalizar(self.busqueda.get()).split()
        f_est = self.filtro.get()

        todos = db.clientes()
        filtrados = []
        for c in todos:
            activo = bool(c.get("activo", 1))
            saldo = float(c.get("saldo") or 0)
            if f_est == "Con saldo" and saldo <= 0:
                continue
            if f_est == "Sin saldo" and (saldo > 0 or not activo):
                continue
            if f_est == "Inactivos" and activo:
                continue
            blob = normalizar(f"{c['nombre']} {c['telefono']} {c['documento']} {c['direccion']}")
            if all(t in blob for t in tokens):
                filtrados.append(c)

        self._lista = filtrados
        self.tabla.cargar([
            (
                c["nombre"],
                c.get("telefono") or "—",
                c.get("documento") or "—",
                "Sin límite" if c.get("limite") is None else formato_moneda(c["limite"], simbolo, decimales),
                formato_moneda(c["saldo"], simbolo, decimales),
                "Activo" if c.get("activo", 1) else "Inactivo",
            )
            for c in filtrados
        ])

    def refresh(self):
        db = self.app.db
        simbolo = db.ajuste("moneda") or "$"
        decimales = int(db.ajuste("decimales") or 0)
        res = db.resumen_clientes()
        self.kpi_total.configure(text=f"{res['total']} ({res['activos']} act.)")
        self.kpi_deudores.configure(text=str(res["con_saldo"]))
        self.kpi_deuda.configure(
            text=formato_moneda(res["deuda_total"], simbolo, decimales),
            text_color=T.ESTADOS["sin"][2] if res["deuda_total"] > 0 else T.ESTADOS["ok"][2],
        )
        self._filtrar()

    def destroy(self):
        if self._espera is not None:
            try:
                self.after_cancel(self._espera)
            except TclError:
                pass
            self._espera = None
        super().destroy()