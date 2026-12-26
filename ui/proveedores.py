"""Proveedores, registro de compras (stock/costo/margen %) y pedido sugerido en PDF/WhatsApp."""
from datetime import datetime
from tkinter import TclError

import customtkinter as ctk

from database import MEDIOS_PAGO
from pdf_gen import abrir_archivo, generar_pedido_reposicion_pdf
from ui import theme as T
from ui.widgets import (
    Modal, Tabla, button, card, confirm, entry, label, option_menu, toast,
)
from utils import (
    abrir_whatsapp,
    formato_moneda,
    normalizar,
    numero_a_texto,
    parse_entero,
    parse_numero,
    recortar,
    redondear,
    registrar_error,
    resumen_pedido_whatsapp,
)

COLUMNAS_PROVEEDORES = [
    ("Nombre", 210),
    ("Teléfono", 136),
    ("CUIT", 118),
    ("Email", 170),
    ("Dirección", 170),
    ("Estado", 76),
]

COLUMNAS_COMPRAS = [
    ("N°", 54),
    ("Fecha y hora", 136),
    ("Proveedor", 190),
    ("Comprobante", 118),
    ("Unid.", 54),
    ("Medio", 110),
    ("Total", 110),
]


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


class _SelectorProductoDialog(Modal):
    """Selector local de productos para agregar a una compra (evita imports circulares)."""

    def __init__(self, app, al_elegir, al_cerrar=None):
        super().__init__(app, "Agregar producto a la compra")
        self.app = app
        self._al_elegir = al_elegir
        self._al_cerrar = al_cerrar
        self._items: list[dict] = []

        self.busqueda = entry(self, "Buscar por nombre, código o categoría...", width=540)
        self.busqueda.pack(fill="x", padx=18, pady=(16, 10))
        self.busqueda.bind("<KeyRelease>", self._al_escribir)
        self.busqueda.bind("<Up>", lambda _e: self._mover(-1))
        self.busqueda.bind("<Down>", lambda _e: self._mover(1))
        self.busqueda.bind("<Return>", self._elegir)
        self.busqueda.bind("<KP_Enter>", self._elegir)

        self.tabla = Tabla(
            self,
            [("Código", 90), ("Nombre", 250), ("Stock", 68), ("Costo", 96)],
            9,
        )
        self.tabla.pack(fill="both", expand=True, padx=18)
        self.tabla.tree.bind("<Double-1>", self._elegir)
        self.tabla.tree.bind("<Return>", self._elegir)
        self.tabla.tree.bind("<KP_Enter>", self._elegir)

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=18, pady=(10, 16))
        button(pie, "Agregar", self._elegir).pack(side="right")
        button(pie, "Cerrar", self.destroy, "ghost").pack(side="right", padx=(0, 8))
        self._filtrar()

    def al_mostrar(self):
        if self._modal_cerrado:
            return
        try:
            self.focus_force()
            self.busqueda.focus_set()
        except TclError:
            pass

    def _al_escribir(self, evento=None):
        if evento is not None and evento.keysym in ("Up", "Down", "Return", "KP_Enter", "Escape"):
            return
        self._filtrar()

    def _mover(self, paso: int):
        hijos = self.tabla.tree.get_children()
        if not hijos:
            return "break"
        sel = self.tabla.tree.selection()
        idx = (0 if paso > 0 else len(hijos) - 1) if not sel else max(0, min(len(hijos) - 1, self.tabla.tree.index(sel[0]) + paso))
        self.tabla.tree.selection_set(hijos[idx])
        self.tabla.tree.focus(hijos[idx])
        self.tabla.tree.see(hijos[idx])
        return "break"

    def _filtrar(self):
        db = self.app.db
        simbolo = db.ajuste("moneda") or "$"
        decimales = int(db.ajuste("decimales") or 0)
        tokens = normalizar(self.busqueda.get()).split()
        self._items = [
            p for p in db.productos()
            if all(t in normalizar(f"{p['nombre']} {p['codigo']} {p['categoria']}") for t in tokens)
        ]
        self.tabla.cargar([
            (
                p["codigo"] or "—",
                p["nombre"],
                "—" if p["stock"] is None else str(p["stock"]),
                formato_moneda(p.get("costo") or 0, simbolo, decimales) if p.get("costo") else "—",
            )
            for p in self._items
        ])
        hijos = self.tabla.tree.get_children()
        if hijos:
            self.tabla.tree.selection_set(hijos[0])
            self.tabla.tree.focus(hijos[0])

    def _elegir(self, _e=None):
        sel = self.tabla.tree.selection()
        if not sel:
            if len(self._items) == 1:
                p = self._items[0]
            else:
                return "break"
        else:
            p = self._items[self.tabla.tree.index(sel[0])]
        cb = self._al_elegir
        self.destroy()
        cb(p["id"])
        return "break"

    def destroy(self):
        if self._modal_cerrado:
            return
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        _restaurar_grab(cb)


