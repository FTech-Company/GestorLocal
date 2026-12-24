"""Ventanas para generar tickets/comprobantes PDF, etiquetas y carteles de góndola."""
from datetime import datetime
from pathlib import Path
from tkinter import filedialog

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
from utils import formato_moneda, normalizar, parse_entero, recortar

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

MAX_FILAS_SELECTOR = 120


def _config_pdf(db) -> dict:
    return {
        "nombre_local": db.ajuste("nombre_local"),
        "moneda": db.ajuste("moneda"),
        "decimales": db.ajuste("decimales"),
        "local_direccion": db.ajuste("local_direccion"),
        "local_telefono": db.ajuste("local_telefono"),
        "local_cuit": db.ajuste("local_cuit"),
        "ticket_pie": db.ajuste("ticket_pie"),
    }


def _restaurar_grab(cb):
    if cb:
        try:
            cb()
        except Exception:
            pass


class DatosComprobanteDialog(Modal):
    """Configuración rápida del encabezado y pie de tickets y comprobantes."""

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

        def campo(fila, etiqueta, valor, placeholder=""):
            label(cuerpo, etiqueta, size=12, muted=True).grid(
                row=fila, column=0, sticky="w", padx=(0, 12), pady=5
            )
            e = entry(cuerpo, placeholder, width=320, height=34)
            e.grid(row=fila, column=1, sticky="ew", pady=5)
            if valor:
                e.insert(0, valor)
            return e

        self.nombre = campo(0, "Nombre del local", db.ajuste("nombre_local"), "Mi Local")
        self.direccion = campo(1, "Dirección", db.ajuste("local_direccion"), "Ej.: Av. San Martín 1234")
        self.telefono = campo(2, "Teléfono / WhatsApp", db.ajuste("local_telefono"), "Ej.: 341 555-0123")
        self.cuit = campo(3, "CUIT / ID fiscal", db.ajuste("local_cuit"), "Opcional")
        self.pie = campo(4, "Mensaje al pie", db.ajuste("ticket_pie"), "¡Gracias por su compra!")

        label(cuerpo, "Formato por defecto", size=12, muted=True).grid(
            row=5, column=0, sticky="w", padx=(0, 12), pady=(8, 4)
        )
        self.formato = segmented(cuerpo, list(FORMATOS_TICKET), lambda _v: None, width=320)
        actual_fmt = INV_FORMATOS.get(db.ajuste("ticket_formato"), "Ticket 80 mm")
        self.formato.set(actual_fmt)
        self.formato.grid(row=5, column=1, sticky="w", pady=(8, 4))

        pie_btns = ctk.CTkFrame(self, fg_color="transparent")
        pie_btns.pack(fill="x", padx=20, pady=(0, 16))
        button(pie_btns, "Cancelar  (Esc)", self.destroy, "ghost").pack(side="right")
        button(pie_btns, "Guardar datos", self._guardar).pack(side="right", padx=(0, 8))

    def _guardar(self):
        nombre = self.nombre.get().strip() or "Mi Local"
        self.app.db.guardar_ajustes(
            nombre_local=nombre,
            local_direccion=self.direccion.get().strip(),
            local_telefono=self.telefono.get().strip(),
            local_cuit=self.cuit.get().strip(),
            ticket_pie=self.pie.get().strip(),
            ticket_formato=FORMATOS_TICKET[self.formato.get()],
        )
        if hasattr(self.app, "actualizar_nombre"):
            self.app.actualizar_nombre()
        toast(self.app, "Datos del comprobante guardados")
        if self._al_guardar:
            self._al_guardar()
        self.destroy()

    def destroy(self):
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        _restaurar_grab(cb)


