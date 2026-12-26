"""Ventanas para generar tickets/comprobantes PDF, emisión ARCA, envío por WhatsApp, etiquetas y carteles."""
import re
import threading
from datetime import datetime
from pathlib import Path
from tkinter import TclError, filedialog

import customtkinter as ctk

from pdf_gen import (
    PRESETS_CARTELES,
    PRESETS_ETIQUETAS,
    abrir_archivo,
    carpeta_documentos,
    generar_carteles_pdf,
    generar_etiquetas_pdf,
    generar_ticket_pdf,
)
from ui import theme as T
from ui.widgets import (
    Modal, button, card, entry, label, option_menu, segmented, toast,
)
from utils import (
    abrir_whatsapp,
    formatear_numero_comprobante,
    formato_moneda,
    mostrar_archivo_en_carpeta,
    normalizar,
    normalizar_punto_venta,
    parse_entero,
    recortar,
    registrar_error,
    resumen_venta_whatsapp,
)

try:
    import arca_client
except Exception:
    arca_client = None

FORMATOS_TICKET = {
    "Ticket 58 mm": "58mm",
    "Ticket 80 mm": "80mm",
    "Comprobante A4": "a4",
}
INV_FORMATOS = {v: k for k, v in FORMATOS_TICKET.items()}

CODIGOS_ETIQUETA = {
    "Code 128": "code128",
    "QR": "qr",
    "Solo texto": "texto",
}

ARCA_TIPOS_UI = {
    "Factura C (Monotributo)": 11,
    "Factura B (Resp. Inscripto)": 6,
    "Factura A (Resp. Inscripto)": 1,
}
INV_ARCA_TIPOS = {1: "Factura A", 6: "Factura B", 11: "Factura C"}

ARCA_DOCS_UI = {
    "Consumidor Final (sin doc.)": 99,
    "DNI": 96,
    "CUIT": 80,
}

MAX_FILAS_SELECTOR = 120


def _config_pdf(db) -> dict:
    if hasattr(db, "config_arca"):
        return db.config_arca()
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


def _moneda_y_decimales(db) -> tuple[str, int]:
    simbolo = db.ajuste("moneda") or "$"
    try:
        decimales = max(0, int(db.ajuste("decimales") or 0))
    except (TypeError, ValueError):
        decimales = 0
    return simbolo, decimales


def _fmt_vto_cae(yyyymmdd: str) -> str:
    s = str(yyyymmdd or "").strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[6:8]}/{s[4:6]}/{s[0:4]}"
    return s


def _resumen_fiscal_venta(venta: dict, cfg: dict) -> tuple[str, str, bool]:
    """Devuelve (titulo_y_nro, subtitulo_fiscal, es_fiscal)."""
    cae = str(venta.get("arca_cae") or "").strip()
    if cae:
        tipo = int(venta.get("arca_tipo_cbte") or 11)
        tit = INV_ARCA_TIPOS.get(tipo, f"Factura ({tipo})")
        pv = int(venta.get("arca_pto_vta") or 1)
        nro = int(venta.get("arca_nro_cbte") or venta.get("id") or 1)
        nro_f = formatear_numero_comprobante(nro, pv)
        vto = _fmt_vto_cae(venta.get("arca_vto") or "")
        ent = " · HOMOLOGACIÓN" if venta.get("arca_entorno") == "homo" else ""
        return f"{tit} N° {nro_f}", f"ARCA CAE: {cae} · Vto.: {vto}{ent}", True
    nro_int = formatear_numero_comprobante(venta["id"], cfg.get("punto_venta", "0001"))
    return f"Comprobante interno N° {nro_int}", "", False


def _asegurar_pdf(ruta_str: str) -> Path:
    destino = Path(ruta_str)
    if not destino.suffix:
        destino = destino.with_suffix(".pdf")
    return destino


def _recuperar_grab(win):
    if getattr(win, "_cerrado", False):
        return
    try:
        if win.winfo_exists():
            win.lift()
            win.grab_set()
    except TclError:
        pass


def _restaurar_grab(cb):
    if cb:
        try:
            cb()
        except Exception:
            pass


def _abrir_pdf_seguro(destino_toast, ruta: Path, mensaje_ok: str):
    try:
        abrir_archivo(ruta)
    except Exception as err:
        toast(
            destino_toast,
            f"PDF creado ({ruta.name}), pero no se pudo abrir automáticamente: {err}",
            "warn",
        )
        return
    toast(destino_toast, mensaje_ok)