class ProveedorDialog(Modal):
    """Alta o edición de un proveedor."""

    def __init__(self, app, proveedor_id: int | None = None, al_guardar=None, al_cerrar=None):
        super().__init__(app, "Editar proveedor" if proveedor_id else "Nuevo proveedor")
        self.app = app
        self.proveedor_id = proveedor_id
        self._al_guardar = al_guardar
        self._al_cerrar = al_cerrar
        self._invalido = False

        prov = app.db.proveedor(proveedor_id) if proveedor_id else None
        if proveedor_id and prov is None:
            self._invalido = True
            toast(app, "El proveedor ya no existe", "error")
            self.after(0, self.destroy)
            return

        label(self, "Editar proveedor" if prov else "Nuevo proveedor", size=18, bold=True).pack(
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
            e = entry(cuerpo, placeholder, width=320, height=34)
            e.grid(row=fila, column=1, sticky="ew", pady=5)
            if valor:
                e.insert(0, valor)
            return e

        self.nombre = campo(0, "Nombre / Razón social *", prov["nombre"] if prov else "", "Ej.: Distribuidora Norte")
        self.telefono = campo(1, "Teléfono / WhatsApp", prov["telefono"] if prov else "", "Ej.: 341 555-0199")
        self.cuit = campo(2, "CUIT", prov["cuit"] if prov else "", "Opcional")
        self.email = campo(3, "Email", prov["email"] if prov else "", "Opcional")
        self.direccion = campo(4, "Dirección", prov["direccion"] if prov else "", "Opcional")
        self.nota = campo(5, "Nota / días de reparto", prov["nota"] if prov else "", "Opcional")

        self.chk_activo = None
        if prov is not None:
            self.chk_activo = ctk.CTkCheckBox(
                cuerpo, text="Proveedor activo", font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT
            )
            if prov.get("activo", 1):
                self.chk_activo.select()
            self.chk_activo.grid(row=6, column=0, columnspan=2, sticky="w", pady=(8, 2))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "Cancelar  (Esc)", self.destroy, "ghost").pack(side="right")
        button(pie, "Guardar proveedor", self._guardar, width=156).pack(side="right", padx=(0, 8))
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
        datos = {
            "nombre": self.nombre.get().strip(),
            "telefono": self.telefono.get().strip(),
            "cuit": self.cuit.get().strip(),
            "email": self.email.get().strip(),
            "direccion": self.direccion.get().strip(),
            "nota": self.nota.get().strip(),
        }
        if self.chk_activo is not None:
            datos["activo"] = 1 if self.chk_activo.get() else 0
        try:
            if self.proveedor_id:
                self.app.db.actualizar_proveedor(self.proveedor_id, datos)
                pid = self.proveedor_id
                msg = f"Proveedor actualizado: {datos['nombre']}"
            else:
                pid = self.app.db.agregar_proveedor(datos)
                msg = f"Proveedor creado: {datos['nombre']}"
        except ValueError as err:
            toast(self, str(err), "error")
            return
        cb = self._al_guardar
        self.destroy()
        toast(self.app, msg)
        if callable(cb):
            cb(pid)

    def destroy(self):
        if self._modal_cerrado:
            return
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        _restaurar_grab(cb)


