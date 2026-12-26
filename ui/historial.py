"""Historial de cambios de precio, costo, stock, ajustes y registro de devoluciones/cambios."""
from datetime import datetime

import customtkinter as ctk

from ui import theme as T
from ui.widgets import Modal, Tabla, button, card, entry, label, option_menu, segmented, toast
from utils import formatear_numero_comprobante, formato_moneda, normalizar, recortar

LIMITE_MOVIMIENTOS = 500

FILTROS_TIPO = {
    "Todos": None,
    "Precio": "precio",
    "Costo": "costo",
    "Stock": "stock",
    "Venta": "venta",
    "Ajuste": "ajuste",
}

ETIQUETAS_TIPO = {
    "precio": "Precio",
    "costo": "Costo",
    "stock": "Stock",
    "venta": "Venta",
    "ajuste": "Ajuste",
}

DESTINO_TXT = {
    "reingresa": "Reingresa stock",
    "rotura": "Baja por rotura",
    "sin_stock": "Sin conteo",
}

COLUMNAS = [
    ("Fecha y hora", 142),
    ("Producto", 200),
    ("Tipo", 78),
    ("Antes", 150),
    ("Después", 150),
    ("Motivo", 200),
]

COLUMNAS_DEV = [
    ("N°", 50),
    ("Fecha y hora", 136),
    ("Venta", 74),
    ("Tipo", 88),
    ("Detalle", 240),
    ("Diferencia", 104),
    ("Medio", 110),
    ("Motivo", 140),
]

COLUMNAS_MODAL = [
    ("Fecha y hora", 142),
    ("Tipo", 78),
    ("Antes", 165),
    ("Después", 165),
    ("Motivo", 220),
]


def _formato_fecha(iso: str) -> str:
    try:
        return datetime.strptime(iso, "%Y-%m-%d %H:%M:%S").strftime("%d/%m/%Y %H:%M:%S")
    except (ValueError, TypeError):
        return str(iso or "")


class DevolucionDetalleDialog(Modal):
    """Muestra el detalle completo de una devolución o cambio parcial."""

    def __init__(self, app, dev_id: int):
        super().__init__(app, f"Devolución / Cambio #{dev_id}")
        self.app = app
        self._invalido = False
        dev = app.db.devolucion_detalle(dev_id)
        if dev is None:
            self._invalido = True
            toast(app, f"No se encontró la devolución #{dev_id}", "error")
            self.after(0, self.destroy)
            return

        db = app.db
        simbolo = db.ajuste("moneda") or "$"
        decimales = int(db.ajuste("decimales") or 0)
        nro_v = formatear_numero_comprobante(dev["venta_id"], db.ajuste("punto_venta"))
        es_cambio = dev["tipo"] == "cambio"

        cab = ctk.CTkFrame(self, fg_color="transparent")
        cab.pack(fill="x", padx=20, pady=(16, 4))
        label(
            cab,
            f"{'Cambio' if es_cambio else 'Devolución'} #{dev['id']}  —  Venta #{dev['venta_id']} ({nro_v})",
            size=17, bold=True,
        ).pack(side="left")
        label(cab, _formato_fecha(dev["fecha"]), size=12, muted=True).pack(side="right")

        if dev.get("motivo"):
            label(self, f"Motivo: {dev['motivo']}", size=12, muted=True, wraplength=660).pack(
                anchor="w", padx=20, pady=(0, 8)
            )

        devueltos = [i for i in dev["items"] if i["rol"] == "devuelto"]
        cambios = [i for i in dev["items"] if i["rol"] == "cambio"]

        label(self, "Ítems devueltos", size=12, bold=True, muted=True).pack(
            anchor="w", padx=20, pady=(4, 4)
        )
        t_dev = Tabla(
            self,
            [("Cant.", 54), ("Producto", 240), ("Valor u.", 96), ("Subtotal", 104), ("Stock", 136)],
            min(5, max(2, len(devueltos))),
        )
        t_dev.pack(fill="x", padx=20)
        t_dev.cargar([
            (
                i["cantidad"],
                i["nombre"],
                formato_moneda(i["precio_unitario"], simbolo, decimales),
                formato_moneda(i["subtotal"], simbolo, decimales),
                DESTINO_TXT.get(i["destino_stock"], i["destino_stock"]),
            )
            for i in devueltos
        ])

        if cambios:
            label(self, "Productos entregados en cambio", size=12, bold=True, muted=True).pack(
                anchor="w", padx=20, pady=(10, 4)
            )
            t_cam = Tabla(
                self,
                [("Cant.", 54), ("Producto", 300), ("Precio u.", 116), ("Subtotal", 116)],
                min(5, max(2, len(cambios))),
            )
            t_cam.pack(fill="x", padx=20)
            t_cam.cargar([
                (
                    i["cantidad"],
                    i["nombre"],
                    formato_moneda(i["precio_unitario"], simbolo, decimales),
                    formato_moneda(i["subtotal"], simbolo, decimales),
                )
                for i in cambios
            ])

        res_card = card(self, fg_color=T.CARD, corner_radius=10)
        res_card.pack(fill="x", padx=20, pady=(12, 10))
        res_c = ctk.CTkFrame(res_card, fg_color="transparent")
        res_c.pack(fill="x", padx=14, pady=10)
        res_c.grid_columnconfigure(1, weight=1)

        label(res_c, "Total devuelto:", size=12, muted=True).grid(row=0, column=0, sticky="w", pady=1)
        label(res_c, formato_moneda(dev["monto_devuelto"], simbolo, decimales), size=12, bold=True, anchor="e").grid(
            row=0, column=1, sticky="e", pady=1
        )
        if es_cambio:
            label(res_c, "Total nuevo cambio:", size=12, muted=True).grid(row=1, column=0, sticky="w", pady=1)
            label(res_c, formato_moneda(dev["monto_nuevo"], simbolo, decimales), size=12, bold=True, anchor="e").grid(
                row=1, column=1, sticky="e", pady=1
            )

        dif = float(dev["diferencia"] or 0)
        if dif > 0:
            etq_d = f"Cobrado al cliente ({dev['medio_pago']}):"
            val_d = f"+{formato_moneda(dif, simbolo, decimales)}"
            col_d = T.ESTADOS["ok"][2]
        elif dif < 0:
            etq_d = f"Reintegrado al cliente ({dev['medio_pago']}):"
            val_d = f"−{formato_moneda(abs(dif), simbolo, decimales)}"
            col_d = T.ESTADOS["sin"][2]
        else:
            etq_d = "Diferencia:"
            val_d = formato_moneda(0, simbolo, decimales)
            col_d = T.TEXT
        label(res_c, etq_d, size=14, bold=True).grid(row=2, column=0, sticky="w", pady=(4, 0))
        label(res_c, val_d, size=15, bold=True, text_color=col_d, anchor="e").grid(
            row=2, column=1, sticky="e", pady=(4, 0)
        )

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")


