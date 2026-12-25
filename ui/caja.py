"""Caja / Ventas: carrito, combos, promos por cantidad, pago mixto, cuotas y resumen."""
from datetime import datetime

import customtkinter as ctk

from database import CUOTAS_OPCIONES, MEDIOS_PAGO, calcular_linea_promo, normalizar_codigo
from ui import theme as T
from ui.combos import CombosDialog
from ui.dialogs import ProductDialog
from ui.exportar import ExportarReportesDialog
from ui.impresion import TicketDialog
from ui.promos import PromosDialog
from ui.widgets import (
    Modal, Tabla, button, card, confirm, entry, info, label, option_menu, segmented, toast,
)
from utils import (
    formato_moneda, normalizar, numero_a_texto, parse_numero, recortar, redondear,
    reproducir_sonido,
)

try:
    from codigo_online import buscar_codigo_async
except Exception:
    buscar_codigo_async = None

PERIODOS = {"Hoy": "dia", "Este mes": "mes", "Todo": "todo"}
MEDIOS_UI = list(MEDIOS_PAGO) + ["Mixto"]

COLUMNAS_VENTAS = [
    ("N°", 58),
    ("Fecha y hora", 136),
    ("Unid.", 52),
    ("Medio de pago", 160),
    ("Desc.", 80),
    ("Rec.", 76),
    ("Total", 104),
    ("Estado", 76),
]


def _fmt_fecha(iso: str) -> str:
    try:
        return datetime.strptime(iso, "%Y-%m-%d %H:%M:%S").strftime("%d/%m/%Y %H:%M:%S")
    except (ValueError, TypeError):
        return str(iso or "")


def _fmt_dia(iso_dia: str) -> str:
    try:
        return datetime.strptime(iso_dia, "%Y-%m-%d").strftime("%d/%m/%Y")
    except (ValueError, TypeError):
        return str(iso_dia or "")


def _a_texto_input(valor: float, decimales: int) -> str:
    if decimales == 0:
        return str(int(round(valor)))
    return numero_a_texto(redondear(valor, decimales))


class BuscarProductoDialog(Modal):
    """Selector de productos para agregar al carrito desde búsqueda o botón."""

    def __init__(self, app, al_elegir, consulta_inicial: str = ""):
        super().__init__(app, "Buscar producto para agregar")
        self.app, self.al_elegir = app, al_elegir
        self._items: list[dict] = []

        self.busqueda = entry(self, "Filtrar por nombre, código o categoría...", width=560)
        self.busqueda.pack(fill="x", padx=18, pady=(16, 10))
        if consulta_inicial:
            self.busqueda.insert(0, consulta_inicial)
        self.busqueda.bind("<KeyRelease>", lambda _e: self._filtrar())
        self.busqueda.bind("<Return>", self._agregar_seleccionado)
        self.busqueda.bind("<KP_Enter>", self._agregar_seleccionado)

        self.tabla = Tabla(
            self,
            [("Código", 96), ("Nombre", 260), ("Stock", 76), ("Precio", 104)],
            10,
        )
        self.tabla.pack(fill="both", expand=True, padx=18)
        self.tabla.tree.bind("<Double-1>", self._agregar_seleccionado)
        self.tabla.tree.bind("<Return>", self._agregar_seleccionado)

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=18, pady=(10, 16))
        self.info = label(pie, "", size=12, muted=True)
        self.info.pack(side="left")
        button(pie, "Agregar al carrito", self._agregar_seleccionado).pack(side="right")
        button(pie, "Cerrar", self.destroy, "ghost").pack(side="right", padx=(0, 8))

        self._filtrar()

    def al_mostrar(self):
        self.focus_force()
        self.busqueda.focus_set()
        self.busqueda.icursor("end")

    def _filtrar(self):
        db = self.app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        promos_mapa = db.promos_activas_mapa()
        tokens = normalizar(self.busqueda.get()).split()
        self._items = [
            p for p in db.productos()
            if p["disponible"]
            and all(
                t in normalizar(f"{p['nombre']} {p['codigo']} {p['categoria']}")
                for t in tokens
            )
        ]
        filas = [
            (
                p["codigo"] or "—",
                f"{p['nombre']}  🏷" if p["id"] in promos_mapa else p["nombre"],
                "—" if p["stock"] is None else str(p["stock"]),
                formato_moneda(p["precio"], simbolo, decimales),
            )
            for p in self._items
        ]
        self.tabla.cargar(filas)
        if filas:
            primero = self.tabla.tree.get_children()[0]
            self.tabla.tree.selection_set(primero)
        self.info.configure(text=f"{len(filas)} disponibles (doble clic o Enter para agregar).")

    def _agregar_seleccionado(self, _evento=None):
        sel = self.tabla.tree.selection()
        if not sel:
            if len(self._items) == 1:
                elegido = self._items[0]
            else:
                return "break"
        else:
            idx = self.tabla.tree.index(sel[0])
            elegido = self._items[idx]
        self.al_elegir(elegido["id"])
        self.destroy()
        return "break"


class VentaDetalleDialog(Modal):
    """Comprobante interno de una venta, con desglose de promos, pagos y anulación."""

    def __init__(self, app, venta_id: int, al_cambiar):
        super().__init__(app, f"Detalle — Venta #{venta_id}")
        self.app, self.venta_id, self.al_cambiar = app, venta_id, al_cambiar
        v = app.db.venta_detalle(venta_id)
        if v is None:
            self.after(10, self.destroy)
            return
        self.venta = v
        db = app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))

        cabecera = ctk.CTkFrame(self, fg_color="transparent")
        cabecera.pack(fill="x", padx=20, pady=(16, 6))
        titulo = f"Venta #{v['id']}  —  {_fmt_fecha(v['fecha'])}"
        label(cabecera, titulo, size=16, bold=True).pack(side="left")
        estado_txt = "ANULADA" if v["anulada"] else "Activa"
        estado_color = T.ESTADOS["sin"][2] if v["anulada"] else T.ESTADOS["ok"][2]
        label(cabecera, estado_txt, size=13, bold=True, text_color=estado_color).pack(side="right")

        sub_txt = f"Medio de pago: {v['medio_pago']}"
        if v["anulada"] and v["fecha_anulacion"]:
            sub_txt += f"   ·   Anulada el {_fmt_fecha(v['fecha_anulacion'])}"
        label(self, sub_txt, size=12, muted=True, wraplength=700).pack(
            anchor="w", padx=20, pady=(0, 6)
        )

        tabla = Tabla(
            self,
            [("Cant.", 52), ("Código", 90), ("Producto", 230),
             ("Precio u.", 96), ("Promo / Pack", 120), ("Subtotal", 104)],
            7,
        )
        tabla.pack(fill="both", expand=True, padx=20)
        tabla.cargar([
            (
                i["cantidad"],
                i["codigo"] or "—",
                i["nombre"],
                formato_moneda(i["precio_unitario"], simbolo, decimales),
                (
                    f"−{formato_moneda(i['descuento_promo'], simbolo, decimales)}"
                    if (i.get("descuento_promo") or 0) > 0 else "—"
                ),
                formato_moneda(i["subtotal"], simbolo, decimales),
            )
            for i in v["items"]
        ])

        pagos = v.get("pagos") or []
        if len(pagos) > 1 or any(p["cuotas"] > 1 for p in pagos):
            label(self, "Desglose de pagos", size=12, bold=True, muted=True).pack(
                anchor="w", padx=20, pady=(8, 3)
            )
            tabla_pagos = Tabla(
                self,
                [("Medio", 136), ("Importe", 108), ("Cuotas", 140),
                 ("Recargo", 104), ("Total tramo", 112)],
                min(4, max(2, len(pagos))),
            )
            tabla_pagos.pack(fill="x", padx=20)
            tabla_pagos.cargar([
                (
                    pg["medio_pago"],
                    formato_moneda(pg["monto_base"], simbolo, decimales),
                    (
                        f"{pg['cuotas']}×{formato_moneda(pg['monto_cuota'], simbolo, decimales)}"
                        if pg["cuotas"] > 1 else "1"
                    ),
                    (
                        f"+{formato_moneda(pg['recargo_monto'], simbolo, decimales)}"
                        if pg["recargo_monto"] > 0 else "—"
                    ),
                    formato_moneda(pg["monto_total"], simbolo, decimales),
                )
                for pg in pagos
            ])

        totales = card(self, fg_color=T.CARD)
        totales.pack(fill="x", padx=20, pady=(8, 8))
        cuerpo = ctk.CTkFrame(totales, fg_color="transparent")
        cuerpo.pack(fill="x", padx=14, pady=10)
        cuerpo.grid_columnconfigure(1, weight=1)

        fila_n = 0

        def linea(titulo_l, valor_l, bold=False, color=None):
            nonlocal fila_n
            label(cuerpo, titulo_l, size=13 if not bold else 16, bold=bold,
                  muted=not bold).grid(row=fila_n, column=0, sticky="w", pady=1)
            kw = {"text_color": color} if color else {}
            label(cuerpo, valor_l, size=13 if not bold else 16, bold=bold,
                  anchor="e", **kw).grid(row=fila_n, column=1, sticky="e", pady=1)
            fila_n += 1

        if (v.get("descuento_promos") or 0) > 0:
            linea(
                "Ahorro en promos / packs",
                f"− {formato_moneda(v['descuento_promos'], simbolo, decimales)}",
                color=T.ESTADOS["ok"][2],
            )
        linea("Subtotal", formato_moneda(v["subtotal"], simbolo, decimales))
        if v["descuento_monto"] > 0:
            linea(
                f"Descuento ({v['descuento_pct']:g} %)",
                f"− {formato_moneda(v['descuento_monto'], simbolo, decimales)}",
            )
        if v["recargo_monto"] > 0:
            linea(
                f"Recargo ({v['recargo_pct']:g} %)",
                f"+ {formato_moneda(v['recargo_monto'], simbolo, decimales)}",
            )
        linea("Total", formato_moneda(v["total"], simbolo, decimales), bold=True)
        tiene_efectivo = any(p["medio_pago"] == "Efectivo" for p in pagos) or v["medio_pago"] == "Efectivo"
        if tiene_efectivo and (v["vuelto"] > 0 or v["medio_pago"] == "Efectivo"):
            linea(
                "Total recibido / Vuelto",
                f"{formato_moneda(v['pagado'], simbolo, decimales)}  /  "
                f"{formato_moneda(v['vuelto'], simbolo, decimales)}",
            )
        if v["nota"]:
            label(self, f"Nota: {v['nota']}", size=12, muted=True,
                  wraplength=700).pack(anchor="w", padx=20, pady=(0, 6))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(4, 16))
        if not v["anulada"]:
            button(pie, "Anular venta", self._anular, "danger").pack(side="left")
        button(
            pie, "📄 Ticket PDF",
            lambda: TicketDialog(
                self.app, self.venta_id,
                al_cerrar=lambda: self.grab_set() if self.winfo_exists() else None,
            ),
            "ghost", width=124,
        ).pack(side="left", padx=(8 if not v["anulada"] else 0, 0))
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")

    def _anular(self):
        self._confirmar_anulacion()

    def _confirmar_anulacion(self):
        if not confirm(
            self,
            "Anular venta",
            f"¿Anular la venta #{self.venta_id}?\n"
            "Se reintegrará el stock de los productos que cuentan unidades.",
            "Anular venta",
            True,
        ):
            self.grab_set()
            return
        try:
            self.app.db.anular_venta(self.venta_id, motivo="Anulada desde Caja")
        except ValueError as error:
            info(self, "No se pudo anular", str(error))
            return
        self.destroy()
        toast(self.app, f"Venta #{self.venta_id} anulada")
        self.al_cambiar()