class EmitirARCADialog(Modal):
    """Solicita autorización electrónica (CAE) en ARCA/WSFEv1 para una venta registrada."""

    def __init__(self, app, venta_id: int, al_emitir=None, al_cerrar=None):
        super().__init__(app, f"Facturación electrónica ARCA — Venta #{venta_id}")
        self.app = app
        self.venta_id = int(venta_id)
        self._al_emitir = al_emitir
        self._al_cerrar = al_cerrar
        self._invalido = False
        self._enviando = False

        db = app.db
        self.venta = db.venta_detalle(self.venta_id)
        if self.venta is None:
            self._invalido = True
            toast(app, f"La venta #{self.venta_id} ya no existe", "error")
            self.after(0, self.destroy)
            return
        if self.venta.get("anulada"):
            self._invalido = True
            toast(app, "No se puede facturar en ARCA una venta anulada", "error")
            self.after(0, self.destroy)
            return

        self.cfg = _config_pdf(db)
        simbolo, decimales = _moneda_y_decimales(db)
        total_txt = formato_moneda(self.venta.get("total", 0), simbolo, decimales)

        label(self, f"Facturación electrónica ARCA — Venta #{self.venta_id}", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 2)
        )
        label(
            self,
            f"Total: {total_txt}  ·  {self.venta.get('medio_pago', '')}",
            size=13, muted=True,
        ).pack(anchor="w", padx=20, pady=(0, 8))

        ya_cae = str(self.venta.get("arca_cae") or "").strip()
        if ya_cae:
            tit_f, sub_f, _ = _resumen_fiscal_venta(self.venta, self.cfg)
            caja_ok = card(self, fg_color=T.CARD, corner_radius=10)
            caja_ok.pack(fill="x", padx=20, pady=(4, 12))
            label(caja_ok, f"✓ Esta venta ya fue autorizada: {tit_f}", size=14, bold=True,
                  text_color=T.ESTADOS["ok"][2]).pack(anchor="w", padx=16, pady=(14, 4))
            label(caja_ok, sub_f, size=12, muted=True).pack(anchor="w", padx=16, pady=(0, 14))
            pie_ok = ctk.CTkFrame(self, fg_color="transparent")
            pie_ok.pack(fill="x", padx=20, pady=(0, 16))
            button(pie_ok, "📄 Abrir Ticket / PDF fiscal", self._abrir_ticket_existente, width=200).pack(
                side="left"
            )
            button(pie_ok, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")
            return

        entorno = "prod" if str(self.cfg.get("arca_entorno") or "homo") == "prod" else "homo"
        pv_num = int(re.sub(r"\D+", "", str(self.cfg.get("arca_pto_vta") or "1")) or 1)
        if entorno == "prod":
            badge_txt = f"ENTORNO: PRODUCCIÓN (COMPROBANTE FISCAL REAL) · Pto. Vta. {pv_num:04d}"
            badge_col = T.ESTADOS["ok"][2]
        else:
            badge_txt = f"ENTORNO: HOMOLOGACIÓN (PRUEBAS — SIN VALIDEZ FISCAL) · Pto. Vta. {pv_num:04d}"
            badge_col = T.ACCENT
        label(self, badge_txt, size=12, bold=True, text_color=badge_col).pack(
            anchor="w", padx=20, pady=(0, 10)
        )

        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(0, 10))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=16, pady=14)
        cuerpo.grid_columnconfigure(1, weight=1)

        label(cuerpo, "Tipo de comprobante:", size=12, muted=True).grid(
            row=0, column=0, sticky="w", padx=(0, 12), pady=5
        )
        self.tipo_cbte = option_menu(
            cuerpo, list(ARCA_TIPOS_UI), lambda _v: self._al_cambiar_tipo(), width=260
        )
        cond = str(self.cfg.get("arca_condicion_iva") or "monotributo").lower()
        self.tipo_cbte.set(
            "Factura C (Monotributo)" if cond == "monotributo" else "Factura B (Resp. Inscripto)"
        )
        self.tipo_cbte.grid(row=0, column=1, sticky="ew", pady=5)

        label(cuerpo, "Documento receptor:", size=12, muted=True).grid(
            row=1, column=0, sticky="w", padx=(0, 12), pady=5
        )
        self.doc_tipo = option_menu(
            cuerpo, list(ARCA_DOCS_UI), lambda _v: self._al_cambiar_doc(), width=260
        )
        self.doc_tipo.set("Consumidor Final (sin doc.)")
        self.doc_tipo.grid(row=1, column=1, sticky="ew", pady=5)

        label(cuerpo, "Número (DNI / CUIT):", size=12, muted=True).grid(
            row=2, column=0, sticky="w", padx=(0, 12), pady=5
        )
        self.doc_nro = entry(cuerpo, "Solo números (ej.: 20123456789)", width=260, height=34)
        self.doc_nro.grid(row=2, column=1, sticky="ew", pady=5)
        self.doc_nro.bind("<Return>", lambda _e: self._solicitar_cae())
        self.doc_nro.bind("<KP_Enter>", lambda _e: self._solicitar_cae())

        # Precargar documento si la venta está asociada a un cliente con DNI/CUIT
        cid = self.venta.get("cliente_id")
        if cid:
            cli = db.cliente(int(cid))
            doc_cli = re.sub(r"\D+", "", str((cli or {}).get("documento") or ""))
            if len(doc_cli) == 11:
                self.doc_tipo.set("CUIT")
                self.doc_nro.insert(0, doc_cli)
            elif 7 <= len(doc_cli) <= 8:
                self.doc_tipo.set("DNI")
                self.doc_nro.insert(0, doc_cli)

        self.abrir_pdf = ctk.CTkCheckBox(
            cuerpo,
            text="Generar y abrir PDF fiscal (con QR y CAE) al autorizar",
            font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT,
        )
        self.abrir_pdf.select()
        self.abrir_pdf.grid(row=3, column=0, columnspan=2, sticky="w", pady=(10, 2))

        self.lbl_estado = label(
            self,
            "Si cerrás esta ventana sin emitir, la venta queda guardada como comprobante interno.",
            size=12, muted=True, wraplength=480, justify="left",
        )
        self.lbl_estado.pack(anchor="w", padx=20, pady=(0, 12))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        self.btn_emitir = button(pie, "⚡ Solicitar CAE en ARCA", self._solicitar_cae, width=196)
        self.btn_emitir.pack(side="left")
        self.btn_cancelar = button(pie, "Dejar interno  (Esc)", self.destroy, "ghost")
        self.btn_cancelar.pack(side="right")

        self._al_cambiar_doc()

    def _abrir_ticket_existente(self):
        vid = self.venta_id
        self.destroy()
        TicketDialog(self.app, vid)

    def _al_cambiar_tipo(self):
        if ARCA_TIPOS_UI.get(self.tipo_cbte.get()) == 1:
            self.doc_tipo.set("CUIT")
            self._al_cambiar_doc()

    def _al_cambiar_doc(self):
        es_cf = ARCA_DOCS_UI.get(self.doc_tipo.get(), 99) == 99
        if es_cf:
            self.doc_nro.delete(0, "end")
            self.doc_nro.configure(state="disabled")
        else:
            self.doc_nro.configure(state="normal")
            try:
                self.doc_nro.focus_set()
            except TclError:
                pass

    def _solicitar_cae(self):
        if self._enviando or self._invalido or self.venta is None:
            return
        if arca_client is None:
            toast(self, "No se encontró el módulo arca_client.py", "error")
            return

        tipo_cbte = ARCA_TIPOS_UI.get(self.tipo_cbte.get(), 11)
        doc_tipo = ARCA_DOCS_UI.get(self.doc_tipo.get(), 99)
        doc_nro = re.sub(r"\D+", "", self.doc_nro.get().strip()) if doc_tipo != 99 else "0"

        if tipo_cbte == 1 and (doc_tipo != 80 or len(doc_nro) != 11):
            toast(self, "Factura A requiere un CUIT válido de 11 dígitos", "error")
            return
        if doc_tipo == 80 and len(doc_nro) != 11:
            toast(self, "El CUIT del receptor debe tener 11 dígitos", "error")
            return
        if doc_tipo == 96 and not (7 <= len(doc_nro) <= 8):
            toast(self, "El DNI del receptor debe tener 7 u 8 dígitos", "error")
            return

        cuit_loc = re.sub(r"\D+", "", str(self.cfg.get("local_cuit") or ""))
        if len(cuit_loc) != 11:
            toast(self, "Configurá el CUIT de 11 dígitos del local en Ajustes", "error")
            return

        self._enviando = True
        self.btn_emitir.configure(state="disabled", text="Solicitando CAE…")
        self.btn_cancelar.configure(state="disabled")
        self.tipo_cbte.configure(state="disabled")
        self.doc_tipo.configure(state="disabled")
        self.doc_nro.configure(state="disabled")
        self.lbl_estado.configure(
            text="Conectando con WSAA / WSFEv1 de ARCA. No cierres esta ventana…",
            text_color=T.MUTED,
        )

        venta_copia = dict(self.venta)
        cfg_copia = dict(self.cfg)

        def _worker():
            try:
                res = arca_client.emitir_comprobante(
                    venta_copia,
                    cfg_copia,
                    tipo_cbte=tipo_cbte,
                    doc_tipo=doc_tipo,
                    doc_nro=doc_nro,
                )
                self.app.after(0, lambda r=res: self._al_autorizar(r))
            except Exception as err:
                msg = str(err)
                self.app.after(0, lambda m=msg: self._al_fallar(m))

        threading.Thread(target=_worker, daemon=True).start()

    def _al_autorizar(self, resultado: dict):
        self._enviando = False
        try:
            venta_act = self.app.db.guardar_datos_arca_venta(self.venta_id, resultado)
        except Exception as err:
            registrar_error(repr(err))
            self._al_fallar(
                f"ARCA devolvió CAE {resultado.get('arca_cae')}, pero falló el guardado local: {err}"
            )
            return

        nro_f = resultado.get("numero_formateado") or str(resultado.get("arca_nro_cbte") or "")
        cae = resultado.get("arca_cae") or ""
        abrir = bool(self.abrir_pdf.get()) if self.winfo_exists() else False
        cb_emitir = self._al_emitir
        self._al_emitir = None

        if self.winfo_exists() and not self._cerrado:
            self.destroy()

        toast(self.app, f"ARCA autorizó {nro_f} · CAE {cae}")
        if callable(cb_emitir):
            try:
                cb_emitir(venta_act)
            except Exception as err:
                registrar_error(repr(err))

        if abrir:
            fmt = self.app.db.ajuste("ticket_formato") or "80mm"
            if fmt not in INV_FORMATOS:
                fmt = "80mm"
            try:
                ruta = generar_ticket_pdf(venta_act, _config_pdf(self.app.db), formato=fmt)
                _abrir_pdf_seguro(self.app, ruta, f"PDF fiscal listo: {ruta.name}")
            except Exception as err:
                registrar_error(repr(err))
                toast(self.app, f"CAE guardado, pero no se pudo abrir el PDF: {err}", "warn")

    def _al_fallar(self, mensaje: str):
        self._enviando = False
        if not self.winfo_exists() or self._cerrado:
            toast(self.app, f"ARCA: {mensaje}", "error")
            return
        self.btn_emitir.configure(state="normal", text="⚡ Reintentar en ARCA")
        self.btn_cancelar.configure(state="normal")
        self.tipo_cbte.configure(state="normal")
        self.doc_tipo.configure(state="normal")
        self._al_cambiar_doc()
        self.lbl_estado.configure(
            text=f"✗ {mensaje}",
            text_color=T.ESTADOS["sin"][2],
        )
        toast(self, "ARCA no autorizó el comprobante", "error")

    def destroy(self):
        if self._enviando:
            toast(self, "Esperá a que ARCA responda antes de cerrar", "warn")
            return
        if self._cerrado:
            return
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        _restaurar_grab(cb)