class CompraDialog(Modal):
    """Registra una compra: suma stock, actualiza costo y recalcula precio según margen %."""

    SIN_PROV = "(Sin proveedor)"

    def __init__(
        self,
        app,
        items_iniciales: list[dict] | None = None,
        proveedor_id: int | None = None,
        al_guardar=None,
    ):
        super().__init__(app, "Registrar compra / reposición")
        self.app = app
        self._al_guardar = al_guardar
        self._simbolo = app.db.ajuste("moneda") or "$"
        self._decimales = int(app.db.ajuste("decimales") or 0)
        self._mapa_provs: dict[str, int] = {}
        self._filas: list[dict] = []

        label(self, "Registrar compra / ingreso de mercadería", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 4)
        )
        label(
            self,
            "Suma stock, actualiza el costo y, si completás Margen %, recalcula el precio de venta.",
            size=12, muted=True,
        ).pack(anchor="w", padx=20, pady=(0, 10))

        # Cabecera proveedor + comprobante
        top = card(self, fg_color=T.CARD, corner_radius=10)
        top.pack(fill="x", padx=20, pady=(0, 10))
        top_in = ctk.CTkFrame(top, fg_color="transparent")
        top_in.pack(fill="x", padx=14, pady=10)

        label(top_in, "Proveedor:", size=12, muted=True).pack(side="left", padx=(0, 6))
        self.prov_menu = option_menu(top_in, [self.SIN_PROV], width=210)
        self.prov_menu.pack(side="left", padx=(0, 6))
        button(top_in, "＋", self._nuevo_prov, "ghost", width=34, height=34).pack(
            side="left", padx=(0, 16)
        )
        label(top_in, "Remito / Factura:", size=12, muted=True).pack(side="left", padx=(0, 6))
        self.comprobante = entry(top_in, "Ej.: A-0001-00001234", width=180, height=34)
        self.comprobante.pack(side="left", fill="x", expand=True)
        self._cargar_provs(seleccionar_id=proveedor_id)

        # Lista de ítems
        items_card = card(self, fg_color=T.CARD, corner_radius=10)
        items_card.pack(fill="both", expand=True, padx=20, pady=(0, 10))
        cab_it = ctk.CTkFrame(items_card, fg_color="transparent")
        cab_it.pack(fill="x", padx=14, pady=(10, 4))
        label(cab_it, "Productos recibidos", size=13, bold=True).pack(side="left")
        button(cab_it, "＋ Agregar producto", self._abrir_selector, width=160, height=30).pack(side="right")

        enc = ctk.CTkFrame(items_card, fg_color="transparent")
        enc.pack(fill="x", padx=18, pady=(2, 2))
        enc.grid_columnconfigure(0, weight=1)
        for col, (tit, w) in enumerate([
            ("Producto", 200), ("Cant.", 64), ("Costo u.", 88), ("Margen %", 72), ("Precio nvo.", 94), ("", 32)
        ]):
            label(enc, tit, size=11, muted=True, width=w).grid(row=0, column=col, sticky="w", padx=3)

        self.scroll = ctk.CTkScrollableFrame(items_card, fg_color=T.BG, width=700, height=190, corner_radius=8)
        self.scroll.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        self.scroll.grid_columnconfigure(0, weight=1)
        self.lbl_vacio = label(
            self.scroll, "Tocá «＋ Agregar producto» para cargar los artículos comprados.",
            size=12, muted=True, anchor="center",
        )
        self.lbl_vacio.grid(row=0, column=0, pady=36)

        # Pie de pago
        bot = card(self, fg_color=T.CARD, corner_radius=10)
        bot.pack(fill="x", padx=20, pady=(0, 12))
        bot_in = ctk.CTkFrame(bot, fg_color="transparent")
        bot_in.pack(fill="x", padx=14, pady=10)

        label(bot_in, "Medio de pago:", size=12, muted=True).pack(side="left", padx=(0, 6))
        self.medio = option_menu(bot_in, list(MEDIOS_PAGO), width=140)
        self.medio.set("Efectivo")
        self.medio.pack(side="left", padx=(0, 12))

        self.chk_caja = ctk.CTkCheckBox(
            bot_in, text="Descontar de caja abierta (si es Efectivo)",
            font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT,
        )
        if app.db.caja_abierta() is not None:
            self.chk_caja.select()
        self.chk_caja.pack(side="left")

        self.lbl_total = label(bot_in, "Total: $ 0", size=16, bold=True, anchor="e")
        self.lbl_total.pack(side="right", fill="x", expand=True)

        fila_nota = ctk.CTkFrame(self, fg_color="transparent")
        fila_nota.pack(fill="x", padx=20, pady=(0, 10))
        self.nota = entry(fila_nota, "Nota opcional (observaciones de la entrega)…", height=32)
        self.nota.pack(fill="x")

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "✓ Guardar compra", self._guardar, width=168).pack(side="left")
        button(pie, "Cancelar  (Esc)", self.destroy, "ghost").pack(side="right")

        for it in items_iniciales or []:
            self._agregar_producto(int(it["id"]), cant_inicial=int(it.get("cantidad") or 1))

    def _cargar_provs(self, seleccionar_id: int | None = None):
        actual = seleccionar_id
        if actual is None:
            actual = self._mapa_provs.get(self.prov_menu.get())
        self._mapa_provs = {}
        opciones = [self.SIN_PROV]
        sel_txt = self.SIN_PROV
        for p in self.app.db.proveedores(solo_activos=True):
            base = recortar(p["nombre"], 26)
            etq = base if base not in self._mapa_provs else f"{base} [#{p['id']}]"
            self._mapa_provs[etq] = int(p["id"])
            opciones.append(etq)
            if actual is not None and int(p["id"]) == int(actual):
                sel_txt = etq
        self.prov_menu.configure(values=opciones)
        self.prov_menu.set(sel_txt)

    def _nuevo_prov(self):
        ProveedorDialog(
            self.app,
            al_guardar=lambda pid: self._cargar_provs(seleccionar_id=pid),
            al_cerrar=lambda: _recuperar_grab(self),
        )

    def _abrir_selector(self):
        _SelectorProductoDialog(
            self.app,
            al_elegir=self._agregar_producto,
            al_cerrar=lambda: _recuperar_grab(self),
        )

    def _agregar_producto(self, pid: int, cant_inicial: int = 1):
        p = self.app.db.producto(pid)
        if p is None:
            return
        for fl in self._filas:
            if fl["prod"]["id"] == pid:
                try:
                    c_act = parse_entero(fl["e_cant"].get().strip() or "0")
                except ValueError:
                    c_act = 0
                fl["e_cant"].delete(0, "end")
                fl["e_cant"].insert(0, str(c_act + max(1, cant_inicial)))
                self._recalcular()
                return

        self.lbl_vacio.grid_forget()
        fila = ctk.CTkFrame(self.scroll, fg_color=T.CARD, corner_radius=6)
        fila.grid_columnconfigure(0, weight=1)

        stk_txt = "sin conteo" if p["stock"] is None else str(p["stock"])
        info_p = ctk.CTkFrame(fila, fg_color="transparent")
        info_p.grid(row=0, column=0, sticky="w", padx=(10, 4), pady=5)
        label(info_p, recortar(p["nombre"], 28), size=12, bold=True).pack(anchor="w")
        label(
            info_p,
            f"Stock: {stk_txt} · Precio act.: {formato_moneda(p['precio'], self._simbolo, self._decimales)}",
            size=10, muted=True,
        ).pack(anchor="w")

        e_cant = entry(fila, "1", width=62, height=30)
        e_cant.insert(0, str(max(1, cant_inicial)))
        e_cant.grid(row=0, column=1, padx=3)

        e_costo = entry(fila, "0", width=86, height=30)
        if p.get("costo"):
            e_costo.insert(0, _a_texto_input(float(p["costo"]), self._decimales))
        e_costo.grid(row=0, column=2, padx=3)

        e_margen = entry(fila, "—", width=68, height=30)
        e_margen.grid(row=0, column=3, padx=3)

        lbl_pnvo = label(fila, "Mantener", size=11, muted=True, width=90)
        lbl_pnvo.grid(row=0, column=4, padx=3)

        st = {
            "prod": p,
            "frame": fila,
            "e_cant": e_cant,
            "e_costo": e_costo,
            "e_margen": e_margen,
            "lbl_pnvo": lbl_pnvo,
        }
        button(fila, "✕", lambda s=st: self._quitar_fila(s), "ghost", width=26, height=28).grid(
            row=0, column=5, padx=(2, 8)
        )
        for campo in (e_cant, e_costo, e_margen):
            campo.bind("<KeyRelease>", lambda _e: self._recalcular())

        self._filas.append(st)
        self._reordenar_filas()
        self._recalcular()

    def _quitar_fila(self, st: dict):
        if st in self._filas:
            self._filas.remove(st)
            st["frame"].destroy()
        self._reordenar_filas()
        self._recalcular()

    def _reordenar_filas(self):
        if not self._filas:
            self.lbl_vacio.grid(row=0, column=0, pady=36)
            return
        for idx, st in enumerate(self._filas):
            st["frame"].grid(row=idx, column=0, sticky="ew", pady=3, padx=2)

    def _recalcular(self):
        total = 0.0
        for st in self._filas:
            try:
                cant = parse_entero(st["e_cant"].get().strip() or "0")
            except ValueError:
                cant = 0
            try:
                costo = parse_numero(st["e_costo"].get().strip() or "0", self._simbolo)
            except ValueError:
                costo = 0.0
            total = redondear(total + max(0, cant) * max(0.0, costo), self._decimales)

            raw_mg = st["e_margen"].get().strip().replace("%", "")
            if raw_mg and costo > 0:
                try:
                    mg = parse_numero(raw_mg)
                    if mg >= 0:
                        pnvo = redondear(costo * (1 + mg / 100), self._decimales)
                        st["lbl_pnvo"].configure(
                            text=formato_moneda(pnvo, self._simbolo, self._decimales),
                            text_color=T.ESTADOS["ok"][2],
                        )
                    else:
                        st["lbl_pnvo"].configure(text="Inválido", text_color=T.ESTADOS["sin"][2])
                except ValueError:
                    st["lbl_pnvo"].configure(text="Inválido", text_color=T.ESTADOS["sin"][2])
            else:
                st["lbl_pnvo"].configure(text="Mantener", text_color=T.MUTED)
        self.lbl_total.configure(text=f"Total: {formato_moneda(total, self._simbolo, self._decimales)}")

    def _guardar(self):
        if not self._filas:
            toast(self, "Agregá al menos un producto a la compra", "error")
            return
        items = []
        try:
            for st in self._filas:
                cant = parse_entero(st["e_cant"].get().strip())
                if cant < 1:
                    raise ValueError(f"La cantidad de «{st['prod']['nombre']}» debe ser 1 o mayor")
                raw_c = st["e_costo"].get().strip()
                costo = 0.0 if not raw_c else parse_numero(raw_c, self._simbolo)
                raw_mg = st["e_margen"].get().strip().replace("%", "")
                act_p = False
                margen = None
                if raw_mg:
                    margen = parse_numero(raw_mg)
                    if margen < 0:
                        raise ValueError("El margen % no puede ser negativo")
                    if costo <= 0:
                        raise ValueError(
                            f"Cargá un costo mayor a 0 en «{st['prod']['nombre']}» para recalcular por margen %"
                        )
                    act_p = True
                items.append({
                    "producto_id": st["prod"]["id"],
                    "cantidad": cant,
                    "costo_unitario": costo,
                    "actualizar_precio": act_p,
                    "margen_pct": margen,
                })
            compra = self.app.db.registrar_compra(
                items=items,
                proveedor_id=self._mapa_provs.get(self.prov_menu.get()),
                comprobante=self.comprobante.get().strip(),
                medio_pago=self.medio.get(),
                nota=self.nota.get().strip(),
                descontar_caja=bool(self.chk_caja.get()),
            )
        except ValueError as err:
            toast(self, str(err), "error")
            return

        cb = self._al_guardar
        self.destroy()
        toast(
            self.app,
            f"Compra #{compra['id']} registrada ({formato_moneda(compra['total'], self._simbolo, self._decimales)})",
        )
        for clave in ("productos", "arqueo", "caja", "historial"):
            pag = self.app.paginas.get(clave)
            if pag is not None and hasattr(pag, "refresh"):
                pag.refresh()
        if callable(cb):
            cb()