class HistorialPage(ctk.CTkFrame):
    TODOS = "Todos los productos"
    TAB_MOVS = "Cambios de catálogo"
    TAB_DEVS = "Devoluciones y cambios"

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._espera = None
        self._espera_dev = None
        self._mapa_productos: dict[str, int] = {}
        self._dev_lista: list[dict] = []

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        cabecera = ctk.CTkFrame(self, fg_color="transparent")
        cabecera.grid(row=0, column=0, sticky="ew")
        label(cabecera, "Historial", size=24, bold=True).pack(side="left")
        button(cabecera, "Actualizar", self.refresh, "ghost", width=110).pack(side="right")

        self.pestanas = ctk.CTkTabview(
            self, fg_color=T.CARD, corner_radius=12, text_color=T.TEXT,
            segmented_button_fg_color=T.BG, segmented_button_unselected_color=T.BG,
            segmented_button_selected_color=T.SELECTED,
            segmented_button_selected_hover_color=T.SELECTED_HOVER,
            command=self._al_cambiar_tab,
        )
        self.pestanas.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        self._armar_movimientos(self.pestanas.add(self.TAB_MOVS))
        self._armar_devoluciones(self.pestanas.add(self.TAB_DEVS))

    def _armar_movimientos(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)

        self.busqueda = entry(tab, "Buscar por producto, valor o motivo...")
        self.busqueda.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 8))
        self.busqueda.bind("<KeyRelease>", self._programar)

        filtros = ctk.CTkFrame(tab, fg_color="transparent")
        filtros.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))
        self.tipo = segmented(filtros, list(FILTROS_TIPO), lambda _v: self.filtrar())
        self.tipo.set("Todos")
        self.tipo.pack(side="left")
        self.producto = option_menu(
            filtros, [self.TODOS], lambda _v: self.filtrar(), width=250
        )
        self.producto.pack(side="right")

        self.tabla = Tabla(tab, COLUMNAS, alto=15)
        self.tabla.grid(row=2, column=0, sticky="nsew", padx=8)

        self.info = label(tab, "", size=12, muted=True)
        self.info.grid(row=3, column=0, sticky="w", padx=8, pady=(8, 4))

    def _armar_devoluciones(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)

        self.busqueda_dev = entry(tab, "Buscar por N° de venta, producto, motivo o medio...")
        self.busqueda_dev.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 8))
        self.busqueda_dev.bind("<KeyRelease>", self._programar_dev)

        filtros = ctk.CTkFrame(tab, fg_color="transparent")
        filtros.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))
        self.tipo_dev = segmented(
            filtros, ["Todos", "Devolución", "Cambio"], lambda _v: self._filtrar_devoluciones()
        )
        self.tipo_dev.set("Todos")
        self.tipo_dev.pack(side="left")
        button(filtros, "Ver detalle", self._ver_detalle_dev, "ghost", width=106).pack(side="right")

        self.tabla_dev = Tabla(tab, COLUMNAS_DEV, alto=15)
        self.tabla_dev.grid(row=2, column=0, sticky="nsew", padx=8)
        self.tabla_dev.tree.bind("<Double-1>", lambda _e: self._ver_detalle_dev())

        self.info_dev = label(tab, "", size=12, muted=True)
        self.info_dev.grid(row=3, column=0, sticky="w", padx=8, pady=(8, 4))

    def _al_cambiar_tab(self):
        if self.pestanas.get() == self.TAB_DEVS:
            self._filtrar_devoluciones()
        else:
            self.filtrar()

    def _programar(self, _evento=None):
        if self._espera:
            self.after_cancel(self._espera)
        self._espera = self.after(200, self.filtrar)

    def _programar_dev(self, _evento=None):
        if self._espera_dev:
            self.after_cancel(self._espera_dev)
        self._espera_dev = self.after(200, self._filtrar_devoluciones)

    def _cargar_selector_productos(self):
        actual = self.producto.get()
        self._mapa_productos = {}
        opciones = [self.TODOS]
        for item in self.app.db.productos_en_movimientos():
            base = recortar(item["nombre"], 28)
            if not item["activo"]:
                base = f"{base} (elim.)"
            etiqueta = base
            if etiqueta in self._mapa_productos:
                etiqueta = f"{base} [#{item['id']}]"
            contador = 2
            while etiqueta in self._mapa_productos:
                etiqueta = f"{base} [#{item['id']}-{contador}]"
                contador += 1
            self._mapa_productos[etiqueta] = item["id"]
            opciones.append(etiqueta)
        self.producto.configure(values=opciones)
        self.producto.set(actual if actual in opciones else self.TODOS)

    def refresh(self):
        self._cargar_selector_productos()
        self.filtrar()
        self._filtrar_devoluciones()

    def filtrar(self):
        self._espera = None
        if not self.winfo_exists():
            return
        pid = self._mapa_productos.get(self.producto.get())
        tipo = FILTROS_TIPO.get(self.tipo.get())
        texto = self.busqueda.get().strip()
        filas_db = self.app.db.movimientos(
            producto_id=pid, tipo=tipo, texto=texto, limite=LIMITE_MOVIMIENTOS
        )
        filas = [
            (
                _formato_fecha(m["fecha"]),
                m["producto_nombre"],
                ETIQUETAS_TIPO.get(m["tipo"], m["tipo"].capitalize()),
                m["valor_anterior"] or "",
                m["valor_nuevo"] or "",
                m["motivo"] or "",
            )
            for m in filas_db
        ]
        self.tabla.cargar(filas)
        if not filas:
            self.info.configure(text="No hay movimientos registrados con ese filtro.")
        elif len(filas) >= LIMITE_MOVIMIENTOS:
            self.info.configure(
                text=f"Mostrando los últimos {LIMITE_MOVIMIENTOS} movimientos."
            )
        else:
            texto_n = "movimiento" if len(filas) == 1 else "movimientos"
            self.info.configure(text=f"{len(filas)} {texto_n} encontrado{'s' if len(filas) != 1 else ''}.")

    def _filtrar_devoluciones(self):
        self._espera_dev = None
        if not self.winfo_exists():
            return
        db = self.app.db
        simbolo = db.ajuste("moneda") or "$"
        decimales = int(db.ajuste("decimales") or 0)
        filtro_t = self.tipo_dev.get()
        tokens = normalizar(self.busqueda_dev.get()).split()

        todas = db.devoluciones(limite=300)
        filtradas = []
        for d in todas:
            if filtro_t == "Devolución" and d["tipo"] != "devolucion":
                continue
            if filtro_t == "Cambio" and d["tipo"] != "cambio":
                continue
            nombres_it = " ".join(i["nombre"] for i in d.get("items") or [])
            blob = normalizar(
                f"#{d['id']} venta #{d['venta_id']} {d['venta_id']} {d['medio_pago']} {d['motivo']} {nombres_it}"
            )
            if all(t in blob for t in tokens):
                filtradas.append(d)

        self._dev_lista = filtradas
        filas = []
        for d in filtradas:
            dev_items = [i for i in d.get("items") or [] if i["rol"] == "devuelto"]
            cam_items = [i for i in d.get("items") or [] if i["rol"] == "cambio"]
            roturas = sum(i["cantidad"] for i in dev_items if i["destino_stock"] == "rotura")
            det = ", ".join(f"{i['cantidad']}×{i['nombre']}" for i in dev_items[:2])
            if len(dev_items) > 2:
                det += "…"
            if cam_items:
                det += " → " + ", ".join(f"{i['cantidad']}×{i['nombre']}" for i in cam_items[:2])
            if roturas > 0:
                det += f" [Rotura: {roturas}u]"
            dif = float(d["diferencia"] or 0)
            if dif > 0:
                dif_txt = f"+{formato_moneda(dif, simbolo, decimales)}"
            elif dif < 0:
                dif_txt = f"−{formato_moneda(abs(dif), simbolo, decimales)}"
            else:
                dif_txt = formato_moneda(0, simbolo, decimales)
            filas.append((
                f"#{d['id']}",
                _formato_fecha(d["fecha"]),
                f"#{d['venta_id']}",
                "Cambio" if d["tipo"] == "cambio" else "Devolución",
                recortar(det or "—", 38),
                dif_txt,
                d["medio_pago"],
                recortar(d["motivo"] or "—", 22),
            ))
        self.tabla_dev.cargar(filas)
        if not filas:
            self.info_dev.configure(text="No hay devoluciones ni cambios registrados con ese filtro.")
        else:
            self.info_dev.configure(text=f"{len(filas)} registro(s) encontrado(s) (doble clic para ver detalle).")

    def _ver_detalle_dev(self):
        sel = self.tabla_dev.tree.selection()
        if not sel:
            toast(self.app, "Seleccioná una devolución o cambio de la lista", "error")
            return
        idx = self.tabla_dev.tree.index(sel[0])
        if 0 <= idx < len(self._dev_lista):
            DevolucionDetalleDialog(self.app, self._dev_lista[idx]["id"])

    def destroy(self):
        for attr in ("_espera", "_espera_dev"):
            timer = getattr(self, attr, None)
            if timer is not None:
                try:
                    self.after_cancel(timer)
                except Exception:
                    pass
                setattr(self, attr, None)
        super().destroy()