class DatosComprobanteDialog(Modal):
    """Configuración rápida del encabezado, logo, punto de venta y pie de comprobantes."""

    def __init__(self, app, al_guardar=None, al_cerrar=None):
        super().__init__(app, "Datos del local para comprobantes")
        self.app = app
        self._al_guardar = al_guardar
        self._al_cerrar = al_cerrar
        db = app.db

        label(self, "Datos del comprobante", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 10)
        )
        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(0, 12))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=16, pady=14)
        cuerpo.grid_columnconfigure(1, weight=1)

        def campo(fila, etiqueta, valor, placeholder="", ancho=340):
            label(cuerpo, etiqueta, size=12, muted=True).grid(
                row=fila, column=0, sticky="w", padx=(0, 12), pady=5
            )
            e = entry(cuerpo, placeholder, width=ancho, height=34)
            e.grid(row=fila, column=1, sticky="ew" if ancho >= 200 else "w", pady=5)
            if valor:
                e.insert(0, valor)
            return e

        self.nombre = campo(0, "Nombre del local", db.ajuste("nombre_local"), "Mi Local")
        self.direccion = campo(1, "Dirección", db.ajuste("local_direccion"), "Ej.: Av. San Martín 1234")
        self.telefono = campo(2, "Teléfono / WhatsApp", db.ajuste("local_telefono"), "Ej.: 341 555-0123")
        self.cuit = campo(3, "CUIT / ID fiscal", db.ajuste("local_cuit"), "Opcional")
        self.punto_venta = campo(4, "Punto de venta", db.ajuste("punto_venta") or "0001", "0001", ancho=100)

        label(cuerpo, "Logo del local", size=12, muted=True).grid(
            row=5, column=0, sticky="w", padx=(0, 12), pady=5
        )
        fila_logo = ctk.CTkFrame(cuerpo, fg_color="transparent")
        fila_logo.grid(row=5, column=1, sticky="ew", pady=5)
        fila_logo.grid_columnconfigure(0, weight=1)
        self.logo = entry(fila_logo, "Opcional (.png / .jpg)", width=180, height=34)
        self.logo.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        if db.ajuste("local_logo"):
            self.logo.insert(0, db.ajuste("local_logo"))
        button(fila_logo, "Elegir…", self._elegir_logo, "ghost", width=76, height=34).grid(
            row=0, column=1, padx=(0, 4)
        )
        button(fila_logo, "Quitar", self._quitar_logo, "ghost", width=64, height=34).grid(
            row=0, column=2
        )

        self.pie = campo(6, "Mensaje al pie", db.ajuste("ticket_pie"), "¡Gracias por su compra!")

        label(cuerpo, "Formato por defecto", size=12, muted=True).grid(
            row=7, column=0, sticky="w", padx=(0, 12), pady=(8, 4)
        )
        self.formato = segmented(cuerpo, list(FORMATOS_TICKET), lambda _v: None, width=340)
        actual_fmt = INV_FORMATOS.get(db.ajuste("ticket_formato"), "Ticket 80 mm")
        self.formato.set(actual_fmt)
        self.formato.grid(row=7, column=1, sticky="w", pady=(8, 4))

        pie_btns = ctk.CTkFrame(self, fg_color="transparent")
        pie_btns.pack(fill="x", padx=20, pady=(0, 16))
        button(pie_btns, "Cancelar  (Esc)", self.destroy, "ghost").pack(side="right")
        button(pie_btns, "Guardar datos", self._guardar).pack(side="right", padx=(0, 8))

    def al_mostrar(self):
        try:
            self.focus_force()
            self.nombre.focus_set()
            self.nombre.select_range(0, "end")
            self.nombre.icursor("end")
        except TclError:
            pass

    def _elegir_logo(self):
        elegido = filedialog.askopenfilename(
            parent=self,
            title="Seleccionar logo del local",
            filetypes=[
                ("Imágenes", "*.png *.jpg *.jpeg *.webp *.bmp"),
                ("Todos los archivos", "*.*"),
            ],
        )
        _recuperar_grab(self)
        if not elegido:
            return
        self.logo.delete(0, "end")
        self.logo.insert(0, elegido)

    def _quitar_logo(self):
        self.logo.delete(0, "end")

    def _guardar(self):
        nombre = self.nombre.get().strip() or "Mi Local"
        fmt = FORMATOS_TICKET.get(self.formato.get(), "80mm")
        try:
            pv = normalizar_punto_venta(self.punto_venta.get())
        except ValueError as err:
            toast(self, str(err), "error")
            self.punto_venta.focus_set()
            return
        logo_ruta = self.logo.get().strip()
        if logo_ruta and not Path(logo_ruta).expanduser().is_file():
            toast(self, "El archivo de logo seleccionado no existe", "error")
            return
        try:
            self.app.db.guardar_ajustes(
                nombre_local=nombre,
                local_direccion=self.direccion.get().strip(),
                local_telefono=self.telefono.get().strip(),
                local_cuit=self.cuit.get().strip(),
                local_logo=logo_ruta,
                punto_venta=pv,
                ticket_pie=self.pie.get().strip(),
                ticket_formato=fmt,
            )
        except Exception as err:
            registrar_error(repr(err))
            toast(self, f"No se pudieron guardar los datos: {err}", "error")
            return
        if callable(getattr(self.app, "actualizar_nombre", None)):
            self.app.actualizar_nombre()
        toast(self.app, "Datos del comprobante guardados")
        if callable(self._al_guardar):
            self._al_guardar()
        self.destroy()

    def destroy(self):
        if self._cerrado:
            return
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        _restaurar_grab(cb)