class CompraDetalleDialog(Modal):
    """Muestra el detalle de una compra registrada."""

    def __init__(self, app, compra_id: int):
        super().__init__(app, f"Compra #{compra_id}")
        self.app = app
        self._invalido = False
        c = app.db.compra_detalle(compra_id)
        if c is None:
            self._invalido = True
            toast(app, "La compra no existe", "error")
            self.after(0, self.destroy)
            return

        simbolo = app.db.ajuste("moneda") or "$"
        decimales = int(app.db.ajuste("decimales") or 0)
        label(self, f"Compra #{c['id']}  —  {_fmt_fecha(c['fecha'])}", size=17, bold=True).pack(
            anchor="w", padx=20, pady=(16, 4)
        )
        sub = f"Proveedor: {c['proveedor_nombre'] or 'Sin especificar'}  ·  Pago: {c['medio_pago']}"
        if c.get("comprobante"):
            sub += f"  ·  Comp.: {c['comprobante']}"
        label(self, sub, size=12, muted=True).pack(anchor="w", padx=20, pady=(0, 8))

        tabla = Tabla(
            self,
            [("Cant.", 54), ("Producto", 240), ("Costo u.", 100), ("Subtotal", 104), ("Precio nvo.", 104)],
            min(8, max(3, len(c["items"]))),
        )
        tabla.pack(fill="both", expand=True, padx=20)
        tabla.cargar([
            (
                i["cantidad"],
                i["nombre"],
                formato_moneda(i["costo_unitario"], simbolo, decimales),
                formato_moneda(i["subtotal"], simbolo, decimales),
                formato_moneda(i["precio_nuevo"], simbolo, decimales) if i.get("precio_nuevo") is not None else "—",
            )
            for i in c["items"]
        ])

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(10, 16))
        label(pie, f"Total compra: {formato_moneda(c['total'], simbolo, decimales)}", size=15, bold=True).pack(side="left")
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")