class ResumenDiarioDialog(Modal):
    """Desglose día por día para el mes actual."""

    def __init__(self, app, resumen_mes: dict):
        super().__init__(app, f"Resumen por día — {resumen_mes['referencia']}")
        db = app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))

        label(
            self,
            f"Ventas activas por día en {resumen_mes['referencia']}",
            size=15, bold=True,
        ).pack(anchor="w", padx=20, pady=(16, 8))

        tabla = Tabla(self, [("Fecha", 130), ("Ventas", 90), ("Total vendido", 150)], 10)
        tabla.pack(fill="both", expand=True, padx=20)
        tabla.cargar([
            (_fmt_dia(d["dia"]), d["cantidad"], formato_moneda(d["total"], simbolo, decimales))
            for d in resumen_mes["por_dia"]
        ])

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(10, 16))
        total_txt = formato_moneda(resumen_mes["total"], simbolo, decimales)
        label(pie, f"Total del mes: {total_txt} ({resumen_mes['cantidad']} ventas)",
              bold=True).pack(side="left")
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")


class FilaCarrito(ctk.CTkFrame):
    """Una línea interactiva del carrito con visualización de promo/sugerencia."""

    def __init__(self, master, pagina, pid: int):
        super().__init__(master, fg_color=T.BG, corner_radius=8)
        self.pagina, self.pid = pagina, pid
        self.grid_columnconfigure(0, weight=1)

        textos = ctk.CTkFrame(self, fg_color="transparent")
        textos.grid(row=0, column=0, sticky="w", padx=(10, 6), pady=6)
        self.lbl_nombre = label(textos, "", size=13, bold=True, wraplength=240)
        self.lbl_nombre.pack(anchor="w")
        self.lbl_unit = label(textos, "", size=11, muted=True)
        self.lbl_unit.pack(anchor="w")
        self.lbl_promo = label(textos, "", size=11)
        self.lbl_promo.pack(anchor="w")

        controles = ctk.CTkFrame(self, fg_color="transparent")
        controles.grid(row=0, column=1, padx=4)
        button(controles, "−", lambda p=pid: pagina.cambiar_cantidad(p, -1),
               "ghost", width=26, height=26, font=T.font(13)).pack(side="left")
        self.lbl_cant = label(controles, "1", size=13, bold=True, width=30, anchor="center")
        self.lbl_cant.pack(side="left")
        button(controles, "+", lambda p=pid: pagina.cambiar_cantidad(p, 1),
               "ghost", width=26, height=26, font=T.font(13)).pack(side="left")

        self.lbl_sub = label(self, "", size=13, bold=True, width=82, anchor="e")
        self.lbl_sub.grid(row=0, column=2, padx=(4, 4))

        button(self, "✕", lambda p=pid: pagina.quitar_item(p),
               "ghost", width=26, height=26, font=T.font(12)).grid(row=0, column=3, padx=(0, 8))

    def actualizar(self, item: dict, res_promo: dict, simbolo: str, decimales: int):
        self.lbl_nombre.configure(text=recortar(item["nombre"], 32))
        stock_txt = "sin conteo" if item["stock"] is None else f"stock: {item['stock']}"
        precio_txt = formato_moneda(item["precio"], simbolo, decimales)
        self.lbl_unit.configure(text=f"{precio_txt} c/u  ·  {stock_txt}")
        if res_promo["descuento_promo"] > 0:
            ahorro_txt = formato_moneda(res_promo["descuento_promo"], simbolo, decimales)
            self.lbl_promo.configure(
                text=f"🏷 {res_promo['promo_etiqueta']}  (−{ahorro_txt})",
                text_color=T.ESTADOS["ok"][2],
            )
            self.lbl_promo.pack(anchor="w")
        elif res_promo["promo_sugerencia"]:
            self.lbl_promo.configure(
                text=f"🏷 Promo disp.: {res_promo['promo_sugerencia']}",
                text_color=T.MUTED,
            )
            self.lbl_promo.pack(anchor="w")
        else:
            self.lbl_promo.pack_forget()
        self.lbl_cant.configure(text=str(item["cantidad"]))
        self.lbl_sub.configure(
            text=formato_moneda(res_promo["subtotal_final"], simbolo, decimales)
        )


class FilaComboCarrito(ctk.CTkFrame):
    """Una línea del carrito correspondiente a un combo / pack."""

    def __init__(self, master, pagina, cid: int):
        super().__init__(master, fg_color=T.BG, corner_radius=8)
        self.pagina, self.cid = pagina, cid
        self.grid_columnconfigure(0, weight=1)

        textos = ctk.CTkFrame(self, fg_color="transparent")
        textos.grid(row=0, column=0, sticky="w", padx=(10, 6), pady=6)
        self.lbl_nombre = label(textos, "", size=13, bold=True, wraplength=240)
        self.lbl_nombre.pack(anchor="w")
        self.lbl_comp = label(textos, "", size=11, muted=True, wraplength=240)
        self.lbl_comp.pack(anchor="w")
        self.lbl_ahorro = label(textos, "", size=11, text_color=T.ESTADOS["ok"][2])
        self.lbl_ahorro.pack(anchor="w")

        controles = ctk.CTkFrame(self, fg_color="transparent")
        controles.grid(row=0, column=1, padx=4)
        button(controles, "−", lambda c=cid: pagina.cambiar_cantidad_combo(c, -1),
               "ghost", width=26, height=26, font=T.font(13)).pack(side="left")
        self.lbl_cant = label(controles, "1", size=13, bold=True, width=30, anchor="center")
        self.lbl_cant.pack(side="left")
        button(controles, "+", lambda c=cid: pagina.cambiar_cantidad_combo(c, 1),
               "ghost", width=26, height=26, font=T.font(13)).pack(side="left")

        self.lbl_sub = label(self, "", size=13, bold=True, width=82, anchor="e")
        self.lbl_sub.grid(row=0, column=2, padx=(4, 4))

        button(self, "✕", lambda c=cid: pagina.quitar_combo(c),
               "ghost", width=26, height=26, font=T.font(12)).grid(row=0, column=3, padx=(0, 8))

    def actualizar(self, combo: dict, simbolo: str, decimales: int):
        cant = combo["cantidad"]
        sub = redondear(combo["precio"] * cant, decimales)
        lista = redondear(
            sum(i["precio"] * i["cantidad"] for i in combo["items"]) * cant, decimales
        )
        ahorro = redondear(max(0.0, lista - sub), decimales)
        self.lbl_nombre.configure(text=f"🎁 {recortar(combo['nombre'], 28)}")
        resumen = ", ".join(f"{i['cantidad']}×{i['nombre']}" for i in combo["items"])
        self.lbl_comp.configure(text=recortar(resumen, 42))
        if ahorro > 0:
            self.lbl_ahorro.configure(
                text=f"Ahorro pack: −{formato_moneda(ahorro, simbolo, decimales)}"
            )
            self.lbl_ahorro.pack(anchor="w")
        else:
            self.lbl_ahorro.pack_forget()
        self.lbl_cant.configure(text=str(cant))
        self.lbl_sub.configure(text=formato_moneda(sub, simbolo, decimales))