class WhatsAppVentaDialog(Modal):
    """Envía el resumen de una venta por WhatsApp (wa.me) o genera el PDF en carpeta."""

    def __init__(self, app, venta_id: int, al_cerrar=None):
        super().__init__(app, f"Enviar por WhatsApp — Venta #{venta_id}")
        self.app = app
        self.venta_id = venta_id
        self._al_cerrar = al_cerrar
        self._invalido = False
        self.venta = app.db.venta_detalle(venta_id)
        if self.venta is None:
            self._invalido = True
            toast(app, f"La venta #{venta_id} ya no existe", "error")
            self.after(0, self.destroy)
            return

        db = app.db
        cfg = _config_pdf(db)
        tit_comp, sub_fiscal, es_fiscal = _resumen_fiscal_venta(self.venta, cfg)
        simbolo, decimales = _moneda_y_decimales(db)
        total_txt = formato_moneda(self.venta.get("total", 0), simbolo, decimales)
        estado_txt = " · ANULADA" if self.venta.get("anulada") else ""

        label(self, f"WhatsApp — {tit_comp}", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 2)
        )
        label(
            self,
            f"Total: {total_txt}  ·  {self.venta.get('medio_pago', '')}{estado_txt}",
            size=13, muted=True,
        ).pack(anchor="w", padx=20, pady=(0, 12))

        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(0, 12))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=16, pady=14)

        label(cuerpo, "Teléfono del cliente (opcional):", size=12, muted=True).pack(
            anchor="w", pady=(0, 4)
        )
        self.telefono = entry(
            cuerpo,
            "Ej.: 341 555-0123 (vacío = elegís el contacto al abrir WhatsApp)",
            width=490, height=34,
        )
        self.telefono.pack(fill="x", pady=(0, 10))
        self.telefono.bind("<Return>", lambda _e: self._enviar())
        self.telefono.bind("<KP_Enter>", lambda _e: self._enviar())

        label(cuerpo, "Mensaje (podés editarlo antes de enviar):", size=12, muted=True).pack(
            anchor="w", pady=(0, 4)
        )
        self.mensaje = ctk.CTkTextbox(
            cuerpo,
            width=490,
            height=180,
            fg_color=T.BG,
            text_color=T.TEXT,
            border_color=T.BORDER,
            border_width=1,
            corner_radius=8,
            font=T.font(12),
        )
        self.mensaje.pack(fill="both", expand=True)
        texto_inicial = resumen_venta_whatsapp(self.venta, cfg)
        if es_fiscal:
            texto_inicial += f"\n\n{tit_comp}\n{sub_fiscal}"
        self.mensaje.insert("1.0", texto_inicial)

        label(
            cuerpo,
            "Tip: si querés adjuntar el PDF en el chat, usá «PDF carpeta» y arrastralo a WhatsApp.",
            size=11, muted=True, wraplength=480, justify="left",
        ).pack(anchor="w", pady=(8, 0))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "💬 Abrir WhatsApp", self._enviar, width=142).pack(side="left")
        button(pie, "📋 Copiar", self._copiar, "ghost", width=98).pack(
            side="left", padx=(8, 0)
        )
        button(pie, "📁 PDF carpeta", self._pdf_en_carpeta, "ghost", width=116).pack(
            side="left", padx=(8, 0)
        )
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost", width=98).pack(
            side="right", padx=(8, 0)
        )

    def al_mostrar(self):
        if self._invalido or self._cerrado:
            return
        try:
            self.focus_force()
            self.telefono.focus_set()
        except TclError:
            pass

    def _texto_actual(self) -> str:
        return self.mensaje.get("1.0", "end-1c").strip()

    def _enviar(self):
        if self.venta is None:
            return
        tel = self.telefono.get().strip()
        msg = self._texto_actual()
        if not msg:
            toast(self, "El mensaje no puede estar vacío", "error")
            return
        if abrir_whatsapp(tel, msg):
            toast(self.app, "Abriendo WhatsApp…")
            self.destroy()
        else:
            toast(self, "No se pudo abrir el navegador para WhatsApp", "error")

    def _copiar(self):
        msg = self._texto_actual()
        if not msg:
            toast(self, "No hay texto para copiar", "error")
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(msg)
            self.update_idletasks()
            toast(self, "Resumen copiado al portapapeles")
        except TclError as err:
            toast(self, f"No se pudo copiar: {err}", "error")

    def _pdf_en_carpeta(self):
        if self.venta is None:
            return
        fmt = self.app.db.ajuste("ticket_formato") or "80mm"
        if fmt not in INV_FORMATOS:
            fmt = "80mm"
        try:
            ruta = generar_ticket_pdf(self.venta, _config_pdf(self.app.db), formato=fmt)
        except PermissionError:
            toast(
                self,
                "No se pudo escribir el PDF. Cerralo si está abierto en otro programa.",
                "error",
            )
            return
        except Exception as err:
            registrar_error(repr(err))
            toast(self, str(err), "error")
            return
        if mostrar_archivo_en_carpeta(ruta):
            toast(self, f"PDF listo y seleccionado: {ruta.name}")
        else:
            toast(self, f"PDF generado en {ruta.parent}", "warn")

    def destroy(self):
        if self._cerrado:
            return
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        _restaurar_grab(cb)