class WhatsAppPedidoDialog(Modal):
    """Envía o copia el pedido de reposición por WhatsApp."""

    def __init__(self, app, pedido: dict):
        super().__init__(app, "Pedido sugerido por WhatsApp")
        self.app = app
        cfg = _config_pdf(app.db)

        label(self, "Enviar pedido por WhatsApp", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 4)
        )
        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(0, 12))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=16, pady=14)

        label(cuerpo, "Teléfono del proveedor (opcional):", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.telefono = entry(cuerpo, "Ej.: 341 555-0199 (vacío = elegís contacto al abrir)", width=470, height=34)
        if pedido.get("proveedor_telefono"):
            self.telefono.insert(0, pedido["proveedor_telefono"])
        self.telefono.pack(fill="x", pady=(0, 10))
        self.telefono.bind("<Return>", lambda _e: self._enviar())
        self.telefono.bind("<KP_Enter>", lambda _e: self._enviar())

        label(cuerpo, "Mensaje del pedido:", size=12, muted=True).pack(anchor="w", pady=(0, 4))
        self.mensaje = ctk.CTkTextbox(
            cuerpo, width=470, height=200,
            fg_color=T.BG, text_color=T.TEXT,
            border_color=T.BORDER, border_width=1,
            corner_radius=8, font=T.font(12),
        )
        self.mensaje.pack(fill="both", expand=True)
        self.mensaje.insert("1.0", resumen_pedido_whatsapp(pedido, cfg))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "💬 Abrir WhatsApp", self._enviar, width=148).pack(side="left")
        button(pie, "📋 Copiar texto", self._copiar, "ghost", width=120).pack(side="left", padx=(8, 0))
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")

    def _enviar(self):
        msg = self.mensaje.get("1.0", "end-1c").strip()
        if not msg:
            toast(self, "El mensaje no puede estar vacío", "error")
            return
        if abrir_whatsapp(self.telefono.get().strip(), msg):
            toast(self.app, "Abriendo WhatsApp…")
            self.destroy()
        else:
            toast(self, "No se pudo abrir WhatsApp", "error")

    def _copiar(self):
        msg = self.mensaje.get("1.0", "end-1c").strip()
        try:
            self.clipboard_clear()
            self.clipboard_append(msg)
            self.update_idletasks()
            toast(self, "Pedido copiado al portapapeles")
        except TclError as err:
            toast(self, f"No se pudo copiar: {err}", "error")