class TramoPagoRow(ctk.CTkFrame):
    """Un medio de pago dentro de una venta en modo Mixto."""

    def __init__(self, master, pagina, medio_inicial: str = "Efectivo"):
        super().__init__(master, fg_color=T.CARD, corner_radius=8)
        self.pagina = pagina

        fila = ctk.CTkFrame(self, fg_color="transparent")
        fila.pack(fill="x", padx=6, pady=6)

        self.medio = option_menu(
            fila, list(MEDIOS_PAGO), lambda _v: self._al_cambiar_medio(), width=118
        )
        self.medio.set(medio_inicial)
        self.medio.pack(side="left", padx=(0, 4))

        self.monto = entry(fila, "Monto", width=86, height=30)
        self.monto.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.monto.bind("<KeyRelease>", lambda _e: pagina._recalcular_totales())
        self.monto.bind("<Return>", pagina._consumir_enter)
        self.monto.bind("<KP_Enter>", pagina._consumir_enter)
        self.monto.bind("<Control-Return>", pagina._cobrar_atajo)
        self.monto.bind("<Control-KP_Enter>", pagina._cobrar_atajo)

        button(
            fila, "Resto", lambda: pagina._completar_resto_tramo(self),
            "ghost", width=48, height=30, font=T.font(11),
        ).pack(side="left", padx=(0, 2))
        button(
            fila, "✕", lambda: pagina._quitar_tramo(self),
            "ghost", width=26, height=30, font=T.font(12),
        ).pack(side="left")

        self.sub_credito = ctk.CTkFrame(self, fg_color="transparent")
        label(self.sub_credito, "Cuotas:", size=11, muted=True).pack(side="left", padx=(8, 4))
        self.cuotas = option_menu(
            self.sub_credito, [str(c) for c in CUOTAS_OPCIONES],
            lambda _v: pagina._recalcular_totales(), width=64,
        )
        self.cuotas.set("1")
        self.cuotas.pack(side="left", padx=(0, 8))
        label(self.sub_credito, "Rec. %:", size=11, muted=True).pack(side="left", padx=(0, 4))
        self.recargo_pct = entry(self.sub_credito, "0", width=56, height=28)
        self.recargo_pct.pack(side="left", padx=(0, 6))
        self.recargo_pct.bind("<KeyRelease>", lambda _e: pagina._recalcular_totales())
        self.recargo_pct.bind("<Return>", pagina._consumir_enter)
        self.recargo_pct.bind("<KP_Enter>", pagina._consumir_enter)
        self.recargo_pct.bind("<Control-Return>", pagina._cobrar_atajo)
        self.recargo_pct.bind("<Control-KP_Enter>", pagina._cobrar_atajo)
        self.lbl_cuota_tramo = label(self.sub_credito, "", size=11, muted=True)
        self.lbl_cuota_tramo.pack(side="left", padx=(2, 6))

        self._actualizar_sub_credito()

    def _al_cambiar_medio(self):
        self._actualizar_sub_credito()
        self.pagina._recalcular_totales()

    def _actualizar_sub_credito(self):
        if self.medio.get() == "Crédito":
            self.sub_credito.pack(fill="x", padx=4, pady=(0, 6))
        else:
            self.cuotas.set("1")
            self.recargo_pct.delete(0, "end")
            self.sub_credito.pack_forget()