class TicketDialog(Modal):
    """Genera y abre/guarda el ticket térmico (58/80 mm) o comprobante A4 (interno o fiscal ARCA)."""

    def __init__(self, app, venta_id: int, al_cerrar=None, al_cambiar=None):
        super().__init__(app, f"Ticket PDF — Venta #{venta_id}")
        self.app = app
        self.venta_id = venta_id
        self._al_cerrar = al_cerrar
        self._al_cambiar = al_cambiar
        self._invalido = False
        self.venta = app.db.venta_detalle(venta_id)
        if self.venta is None:
            self._invalido = True
            toast(app, f"La venta #{venta_id} ya no existe", "error")
            self.after(0, self.destroy)
            return

        db = app.db
        self.lbl_titulo = label(self, "", size=18, bold=True)
        self.lbl_titulo.pack(anchor="w", padx=20, pady=(16, 2))
        self.lbl_sub = label(self, "", size=13, muted=True)
        self.lbl_sub.pack(anchor="w", padx=20, pady=(0, 2))
        self.lbl_fiscal = label(self, "", size=12, bold=True, text_color=T.ESTADOS["ok"][2])
        self.lbl_fiscal.pack(anchor="w", padx=20, pady=(0, 10))

        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(0, 12))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=16, pady=14)

        label(cuerpo, "Elegí el formato:", size=12, muted=True).pack(anchor="w", pady=(0, 6))
        self.formato = segmented(cuerpo, list(FORMATOS_TICKET), lambda _v: None, width=480)
        actual_fmt = INV_FORMATOS.get(db.ajuste("ticket_formato"), "Ticket 80 mm")
        self.formato.set(actual_fmt)
        self.formato.pack(fill="x", pady=(0, 10))

        self.recordar = ctk.CTkCheckBox(
            cuerpo, text="Usar como formato predeterminado",
            font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT,
        )
        self.recordar.pack(anchor="w", pady=(0, 10))

        fila_local = ctk.CTkFrame(cuerpo, fg_color="transparent")
        fila_local.pack(fill="x")
        self.lbl_local = label(fila_local, "", size=12, muted=True, wraplength=320, justify="left")
        self.lbl_local.pack(side="left", fill="x", expand=True)
        button(
            fila_local, "Datos del local…", self._editar_datos, "ghost", width=124, height=30
        ).pack(side="right", padx=(8, 0))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "📄 Generar y abrir", lambda: self._generar(elegir_ruta=False), width=146).pack(
            side="left"
        )
        button(pie, "💬 WhatsApp", self._abrir_whatsapp, "ghost", width=110).pack(
            side="left", padx=(8, 0)
        )
        self.btn_arca = button(
            pie, "⚡ Facturar ARCA", self._emitir_arca, "ghost", width=132
        )
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost", width=96).pack(side="right")
        button(pie, "Guardar como…", lambda: self._generar(elegir_ruta=True), "ghost", width=118).pack(
            side="right", padx=(8, 8)
        )

        self._refrescar_cabecera()
        self._refrescar_resumen_local()

    def _refrescar_cabecera(self):
        if self._invalido or self._cerrado or self.venta is None:
            return
        db = self.app.db
        cfg = _config_pdf(db)
        tit_comp, sub_fiscal, es_fiscal = _resumen_fiscal_venta(self.venta, cfg)
        simbolo, decimales = _moneda_y_decimales(db)
        total_txt = formato_moneda(self.venta.get("total", 0), simbolo, decimales)
        estado_txt = " · ANULADA" if self.venta.get("anulada") else ""
        self.lbl_titulo.configure(text=tit_comp)
        self.lbl_sub.configure(
            text=f"Total: {total_txt}  ·  {self.venta.get('medio_pago', '')}{estado_txt}"
        )
        if es_fiscal:
            self.lbl_fiscal.configure(text=f"✓ {sub_fiscal} (el PDF incluye QR fiscal)")
            self.btn_arca.pack_forget()
        else:
            self.lbl_fiscal.configure(text="")
            if (
                not self.venta.get("anulada")
                and db.ajuste("arca_activo") == "1"
                and arca_client is not None
            ):
                self.btn_arca.pack(side="left", padx=(8, 0))
            else:
                self.btn_arca.pack_forget()

    def _refrescar_resumen_local(self):
        if self._invalido or self._cerrado:
            return
        cfg = _config_pdf(self.app.db)
        partes = [cfg["nombre_local"] or "Mi Local"]
        if cfg.get("local_direccion"):
            partes.append(cfg["local_direccion"])
        if cfg.get("local_telefono"):
            partes.append(f"Tel: {cfg['local_telefono']}")
        if cfg.get("local_cuit"):
            partes.append(f"CUIT: {cfg['local_cuit']}")
        if cfg.get("local_logo"):
            partes.append("Logo activo")
        self.lbl_local.configure(text=" · ".join(partes))

    def _editar_datos(self):
        DatosComprobanteDialog(
            self.app,
            al_guardar=self._refrescar_resumen_local,
            al_cerrar=lambda: _recuperar_grab(self),
        )

    def _abrir_whatsapp(self):
        WhatsAppVentaDialog(
            self.app,
            self.venta_id,
            al_cerrar=lambda: _recuperar_grab(self),
        )

    def _emitir_arca(self):
        EmitirARCADialog(
            self.app,
            self.venta_id,
            al_emitir=self._al_emitir_arca,
            al_cerrar=lambda: _recuperar_grab(self),
        )

    def _al_emitir_arca(self, venta_actualizada: dict):
        self.venta = venta_actualizada
        self._refrescar_cabecera()
        if callable(self._al_cambiar):
            self._al_cambiar()

    def _generar(self, elegir_ruta: bool):
        if self.venta is None:
            return
        fmt = FORMATOS_TICKET.get(self.formato.get(), "80mm")
        destino: Path | None = None
        if elegir_ruta:
            pref = "factura" if self.venta.get("arca_cae") else "ticket"
            sugerido = f"{pref}_{self.venta_id:06d}_{fmt}.pdf"
            elegido = filedialog.asksaveasfilename(
                parent=self,
                title="Guardar comprobante PDF",
                initialdir=str(carpeta_documentos("tickets")),
                initialfile=sugerido,
                defaultextension=".pdf",
                filetypes=[("PDF", "*.pdf")],
            )
            if not elegido:
                _recuperar_grab(self)
                return
            destino = _asegurar_pdf(elegido)
        try:
            ruta = generar_ticket_pdf(
                self.venta, _config_pdf(self.app.db), ruta=destino, formato=fmt
            )
        except PermissionError:
            toast(
                self,
                "No se pudo escribir el PDF. Cerralo si está abierto en otro programa o elegí otro nombre.",
                "error",
            )
            _recuperar_grab(self)
            return
        except Exception as error:
            registrar_error(repr(error))
            toast(self, str(error), "error")
            _recuperar_grab(self)
            return

        if self.recordar.get():
            try:
                self.app.db.guardar_ajustes(ticket_formato=fmt)
            except Exception as err:
                registrar_error(repr(err))

        _abrir_pdf_seguro(self.app, ruta, f"PDF listo: {ruta.name}")
        self.destroy()

    def destroy(self):
        if self._cerrado:
            return
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        _restaurar_grab(cb)