class TicketDialog(Modal):
    """Genera y abre/guarda el ticket térmico (58/80 mm) o comprobante A4 de una venta."""

    def __init__(self, app, venta_id: int, al_cerrar=None):
        super().__init__(app, f"Ticket PDF — Venta #{venta_id}")
        self.app = app
        self.venta_id = venta_id
        self._al_cerrar = al_cerrar
        self.venta = app.db.venta_detalle(venta_id)
        if self.venta is None:
            self.after(10, self.destroy)
            return

        db = app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        total_txt = formato_moneda(self.venta["total"], simbolo, decimales)
        estado_txt = " · ANULADA" if self.venta["anulada"] else ""

        label(self, f"Comprobante — Venta #{venta_id}", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 2)
        )
        label(
            self,
            f"Total: {total_txt}  ·  {self.venta['medio_pago']}{estado_txt}",
            size=13, muted=True,
        ).pack(anchor="w", padx=20, pady=(0, 12))

        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(0, 12))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=16, pady=14)

        label(cuerpo, "Elegí el formato:", size=12, muted=True).pack(anchor="w", pady=(0, 6))
        self.formato = segmented(cuerpo, list(FORMATOS_TICKET), lambda _v: None, width=410)
        actual_fmt = INV_FORMATOS.get(db.ajuste("ticket_formato"), "Ticket 80 mm")
        self.formato.set(actual_fmt)
        self.formato.pack(fill="x", pady=(0, 10))

        self.recordar = ctk.CTkCheckBox(
            cuerpo, text="Usar como formato predeterminado",
            font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT,
        )
        self.recordar.select()
        self.recordar.pack(anchor="w", pady=(0, 10))

        fila_local = ctk.CTkFrame(cuerpo, fg_color="transparent")
        fila_local.pack(fill="x")
        self.lbl_local = label(fila_local, "", size=12, muted=True, wraplength=275, justify="left")
        self.lbl_local.pack(side="left", fill="x", expand=True)
        button(
            fila_local, "Datos del local…", self._editar_datos, "ghost", width=124, height=30
        ).pack(side="right", padx=(8, 0))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")
        button(pie, "Guardar como…", lambda: self._generar(elegir_ruta=True), "ghost", width=124).pack(
            side="right", padx=(0, 8)
        )
        button(pie, "📄 Generar y abrir", lambda: self._generar(elegir_ruta=False), width=152).pack(
            side="left"
        )

        self._refrescar_resumen_local()

    def _refrescar_resumen_local(self):
        cfg = _config_pdf(self.app.db)
        partes = [cfg["nombre_local"] or "Mi Local"]
        if cfg["local_direccion"]:
            partes.append(cfg["local_direccion"])
        if cfg["local_telefono"]:
            partes.append(f"Tel: {cfg['local_telefono']}")
        if cfg["local_cuit"]:
            partes.append(f"CUIT: {cfg['local_cuit']}")
        self.lbl_local.configure(text=" · ".join(partes))

    def _editar_datos(self):
        DatosComprobanteDialog(
            self.app,
            al_guardar=self._refrescar_resumen_local,
            al_cerrar=lambda: self.grab_set() if self.winfo_exists() else None,
        )

    def _generar(self, elegir_ruta: bool):
        fmt = FORMATOS_TICKET[self.formato.get()]
        if self.recordar.get():
            self.app.db.guardar_ajustes(ticket_formato=fmt)
        destino: Path | None = None
        if elegir_ruta:
            sugerido = f"ticket_{self.venta_id:06d}_{fmt}.pdf"
            elegido = filedialog.asksaveasfilename(
                parent=self,
                title="Guardar comprobante PDF",
                initialdir=str(carpeta_documentos("tickets")),
                initialfile=sugerido,
                defaultextension=".pdf",
                filetypes=[("PDF", "*.pdf")],
            )
            if not elegido:
                self.grab_set()
                return
            destino = Path(elegido)
        try:
            ruta = generar_ticket_pdf(
                self.venta, _config_pdf(self.app.db), ruta=destino, formato=fmt
            )
            abrir_archivo(ruta)
        except Exception as error:
            toast(self, str(error), "error")
            return
        toast(self.app, f"PDF listo: {ruta.name}")
        self.destroy()

    def destroy(self):
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        _restaurar_grab(cb)