class HistorialDialog(Modal):
    """Modal con los cambios registrados para un único producto."""

    def __init__(self, app, pid: int, nombre: str):
        super().__init__(app, f"Historial — {recortar(nombre, 42)}")
        self.resizable(True, True)
        self.minsize(720, 420)
        self.app, self.pid = app, pid

        cabecera = ctk.CTkFrame(self, fg_color="transparent")
        cabecera.pack(fill="x", padx=20, pady=(18, 8))
        label(cabecera, nombre, size=16, bold=True, wraplength=740).pack(anchor="w")

        self.tipo = segmented(
            self, list(FILTROS_TIPO), lambda _v: self._cargar()
        )
        self.tipo.set("Todos")
        self.tipo.pack(anchor="w", padx=20, pady=(0, 10))

        self.tabla = Tabla(self, COLUMNAS_MODAL, alto=12)
        self.tabla.pack(fill="both", expand=True, padx=20)

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(10, 18))
        self.info = label(pie, "", size=12, muted=True)
        self.info.pack(side="left")
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")

        self._cargar()

    def _cargar(self):
        tipo = FILTROS_TIPO.get(self.tipo.get())
        filas_db = self.app.db.movimientos(
            producto_id=self.pid, tipo=tipo, limite=LIMITE_MOVIMIENTOS
        )
        filas = [
            (
                _formato_fecha(m["fecha"]),
                ETIQUETAS_TIPO.get(m["tipo"], m["tipo"].capitalize()),
                m["valor_anterior"] or "",
                m["valor_nuevo"] or "",
                m["motivo"] or "",
            )
            for m in filas_db
        ]
        self.tabla.cargar(filas)
        if not filas:
            self.info.configure(text="Todavía no hay movimientos registrados para este producto.")
        else:
            texto_n = "movimiento" if len(filas) == 1 else "movimientos"
            self.info.configure(text=f"{len(filas)} {texto_n}.")