class EtiquetasDialog(Modal):
    """Generador A4 de etiquetas adhesivas (Code 128/QR) y carteles de góndola."""

    TODAS = "Todas las categorías"

    def __init__(self, app, al_cerrar=None):
        super().__init__(app, "Etiquetas y carteles de góndola (PDF)")
        self.resizable(True, True)
        self.minsize(780, 500)
        self.app = app
        self._al_cerrar = al_cerrar
        self._espera = None
        self._productos: list[dict] = app.db.productos()
        self._promos_mapa = app.db.promos_activas_mapa() or {}
        self._seleccion: dict[int, int] = {}
        self._filas_visibles: list[tuple[dict, ctk.BooleanVar, ctk.CTkEntry]] = []

        label(self, "Etiquetas y carteles de góndola (PDF)", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(14, 8)
        )

        cuerpo = ctk.CTkFrame(self, fg_color="transparent")
        cuerpo.pack(fill="both", expand=True, padx=20, pady=(0, 10))
        cuerpo.grid_columnconfigure(0, weight=3)
        cuerpo.grid_columnconfigure(1, weight=2)
        cuerpo.grid_rowconfigure(0, weight=1)

        # Izquierda: selector de productos
        izq = card(cuerpo, fg_color=T.CARD, corner_radius=10)
        izq.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        izq.grid_columnconfigure(0, weight=1)
        izq.grid_rowconfigure(2, weight=1)

        filtros = ctk.CTkFrame(izq, fg_color="transparent")
        filtros.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 6))
        self.busqueda = entry(filtros, "Buscar nombre o código…", width=220, height=32)
        self.busqueda.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.busqueda.bind("<KeyRelease>", self._programar_filtro)
        cats = [self.TODAS] + app.db.categorias()
        self.categoria = option_menu(
            filtros, cats, lambda _v: self._filtrar(), width=164
        )
        self.categoria.pack(side="right")

        acciones_sel = ctk.CTkFrame(izq, fg_color="transparent")
        acciones_sel.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 6))
        button(acciones_sel, "Marcar visibles", self._marcar_visibles, "ghost", height=28, width=116, font=T.font(11)).pack(side="left")
        button(acciones_sel, "Usar stock", self._usar_stock, "ghost", height=28, width=88, font=T.font(11)).pack(side="left", padx=6)
        button(acciones_sel, "Desmarcar", self._desmarcar_todo, "ghost", height=28, width=88, font=T.font(11)).pack(side="left")
        self.lbl_sel = label(acciones_sel, "0 selecc.", size=11, muted=True, anchor="e")
        self.lbl_sel.pack(side="right", fill="x", expand=True)

        self.lista = ctk.CTkScrollableFrame(izq, fg_color=T.BG, width=440, height=360, corner_radius=8)
        self.lista.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 6))
        self.lista.grid_columnconfigure(0, weight=1)

        self.lbl_nota_lista = label(
            izq, "Cant. aplica a etiquetas adhesivas (en carteles se imprime 1 por producto).",
            size=11, muted=True, wraplength=420,
        )
        self.lbl_nota_lista.grid(row=3, column=0, sticky="w", padx=12, pady=(0, 10))

        # Derecha: pestañas Etiquetas / Carteles
        self.pestanas = ctk.CTkTabview(
            cuerpo, fg_color=T.CARD, corner_radius=10, text_color=T.TEXT,
            segmented_button_fg_color=T.BG, segmented_button_unselected_color=T.BG,
            segmented_button_selected_color=T.SELECTED,
            segmented_button_selected_hover_color=T.SELECTED_HOVER,
            width=360,
        )
        self.pestanas.grid(row=0, column=1, sticky="nsew")
        self._armar_tab_etiquetas(self.pestanas.add("Etiquetas"))
        self._armar_tab_carteles(self.pestanas.add("Carteles"))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 14))
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")
        button(pie, "Guardar como…", lambda: self._generar(elegir_ruta=True), "ghost", width=124).pack(
            side="right", padx=(0, 8)
        )
        button(pie, "🖨 Generar y abrir PDF", lambda: self._generar(elegir_ruta=False), width=178).pack(
            side="left"
        )

        self._filtrar()

    def al_mostrar(self):
        if self._cerrado:
            return
        try:
            self.focus_force()
            self.busqueda.focus_set()
        except TclError:
            pass

    def _armar_tab_etiquetas(self, tab):
        f = ctk.CTkFrame(tab, fg_color="transparent")
        f.pack(fill="both", expand=True, padx=10, pady=8)

        label(f, "Tamaño de etiqueta (hoja A4):", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self._map_etq = {vals[0]: k for k, vals in PRESETS_ETIQUETAS.items()}
        self.etq_preset = option_menu(f, list(self._map_etq), lambda _v: None, width=300)
        self.etq_preset.set(PRESETS_ETIQUETAS["mediana"][0])
        self.etq_preset.pack(fill="x", pady=(0, 12))

        label(f, "Tipo de código:", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.etq_codigo = segmented(f, list(CODIGOS_ETIQUETA), lambda _v: None, width=300)
        self.etq_codigo.set("Code 128")
        self.etq_codigo.pack(fill="x", pady=(0, 12))

        self.etq_precio = ctk.CTkCheckBox(
            f, text="Mostrar precio", font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT
        )
        self.etq_precio.select()
        self.etq_precio.pack(anchor="w", pady=4)

        self.etq_texto_cod = ctk.CTkCheckBox(
            f, text="Mostrar texto del código", font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT
        )
        self.etq_texto_cod.select()
        self.etq_texto_cod.pack(anchor="w", pady=4)

        self.etq_borde = ctk.CTkCheckBox(
            f, text="Dibujar bordes de corte", font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT
        )
        self.etq_borde.select()
        self.etq_borde.pack(anchor="w", pady=(4, 12))

        fila_slot = ctk.CTkFrame(f, fg_color="transparent")
        fila_slot.pack(fill="x", pady=(0, 6))
        label(fila_slot, "Empezar en casillero N°:", size=12, muted=True).pack(side="left")
        self.etq_inicio = entry(fila_slot, "1", width=64, height=30)
        self.etq_inicio.insert(0, "1")
        self.etq_inicio.pack(side="right")

        label(
            f,
            "Si un producto no tiene código cargado, se genera uno temporal tipo P00012 para no frenar la impresión.",
            size=11, muted=True, wraplength=300, justify="left",
        ).pack(anchor="w", pady=(10, 0))

    def _armar_tab_carteles(self, tab):
        f = ctk.CTkFrame(tab, fg_color="transparent")
        f.pack(fill="both", expand=True, padx=10, pady=8)

        label(f, "Tamaño del cartel (hoja A4):", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self._map_car = {vals[0]: k for k, vals in PRESETS_CARTELES.items()}
        self.car_preset = option_menu(f, list(self._map_car), lambda _v: None, width=300)
        self.car_preset.set(PRESETS_CARTELES["gondola"][0])
        self.car_preset.pack(fill="x", pady=(0, 12))

        label(f, "Texto de banda superior (opcional):", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.car_banner = entry(f, "Ej.: OFERTA, PROMO… (vacío = auto)", width=300, height=32)
        self.car_banner.pack(fill="x", pady=(0, 12))

        self.car_promo = ctk.CTkCheckBox(
            f, text="Destacar promos activas", font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT
        )
        self.car_promo.select()
        self.car_promo.pack(anchor="w", pady=4)

        self.car_qr = ctk.CTkCheckBox(
            f, text="Incluir código QR del producto", font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT
        )
        self.car_qr.pack(anchor="w", pady=4)

        self.car_sku = ctk.CTkCheckBox(
            f, text="Mostrar código / SKU", font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT
        )
        self.car_sku.select()
        self.car_sku.pack(anchor="w", pady=4)

        self.car_fecha = ctk.CTkCheckBox(
            f, text="Mostrar fecha de impresión", font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT
        )
        self.car_fecha.select()
        self.car_fecha.pack(anchor="w", pady=4)

        label(
            f,
            "Si el producto tiene promos activas (N×M o precio × cant.), el cartel pasa automáticamente a rojo y muestra la regla.",
            size=11, muted=True, wraplength=300, justify="left",
        ).pack(anchor="w", pady=(12, 0))

    def _cancelar_espera(self):
        if self._espera is not None:
            try:
                self.after_cancel(self._espera)
            except TclError:
                pass
            self._espera = None

    def _programar_filtro(self, _evento=None):
        self._cancelar_espera()
        if self._cerrado:
            return
        try:
            self._espera = self.after(150, self._filtrar)
        except TclError:
            self._espera = None

    @staticmethod
    def _parse_cant_campo(texto: str, estricto: bool = False) -> int:
        limpio = (texto or "").strip()
        if not limpio:
            if estricto:
                raise ValueError("Ingresá una cantidad válida")
            return 1
        c = parse_entero(limpio)
        if c < 1:
            if estricto:
                raise ValueError("La cantidad debe ser 1 o mayor")
            return 1
        return c

    def _sincronizar_visibles(self, estricto: bool = False):
        for prod, var, e_cant in self._filas_visibles:
            pid = prod["id"]
            if var.get():
                try:
                    c = self._parse_cant_campo(e_cant.get(), estricto=estricto)
                except ValueError:
                    if estricto:
                        nom = recortar(prod.get("nombre") or f"#{pid}", 30)
                        raise ValueError(
                            f"Cantidad inválida en «{nom}»: debe ser un entero mayor o igual a 1."
                        ) from None
                    c = 1
                self._seleccion[pid] = c
            else:
                self._seleccion.pop(pid, None)

    def _filtrar(self):
        self._espera = None
        if self._cerrado:
            return
        try:
            if not self.winfo_exists():
                return
        except TclError:
            return

        self._sincronizar_visibles(estricto=False)
        for child in self.lista.winfo_children():
            child.destroy()
        self._filas_visibles.clear()

        cat = self.categoria.get()
        tokens = normalizar(self.busqueda.get()).split()
        filtrados = [
            p for p in self._productos
            if (cat == self.TODAS or (p.get("categoria") or "") == cat)
            and all(
                t in normalizar(
                    f"{p.get('nombre') or ''} {p.get('codigo') or ''} {p.get('categoria') or ''}"
                )
                for t in tokens
            )
        ]

        simbolo, decimales = _moneda_y_decimales(self.app.db)
        visibles = filtrados[:MAX_FILAS_SELECTOR]
        for idx, p in enumerate(visibles):
            pid = p["id"]
            fila = ctk.CTkFrame(self.lista, fg_color=T.CARD, corner_radius=6)
            fila.grid(row=idx, column=0, sticky="ew", pady=2, padx=2)
            fila.grid_columnconfigure(0, weight=1)

            var = ctk.BooleanVar(value=pid in self._seleccion)
            nom = recortar(p.get("nombre") or "Sin nombre", 32)
            if pid in self._promos_mapa:
                nom += " 🏷"
            p_txt = formato_moneda(p.get("precio") or 0, simbolo, decimales)
            chk = ctk.CTkCheckBox(
                fila, text=f"{nom}  ·  {p_txt}",
                variable=var, font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT,
            )
            chk.grid(row=0, column=0, sticky="w", padx=(8, 4), pady=5)

            lbl_cant = label(fila, "×", size=11, muted=True)
            lbl_cant.grid(row=0, column=1, padx=(0, 2))
            e_cant = entry(fila, "1", width=44, height=26)
            e_cant.insert(0, str(self._seleccion.get(pid, 1)))
            e_cant.grid(row=0, column=2, padx=(0, 6), pady=4)
            chk.configure(command=lambda p_id=pid, v=var, ec=e_cant: self._toggle_row(p_id, v, ec))
            e_cant.bind("<KeyRelease>", lambda _ev, p_id=pid, v=var, ec=e_cant: self._editar_cant(p_id, v, ec))
            self._filas_visibles.append((p, var, e_cant))

        if len(filtrados) > MAX_FILAS_SELECTOR:
            label(
                self.lista,
                f"Mostrando {MAX_FILAS_SELECTOR} de {len(filtrados)}. Filtrá por texto o categoría.",
                size=11, muted=True,
            ).grid(row=len(visibles), column=0, pady=8)
        elif not visibles:
            label(self.lista, "Sin productos para ese filtro.", muted=True).grid(row=0, column=0, pady=24)

        self._actualizar_contador()

    def _toggle_row(self, pid: int, var: ctk.BooleanVar, e_cant: ctk.CTkEntry | None = None):
        if var.get():
            c = 1
            if e_cant is not None:
                try:
                    c = self._parse_cant_campo(e_cant.get(), estricto=False)
                except ValueError:
                    c = 1
            self._seleccion[pid] = c
        else:
            self._seleccion.pop(pid, None)
        self._actualizar_contador()

    def _editar_cant(self, pid: int, var: ctk.BooleanVar, e_cant: ctk.CTkEntry):
        txt = e_cant.get().strip()
        if not txt:
            return
        try:
            c = parse_entero(txt)
        except ValueError:
            return
        if c >= 1:
            var.set(True)
            self._seleccion[pid] = c
            self._actualizar_contador()

    def _marcar_visibles(self):
        for prod, var, e_cant in self._filas_visibles:
            var.set(True)
            try:
                c = self._parse_cant_campo(e_cant.get(), estricto=False)
            except ValueError:
                c = 1
            self._seleccion[prod["id"]] = c
        self._actualizar_contador()

    def _usar_stock(self):
        self._sincronizar_visibles(estricto=False)
        cambiados = 0
        for prod, var, e_cant in self._filas_visibles:
            stock = prod.get("stock")
            if var.get() and isinstance(stock, (int, float)) and stock > 0:
                cant = max(1, int(stock))
                e_cant.delete(0, "end")
                e_cant.insert(0, str(cant))
                self._seleccion[prod["id"]] = cant
                cambiados += 1
        self._actualizar_contador()
        if cambiados:
            toast(self, f"Stock copiado a {cambiados} producto(s) visible(s)")
        else:
            toast(self, "Marcá productos visibles con stock numérico mayor a 0", "error")

    def _desmarcar_todo(self):
        self._seleccion.clear()
        for _, var, _ in self._filas_visibles:
            var.set(False)
        self._actualizar_contador()

    def _actualizar_contador(self):
        n_prod = len(self._seleccion)
        n_etq = sum(self._seleccion.values())
        self.lbl_sel.configure(text=f"{n_prod} prod. · {n_etq} u.")

    def _generar(self, elegir_ruta: bool):
        es_etiquetas = self.pestanas.get() == "Etiquetas"
        try:
            self._sincronizar_visibles(estricto=es_etiquetas)
        except ValueError as err:
            toast(self, str(err), "error")
            return

        if not self._seleccion:
            toast(self, "Marcá al menos un producto de la lista", "error")
            return

        mapa_prod = {p["id"]: p for p in self._productos}

        destino: Path | None = None
        if elegir_ruta:
            prefijo = "etiquetas" if es_etiquetas else "carteles"
            sugerido = f"{prefijo}_{datetime.now():%Y%m%d_%H%M%S}.pdf"
            elegido = filedialog.asksaveasfilename(
                parent=self,
                title="Guardar PDF",
                initialdir=str(carpeta_documentos("etiquetas")),
                initialfile=sugerido,
                defaultextension=".pdf",
                filetypes=[("PDF", "*.pdf")],
            )
            if not elegido:
                _recuperar_grab(self)
                return
            destino = _asegurar_pdf(elegido)

        cfg = _config_pdf(self.app.db)
        try:
            if es_etiquetas:
                raw_slot = self.etq_inicio.get().strip() or "1"
                try:
                    inicio_slot = parse_entero(raw_slot)
                except ValueError:
                    raise ValueError("El casillero inicial debe ser un número entero") from None
                if inicio_slot < 1:
                    raise ValueError("El casillero inicial debe ser 1 o mayor")

                items = [
                    (mapa_prod[pid], cant)
                    for pid, cant in self._seleccion.items()
                    if pid in mapa_prod and cant > 0
                ]
                if not items:
                    raise ValueError("No hay productos válidos seleccionados para imprimir.")

                preset_etq = self._map_etq.get(self.etq_preset.get(), "mediana")
                tipo_cod = CODIGOS_ETIQUETA.get(self.etq_codigo.get(), "code128")
                ruta = generar_etiquetas_pdf(
                    items=items,
                    config=cfg,
                    ruta=destino,
                    preset=preset_etq,
                    tipo_codigo=tipo_cod,
                    mostrar_precio=bool(self.etq_precio.get()),
                    mostrar_codigo=bool(self.etq_texto_cod.get()),
                    borde_corte=bool(self.etq_borde.get()),
                    inicio_casillero=inicio_slot,
                )
            else:
                prods = [mapa_prod[pid] for pid in self._seleccion if pid in mapa_prod]
                if not prods:
                    raise ValueError("No hay productos válidos seleccionados para imprimir.")

                preset_car = self._map_car.get(self.car_preset.get(), "gondola")
                ruta = generar_carteles_pdf(
                    productos=prods,
                    promos_mapa=self._promos_mapa,
                    config=cfg,
                    ruta=destino,
                    preset=preset_car,
                    mostrar_promo=bool(self.car_promo.get()),
                    mostrar_codigo_barras=bool(self.car_qr.get()),
                    mostrar_sku=bool(self.car_sku.get()),
                    mostrar_fecha=bool(self.car_fecha.get()),
                    titulo_banner=self.car_banner.get().strip(),
                )
        except PermissionError:
            toast(
                self,
                "No se pudo escribir el PDF. Cerralo si está abierto en otro programa o elegí otro nombre.",
                "error",
            )
            _recuperar_grab(self)
            return
        except Exception as error:
            registrar_error(repr(error))
            toast(self, str(error), "error")
            _recuperar_grab(self)
            return

        _abrir_pdf_seguro(self, ruta, f"PDF listo: {ruta.name}")

    def destroy(self):
        if self._cerrado:
            return
        self._cancelar_espera()
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        _restaurar_grab(cb)