class EtiquetasDialog(Modal):
    """Generador A4 de etiquetas adhesivas (Code 128/QR) y carteles de góndola."""

    TODAS = "Todas las categorías"

    def __init__(self, app, al_cerrar=None):
        super().__init__(app, "Etiquetas y carteles de góndola (PDF)")
        self.app = app
        self._al_cerrar = al_cerrar
        self._espera = None
        self._productos: list[dict] = app.db.productos()
        self._promos_mapa = app.db.promos_activas_mapa()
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

    def _programar_filtro(self, _evento=None):
        if self._espera:
            self.after_cancel(self._espera)
        self._espera = self.after(150, self._filtrar)

    def _sincronizar_visibles(self):
        for prod, var, e_cant in self._filas_visibles:
            pid = prod["id"]
            if var.get():
                try:
                    c = max(1, parse_entero(e_cant.get().strip() or "1"))
                except ValueError:
                    c = 1
                self._seleccion[pid] = c
            else:
                self._seleccion.pop(pid, None)

    def _filtrar(self):
        self._espera = None
        self._sincronizar_visibles()
        for child in self.lista.winfo_children():
            child.destroy()
        self._filas_visibles.clear()

        cat = self.categoria.get()
        tokens = normalizar(self.busqueda.get()).split()
        filtrados = [
            p for p in self._productos
            if (cat == self.TODAS or p["categoria"] == cat)
            and all(
                t in normalizar(f"{p['nombre']} {p['codigo']} {p['categoria']}")
                for t in tokens
            )
        ]

        db = self.app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        visibles = filtrados[:MAX_FILAS_SELECTOR]
        for idx, p in enumerate(visibles):
            pid = p["id"]
            fila = ctk.CTkFrame(self.lista, fg_color=T.CARD, corner_radius=6)
            fila.grid(row=idx, column=0, sticky="ew", pady=2, padx=2)
            fila.grid_columnconfigure(0, weight=1)

            var = ctk.BooleanVar(value=pid in self._seleccion)
            nom = recortar(p["nombre"], 32)
            if pid in self._promos_mapa:
                nom += " 🏷"
            p_txt = formato_moneda(p["precio"], simbolo, decimales)
            chk = ctk.CTkCheckBox(
                fila, text=f"{nom}  ·  {p_txt}",
                variable=var, font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT,
                command=lambda p_id=pid, v=var, e=None: self._toggle_row(p_id, v),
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
                    c = max(1, parse_entero(e_cant.get().strip() or "1"))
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
                c = max(1, parse_entero(e_cant.get().strip() or "1"))
            except ValueError:
                c = 1
            self._seleccion[prod["id"]] = c
        self._actualizar_contador()

    def _usar_stock(self):
        self._sincronizar_visibles()
        cambiados = 0
        for prod, var, e_cant in self._filas_visibles:
            if var.get() and prod["stock"] is not None and prod["stock"] > 0:
                cant = int(prod["stock"])
                e_cant.delete(0, "end")
                e_cant.insert(0, str(cant))
                self._seleccion[prod["id"]] = cant
                cambiados += 1
        self._actualizar_contador()
        if cambiados:
            toast(self, f"Stock copiado a {cambiados} producto(s)")
        else:
            toast(self, "Marcá productos con stock numérico > 0", "error")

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
        self._sincronizar_visibles()
        if not self._seleccion:
            toast(self, "Marcá al menos un producto de la lista", "error")
            return

        mapa_prod = {p["id"]: p for p in self._productos}
        es_etiquetas = self.pestanas.get() == "Etiquetas"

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
                self.grab_set()
                return
            destino = Path(elegido)

        cfg = _config_pdf(self.app.db)
        try:
            if es_etiquetas:
                raw_slot = self.etq_inicio.get().strip() or "1"
                try:
                    inicio_slot = max(1, parse_entero(raw_slot))
                except ValueError:
                    raise ValueError("El casillero inicial debe ser un número entero") from None
                items = [
                    (mapa_prod[pid], cant)
                    for pid, cant in self._seleccion.items()
                    if pid in mapa_prod and cant > 0
                ]
                ruta = generar_etiquetas_pdf(
                    items=items,
                    config=cfg,
                    ruta=destino,
                    preset=self._map_etq[self.etq_preset.get()],
                    tipo_codigo=CODIGOS_ETIQUETA[self.etq_codigo.get()],
                    mostrar_precio=bool(self.etq_precio.get()),
                    mostrar_codigo=bool(self.etq_texto_cod.get()),
                    borde_corte=bool(self.etq_borde.get()),
                    inicio_casillero=inicio_slot,
                )
            else:
                prods = [mapa_prod[pid] for pid in self._seleccion if pid in mapa_prod]
                ruta = generar_carteles_pdf(
                    productos=prods,
                    promos_mapa=self._promos_mapa,
                    config=cfg,
                    ruta=destino,
                    preset=self._map_car[self.car_preset.get()],
                    mostrar_promo=bool(self.car_promo.get()),
                    mostrar_codigo_barras=bool(self.car_qr.get()),
                    mostrar_sku=bool(self.car_sku.get()),
                    mostrar_fecha=bool(self.car_fecha.get()),
                    titulo_banner=self.car_banner.get().strip(),
                )
            abrir_archivo(ruta)
        except Exception as error:
            toast(self, str(error), "error")
            return
        toast(self.app, f"PDF listo: {ruta.name}")

    def destroy(self):
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        _restaurar_grab(cb)