class CajaPage(ctk.CTkFrame):
    COBRAR = "Cobrar"
    VENTAS = "Ventas y Resumen"

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.carrito: dict[int, dict] = {}
        self._filas_carrito: dict[int, FilaCarrito] = {}
        self.carrito_combos: dict[int, dict] = {}
        self._filas_combos: dict[int, FilaComboCarrito] = {}
        self._promos_mapa: dict[int, list[dict]] = {}
        self._legs_mixto: list[TramoPagoRow] = []
        self._efectivo_visible = False
        self._ultimo_resumen_mes: dict | None = None
        self._ultima_venta_id: int | None = None
        self._dia_activo = datetime.now().strftime("%Y-%m-%d")
        self._programar_chequeo_dia()

        label(self, "Caja y ventas", size=24, bold=True).pack(anchor="w")
        self.pestanas = ctk.CTkTabview(
            self, fg_color=T.CARD, corner_radius=12, text_color=T.TEXT,
            segmented_button_fg_color=T.BG, segmented_button_unselected_color=T.BG,
            segmented_button_selected_color=T.SELECTED,
            segmented_button_selected_hover_color=T.SELECTED_HOVER,
            command=self._al_cambiar_tab,
        )
        self.pestanas.pack(fill="both", expand=True, pady=(8, 0))
        self._armar_cobrar(self.pestanas.add(self.COBRAR))
        self._armar_ventas(self.pestanas.add(self.VENTAS))

    def _sonar(self, tipo: str = "ok"):
        try:
            activo = self.app.db.ajuste("sonido_escaneo") != "0"
        except Exception:
            activo = True
        if activo:
            reproducir_sonido(tipo)

    # ---------- pestaña Cobrar ----------
    def _armar_cobrar(self, tab):
        tab.grid_columnconfigure(0, weight=3)
        tab.grid_columnconfigure(1, weight=2)
        tab.grid_rowconfigure(0, weight=1)

        # Columna izquierda: escaneo/búsqueda + carrito
        izq = ctk.CTkFrame(tab, fg_color="transparent")
        izq.grid(row=0, column=0, sticky="nsew", padx=(6, 10), pady=6)
        izq.grid_columnconfigure(0, weight=1)
        izq.grid_rowconfigure(1, weight=1)

        barra_scan = ctk.CTkFrame(izq, fg_color="transparent")
        barra_scan.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.scan_entrada = entry(
            barra_scan, "Escaneá código/QR o buscá por nombre + Enter",
            height=42, font=T.font(14),
        )
        self.scan_entrada.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.scan_entrada.bind("<Return>", self._al_escanear)
        self.scan_entrada.bind("<KP_Enter>", self._al_escanear)
        button(barra_scan, "Agregar", self._al_escanear, height=42, width=88).pack(side="left", padx=(0, 6))
        button(barra_scan, "Buscar… (F2)", lambda: self._abrir_buscador(""),
               "ghost", height=42, width=116).pack(side="left")

        self.lista_carrito = ctk.CTkScrollableFrame(izq, fg_color="transparent")
        self.lista_carrito.grid(row=1, column=0, sticky="nsew")
        self.lista_carrito.grid_columnconfigure(0, weight=1)
        self.lbl_vacio = label(
            self.lista_carrito,
            "El carrito está vacío.\nEscaneá un código o presioná F2 para buscar un producto.",
            muted=True, anchor="center", justify="center",
        )
        self.lbl_vacio.grid(row=0, column=0, pady=40)

        pie_izq = ctk.CTkFrame(izq, fg_color="transparent")
        pie_izq.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.lbl_resumen_carrito = label(pie_izq, "0 productos · 0 u.", size=12, muted=True)
        self.lbl_resumen_carrito.pack(side="left")
        button(pie_izq, "Vaciar carrito", self.vaciar_carrito,
               "ghost", height=32, width=114).pack(side="right")
        button(pie_izq, "🏷 Promos", self._abrir_promos,
               "ghost", height=32, width=98).pack(side="right", padx=(0, 6))
        button(pie_izq, "🎁 Combos", self._abrir_combos,
               "ghost", height=32, width=104).pack(side="right", padx=(0, 6))

        # Columna derecha: panel de cobro
        der = ctk.CTkScrollableFrame(tab, fg_color=T.BG, corner_radius=10)
        der.grid(row=0, column=1, sticky="nsew", padx=(4, 6), pady=6)
        der.grid_columnconfigure(0, weight=1)

        fila_sub = ctk.CTkFrame(der, fg_color="transparent")
        fila_sub.pack(fill="x", padx=12, pady=(10, 2))
        label(fila_sub, "Subtotal", size=14, muted=True).pack(side="left")
        self.lbl_subtotal = label(fila_sub, "$ 0", size=15, bold=True)
        self.lbl_subtotal.pack(side="right")

        self.lbl_ahorro_promos = label(der, "", size=12, text_color=T.ESTADOS["ok"][2])

        # Descuento (% o $)
        label(der, "Descuento adicional", size=12, muted=True).pack(anchor="w", padx=12, pady=(6, 2))
        fila_desc = ctk.CTkFrame(der, fg_color="transparent")
        fila_desc.pack(fill="x", padx=12, pady=(0, 6))
        self.desc_tipo = segmented(
            fila_desc, ["%", "$"], lambda _v: self._recalcular_totales(), width=78
        )
        self.desc_tipo.set("%")
        self.desc_tipo.pack(side="left", padx=(0, 8))
        self.desc_valor = entry(fila_desc, "0", width=84, height=34)
        self.desc_valor.pack(side="left")
        self.desc_valor.bind("<KeyRelease>", lambda _e: self._recalcular_totales())
        self.desc_valor.bind("<Return>", self._consumir_enter)
        self.desc_valor.bind("<KP_Enter>", self._consumir_enter)
        self.lbl_desc_calc = label(fila_desc, "—", size=12, muted=True, anchor="e")
        self.lbl_desc_calc.pack(side="right", fill="x", expand=True)

        # Medio de pago (incluye Mixto)
        label(der, "Medio de pago", size=12, muted=True).pack(anchor="w", padx=12, pady=(2, 2))
        self.medio_pago = option_menu(
            der, MEDIOS_UI, lambda _v: self._al_cambiar_medio(), width=240
        )
        self.medio_pago.set("Efectivo")
        self.medio_pago.pack(fill="x", padx=12, pady=(0, 6))

        # Contenedor dinámico según medio de pago
        self.extra_pago = ctk.CTkFrame(der, fg_color="transparent")
        self.extra_pago.pack(fill="x", padx=12)

        # Bloque Crédito individual
        self.credito_frame = ctk.CTkFrame(self.extra_pago, fg_color="transparent")
        fila_cred = ctk.CTkFrame(self.credito_frame, fg_color="transparent")
        fila_cred.pack(fill="x", pady=(0, 4))
        col_c = ctk.CTkFrame(fila_cred, fg_color="transparent")
        col_c.pack(side="left", fill="x", expand=True, padx=(0, 6))
        label(col_c, "Cuotas", size=12, muted=True).pack(anchor="w")
        self.cuotas = option_menu(
            col_c, [str(c) for c in CUOTAS_OPCIONES],
            lambda _v: self._recalcular_totales(), width=100,
        )
        self.cuotas.set("1")
        self.cuotas.pack(fill="x", pady=(2, 0))
        col_r = ctk.CTkFrame(fila_cred, fg_color="transparent")
        col_r.pack(side="left", fill="x", expand=True, padx=(6, 0))
        label(col_r, "Recargo %", size=12, muted=True).pack(anchor="w")
        self.recargo_pct = entry(col_r, "0", height=34)
        self.recargo_pct.pack(fill="x", pady=(2, 0))
        self.recargo_pct.bind("<KeyRelease>", lambda _e: self._recalcular_totales())
        self.recargo_pct.bind("<Return>", self._consumir_enter)
        self.recargo_pct.bind("<KP_Enter>", self._consumir_enter)
        self.lbl_cuota = label(self.credito_frame, "", size=12, bold=True)
        self.lbl_cuota.pack(anchor="w", pady=(0, 4))

        # Bloque Pago Mixto
        self.mixto_frame = ctk.CTkFrame(self.extra_pago, fg_color="transparent")
        self.mixto_legs_box = ctk.CTkFrame(self.mixto_frame, fg_color="transparent")
        self.mixto_legs_box.pack(fill="x")
        barra_mixto = ctk.CTkFrame(self.mixto_frame, fg_color="transparent")
        barra_mixto.pack(fill="x", pady=(2, 4))
        button(
            barra_mixto, "＋ Agregar medio", lambda: self._agregar_tramo("QR / Billetera"),
            "ghost", height=28, width=136, font=T.font(12),
        ).pack(side="left")
        self.lbl_mixto_estado = label(barra_mixto, "", size=12, bold=True, anchor="e")
        self.lbl_mixto_estado.pack(side="right", fill="x", expand=True)

        # Bloque Efectivo (paga con + vuelto)
        self.efectivo_frame = ctk.CTkFrame(self.extra_pago, fg_color="transparent")
        fila_ef = ctk.CTkFrame(self.efectivo_frame, fg_color="transparent")
        fila_ef.pack(fill="x", pady=(4, 4))
        self.lbl_paga_con = label(fila_ef, "Paga con", size=12, muted=True)
        self.lbl_paga_con.pack(side="left")
        self.pagado = entry(fila_ef, "Exacto", width=124, height=34)
        self.pagado.pack(side="right")
        self.pagado.bind("<KeyRelease>", lambda _e: self._recalcular_totales())
        self.pagado.bind("<Return>", self._consumir_enter)
        self.pagado.bind("<KP_Enter>", self._consumir_enter)
        self.lbl_vuelto = label(self.efectivo_frame, "Vuelto: exacto", size=13, bold=True)
        self.lbl_vuelto.pack(anchor="e", pady=(0, 4))

        # Caja de Total
        caja_total = card(der, fg_color=T.CARD, corner_radius=10)
        caja_total.pack(fill="x", padx=12, pady=(8, 8))
        label(caja_total, "TOTAL A COBRAR", size=11, bold=True, muted=True).pack(
            anchor="w", padx=14, pady=(10, 0)
        )
        self.lbl_total = label(caja_total, "$ 0", size=26, bold=True)
        self.lbl_total.pack(anchor="w", padx=14, pady=(2, 2))
        self.lbl_detalle_total = label(caja_total, "", size=11, muted=True, wraplength=280)
        self.lbl_detalle_total.pack(anchor="w", padx=14, pady=(0, 10))

        # Nota opcional
        label(der, "Nota (opcional)", size=12, muted=True).pack(anchor="w", padx=12, pady=(0, 2))
        self.nota = entry(der, "Ej.: Cliente, últ. 4 dígitos…", height=34)
        self.nota.pack(fill="x", padx=12, pady=(0, 12))
        self.nota.bind("<Return>", self._consumir_enter)
        self.nota.bind("<KP_Enter>", self._consumir_enter)

        for campo in (self.scan_entrada, self.desc_valor, self.recargo_pct, self.pagado, self.nota):
            campo.bind("<Control-Return>", self._cobrar_atajo)
            campo.bind("<Control-KP_Enter>", self._cobrar_atajo)

        button(der, "✓ Cobrar venta  (F9 / Ctrl+Enter)", self.cobrar, height=44).pack(
            fill="x", padx=12, pady=(0, 6)
        )
        self.btn_ultimo_ticket = button(
            der, "📄 Ticket de última venta",
            self._abrir_ultimo_ticket, "ghost", height=32,
        )
        self.btn_ultimo_ticket.pack(fill="x", padx=12, pady=(0, 12))
        self.btn_ultimo_ticket.configure(state="disabled")

        self._al_cambiar_medio()

    def _abrir_promos(self):
        PromosDialog(self.app, al_cambiar=self._dibujar_carrito)

    def _abrir_combos(self):
        CombosDialog(
            self.app,
            al_cambiar=self._dibujar_carrito,
            al_agregar_carrito=self.agregar_combo_al_carrito,
        )

    def _cobrar_atajo(self, _evento=None):
        self.cobrar()
        return "break"

    def _consumir_enter(self, _evento=None):
        self._recalcular_totales()
        return "break"

    def _agregar_tramo(self, medio_inicial: str = "Transferencia"):
        row = TramoPagoRow(self.mixto_legs_box, self, medio_inicial=medio_inicial)
        row.pack(fill="x", pady=2)
        self._legs_mixto.append(row)
        self._recalcular_totales()

    def _quitar_tramo(self, row: TramoPagoRow):
        if len(self._legs_mixto) <= 2:
            toast(self.app, "En pago mixto dejá al menos 2 medios (o cambiá a un medio único)", "error")
            return
        self._legs_mixto.remove(row)
        row.destroy()
        self._recalcular_totales()

    def _completar_resto_tramo(self, row: TramoPagoRow):
        decimales = int(self.app.db.ajuste("decimales"))
        m = self._calcular_montos(estricto=False)
        otros = 0.0
        for lg in self._legs_mixto:
            if lg is not row:
                otros += self._leer_numero_suave(lg.monto, 0.0)
        resto = redondear(max(0.0, m["base"] - otros), decimales)
        row.monto.delete(0, "end")
        row.monto.insert(0, _a_texto_input(resto, decimales))
        self._recalcular_totales()

    def _reset_tramos_mixto(self):
        for row in self._legs_mixto:
            row.destroy()
        self._legs_mixto.clear()
        self._agregar_tramo("Efectivo")
        self._agregar_tramo("Transferencia")

    def _al_cambiar_medio(self):
        medio = self.medio_pago.get()
        self.credito_frame.pack_forget()
        self.mixto_frame.pack_forget()
        self.efectivo_frame.pack_forget()
        self._efectivo_visible = False
        if medio == "Crédito":
            self.credito_frame.pack(fill="x")
        elif medio == "Efectivo":
            self.cuotas.set("1")
            self.recargo_pct.delete(0, "end")
            self.lbl_paga_con.configure(text="Paga con")
            self.efectivo_frame.pack(fill="x")
            self._efectivo_visible = True
        elif medio == "Mixto":
            self.cuotas.set("1")
            self.recargo_pct.delete(0, "end")
            self.lbl_paga_con.configure(text="Paga con (ef.)")
            self.mixto_frame.pack(fill="x")
            if not self._legs_mixto:
                self._reset_tramos_mixto()
        else:
            self.cuotas.set("1")
            self.recargo_pct.delete(0, "end")
            self.pagado.delete(0, "end")
        self._recalcular_totales()

    def _al_escanear(self, _evento=None):
        crudo = self.scan_entrada.get()
        texto = normalizar_codigo(crudo)
        if not texto:
            self.scan_entrada.delete(0, "end")
            self.scan_entrada.focus_set()
            return "break"

        encontrado = self.app.db.buscar_por_codigo(texto)
        if encontrado is not None:
            self.scan_entrada.delete(0, "end")
            self._sonar("ok" if self.agregar_al_carrito(encontrado["id"]) else "error")
            self.after(20, self.scan_entrada.focus_set)
            return "break"

        combo_enc = self.app.db.buscar_combo_por_codigo(texto)
        if combo_enc is not None:
            self.scan_entrada.delete(0, "end")
            self._sonar("ok" if self.agregar_combo_al_carrito(combo_enc["id"]) else "error")
            self.after(20, self.scan_entrada.focus_set)
            return "break"

        tokens = normalizar(texto).split()
        coincidencias = [
            p for p in self.app.db.productos()
            if all(
                t in normalizar(f"{p['nombre']} {p['codigo']} {p['categoria']}")
                for t in tokens
            )
        ]
        if len(coincidencias) == 1:
            self.scan_entrada.delete(0, "end")
            self._sonar("ok" if self.agregar_al_carrito(coincidencias[0]["id"]) else "error")
            self.after(20, self.scan_entrada.focus_set)
            return "break"
        if len(coincidencias) > 1:
            self._abrir_buscador(texto)
            return "break"

        combos_coinc = [
            c for c in self.app.db.combos(solo_activos=True)
            if all(t in normalizar(f"{c['nombre']} {c['codigo']}") for t in tokens)
        ]
        if len(combos_coinc) == 1:
            self.scan_entrada.delete(0, "end")
            self._sonar("ok" if self.agregar_combo_al_carrito(combos_coinc[0]["id"]) else "error")
            self.after(20, self.scan_entrada.focus_set)
            return "break"

        if buscar_codigo_async is not None and texto.isdigit() and len(texto) >= 8:
            toast(self.app, "No está cargado. Buscando en internet...")
            buscar_codigo_async(
                self,
                texto,
                lambda datos: self._al_recibir_codigo_online(texto, datos),
            )
            return "break"

        self._sonar("error")
        toast(self.app, f"No se encontró: {texto}", "error")
        self.scan_entrada.select_range(0, "end")
        self.scan_entrada.focus_set()
        return "break"

    def _al_recibir_codigo_online(self, codigo: str, datos: dict | None):
        if not datos:
            self._sonar("error")
            toast(self.app, f"No se encontró: {codigo}", "error")
            self.scan_entrada.select_range(0, "end")
            self.scan_entrada.focus_set()
            return

        self._sonar("ok")
        nom = datos.get("nombre", "")
        cat = datos.get("categoria", "")
        if confirm(
            self.app,
            "Producto encontrado en internet",
            f"Código: {codigo}\nNombre: {nom}\n\n"
            "¿Querés crearlo ahora para sumarlo al carrito?",
            "Crear y agregar",
        ):
            base = {
                "codigo": codigo,
                "nombre": nom,
                "categoria": cat,
                "precio": 0,
                "costo": 0,
                "stock": None,
                "stock_min": None,
                "disponible": 1,
                "nota": "",
            }
            ProductDialog(
                self.app,
                lambda: self._agregar_si_creado(codigo),
                base=base,
            )
        else:
            self.scan_entrada.focus_set()

    def _agregar_si_creado(self, codigo: str):
        nuevo = self.app.db.buscar_por_codigo(codigo)
        if nuevo:
            self.scan_entrada.delete(0, "end")
            self.agregar_al_carrito(nuevo["id"])
        self.after(40, self.scan_entrada.focus_set)

    def _abrir_buscador(self, inicial: str = ""):
        BuscarProductoDialog(self.app, self._desde_buscador, consulta_inicial=inicial)

    def _desde_buscador(self, pid: int):
        self.scan_entrada.delete(0, "end")
        self.agregar_al_carrito(pid)
        self.after(40, self.scan_entrada.focus_set)

    def _stock_reservado(self, pid: int) -> int:
        total = self.carrito[pid]["cantidad"] if pid in self.carrito else 0
        for c in self.carrito_combos.values():
            for it in c["items"]:
                if it["producto_id"] == pid:
                    total += it["cantidad"] * c["cantidad"]
        return total

    def agregar_al_carrito(self, pid: int) -> bool:
        p = self.app.db.producto(pid)
        if p is None:
            toast(self.app, "El producto ya no existe", "error")
            return False
        if not p["disponible"]:
            toast(self.app, f"«{p['nombre']}» está marcado como no disponible", "error")
            return False
        if p["stock"] is not None and self._stock_reservado(pid) + 1 > p["stock"]:
            toast(
                self.app,
                f"Stock insuficiente para «{p['nombre']}» (disponible: {p['stock']})",
                "error",
            )
            return False
        actual_en_carrito = self.carrito[pid]["cantidad"] if pid in self.carrito else 0
        nueva_cant = actual_en_carrito + 1
        self.carrito[pid] = {
            "producto_id": pid,
            "codigo": p["codigo"],
            "nombre": p["nombre"],
            "precio": p["precio"],
            "stock": p["stock"],
            "cantidad": nueva_cant,
        }
        self._dibujar_carrito()
        toast(self.app, f"Agregado: {p['nombre']} (×{nueva_cant})")
        return True

    def cambiar_cantidad(self, pid: int, delta: int):
        item = self.carrito.get(pid)
        if not item:
            return
        nueva = item["cantidad"] + delta
        if nueva <= 0:
            self.quitar_item(pid)
            return
        p = self.app.db.producto(pid)
        stock_actual = p["stock"] if p else item["stock"]
        item["stock"] = stock_actual
        if delta > 0 and stock_actual is not None and self._stock_reservado(pid) + delta > stock_actual:
            toast(
                self.app,
                f"Stock máximo disponible para «{item['nombre']}»: {stock_actual}",
                "error",
            )
            return
        item["cantidad"] = nueva
        self._dibujar_carrito()

    def quitar_item(self, pid: int):
        self.carrito.pop(pid, None)
        fila = self._filas_carrito.pop(pid, None)
        if fila is not None:
            fila.destroy()
        self._dibujar_carrito()

    def agregar_combo_al_carrito(self, cid: int) -> bool:
        combo = self.app.db.combo(cid)
        if combo is None or not combo["activo"] or not combo["items"]:
            toast(self.app, "Ese combo no está disponible", "error")
            return False
        for it in combo["items"]:
            p = self.app.db.producto(it["producto_id"])
            if p is None or not p["disponible"]:
                toast(self.app, f"«{it['nombre']}» no está disponible", "error")
                return False
            if p["stock"] is not None and self._stock_reservado(p["id"]) + it["cantidad"] > p["stock"]:
                toast(
                    self.app,
                    f"Stock insuficiente de «{p['nombre']}» para el combo (disp.: {p['stock']})",
                    "error",
                )
                return False
        if cid in self.carrito_combos:
            combo["cantidad"] = self.carrito_combos[cid]["cantidad"] + 1
        else:
            combo["cantidad"] = 1
        self.carrito_combos[cid] = combo
        self._dibujar_carrito()
        toast(self.app, f"Combo agregado: {combo['nombre']} (×{combo['cantidad']})")
        return True

    def cambiar_cantidad_combo(self, cid: int, delta: int):
        item = self.carrito_combos.get(cid)
        if not item:
            return
        nueva = item["cantidad"] + delta
        if nueva <= 0:
            self.quitar_combo(cid)
            return
        if delta > 0:
            for it in item["items"]:
                p = self.app.db.producto(it["producto_id"])
                if p is not None and p["stock"] is not None:
                    if self._stock_reservado(p["id"]) + it["cantidad"] * delta > p["stock"]:
                        toast(
                            self.app,
                            f"Stock máximo para «{p['nombre']}»: {p['stock']}",
                            "error",
                        )
                        return
        item["cantidad"] = nueva
        self._dibujar_carrito()

    def quitar_combo(self, cid: int):
        self.carrito_combos.pop(cid, None)
        fila = self._filas_combos.pop(cid, None)
        if fila is not None:
            fila.destroy()
        self._dibujar_carrito()

    def vaciar_carrito(self, confirmar: bool = True):
        if not self.carrito and not self.carrito_combos:
            return
        if confirmar and not confirm(
            self.app, "Vaciar carrito", "¿Quitar todos los productos del carrito?", "Vaciar"
        ):
            return
        self.carrito.clear()
        for fila in self._filas_carrito.values():
            fila.destroy()
        self._filas_carrito.clear()
        self.carrito_combos.clear()
        for fila in self._filas_combos.values():
            fila.destroy()
        self._filas_combos.clear()
        self.desc_valor.delete(0, "end")
        self.recargo_pct.delete(0, "end")
        self.pagado.delete(0, "end")
        self.nota.delete(0, "end")
        if self._legs_mixto:
            self._reset_tramos_mixto()
        self._dibujar_carrito()
        self.scan_entrada.focus_set()

    def _dibujar_carrito(self):
        db = self.app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        self._promos_mapa = db.promos_activas_mapa()
        if not self.carrito and not self.carrito_combos:
            for fila in self._filas_carrito.values():
                fila.grid_forget()
            for fila in self._filas_combos.values():
                fila.grid_forget()
            self.lbl_vacio.grid(row=0, column=0, pady=40)
            self.lbl_resumen_carrito.configure(text="0 productos · 0 u.")
            self._recalcular_totales()
            return
        self.lbl_vacio.grid_forget()
        for n, (pid, item) in enumerate(self.carrito.items()):
            fila = self._filas_carrito.get(pid)
            if fila is None:
                fila = FilaCarrito(self.lista_carrito, self, pid)
                self._filas_carrito[pid] = fila
            res_pr = calcular_linea_promo(
                item["precio"], item["cantidad"],
                self._promos_mapa.get(pid), decimales, simbolo,
            )
            fila.actualizar(item, res_pr, simbolo, decimales)
            fila.grid(row=n, column=0, sticky="ew", pady=3, padx=(0, 4))

        base_fila = len(self.carrito)
        for m, (cid, combo) in enumerate(self.carrito_combos.items()):
            fila_c = self._filas_combos.get(cid)
            if fila_c is None:
                fila_c = FilaComboCarrito(self.lista_carrito, self, cid)
                self._filas_combos[cid] = fila_c
            fila_c.actualizar(combo, simbolo, decimales)
            fila_c.grid(row=base_fila + m, column=0, sticky="ew", pady=3, padx=(0, 4))

        u_prod = sum(i["cantidad"] for i in self.carrito.values())
        u_comb = sum(c["cantidad"] for c in self.carrito_combos.values())
        partes = []
        if self.carrito:
            partes.append(
                f"{len(self.carrito)} {'producto' if len(self.carrito) == 1 else 'productos'}"
            )
        if self.carrito_combos:
            partes.append(
                f"{len(self.carrito_combos)} {'combo' if len(self.carrito_combos) == 1 else 'combos'}"
            )
        partes.append(f"{u_prod + u_comb} u.")
        self.lbl_resumen_carrito.configure(text=" · ".join(partes))
        self._recalcular_totales()

    def _leer_numero_suave(self, campo, defecto: float = 0.0) -> float:
        texto = campo.get().strip()
        if not texto:
            return defecto
        try:
            return parse_numero(texto, self.app.db.ajuste("moneda"))
        except ValueError:
            return defecto

    def _calcular_montos(self, estricto: bool = False) -> dict:
        db = self.app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        subtotal = 0.0
        ahorro_promos = 0.0
        for pid, item in self.carrito.items():
            res_pr = calcular_linea_promo(
                item["precio"], item["cantidad"],
                self._promos_mapa.get(pid), decimales, simbolo,
            )
            subtotal = redondear(subtotal + res_pr["subtotal_final"], decimales)
            ahorro_promos = redondear(ahorro_promos + res_pr["descuento_promo"], decimales)

        for c in self.carrito_combos.values():
            sub_c = redondear(c["precio"] * c["cantidad"], decimales)
            lista_c = redondear(
                sum(i["precio"] * i["cantidad"] for i in c["items"]) * c["cantidad"],
                decimales,
            )
            subtotal = redondear(subtotal + sub_c, decimales)
            ahorro_promos = redondear(ahorro_promos + max(0.0, lista_c - sub_c), decimales)

        desc_tipo = "pct" if self.desc_tipo.get() == "%" else "monto"
        raw_desc = self.desc_valor.get().strip()
        if estricto and raw_desc:
            try:
                desc_val = parse_numero(raw_desc, simbolo)
            except ValueError:
                raise ValueError("El descuento no es un número válido") from None
        else:
            desc_val = self._leer_numero_suave(self.desc_valor, 0.0)
        if desc_val < 0:
            if estricto:
                raise ValueError("El descuento no puede ser negativo")
            desc_val = 0.0

        if desc_tipo == "pct":
            if estricto and desc_val > 100:
                raise ValueError("El descuento no puede superar el 100 %")
            desc_pct_eff = min(desc_val, 100.0)
            desc_monto = redondear(subtotal * desc_pct_eff / 100, decimales)
        else:
            if estricto and desc_val > subtotal:
                raise ValueError("El descuento no puede superar el subtotal")
            desc_monto = redondear(min(desc_val, subtotal), decimales)

        base = redondear(max(0.0, subtotal - desc_monto), decimales)
        medio = self.medio_pago.get()
        pagos_payload: list[dict] | None = None
        suma_base_mixto = 0.0
        tiene_efectivo = medio == "Efectivo"
        efectivo_base = base if medio == "Efectivo" else 0.0
        cuotas_n = 1
        rec_pct = 0.0
        rec_monto = 0.0
        total = base
        monto_cuota = total

        if medio == "Mixto":
            pagos_payload = []
            tiene_efectivo = False
            efectivo_base = 0.0
            for idx, row in enumerate(self._legs_mixto, start=1):
                m_row = row.medio.get()
                raw_m = row.monto.get().strip()
                if estricto:
                    if not raw_m:
                        raise ValueError(f"Ingresá el monto del medio de pago #{idx}")
                    try:
                        m_base = redondear(parse_numero(raw_m, simbolo), decimales)
                    except ValueError:
                        raise ValueError(f"El monto del medio #{idx} no es válido") from None
                    if base > 0 and m_base <= 0:
                        raise ValueError(f"El monto del medio #{idx} debe ser mayor a 0")
                else:
                    m_base = redondear(max(0.0, self._leer_numero_suave(row.monto, 0.0)), decimales)

                raw_r = row.recargo_pct.get().strip() if m_row == "Crédito" else ""
                if estricto and raw_r:
                    try:
                        r_p = parse_numero(raw_r, simbolo)
                    except ValueError:
                        raise ValueError(f"El recargo del medio #{idx} no es válido") from None
                    if r_p < 0:
                        raise ValueError(f"El recargo del medio #{idx} no puede ser negativo")
                else:
                    r_p = (
                        max(0.0, self._leer_numero_suave(row.recargo_pct, 0.0))
                        if m_row == "Crédito" else 0.0
                    )
                c_row = int(row.cuotas.get()) if m_row == "Crédito" else 1
                r_m = redondear(m_base * r_p / 100, decimales)
                m_tot = redondear(m_base + r_m, decimales)
                m_cuo = redondear(m_tot / c_row, decimales)
                if m_row == "Crédito":
                    etq = "cuota" if c_row == 1 else "cuotas"
                    row.lbl_cuota_tramo.configure(
                        text=f"→ {c_row} {etq} de {formato_moneda(m_cuo, simbolo, decimales)}"
                        if m_base > 0 else ""
                    )
                suma_base_mixto = redondear(suma_base_mixto + m_base, decimales)
                rec_monto = redondear(rec_monto + r_m, decimales)
                if m_row == "Efectivo":
                    tiene_efectivo = True
                    efectivo_base = redondear(efectivo_base + m_base, decimales)
                pagos_payload.append({
                    "medio_pago": m_row,
                    "monto_base": m_base,
                    "cuotas": c_row,
                    "recargo_pct": r_p,
                })
            if estricto and suma_base_mixto != base:
                faltan = formato_moneda(abs(base - suma_base_mixto), simbolo, decimales)
                if suma_base_mixto < base:
                    raise ValueError(f"Faltan asignar {faltan} en pago mixto")
                raise ValueError(f"Los pagos mixtos se pasan por {faltan}")
            total = redondear(base + rec_monto, decimales)
        else:
            cuotas_n = int(self.cuotas.get()) if medio == "Crédito" else 1
            raw_rec = self.recargo_pct.get().strip() if medio == "Crédito" else ""
            if estricto and raw_rec:
                try:
                    rec_pct = parse_numero(raw_rec, simbolo)
                except ValueError:
                    raise ValueError("El recargo no es un número válido") from None
            else:
                rec_pct = (
                    self._leer_numero_suave(self.recargo_pct, 0.0)
                    if medio == "Crédito" else 0.0
                )
            if rec_pct < 0:
                if estricto:
                    raise ValueError("El recargo no puede ser negativo")
                rec_pct = 0.0
            rec_monto = redondear(base * rec_pct / 100, decimales)
            total = redondear(base + rec_monto, decimales)
            monto_cuota = redondear(total / cuotas_n, decimales)

        pagado_val = None
        if tiene_efectivo:
            raw_pago = self.pagado.get().strip()
            if raw_pago:
                if estricto:
                    try:
                        pagado_val = parse_numero(raw_pago, simbolo)
                    except ValueError:
                        raise ValueError("El monto recibido no es válido") from None
                else:
                    try:
                        pagado_val = parse_numero(raw_pago, simbolo)
                    except ValueError:
                        pagado_val = None

        return {
            "subtotal": subtotal,
            "ahorro_promos": ahorro_promos,
            "desc_tipo": desc_tipo,
            "desc_val": desc_val,
            "desc_monto": desc_monto,
            "base": base,
            "medio": medio,
            "cuotas": cuotas_n,
            "rec_pct": rec_pct,
            "rec_monto": rec_monto,
            "total": total,
            "monto_cuota": monto_cuota,
            "pagos": pagos_payload,
            "suma_base_mixto": suma_base_mixto,
            "tiene_efectivo": tiene_efectivo,
            "efectivo_base": efectivo_base,
            "pagado": pagado_val,
        }

    def _recalcular_totales(self):
        db = self.app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        m = self._calcular_montos(estricto=False)

        self.lbl_subtotal.configure(text=formato_moneda(m["subtotal"], simbolo, decimales))
        if m["ahorro_promos"] > 0:
            self.lbl_ahorro_promos.configure(
                text=f"🏷 Ahorro en promos / packs: −{formato_moneda(m['ahorro_promos'], simbolo, decimales)}"
            )
            self.lbl_ahorro_promos.pack(anchor="w", padx=12, pady=(0, 2))
        else:
            self.lbl_ahorro_promos.pack_forget()

        if m["desc_monto"] > 0:
            self.lbl_desc_calc.configure(
                text=f"− {formato_moneda(m['desc_monto'], simbolo, decimales)}",
                text_color=T.ESTADOS["ok"][2],
            )
        else:
            self.lbl_desc_calc.configure(text="—", text_color=T.MUTED)

        if m["medio"] == "Crédito":
            cuota_txt = formato_moneda(m["monto_cuota"], simbolo, decimales)
            etiqueta = "cuota" if m["cuotas"] == 1 else "cuotas"
            self.lbl_cuota.configure(text=f"{m['cuotas']} {etiqueta} de {cuota_txt}")
        elif m["medio"] == "Mixto":
            diff = redondear(m["base"] - m["suma_base_mixto"], decimales)
            if m["base"] == 0 or diff == 0:
                self.lbl_mixto_estado.configure(
                    text="✓ Importe cubierto", text_color=T.ESTADOS["ok"][2]
                )
            elif diff > 0:
                self.lbl_mixto_estado.configure(
                    text=f"Falta: {formato_moneda(diff, simbolo, decimales)}",
                    text_color=T.ESTADOS["sin"][2],
                )
            else:
                self.lbl_mixto_estado.configure(
                    text=f"Excede: {formato_moneda(-diff, simbolo, decimales)}",
                    text_color=T.ESTADOS["sin"][2],
                )
            if m["tiene_efectivo"] and not self._efectivo_visible:
                self.efectivo_frame.pack(fill="x")
                self._efectivo_visible = True
            elif not m["tiene_efectivo"] and self._efectivo_visible:
                self.pagado.delete(0, "end")
                self.efectivo_frame.pack_forget()
                self._efectivo_visible = False

        if m["tiene_efectivo"]:
            objetivo = m["efectivo_base"] if m["medio"] == "Mixto" else m["total"]
            if m["pagado"] is None:
                self.lbl_vuelto.configure(text="Vuelto: exacto", text_color=T.MUTED)
            elif m["pagado"] < objetivo:
                falta = formato_moneda(objetivo - m["pagado"], simbolo, decimales)
                self.lbl_vuelto.configure(
                    text=f"Falta: {falta}", text_color=T.ESTADOS["sin"][2]
                )
            else:
                vuelto = formato_moneda(m["pagado"] - objetivo, simbolo, decimales)
                self.lbl_vuelto.configure(
                    text=f"Vuelto: {vuelto}", text_color=T.ESTADOS["ok"][2]
                )

        self.lbl_total.configure(text=formato_moneda(m["total"], simbolo, decimales))
        partes = []
        if m["ahorro_promos"] > 0:
            partes.append(f"Promos/Packs −{formato_moneda(m['ahorro_promos'], simbolo, decimales)}")
        if m["desc_monto"] > 0:
            partes.append(f"Desc. −{formato_moneda(m['desc_monto'], simbolo, decimales)}")
        if m["rec_monto"] > 0:
            partes.append(f"Rec. +{formato_moneda(m['rec_monto'], simbolo, decimales)}")
        self.lbl_detalle_total.configure(text="  ·  ".join(partes))

    def cobrar(self):
        if not self.carrito and not self.carrito_combos:
            toast(self.app, "Agregá al menos un producto o combo al carrito", "error")
            self.scan_entrada.focus_set()
            return
        self._promos_mapa = self.app.db.promos_activas_mapa()
        try:
            m = self._calcular_montos(estricto=True)
            venta = self.app.db.registrar_venta(
                items=[
                    {"producto_id": pid, "cantidad": item["cantidad"]}
                    for pid, item in self.carrito.items()
                ],
                medio_pago=m["medio"] if m["medio"] != "Mixto" else "Efectivo",
                descuento_tipo=m["desc_tipo"],
                descuento_valor=m["desc_val"],
                recargo_pct=m["rec_pct"],
                cuotas=m["cuotas"],
                pagado=m["pagado"],
                nota=self.nota.get().strip(),
                pagos=m["pagos"],
                combos=[
                    {"combo_id": cid, "cantidad": c["cantidad"]}
                    for cid, c in self.carrito_combos.items()
                ],
            )
        except ValueError as error:
            toast(self.app, str(error), "error")
            return

        db = self.app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        total_txt = formato_moneda(venta["total"], simbolo, decimales)
        aviso = f"Venta #{venta['id']} cobrada: {total_txt}"
        if venta["vuelto"] > 0:
            aviso += f"  ·  Vuelto: {formato_moneda(venta['vuelto'], simbolo, decimales)}"
        elif venta["cuotas"] > 1:
            cuota_txt = formato_moneda(venta["monto_cuota"], simbolo, decimales)
            aviso += f"  ·  {venta['cuotas']}×{cuota_txt}"
        self._ultima_venta_id = venta["id"]
        self.btn_ultimo_ticket.configure(
            state="normal", text=f"📄 Ticket PDF — Venta #{venta['id']}"
        )
        self.vaciar_carrito(confirmar=False)
        self._cargar_ventas()
        toast(self.app, aviso)

    # ---------- pestaña Ventas y Resumen ----------
    def _armar_ventas(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(3, weight=1)

        barra = ctk.CTkFrame(tab, fg_color="transparent")
        barra.grid(row=0, column=0, sticky="ew", padx=8, pady=(4, 8))
        self.periodo = segmented(barra, list(PERIODOS), lambda _v: self._cargar_ventas())
        self.periodo.set("Hoy")
        self.periodo.pack(side="left")

        button(barra, "Anular venta", self._anular_seleccionada,
               "danger", width=116).pack(side="right")
        button(barra, "Ver detalle", self._ver_detalle_seleccionada,
               "ghost", width=102).pack(side="right", padx=6)
        button(barra, "Ticket PDF", self._ticket_seleccionada,
               "ghost", width=98).pack(side="right", padx=(6, 0))
        self.btn_por_dia = button(
            barra, "Por día", self._ver_resumen_diario, "ghost", width=82
        )
        self.btn_por_dia.pack(side="right")
        button(
            barra, "Exportar",
            lambda: ExportarReportesDialog(self.app, modo_inicial="ventas"),
            "ghost", width=86,
        ).pack(side="right", padx=(0, 6))

        kpis = ctk.CTkFrame(tab, fg_color="transparent")
        kpis.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))
        for n in range(4):
            kpis.grid_columnconfigure(n, weight=1, uniform="kpi")

        def tarjeta_kpi(col, titulo):
            caja = card(kpis, fg_color=T.BG, corner_radius=10)
            caja.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 4, 0 if col == 3 else 4))
            label(caja, titulo, size=11, muted=True).pack(anchor="w", padx=12, pady=(10, 0))
            val = label(caja, "—", size=19, bold=True)
            val.pack(anchor="w", padx=12, pady=(2, 0))
            sub = label(caja, "", size=11, muted=True)
            sub.pack(anchor="w", padx=12, pady=(0, 10))
            return val, sub

        self.kpi_total = tarjeta_kpi(0, "Total vendido")
        self.kpi_ticket = tarjeta_kpi(1, "Ticket promedio")
        self.kpi_ganancia = tarjeta_kpi(2, "Ganancia est.")
        self.kpi_anuladas = tarjeta_kpi(3, "Anuladas")

        self.lbl_medios = label(tab, "", size=12, muted=True, wraplength=900, justify="left")
        self.lbl_medios.grid(row=2, column=0, sticky="w", padx=10, pady=(0, 6))

        self.tabla_ventas = Tabla(tab, COLUMNAS_VENTAS, alto=11)
        self.tabla_ventas.grid(row=3, column=0, sticky="nsew", padx=8, pady=(0, 6))
        self.tabla_ventas.tree.bind("<Double-1>", lambda _e: self._ver_detalle_seleccionada())

    def _abrir_ultimo_ticket(self):
        if self._ultima_venta_id is not None:
            TicketDialog(self.app, self._ultima_venta_id)

    def _ticket_seleccionada(self):
        vid = self._venta_seleccionada_id()
        if vid is not None:
            TicketDialog(self.app, vid)

    def _programar_chequeo_dia(self):
        """Detecta automáticamente cuando pasa la medianoche y refresca 'Hoy'."""
        hoy = datetime.now().strftime("%Y-%m-%d")
        if hoy != self._dia_activo:
            self._dia_activo = hoy
            self._cargar_ventas()
        if self.winfo_exists():
            self.after(30_000, self._programar_chequeo_dia)

    def _cargar_ventas(self):
        db = self.app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        periodo_cod = PERIODOS[self.periodo.get()]
        hoy = datetime.now().strftime("%Y-%m-%d")
        mes = datetime.now().strftime("%Y-%m")
        self._dia_activo = hoy

        res = db.resumen_ventas(
            periodo=periodo_cod,
            referencia=hoy if periodo_cod == "dia" else (mes if periodo_cod == "mes" else None),
        )
        self._ultimo_resumen_mes = res if periodo_cod == "mes" else None

        if periodo_cod == "dia":
            lista = db.ventas(desde=hoy, hasta=hoy)
        elif periodo_cod == "mes":
            lista = db.ventas(desde=f"{mes}-01", hasta=f"{mes}-31")
        else:
            lista = db.ventas()

        self.kpi_total[0].configure(text=formato_moneda(res["total"], simbolo, decimales))
        txt_v = "venta" if res["cantidad"] == 1 else "ventas"
        self.kpi_total[1].configure(text=f"{res['cantidad']} {txt_v} · {res['unidades']} u.")

        self.kpi_ticket[0].configure(text=formato_moneda(res["ticket_promedio"], simbolo, decimales))
        desc_total = redondear(res["descuentos"] + res.get("descuento_promos", 0), decimales)
        self.kpi_ticket[1].configure(
            text=f"Desc.+Prom.: {formato_moneda(desc_total, simbolo, decimales)}"
        )

        if res["items_con_costo"] > 0:
            self.kpi_ganancia[0].configure(
                text=formato_moneda(res["ganancia_estimada"], simbolo, decimales)
            )
            self.kpi_ganancia[1].configure(text="Sobre prod. con costo")
        else:
            self.kpi_ganancia[0].configure(text="—")
            self.kpi_ganancia[1].configure(text="Sin costos cargados")
        self.kpi_anuladas[0].configure(text=str(res["anuladas"]))
        self.kpi_anuladas[1].configure(
            text=f"Rec.: {formato_moneda(res['recargos'], simbolo, decimales)}"
        )

        if res["por_medio"]:
            partes = [
                f"{medio}: {formato_moneda(datos['total'], simbolo, decimales)} ({datos['cantidad']})"
                for medio, datos in sorted(
                    res["por_medio"].items(), key=lambda x: x[1]["total"], reverse=True
                )
            ]
            self.lbl_medios.configure(text="Por medio de pago:  " + "   ·   ".join(partes))
        else:
            self.lbl_medios.configure(text="Todavía no hay ventas activas en este período.")

        filas = []
        for v in lista:
            medio = v["medio_pago"]
            if v["cuotas"] > 1:
                medio = f"{medio} ({v['cuotas']}c)"
            desc_linea = redondear(v["descuento_monto"] + (v.get("descuento_promos") or 0), decimales)
            desc = formato_moneda(desc_linea, simbolo, decimales) if desc_linea else "—"
            rec = formato_moneda(v["recargo_monto"], simbolo, decimales) if v["recargo_monto"] else "—"
            filas.append((
                f"#{v['id']}",
                _fmt_fecha(v["fecha"]),
                v["unidades"],
                recortar(medio, 24),
                desc,
                rec,
                formato_moneda(v["total"], simbolo, decimales),
                "Anulada" if v["anulada"] else "OK",
            ))
        self.tabla_ventas.cargar(filas)

    def _venta_seleccionada_id(self) -> int | None:
        sel = self.tabla_ventas.tree.selection()
        if not sel:
            toast(self.app, "Seleccioná una venta de la lista", "error")
            return None
        valores = self.tabla_ventas.tree.item(sel[0], "values")
        if not valores:
            return None
        return int(str(valores[0]).lstrip("#"))

    def _ver_detalle_seleccionada(self):
        vid = self._venta_seleccionada_id()
        if vid is not None:
            VentaDetalleDialog(self.app, vid, self._cargar_ventas)

    def _anular_seleccionada(self):
        vid = self._venta_seleccionada_id()
        if vid is None:
            return
        self._ejecutar_anular(vid)

    def _ejecutar_anular(self, vid: int):
        v = self.app.db.venta_detalle(vid)
        if not v:
            return
        if v["anulada"]:
            toast(self.app, f"La venta #{vid} ya está anulada", "error")
            return
        if not confirm(
            self.app, "Anular venta",
            f"¿Anular la venta #{vid}?\n"
            "Se reintegrará el stock de los productos que cuentan unidades.",
            "Anular venta", True,
        ):
            return
        try:
            self.app.db.anular_venta(vid, motivo="Anulada desde Caja")
        except ValueError as error:
            toast(self.app, str(error), "error")
            return
        self._cargar_ventas()
        toast(self.app, f"Venta #{vid} anulada")

    def _ver_resumen_diario(self):
        res_mes = self._ultimo_resumen_mes or self.app.db.resumen_ventas("mes")
        if not res_mes["por_dia"]:
            toast(self.app, "No hay ventas registradas este mes", "error")
            return
        ResumenDiarioDialog(self.app, res_mes)

    # ---------- navegación y atajos ----------
    def ir_a_cobrar(self):
        self.pestanas.set(self.COBRAR)
        self._al_cambiar_tab()
        self.after(60, self.scan_entrada.focus_set)

    def accion_f2(self):
        if self.pestanas.get() == self.COBRAR:
            self._abrir_buscador(normalizar_codigo(self.scan_entrada.get()))
        else:
            self.ir_a_cobrar()

    def accion_f9(self):
        if self.pestanas.get() == self.COBRAR:
            self.cobrar()
        else:
            self.ir_a_cobrar()

    def _al_cambiar_tab(self):
        if self.pestanas.get() == self.COBRAR:
            if not getattr(self.app, "_navegando_teclado", False):
                self.scan_entrada.focus_set()
        else:
            self._cargar_ventas()

    def on_submit(self, event):
        if self.pestanas.get() != self.COBRAR:
            return
        if event.keysym in ("s", "S", "F9"):
            self.cobrar()
        elif event.keysym in ("Return", "KP_Enter") and (event.state & 0x0004):
            self.cobrar()

    def refresh(self):
        self._dibujar_carrito()
        self._cargar_ventas()
        if self.pestanas.get() == self.COBRAR and not getattr(self.app, "_navegando_teclado", False):
            self.after(120, self.scan_entrada.focus_set)