class ProveedoresPage(ctk.CTkFrame):
    TAB_PEDIDO = "Pedido sugerido"
    TAB_PROVS = "Proveedores"
    TAB_COMPRAS = "Compras"
    TODOS_PROVS = "Todos los proveedores"

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._provs: list[dict] = []
        self._compras: list[dict] = []
        self._mapa_filtro_prov: dict[str, int] = {}
        self._filas_pedido: list[dict] = []

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        cab = ctk.CTkFrame(self, fg_color="transparent")
        cab.grid(row=0, column=0, sticky="ew")
        label(cab, "Proveedores y compras", size=24, bold=True).pack(side="left")
        button(cab, "＋ Registrar compra", self._nueva_compra, width=164).pack(side="right")
        button(cab, "＋ Nuevo proveedor", self._nuevo_prov, "ghost", width=152).pack(side="right", padx=(0, 8))

        self.pestanas = ctk.CTkTabview(
            self, fg_color=T.CARD, corner_radius=12, text_color=T.TEXT,
            segmented_button_fg_color=T.BG, segmented_button_unselected_color=T.BG,
            segmented_button_selected_color=T.SELECTED,
            segmented_button_selected_hover_color=T.SELECTED_HOVER,
            command=self._al_cambiar_tab,
        )
        self.pestanas.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        self._armar_pedido(self.pestanas.add(self.TAB_PEDIDO))
        self._armar_proveedores(self.pestanas.add(self.TAB_PROVS))
        self._armar_compras(self.pestanas.add(self.TAB_COMPRAS))

    # ---------- Tab Pedido sugerido ----------
    def _armar_pedido(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)

        barra = ctk.CTkFrame(tab, fg_color="transparent")
        barra.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 8))
        label(barra, "Proveedor:", size=12, muted=True).pack(side="left", padx=(0, 6))
        self.filtro_prov_pedido = option_menu(
            barra, [self.TODOS_PROVS], lambda _v: self._cargar_pedido(), width=210
        )
        self.filtro_prov_pedido.pack(side="left", padx=(0, 8))
        button(barra, "↻ Actualizar", self._cargar_pedido, "ghost", width=104).pack(side="left")

        button(barra, "💬 WhatsApp", self._pedido_whatsapp, width=116).pack(side="right")
        button(barra, "📄 Generar PDF", self._pedido_pdf, "ghost", width=124).pack(side="right", padx=(6, 6))
        button(barra, "📦 Cargar compra", self._pedido_a_compra, "ghost", width=132).pack(side="right")

        self.scroll_pedido = ctk.CTkScrollableFrame(tab, fg_color=T.BG, corner_radius=8)
        self.scroll_pedido.grid(row=1, column=0, sticky="nsew", padx=8)
        self.scroll_pedido.grid_columnconfigure(0, weight=1)

        self.lbl_info_pedido = label(tab, "", size=12, muted=True)
        self.lbl_info_pedido.grid(row=2, column=0, sticky="w", padx=8, pady=(8, 4))

    def _cargar_pedido(self):
        db = self.app.db
        simbolo = db.ajuste("moneda") or "$"
        decimales = int(db.ajuste("decimales") or 0)
        for w in self.scroll_pedido.winfo_children():
            w.destroy()
        self._filas_pedido.clear()

        prov_id = self._mapa_filtro_prov.get(self.filtro_prov_pedido.get())
        items = db.pedido_sugerido(proveedor_id=prov_id)
        if not items:
            label(
                self.scroll_pedido,
                "🎉 No hay productos con stock bajo o agotado para este filtro.",
                muted=True, anchor="center",
            ).grid(row=0, column=0, pady=40)
            self.lbl_info_pedido.configure(text="0 productos para reponer.")
            return

        for idx, it in enumerate(items):
            fila = ctk.CTkFrame(self.scroll_pedido, fg_color=T.CARD, corner_radius=6)
            fila.grid(row=idx, column=0, sticky="ew", pady=2, padx=2)
            fila.grid_columnconfigure(0, weight=1)

            var = ctk.BooleanVar(value=True)
            tag_stk = "AGOTADO" if it["stock"] == 0 else f"stock: {it['stock']}/{it['stock_min']}"
            prov_txt = f" · {it['proveedor_nombre']}" if it["proveedor_nombre"] else ""
            chk = ctk.CTkCheckBox(
                fila,
                text=f"{recortar(it['nombre'], 38)}   ({tag_stk}{prov_txt})",
                variable=var, font=T.font(12, it["stock"] == 0),
                text_color=T.ESTADOS["sin"][2] if it["stock"] == 0 else T.TEXT,
                fg_color=T.ACCENT,
            )
            chk.grid(row=0, column=0, sticky="w", padx=(10, 6), pady=6)

            costo_txt = formato_moneda(it["costo"], simbolo, decimales) if it["costo"] > 0 else "—"
            label(fila, f"Costo: {costo_txt}", size=11, muted=True, width=108).grid(row=0, column=1, padx=4)
            label(fila, "Pedir:", size=11, muted=True).grid(row=0, column=2, padx=(4, 2))
            e_cant = entry(fila, "1", width=54, height=28)
            e_cant.insert(0, str(it["cantidad"]))
            e_cant.grid(row=0, column=3, padx=(0, 10), pady=4)
            self._filas_pedido.append({"item": it, "var": var, "e_cant": e_cant})

        self.lbl_info_pedido.configure(
            text=f"{len(items)} producto(s) en stock bajo o agotado. Ajustá cantidades y exportá en PDF o WhatsApp."
        )

    def _recolectar_pedido(self) -> dict | None:
        seleccionados = []
        for fl in self._filas_pedido:
            if not fl["var"].get():
                continue
            try:
                cant = parse_entero(fl["e_cant"].get().strip() or "0")
            except ValueError:
                toast(self.app, f"Cantidad inválida en «{fl['item']['nombre']}»", "error")
                return None
            if cant > 0:
                copia = dict(fl["item"])
                copia["cantidad"] = cant
                seleccionados.append(copia)
        if not seleccionados:
            toast(self.app, "Marcá al menos un producto con cantidad mayor a 0", "error")
            return None
        prov_id = self._mapa_filtro_prov.get(self.filtro_prov_pedido.get())
        prov_obj = self.app.db.proveedor(prov_id) if prov_id is not None else None
        return {
            "id": int(datetime.now().strftime("%H%M%S")),
            "fecha": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "proveedor_id": prov_id,
            "proveedor_nombre": prov_obj["nombre"] if prov_obj else "",
            "proveedor_telefono": prov_obj["telefono"] if prov_obj else "",
            "items": seleccionados,
            "nota": "",
        }

    def _pedido_pdf(self):
        pedido = self._recolectar_pedido()
        if pedido is None:
            return
        try:
            ruta = generar_pedido_reposicion_pdf(pedido, _config_pdf(self.app.db))
            abrir_archivo(ruta)
            toast(self.app, f"Pedido PDF listo: {ruta.name}")
        except Exception as err:
            registrar_error(repr(err))
            toast(self.app, str(err), "error")

    def _pedido_whatsapp(self):
        pedido = self._recolectar_pedido()
        if pedido is not None:
            WhatsAppPedidoDialog(self.app, pedido)

    def _pedido_a_compra(self):
        pedido = self._recolectar_pedido()
        if pedido is None:
            return
        CompraDialog(
            self.app,
            items_iniciales=pedido["items"],
            proveedor_id=pedido["proveedor_id"],
            al_guardar=self.refresh,
        )

    # ---------- Tab Proveedores ----------
    def _armar_proveedores(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)

        barra = ctk.CTkFrame(tab, fg_color="transparent")
        barra.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 8))
        self.busqueda = entry(barra, "Buscar proveedor por nombre, teléfono o CUIT...", width=320, height=34)
        self.busqueda.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.busqueda.bind("<KeyRelease>", lambda _e: self._filtrar_provs())

        button(barra, "Eliminar", self._eliminar_prov, "danger", width=88).pack(side="right")
        button(barra, "Editar", self._editar_prov, "ghost", width=78).pack(side="right", padx=(6, 6))
        button(barra, "Ver pedido", self._pedido_de_prov, "ghost", width=102).pack(side="right")

        self.tabla_provs = Tabla(tab, COLUMNAS_PROVEEDORES, alto=13)
        self.tabla_provs.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 6))
        self.tabla_provs.tree.bind("<Double-1>", lambda _e: self._editar_prov())

    def _filtrar_provs(self):
        tokens = normalizar(self.busqueda.get()).split()
        todos = self.app.db.proveedores()
        self._provs = [
            p for p in todos
            if all(t in normalizar(f"{p['nombre']} {p['telefono']} {p['cuit']} {p['email']}") for t in tokens)
        ]
        self.tabla_provs.cargar([
            (
                p["nombre"],
                p.get("telefono") or "—",
                p.get("cuit") or "—",
                p.get("email") or "—",
                p.get("direccion") or "—",
                "Activo" if p.get("activo", 1) else "Inactivo",
            )
            for p in self._provs
        ])

    def _prov_sel(self) -> dict | None:
        sel = self.tabla_provs.tree.selection()
        if not sel:
            toast(self.app, "Seleccioná un proveedor de la lista", "error")
            return None
        idx = self.tabla_provs.tree.index(sel[0])
        return self._provs[idx] if 0 <= idx < len(self._provs) else None

    def _nuevo_prov(self):
        ProveedorDialog(self.app, al_guardar=lambda _pid: self.refresh())

    def _editar_prov(self):
        p = self._prov_sel()
        if p is not None:
            ProveedorDialog(self.app, proveedor_id=p["id"], al_guardar=lambda _pid: self.refresh())

    def _eliminar_prov(self):
        p = self._prov_sel()
        if p is None:
            return
        if not confirm(
            self.app, "Eliminar proveedor",
            f"¿Eliminar a «{p['nombre']}»?\nLos productos vinculados quedarán sin proveedor asignado.",
            "Eliminar", True,
        ):
            return
        self.app.db.eliminar_proveedor(p["id"])
        self.refresh()
        toast(self.app, f"Proveedor eliminado: {p['nombre']}")

    def _pedido_de_prov(self):
        p = self._prov_sel()
        if p is None:
            return
        for etq, pid in self._mapa_filtro_prov.items():
            if pid == p["id"]:
                self.filtro_prov_pedido.set(etq)
                break
        self.pestanas.set(self.TAB_PEDIDO)
        self._cargar_pedido()

    # ---------- Tab Compras ----------
    def _armar_compras(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)

        barra = ctk.CTkFrame(tab, fg_color="transparent")
        barra.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 8))
        label(barra, "Historial de compras e ingresos de stock", size=13, muted=True).pack(side="left")
        button(barra, "Ver detalle", self._detalle_compra, "ghost", width=102).pack(side="right")

        self.tabla_compras = Tabla(tab, COLUMNAS_COMPRAS, alto=13)
        self.tabla_compras.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 6))
        self.tabla_compras.tree.bind("<Double-1>", lambda _e: self._detalle_compra())

    def _nueva_compra(self):
        CompraDialog(self.app, al_guardar=self.refresh)

    def _cargar_compras(self):
        db = self.app.db
        simbolo = db.ajuste("moneda") or "$"
        decimales = int(db.ajuste("decimales") or 0)
        self._compras = db.compras(limite=200)
        self.tabla_compras.cargar([
            (
                f"#{c['id']}",
                _fmt_fecha(c["fecha"]),
                c.get("proveedor_nombre") or "Sin especificar",
                c.get("comprobante") or "—",
                c.get("unidades") or 0,
                c.get("medio_pago") or "",
                formato_moneda(c["total"], simbolo, decimales),
            )
            for c in self._compras
        ])

    def _detalle_compra(self):
        sel = self.tabla_compras.tree.selection()
        if not sel:
            toast(self.app, "Seleccioná una compra de la lista", "error")
            return
        idx = self.tabla_compras.tree.index(sel[0])
        if 0 <= idx < len(self._compras):
            CompraDetalleDialog(self.app, self._compras[idx]["id"])

    def _al_cambiar_tab(self):
        tab = self.pestanas.get()
        if tab == self.TAB_PEDIDO:
            self._cargar_pedido()
        elif tab == self.TAB_PROVS:
            self._filtrar_provs()
        else:
            self._cargar_compras()

    def refresh(self):
        actual_id = self._mapa_filtro_prov.get(self.filtro_prov_pedido.get())
        self._mapa_filtro_prov = {}
        opciones = [self.TODOS_PROVS]
        sel_txt = self.TODOS_PROVS
        for p in self.app.db.proveedores():
            base = recortar(p["nombre"], 26)
            etq = base if base not in self._mapa_filtro_prov else f"{base} [#{p['id']}]"
            self._mapa_filtro_prov[etq] = int(p["id"])
            opciones.append(etq)
            if actual_id is not None and int(p["id"]) == int(actual_id):
                sel_txt = etq
        self.filtro_prov_pedido.configure(values=opciones)
        self.filtro_prov_pedido.set(sel_txt)
        self._cargar_pedido()
        self._filtrar_provs()
        self._cargar_compras()