"""Caja / Ventas: carrito, espera, billetes rápidos, estado de caja, devoluciones/cambios, Cta. Cte., combos, WhatsApp y ARCA opcional."""
import calendar
from datetime import datetime
from tkinter import TclError

import customtkinter as ctk

from database import CUOTAS_OPCIONES, MEDIO_CTA_CTE, MEDIOS_PAGO, calcular_linea_promo, normalizar_codigo
from ui import theme as T
from ui.arqueo import AbrirCajaDialog, CerrarCajaDialog, MovimientoCajaDialog
from ui.clientes import ClienteDialog
from ui.combos import CombosDialog
from ui.dialogs import ProductDialog
from ui.exportar import ExportarReportesDialog
from ui.impresion import EmitirARCADialog, INV_ARCA_TIPOS, TicketDialog, WhatsAppVentaDialog
from ui.promos import PromosDialog
from ui.widgets import (
    Modal, Tabla, button, card, confirm, entry, info, label, option_menu, segmented, toast,
)
from utils import (
    formatear_numero_comprobante, formato_moneda, normalizar, numero_a_texto, parse_numero,
    recortar, redondear, reproducir_sonido,
)

try:
    from codigo_online import buscar_codigo_async
except Exception:
    buscar_codigo_async = None

try:
    import arca_client
except Exception:
    arca_client = None

PERIODOS = {"Hoy": "dia", "Este mes": "mes", "Todo": "todo"}
MEDIOS_UI = list(MEDIOS_PAGO) + [MEDIO_CTA_CTE, "Mixto"]
MEDIOS_MIXTO = list(MEDIOS_PAGO) + [MEDIO_CTA_CTE]
BILLETES_RAPIDOS = (1000, 2000, 5000, 10000, 20000)

COLUMNAS_VENTAS = [
    ("N°", 58),
    ("Fecha y hora", 136),
    ("Unid.", 52),
    ("Medio de pago", 150),
    ("Desc.", 78),
    ("Rec.", 74),
    ("Total", 102),
    ("Estado", 92),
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


def _fmt_vto_cae(yyyymmdd: str) -> str:
    s = str(yyyymmdd or "").strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[6:8]}/{s[4:6]}/{s[0:4]}"
    return s


def _estado_venta_tabla(v: dict) -> str:
    if v.get("anulada"):
        return "Anulada"
    if str(v.get("arca_cae") or "").strip():
        tipo = int(v.get("arca_tipo_cbte") or 11)
        letra = {1: "A", 6: "B", 11: "C"}.get(tipo, str(tipo))
        marca_h = "*" if v.get("arca_entorno") == "homo" else ""
        return f"ARCA ({letra}{marca_h})"
    return "OK"


def _arca_habilitado(db) -> bool:
    return arca_client is not None and db.ajuste("arca_activo") == "1"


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


def _restaurar_grab(cb):
    if cb:
        try:
            cb()
        except Exception:
            pass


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
        self.busqueda.bind("<KeyRelease>", self._al_escribir)
        self.busqueda.bind("<Up>", lambda _e: self._mover_seleccion(-1))
        self.busqueda.bind("<Down>", lambda _e: self._mover_seleccion(1))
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
        self.tabla.tree.bind("<KP_Enter>", self._agregar_seleccionado)

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=18, pady=(10, 16))
        self.info = label(pie, "", size=12, muted=True)
        self.info.pack(side="left")
        button(pie, "Agregar al carrito", self._agregar_seleccionado).pack(side="right")
        button(pie, "Cerrar", self.destroy, "ghost").pack(side="right", padx=(0, 8))

        self._filtrar()

    def al_mostrar(self):
        if self._modal_cerrado or self._cerrado:
            return
        try:
            self.focus_force()
            self.busqueda.focus_set()
            self.busqueda.icursor("end")
        except TclError:
            pass

    def _al_escribir(self, evento=None):
        if evento is not None and evento.keysym in ("Up", "Down", "Left", "Right", "Return", "KP_Enter", "Escape"):
            return
        self._filtrar()

    def _mover_seleccion(self, paso: int):
        hijos = self.tabla.tree.get_children()
        if not hijos:
            return "break"
        sel = self.tabla.tree.selection()
        if not sel:
            idx = 0 if paso > 0 else len(hijos) - 1
        else:
            actual = self.tabla.tree.index(sel[0])
            idx = max(0, min(len(hijos) - 1, actual + paso))
        nuevo = hijos[idx]
        self.tabla.tree.selection_set(nuevo)
        self.tabla.tree.focus(nuevo)
        self.tabla.tree.see(nuevo)
        return "break"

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
            self.tabla.tree.focus(primero)
            self.tabla.tree.see(primero)
        self.info.configure(text=f"{len(filas)} disponibles (↑/↓ para mover, doble clic o Enter para agregar).")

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


class PausarVentaDialog(Modal):
    """Pide una referencia rápida opcional antes de guardar el carrito en espera."""

    def __init__(self, app, referencia_inicial: str, resumen_txt: str, al_confirmar):
        super().__init__(app, "Pausar venta")
        self.app = app
        self._al_confirmar = al_confirmar

        label(self, "Pausar venta en espera", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 4)
        )
        label(self, resumen_txt, size=12, muted=True, wraplength=420).pack(
            anchor="w", padx=20, pady=(0, 12)
        )

        label(self, "Referencia / cliente (opcional):", size=12, muted=True).pack(
            anchor="w", padx=20, pady=(0, 4)
        )
        self.referencia = entry(
            self, "Ej.: Señora de rojo, vuelve en 5 min… (Enter para guardar)", width=420, height=36
        )
        self.referencia.pack(fill="x", padx=20, pady=(0, 14))
        if referencia_inicial:
            self.referencia.insert(0, referencia_inicial)
        self.referencia.bind("<Return>", lambda _e: self._confirmar())
        self.referencia.bind("<KP_Enter>", lambda _e: self._confirmar())

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "Cancelar  (Esc)", self.destroy, "ghost").pack(side="right")
        button(pie, "⏸ Pausar venta", self._confirmar, width=136).pack(
            side="right", padx=(0, 8)
        )

    def al_mostrar(self):
        if self._modal_cerrado or self._cerrado:
            return
        try:
            self.focus_force()
            self.referencia.focus_set()
            self.referencia.icursor("end")
        except TclError:
            pass

    def _confirmar(self):
        etiqueta = self.referencia.get().strip()
        cb = self._al_confirmar
        self.destroy()
        cb(etiqueta)


class VentasEsperaDialog(Modal):
    """Lista las ventas pausadas para retomarlas en Caja o descartarlas."""

    def __init__(self, app, al_retomar, al_cambiar_lista):
        super().__init__(app, "Ventas en espera")
        self.app = app
        self._al_retomar = al_retomar
        self._al_cambiar_lista = al_cambiar_lista
        self._lista: list[dict] = []

        label(self, "Ventas pausadas en espera", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 4)
        )
        label(
            self,
            "Seleccioná una venta para retomarla en el mostrador o descartarla.",
            size=12, muted=True,
        ).pack(anchor="w", padx=20, pady=(0, 10))

        self.tabla = Tabla(
            self,
            [("N°", 50), ("Fecha y hora", 136), ("Referencia", 230), ("Unid.", 54), ("Total", 104)],
            8,
        )
        self.tabla.pack(fill="both", expand=True, padx=20)
        self.tabla.tree.bind("<<TreeviewSelect>>", lambda _e: self._actualizar_detalle())
        self.tabla.tree.bind("<Double-1>", lambda _e: self._retomar())
        self.tabla.tree.bind("<Return>", lambda _e: self._retomar())
        self.tabla.tree.bind("<KP_Enter>", lambda _e: self._retomar())

        self.lbl_detalle = label(
            self, "", size=12, muted=True, wraplength=560, justify="left"
        )
        self.lbl_detalle.pack(anchor="w", padx=20, pady=(8, 10))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "▶ Retomar venta", self._retomar, width=148).pack(side="left")
        button(pie, "Descartar", self._descartar, "danger", width=102).pack(
            side="left", padx=(8, 0)
        )
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")

        self._cargar()

    def _cargar(self):
        db = self.app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        self._lista = db.ventas_espera()
        filas = [
            (
                f"#{v['id']}",
                _fmt_fecha(v["fecha"]),
                recortar(v.get("etiqueta") or "Sin referencia", 34),
                v.get("unidades") or 0,
                formato_moneda(v.get("total") or 0, simbolo, decimales),
            )
            for v in self._lista
        ]
        self.tabla.cargar(filas)
        if filas:
            primero = self.tabla.tree.get_children()[0]
            self.tabla.tree.selection_set(primero)
            self.tabla.tree.focus(primero)
            self.tabla.tree.see(primero)
        self._actualizar_detalle()

    def _seleccionada(self) -> dict | None:
        sel = self.tabla.tree.selection()
        if not sel:
            return None
        idx = self.tabla.tree.index(sel[0])
        if 0 <= idx < len(self._lista):
            return self._lista[idx]
        return None

    def _actualizar_detalle(self):
        v = self._seleccionada()
        if v is None:
            self.lbl_detalle.configure(text="No hay ventas en espera.")
            return
        partes = [f"{i.get('cantidad', 1)}× {i.get('nombre', '')}" for i in v.get("items") or []]
        partes.extend(
            f"{c.get('cantidad', 1)}× [Combo] {c.get('nombre', '')}"
            for c in v.get("combos") or []
        )
        resumen = ", ".join(partes) if partes else "Sin detalle"
        txt = f"Ítems: {recortar(resumen, 110)}"
        if v.get("nota"):
            txt += f"\nNota: {v['nota']}"
        self.lbl_detalle.configure(text=txt)

    def _retomar(self):
        v = self._seleccionada()
        if v is None:
            toast(self, "Seleccioná una venta en espera", "error")
            return
        espera_id = v["id"]
        if not self._al_retomar(espera_id, padre_modal=self):
            _recuperar_grab(self)
            return
        self.destroy()

    def _descartar(self):
        v = self._seleccionada()
        if v is None:
            toast(self, "Seleccioná una venta en espera", "error")
            return
        if not confirm(
            self,
            "Descartar venta en espera",
            f"¿Descartar la venta en espera #{v['id']} ({v.get('etiqueta') or 'sin referencia'})?",
            "Descartar",
            True,
        ):
            _recuperar_grab(self)
            return
        self.app.db.eliminar_venta_espera(v["id"])
        self._al_cambiar_lista()
        self._cargar()
        toast(self, f"Venta en espera #{v['id']} descartada")
        if not self._lista:
            self.destroy()
        else:
            _recuperar_grab(self)


class DevolucionDialog(Modal):
    """Devolución parcial o cambio por otros productos con destino de stock e impacto en Arqueo Z."""

    DESTINOS_CON_STOCK = ("Reingresa stock", "Baja por rotura")
    DESTINOS_SIN_STOCK = ("Sin conteo", "Baja por rotura")

    def __init__(self, app, venta_id: int, al_guardar=None, al_cerrar=None):
        super().__init__(app, f"Devolución / Cambio — Venta #{venta_id}")
        self.app = app
        self.venta_id = venta_id
        self._al_guardar = al_guardar
        self._al_cerrar = al_cerrar
        self._invalido = False

        v = app.db.venta_detalle(venta_id)
        if v is None:
            self._invalido = True
            toast(app, f"La venta #{venta_id} no existe", "error")
            self.after(0, self.destroy)
            return
        if v["anulada"]:
            self._invalido = True
            toast(app, "No se puede devolver una venta anulada", "error")
            self.after(0, self.destroy)
            return
        disponibles = [i for i in v["items"] if int(i.get("cantidad_disponible_devolver") or 0) > 0]
        if not disponibles:
            self._invalido = True
            toast(app, f"Todos los ítems de la venta #{venta_id} ya fueron devueltos", "warn")
            self.after(0, self.destroy)
            return

        self.venta = v
        db = app.db
        self._simbolo = db.ajuste("moneda") or "$"
        self._decimales = int(db.ajuste("decimales") or 0)
        self._factor_desc = (
            max(0.0, (v["subtotal"] - v["descuento_monto"]) / v["subtotal"])
            if v["subtotal"] > 0 else 1.0
        )
        self._lineas_dev: list[dict] = []
        self._cambios: dict[int, dict] = {}
        self._filas_cambio: dict[int, ctk.CTkFrame] = {}

        nro_comp = formatear_numero_comprobante(venta_id, db.ajuste("punto_venta"))
        label(self, f"Devolución o cambio — Venta #{venta_id} ({nro_comp})", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(16, 2)
        )
        label(
            self,
            "Indicá cuántas unidades devuelve el cliente y si reingresan al stock o van a rotura/merma.",
            size=12, muted=True, wraplength=680,
        ).pack(anchor="w", padx=20, pady=(0, 10))

        card_dev = card(self, fg_color=T.CARD, corner_radius=10)
        card_dev.pack(fill="x", padx=20, pady=(0, 10))
        label(card_dev, "1. Ítems del ticket a devolver", size=13, bold=True).pack(
            anchor="w", padx=14, pady=(10, 4)
        )
        scroll_dev = ctk.CTkScrollableFrame(card_dev, fg_color=T.BG, width=660, height=150, corner_radius=8)
        scroll_dev.pack(fill="x", padx=12, pady=(0, 10))
        scroll_dev.grid_columnconfigure(0, weight=1)

        for idx, item in enumerate(disponibles):
            disp = int(item["cantidad_disponible_devolver"])
            neto_linea = redondear(float(item["subtotal"]) * self._factor_desc, self._decimales)
            pu_neto = redondear(neto_linea / max(1, int(item["cantidad"])), self._decimales)
            pid = item.get("producto_id")
            prod = db.producto(pid) if pid is not None else None
            tiene_stock = prod is not None and prod["stock"] is not None

            fila = ctk.CTkFrame(scroll_dev, fg_color=T.CARD, corner_radius=6)
            fila.grid(row=idx, column=0, sticky="ew", pady=3, padx=2)
            fila.grid_columnconfigure(0, weight=1)

            info_f = ctk.CTkFrame(fila, fg_color="transparent")
            info_f.grid(row=0, column=0, sticky="w", padx=(10, 6), pady=6)
            label(info_f, recortar(item["nombre"], 34), size=13, bold=True).pack(anchor="w")
            label(
                info_f,
                f"Disp. p/devolver: {disp} u. · Valor u.: {formato_moneda(pu_neto, self._simbolo, self._decimales)}",
                size=11, muted=True,
            ).pack(anchor="w")

            ctrl = ctk.CTkFrame(fila, fg_color="transparent")
            ctrl.grid(row=0, column=1, padx=4)
            linea_state = {
                "item": item,
                "prod": prod,
                "tiene_stock": tiene_stock,
                "disp": disp,
                "neto_linea": neto_linea,
                "pu_neto": pu_neto,
                "cant": 0,
            }
            button(
                ctrl, "−", lambda st=linea_state: self._ajustar_dev(st, -1),
                "ghost", width=26, height=26, font=T.font(13),
            ).pack(side="left")
            lbl_c = label(ctrl, "0", size=13, bold=True, width=28, anchor="center")
            lbl_c.pack(side="left")
            button(
                ctrl, "+", lambda st=linea_state: self._ajustar_dev(st, 1),
                "ghost", width=26, height=26, font=T.font(13),
            ).pack(side="left")

            opciones_dest = list(self.DESTINOS_CON_STOCK if tiene_stock else self.DESTINOS_SIN_STOCK)
            dest_menu = option_menu(ctrl, opciones_dest, width=142, height=28)
            dest_menu.set(opciones_dest[0])
            dest_menu.pack(side="left", padx=(8, 4))

            lbl_sub = label(fila, formato_moneda(0, self._simbolo, self._decimales), size=13, bold=True, width=82, anchor="e")
            lbl_sub.grid(row=0, column=2, padx=(4, 10))

            linea_state["lbl_cant"] = lbl_c
            linea_state["dest_menu"] = dest_menu
            linea_state["lbl_sub"] = lbl_sub
            self._lineas_dev.append(linea_state)

        card_cam = card(self, fg_color=T.CARD, corner_radius=10)
        card_cam.pack(fill="x", padx=20, pady=(0, 10))
        cab_cam = ctk.CTkFrame(card_cam, fg_color="transparent")
        cab_cam.pack(fill="x", padx=14, pady=(10, 4))
        label(cab_cam, "2. Cambio por otro producto (opcional)", size=13, bold=True).pack(side="left")
        button(
            cab_cam, "＋ Agregar producto de cambio", self._abrir_buscador_cambio,
            "ghost", height=28, width=206, font=T.font(12),
        ).pack(side="right")

        self.scroll_cam = ctk.CTkScrollableFrame(card_cam, fg_color=T.BG, width=660, height=104, corner_radius=8)
        self.scroll_cam.pack(fill="x", padx=12, pady=(0, 10))
        self.scroll_cam.grid_columnconfigure(0, weight=1)
        self.lbl_sin_cambio = label(
            self.scroll_cam,
            "Sin productos de cambio (solo devolución de dinero).",
            size=12, muted=True, anchor="center",
        )
        self.lbl_sin_cambio.grid(row=0, column=0, pady=24)

        card_res = card(self, fg_color=T.CARD, corner_radius=10)
        card_res.pack(fill="x", padx=20, pady=(0, 12))
        f_res = ctk.CTkFrame(card_res, fg_color="transparent")
        f_res.pack(fill="x", padx=14, pady=10)
        f_res.grid_columnconfigure(0, weight=1)
        f_res.grid_columnconfigure(1, weight=1)

        izq_r = ctk.CTkFrame(f_res, fg_color="transparent")
        izq_r.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        label(izq_r, "Medio de pago / reintegro:", size=12, muted=True).pack(anchor="w", pady=(0, 3))
        self.medio_pago = option_menu(
            izq_r, list(MEDIOS_PAGO), lambda _v: self._recalcular(), width=220
        )
        self.medio_pago.set("Efectivo")
        self.medio_pago.pack(anchor="w", pady=(0, 8))
        label(izq_r, "Motivo (opcional):", size=12, muted=True).pack(anchor="w", pady=(0, 3))
        self.motivo = entry(izq_r, "Ej.: Talle incorrecto, envase dañado…", width=310, height=32)
        self.motivo.pack(fill="x")

        der_r = ctk.CTkFrame(f_res, fg_color=T.BG, corner_radius=8)
        der_r.grid(row=0, column=1, sticky="nsew")
        der_in = ctk.CTkFrame(der_r, fg_color="transparent")
        der_in.pack(fill="both", expand=True, padx=12, pady=10)
        der_in.grid_columnconfigure(1, weight=1)

        label(der_in, "Total devuelto:", size=12, muted=True).grid(row=0, column=0, sticky="w", pady=1)
        self.lbl_tot_dev = label(der_in, "$ 0", size=12, bold=True, anchor="e")
        self.lbl_tot_dev.grid(row=0, column=1, sticky="e", pady=1)

        label(der_in, "Total cambio:", size=12, muted=True).grid(row=1, column=0, sticky="w", pady=1)
        self.lbl_tot_cam = label(der_in, "$ 0", size=12, bold=True, anchor="e")
        self.lbl_tot_cam.grid(row=1, column=1, sticky="e", pady=1)

        self.lbl_dif_tit = label(der_in, "Diferencia:", size=13, bold=True)
        self.lbl_dif_tit.grid(row=2, column=0, sticky="w", pady=(6, 2))
        self.lbl_dif_val = label(der_in, "$ 0", size=16, bold=True, anchor="e")
        self.lbl_dif_val.grid(row=2, column=1, sticky="e", pady=(6, 2))

        self.lbl_arqueo_nota = label(
            der_in, "", size=11, muted=True, wraplength=280, justify="left"
        )
        self.lbl_arqueo_nota.grid(row=3, column=0, columnspan=2, sticky="w", pady=(2, 0))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 16))
        button(pie, "✓ Confirmar devolución / cambio", self._confirmar, width=230).pack(side="left")
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")

        self._recalcular()

    @staticmethod
    def _subtotal_linea(st: dict) -> float:
        cant = st["cant"]
        if cant <= 0:
            return 0.0
        item = st["item"]
        if cant == int(item["cantidad"]) and int(item["cantidad_devuelta"]) == 0:
            return st["neto_linea"]
        max_rest = max(0.0, st["neto_linea"] - st["pu_neto"] * int(item["cantidad_devuelta"]))
        return min(max_rest, st["pu_neto"] * cant)

    def _ajustar_dev(self, st: dict, delta: int):
        nueva = max(0, min(st["disp"], st["cant"] + delta))
        if nueva == st["cant"]:
            return
        st["cant"] = nueva
        st["lbl_cant"].configure(text=str(nueva))
        sub = redondear(self._subtotal_linea(st), self._decimales)
        st["lbl_sub"].configure(text=formato_moneda(sub, self._simbolo, self._decimales))
        self._recalcular()

    def _abrir_buscador_cambio(self):
        BuscarProductoDialog(self.app, self._agregar_producto_cambio)

    def _stock_extra_por_reingreso(self, pid: int) -> int:
        extra = 0
        for st in self._lineas_dev:
            if st["cant"] > 0 and st["item"].get("producto_id") == pid:
                if st["dest_menu"].get() == "Reingresa stock":
                    extra += st["cant"]
        return extra

    def _agregar_producto_cambio(self, pid: int):
        p = self.app.db.producto(pid)
        if p is None or not p["disponible"]:
            toast(self, "Ese producto no está disponible", "error")
            _recuperar_grab(self)
            return
        actual = self._cambios[pid]["cantidad"] if pid in self._cambios else 0
        if p["stock"] is not None:
            disp_total = p["stock"] + self._stock_extra_por_reingreso(pid)
            if actual + 1 > disp_total:
                toast(self, f"Stock insuficiente de «{p['nombre']}» (disp.: {disp_total})", "error")
                _recuperar_grab(self)
                return
        self._cambios[pid] = {
            "producto_id": pid,
            "nombre": p["nombre"],
            "precio": float(p["precio"]),
            "stock": p["stock"],
            "cantidad": actual + 1,
        }
        self._dibujar_cambios()
        _recuperar_grab(self)

    def _cambiar_cant_cambio(self, pid: int, delta: int):
        c = self._cambios.get(pid)
        if not c:
            return
        nueva = c["cantidad"] + delta
        if nueva <= 0:
            self._cambios.pop(pid, None)
            fila = self._filas_cambio.pop(pid, None)
            if fila is not None:
                fila.destroy()
            self._dibujar_cambios()
            return
        if delta > 0 and c["stock"] is not None:
            disp_total = c["stock"] + self._stock_extra_por_reingreso(pid)
            if nueva > disp_total:
                toast(self, f"Stock máximo para «{c['nombre']}»: {disp_total}", "error")
                return
        c["cantidad"] = nueva
        self._dibujar_cambios()

    def _dibujar_cambios(self):
        if not self._cambios:
            for f in self._filas_cambio.values():
                f.grid_forget()
            self.lbl_sin_cambio.grid(row=0, column=0, pady=24)
            self._recalcular()
            return
        self.lbl_sin_cambio.grid_forget()
        for idx, (pid, c) in enumerate(self._cambios.items()):
            fila = self._filas_cambio.get(pid)
            if fila is None:
                fila = ctk.CTkFrame(self.scroll_cam, fg_color=T.CARD, corner_radius=6)
                fila.grid_columnconfigure(0, weight=1)
                lbl_nom = label(fila, "", size=13, bold=True)
                lbl_nom.grid(row=0, column=0, sticky="w", padx=(10, 6), pady=6)
                ctrl = ctk.CTkFrame(fila, fg_color="transparent")
                ctrl.grid(row=0, column=1, padx=4)
                button(ctrl, "−", lambda p_id=pid: self._cambiar_cant_cambio(p_id, -1),
                       "ghost", width=26, height=26, font=T.font(13)).pack(side="left")
                lbl_cnt = label(ctrl, "1", size=13, bold=True, width=28, anchor="center")
                lbl_cnt.pack(side="left")
                button(ctrl, "+", lambda p_id=pid: self._cambiar_cant_cambio(p_id, 1),
                       "ghost", width=26, height=26, font=T.font(13)).pack(side="left")
                lbl_sub = label(fila, "", size=13, bold=True, width=82, anchor="e")
                lbl_sub.grid(row=0, column=2, padx=(4, 4))
                button(fila, "✕", lambda p_id=pid: self._cambiar_cant_cambio(p_id, -999999),
                       "ghost", width=26, height=26, font=T.font(12)).grid(row=0, column=3, padx=(0, 8))
                fila._refs = (lbl_nom, lbl_cnt, lbl_sub)  # type: ignore[attr-defined]
                self._filas_cambio[pid] = fila

            lbl_nom, lbl_cnt, lbl_sub = fila._refs  # type: ignore[attr-defined]
            sub = redondear(c["precio"] * c["cantidad"], self._decimales)
            lbl_nom.configure(
                text=f"{recortar(c['nombre'], 34)}  ({formato_moneda(c['precio'], self._simbolo, self._decimales)} c/u)"
            )
            lbl_cnt.configure(text=str(c["cantidad"]))
            lbl_sub.configure(text=formato_moneda(sub, self._simbolo, self._decimales))
            fila.grid(row=idx, column=0, sticky="ew", pady=3, padx=2)
        self._recalcular()

    def _recalcular(self):
        tot_dev = 0.0
        for st in self._lineas_dev:
            tot_dev = redondear(tot_dev + self._subtotal_linea(st), self._decimales)
        tot_cam = 0.0
        for c in self._cambios.values():
            tot_cam = redondear(tot_cam + c["precio"] * c["cantidad"], self._decimales)
        dif = redondear(tot_cam - tot_dev, self._decimales)

        self.lbl_tot_dev.configure(text=formato_moneda(tot_dev, self._simbolo, self._decimales))
        self.lbl_tot_cam.configure(text=formato_moneda(tot_cam, self._simbolo, self._decimales))

        if dif > 0:
            self.lbl_dif_tit.configure(text="A cobrar al cliente:")
            self.lbl_dif_val.configure(
                text=f"+{formato_moneda(dif, self._simbolo, self._decimales)}",
                text_color=T.ESTADOS["ok"][2],
            )
        elif dif < 0:
            self.lbl_dif_tit.configure(text="A reintegrar:")
            self.lbl_dif_val.configure(
                text=f"−{formato_moneda(abs(dif), self._simbolo, self._decimales)}",
                text_color=T.ESTADOS["sin"][2],
            )
        else:
            self.lbl_dif_tit.configure(text="Diferencia:")
            self.lbl_dif_val.configure(
                text=formato_moneda(0, self._simbolo, self._decimales),
                text_color=T.TEXT,
            )

        abierta = self.app.db.caja_abierta() is not None
        if dif != 0 and self.medio_pago.get() == "Efectivo":
            if abierta:
                mov_t = "ingreso" if dif > 0 else "retiro"
                self.lbl_arqueo_nota.configure(
                    text=f"✓ Se registrará un {mov_t} automático en el Arqueo Z del turno abierto."
                )
            else:
                self.lbl_arqueo_nota.configure(
                    text="ℹ No hay una caja abierta en este momento (solo se registrará en Historial)."
                )
        else:
            self.lbl_arqueo_nota.configure(text="")

    def _confirmar(self):
        items_dev = []
        for st in self._lineas_dev:
            if st["cant"] <= 0:
                continue
            dest_ui = st["dest_menu"].get()
            if dest_ui == "Baja por rotura":
                dest_cod = "rotura"
            elif dest_ui == "Reingresa stock":
                dest_cod = "reingresa"
            else:
                dest_cod = "sin_stock"
            items_dev.append({
                "venta_item_id": st["item"]["id"],
                "cantidad": st["cant"],
                "destino_stock": dest_cod,
            })
        if not items_dev:
            toast(self, "Marcá al menos 1 unidad a devolver", "error")
            return

        items_cam = [
            {"producto_id": pid, "cantidad": c["cantidad"]}
            for pid, c in self._cambios.items()
        ]
        try:
            dev = self.app.db.registrar_devolucion(
                venta_id=self.venta_id,
                items_devolver=items_dev,
                items_cambio=items_cam,
                medio_pago=self.medio_pago.get(),
                motivo=self.motivo.get().strip(),
            )
        except ValueError as err:
            toast(self, str(err), "error")
            return

        dif = float(dev["diferencia"] or 0)
        if dif > 0:
            aviso = f"Cambio #{dev['id']} registrado · Cobrado: +{formato_moneda(dif, self._simbolo, self._decimales)}"
        elif dif < 0:
            etq = "Cambio" if dev["tipo"] == "cambio" else "Devolución"
            aviso = f"{etq} #{dev['id']} registrado · Reintegro: {formato_moneda(abs(dif), self._simbolo, self._decimales)}"
        else:
            aviso = f"Cambio #{dev['id']} registrado sin diferencia"

        cb_guardar = self._al_guardar
        self.destroy()
        toast(self.app, aviso)
        if callable(cb_guardar):
            cb_guardar()

    def destroy(self):
        if self._modal_cerrado:
            return
        cb = self._al_cerrar
        self._al_cerrar = None
        super().destroy()
        _restaurar_grab(cb)


class VentaDetalleDialog(Modal):
    """Comprobante de una venta (interno o fiscal ARCA), con promos, pagos, cliente, devoluciones, WhatsApp y anulación."""

    def __init__(self, app, venta_id: int, al_cambiar):
        super().__init__(app, f"Detalle — Venta #{venta_id}")
        self.app, self.venta_id, self.al_cambiar = app, venta_id, al_cambiar
        self._invalido = False
        v = app.db.venta_detalle(venta_id)
        if v is None:
            self._invalido = True
            self.after(10, self.destroy)
            return
        self.venta = v
        db = app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        tiene_cae = bool(str(v.get("arca_cae") or "").strip())

        if tiene_cae:
            tipo_f = INV_ARCA_TIPOS.get(int(v.get("arca_tipo_cbte") or 11), "Factura")
            nro_comp = formatear_numero_comprobante(
                int(v.get("arca_nro_cbte") or v["id"]),
                int(v.get("arca_pto_vta") or 1),
            )
            titulo = f"Venta #{v['id']} · {tipo_f} {nro_comp}  —  {_fmt_fecha(v['fecha'])}"
        else:
            nro_comp = formatear_numero_comprobante(v["id"], db.ajuste("punto_venta"))
            titulo = f"Venta #{v['id']} ({nro_comp})  —  {_fmt_fecha(v['fecha'])}"

        cabecera = ctk.CTkFrame(self, fg_color="transparent")
        cabecera.pack(fill="x", padx=20, pady=(16, 6))
        label(cabecera, titulo, size=16, bold=True).pack(side="left")
        estado_txt = "ANULADA" if v["anulada"] else ("ARCA Autorizada" if tiene_cae else "Activa")
        estado_color = T.ESTADOS["sin"][2] if v["anulada"] else T.ESTADOS["ok"][2]
        label(cabecera, estado_txt, size=13, bold=True, text_color=estado_color).pack(side="right")

        sub_txt = f"Medio de pago: {v['medio_pago']}"
        if v.get("cliente_nombre"):
            sub_txt += f"   ·   Cliente: {v['cliente_nombre']}"
        if v["anulada"] and v["fecha_anulacion"]:
            sub_txt += f"   ·   Anulada el {_fmt_fecha(v['fecha_anulacion'])}"
        label(self, sub_txt, size=12, muted=True, wraplength=700).pack(
            anchor="w", padx=20, pady=(0, 4)
        )

        if tiene_cae:
            ent_tag = " · ENTORNO HOMOLOGACIÓN (SIN VALIDEZ FISCAL)" if v.get("arca_entorno") == "homo" else ""
            label(
                self,
                f"✓ ARCA CAE: {v['arca_cae']}   ·   Vto.: {_fmt_vto_cae(v.get('arca_vto') or '')}{ent_tag}",
                size=12, bold=True, text_color=T.ESTADOS["ok"][2], wraplength=700,
            ).pack(anchor="w", padx=20, pady=(0, 6))

        tabla = Tabla(
            self,
            [("Cant.", 52), ("Código", 90), ("Producto", 210),
             ("Precio u.", 92), ("Promo / Pack", 112), ("Dev.", 52), ("Subtotal", 100)],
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
                str(i["cantidad_devuelta"]) if (i.get("cantidad_devuelta") or 0) > 0 else "—",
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
                  wraplength=700).pack(anchor="w", padx=20, pady=(0, 4))

        devs = v.get("devoluciones") or []
        if devs:
            res_devs = []
            for d in devs:
                etq = "Cambio" if d["tipo"] == "cambio" else "Dev."
                dif = float(d["diferencia"] or 0)
                dif_s = f"+{formato_moneda(dif, simbolo, decimales)}" if dif > 0 else (
                    f"−{formato_moneda(abs(dif), simbolo, decimales)}" if dif < 0 else "sin dif."
                )
                res_devs.append(f"{etq} #{d['id']} ({dif_s})")
            label(
                self,
                "↩ Devoluciones/cambios registrados: " + " · ".join(res_devs),
                size=12, text_color=T.ACCENT, wraplength=700,
            ).pack(anchor="w", padx=20, pady=(0, 6))

        tiene_disponible_dev = (
            not v["anulada"]
            and any(int(i.get("cantidad_disponible_devolver") or 0) > 0 for i in v["items"])
        )

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(4, 16))
        if not v["anulada"] and not devs:
            button(pie, "Anular venta", self._anular, "danger", width=112).pack(
                side="left", padx=(0, 8)
            )
        if tiene_disponible_dev:
            button(
                pie, "↩ Devolver / Cambiar",
                lambda: DevolucionDialog(
                    self.app, self.venta_id,
                    al_guardar=self._despues_de_devolucion,
                    al_cerrar=lambda: _recuperar_grab(self),
                ),
                "ghost", width=152,
            ).pack(side="left", padx=(0, 8))
        if not v["anulada"] and not tiene_cae and _arca_habilitado(db):
            button(
                pie, "⚡ Facturar ARCA",
                lambda: EmitirARCADialog(
                    self.app, self.venta_id,
                    al_emitir=self._despues_de_arca,
                    al_cerrar=lambda: _recuperar_grab(self),
                ),
                "ghost", width=132,
            ).pack(side="left", padx=(0, 8))
        button(
            pie, "📄 PDF fiscal" if tiene_cae else "📄 Ticket PDF",
            lambda: TicketDialog(
                self.app, self.venta_id,
                al_cerrar=lambda: _recuperar_grab(self),
                al_cambiar=self.al_cambiar,
            ),
            "ghost", width=114,
        ).pack(side="left", padx=(0, 8))
        button(
            pie, "💬 WhatsApp",
            lambda: WhatsAppVentaDialog(
                self.app, self.venta_id,
                al_cerrar=lambda: _recuperar_grab(self),
            ),
            "ghost", width=106,
        ).pack(side="left")
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")

    def _despues_de_devolucion(self):
        self.destroy()
        self.al_cambiar()

    def _despues_de_arca(self, _venta_act):
        self.destroy()
        self.al_cambiar()

    def _anular(self):
        self._confirmar_anulacion()

    def _confirmar_anulacion(self):
        aviso_fiscal = ""
        if str(self.venta.get("arca_cae") or "").strip():
            aviso_fiscal = (
                "\n\n⚠ Atención: esta venta tiene CAE autorizado en ARCA. "
                "La anulación local reintegra stock pero NO emite Nota de Crédito en ARCA."
            )
        if not confirm(
            self,
            "Anular venta",
            f"¿Anular la venta #{self.venta_id}?\n"
            "Se reintegrará el stock (y si era Cuenta Corriente, se descontará del saldo del cliente)."
            f"{aviso_fiscal}",
            "Anular venta",
            True,
        ):
            _recuperar_grab(self)
            return
        try:
            self.app.db.anular_venta(self.venta_id, motivo="Anulada desde Caja")
        except ValueError as error:
            info(self, "No se pudo anular", str(error))
            _recuperar_grab(self)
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
            fila, MEDIOS_MIXTO, lambda _v: self._al_cambiar_medio(), width=124
        )
        self.medio.set(medio_inicial)
        self.medio.pack(side="left", padx=(0, 4))

        self.monto = entry(fila, "Monto", width=80, height=30)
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
    SIN_CLIENTES = "(Sin clientes activos)"

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.carrito: dict[int, dict] = {}
        self._filas_carrito: dict[int, FilaCarrito] = {}
        self.carrito_combos: dict[int, dict] = {}
        self._filas_combos: dict[int, FilaComboCarrito] = {}
        self._promos_mapa: dict[int, list[dict]] = {}
        self._legs_mixto: list[TramoPagoRow] = []
        self._mapa_clientes: dict[str, int] = {}
        self._efectivo_visible = False
        self._cc_visible = False
        self._ultimo_resumen_mes: dict | None = None
        self._ultima_venta_id: int | None = None
        self._dia_activo = datetime.now().strftime("%Y-%m-%d")
        self._after_dia = None

        cab = ctk.CTkFrame(self, fg_color="transparent")
        cab.pack(fill="x")
        label(cab, "Caja y ventas", size=24, bold=True).pack(side="left")

        self.caja_bar = ctk.CTkFrame(cab, fg_color="transparent")
        self.caja_bar.pack(side="right")
        self.lbl_estado_caja = label(self.caja_bar, "", size=12, bold=True)
        self.lbl_estado_caja.pack(side="left", padx=(0, 8))
        self.btn_abrir_caja = button(
            self.caja_bar, "🔓 Abrir caja", self._abrir_caja_rapido, "ghost", height=30, width=116
        )
        self.btn_mov_caja = button(
            self.caja_bar, "＋ Ingreso / Retiro", self._mov_caja_rapido, "ghost", height=30, width=136
        )
        self.btn_cerrar_caja = button(
            self.caja_bar, "🧾 Arqueo Z", self._cerrar_caja_rapido, "ghost", height=30, width=106
        )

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
        self._actualizar_estado_arca()
        self._actualizar_btn_ultimo_ticket()
        self._actualizar_btn_espera()
        self._actualizar_estado_caja()
        self._programar_chequeo_dia()

    def _enfocar_scan_si_corresponde(self):
        try:
            if (
                not getattr(self.app, "_saliendo", False)
                and self.winfo_exists()
                and self.pestanas.get() == self.COBRAR
                and not getattr(self.app, "_navegando_teclado", False)
                and not self.app._hay_modal_abierto()
            ):
                self.scan_entrada.focus_set()
        except TclError:
            pass

    def _sonar(self, tipo: str = "ok"):
        try:
            activo = self.app.db.ajuste("sonido_escaneo") != "0"
        except Exception:
            activo = True
        if activo:
            reproducir_sonido(tipo)

    def _actualizar_estado_arca(self):
        db = self.app.db
        activo = _arca_habilitado(db)
        if activo:
            ent = "Prod." if db.ajuste("arca_entorno") == "prod" else "Homo."
            self.chk_arca_cobrar.configure(text=f"⚡ Facturar en ARCA al cobrar ({ent})")
            if db.ajuste("arca_emitir_auto") == "1":
                self.chk_arca_cobrar.select()
            else:
                self.chk_arca_cobrar.deselect()
            if not self.arca_cobro_frame.winfo_ismapped():
                self.arca_cobro_frame.pack(
                    before=self.btn_cobrar, fill="x", padx=12, pady=(0, 8)
                )
            self.btn_arca_ventas.pack(side="left")
        else:
            self.chk_arca_cobrar.deselect()
            self.arca_cobro_frame.pack_forget()
            self.btn_arca_ventas.pack_forget()

    def _actualizar_estado_caja(self):
        db = self.app.db
        simbolo = db.ajuste("moneda") or "$"
        decimales = int(db.ajuste("decimales") or 0)
        sesion = db.caja_abierta()
        for b in (self.btn_abrir_caja, self.btn_mov_caja, self.btn_cerrar_caja):
            b.pack_forget()
        if sesion is None:
            self.lbl_estado_caja.configure(text="⚪ Caja cerrada", text_color=T.MUTED)
            self.btn_abrir_caja.pack(side="left")
        else:
            esp = formato_moneda(sesion["efectivo_esperado"], simbolo, decimales)
            self.lbl_estado_caja.configure(
                text=f"🟢 Turno #{sesion['id']} · Esperado: {esp}",
                text_color=T.ESTADOS["ok"][2],
            )
            self.btn_mov_caja.pack(side="left", padx=(0, 6))
            self.btn_cerrar_caja.pack(side="left")

    def _refrescar_caja_y_arqueo(self):
        self._actualizar_estado_caja()
        for clave in ("arqueo", "historial", "clientes"):
            pag = self.app.paginas.get(clave)
            if pag is not None and hasattr(pag, "refresh"):
                pag.refresh()

    def _abrir_caja_rapido(self):
        AbrirCajaDialog(self.app, al_abrir=self._refrescar_caja_y_arqueo)

    def _mov_caja_rapido(self):
        MovimientoCajaDialog(self.app, al_guardar=self._refrescar_caja_y_arqueo)

    def _cerrar_caja_rapido(self):
        CerrarCajaDialog(self.app, al_cerrar_caja=self._refrescar_caja_y_arqueo)

    # ---------- clientes / cuenta corriente ----------
    def _cargar_clientes_combo(self, seleccionar_id: int | None = None):
        actual_id = seleccionar_id if seleccionar_id is not None else self._cliente_seleccionado_id()
        clientes = self.app.db.clientes(solo_activos=True)
        self._mapa_clientes = {}
        etiquetas = []
        etq_sel = None
        for c in clientes:
            base = recortar(c["nombre"], 28)
            etq = base
            if etq in self._mapa_clientes:
                etq = f"{base} [#{c['id']}]"
            self._mapa_clientes[etq] = int(c["id"])
            etiquetas.append(etq)
            if actual_id is not None and int(c["id"]) == int(actual_id):
                etq_sel = etq
        if etiquetas:
            self.cliente_menu.configure(values=etiquetas, state="normal")
            self.cliente_menu.set(etq_sel if etq_sel else etiquetas[0])
        else:
            self.cliente_menu.configure(values=[self.SIN_CLIENTES], state="disabled")
            self.cliente_menu.set(self.SIN_CLIENTES)

    def _cliente_seleccionado_id(self) -> int | None:
        if not hasattr(self, "cliente_menu"):
            return None
        return self._mapa_clientes.get(self.cliente_menu.get())

    def _nuevo_cliente_desde_caja(self):
        ClienteDialog(self.app, al_guardar=self._al_crear_cliente_desde_caja)

    def _al_crear_cliente_desde_caja(self, cid: int):
        self._cargar_clientes_combo(seleccionar_id=cid)
        self._recalcular_totales()
        pag_cli = self.app.paginas.get("clientes")
        if pag_cli is not None and hasattr(pag_cli, "refresh"):
            pag_cli.refresh()

    # ---------- pestaña Cobrar ----------
    def _armar_cobrar(self, tab):
        tab.grid_columnconfigure(0, weight=3)
        tab.grid_columnconfigure(1, weight=2)
        tab.grid_rowconfigure(0, weight=1)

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

        fila_resumen = ctk.CTkFrame(pie_izq, fg_color="transparent")
        fila_resumen.pack(fill="x")
        self.lbl_resumen_carrito = label(fila_resumen, "0 productos · 0 u.", size=12, muted=True)
        self.lbl_resumen_carrito.pack(side="left")
        button(fila_resumen, "Vaciar carrito", self.vaciar_carrito,
               "ghost", height=28, width=108, font=T.font(12)).pack(side="right")

        fila_acciones_carrito = ctk.CTkFrame(pie_izq, fg_color="transparent")
        fila_acciones_carrito.pack(fill="x", pady=(6, 0))
        button(fila_acciones_carrito, "🎁 Combos", self._abrir_combos,
               "ghost", height=32, width=98).pack(side="left")
        button(fila_acciones_carrito, "🏷 Promos", self._abrir_promos,
               "ghost", height=32, width=94).pack(side="left", padx=(6, 0))
        button(fila_acciones_carrito, "⏸ Pausar", self._pausar_venta,
               "ghost", height=32, width=92).pack(side="right")
        self.btn_espera = button(
            fila_acciones_carrito, "📋 En espera (0)", self._abrir_ventas_espera,
            "ghost", height=32, width=128,
        )
        self.btn_espera.pack(side="right", padx=(6, 6))

        der = ctk.CTkScrollableFrame(tab, fg_color=T.BG, corner_radius=10)
        der.grid(row=0, column=1, sticky="nsew", padx=(4, 6), pady=6)
        der.grid_columnconfigure(0, weight=1)

        self.fila_sub = ctk.CTkFrame(der, fg_color="transparent")
        self.fila_sub.pack(fill="x", padx=12, pady=(10, 2))
        label(self.fila_sub, "Subtotal", size=14, muted=True).pack(side="left")
        self.lbl_subtotal = label(self.fila_sub, "$ 0", size=15, bold=True)
        self.lbl_subtotal.pack(side="right")

        self.lbl_ahorro_promos = label(der, "", size=12, text_color=T.ESTADOS["ok"][2])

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

        label(der, "Medio de pago", size=12, muted=True).pack(anchor="w", padx=12, pady=(2, 2))
        self.medio_pago = option_menu(
            der, MEDIOS_UI, lambda _v: self._al_cambiar_medio(), width=240
        )
        self.medio_pago.set("Efectivo")
        self.medio_pago.pack(fill="x", padx=12, pady=(0, 6))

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

        # Bloque Cuenta Corriente (cliente)
        self.cc_frame = ctk.CTkFrame(self.extra_pago, fg_color="transparent")
        label(self.cc_frame, "Cliente (Cuenta Corriente)", size=12, muted=True).pack(anchor="w", pady=(2, 2))
        fila_cli = ctk.CTkFrame(self.cc_frame, fg_color="transparent")
        fila_cli.pack(fill="x", pady=(0, 4))
        self.cliente_menu = option_menu(
            fila_cli, [self.SIN_CLIENTES], lambda _v: self._recalcular_totales(), width=180
        )
        self.cliente_menu.pack(side="left", fill="x", expand=True, padx=(0, 6))
        button(
            fila_cli, "＋ Nuevo", self._nuevo_cliente_desde_caja,
            "ghost", width=76, height=34, font=T.font(12),
        ).pack(side="right")
        self.lbl_cc_info = label(self.cc_frame, "", size=11, muted=True, wraplength=280, justify="left")
        self.lbl_cc_info.pack(anchor="w", pady=(0, 4))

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

        # Bloque Efectivo (paga con + billetes rápidos + vuelto)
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

        billetes_box = ctk.CTkFrame(self.efectivo_frame, fg_color="transparent")
        billetes_box.pack(fill="x", pady=(2, 4))
        for col in range(3):
            billetes_box.grid_columnconfigure(col, weight=1, uniform="billete")
        botones_ef: list[tuple[str, int | None]] = [("Exacto", None)] + [
            (formato_moneda(b, "$", 0), b) for b in BILLETES_RAPIDOS
        ]
        for idx, (texto_b, monto_b) in enumerate(botones_ef):
            fila_b, col_b = divmod(idx, 3)
            cmd = self._pago_exacto if monto_b is None else (lambda v=monto_b: self._aplicar_billete(v))
            button(
                billetes_box, texto_b, cmd, "ghost", height=28, width=70, font=T.font(11)
            ).grid(row=fila_b, column=col_b, sticky="ew", padx=2, pady=2)

        self.lbl_vuelto = label(self.efectivo_frame, "Vuelto: exacto", size=13, bold=True)
        self.lbl_vuelto.pack(anchor="e", pady=(0, 4))

        caja_total = card(der, fg_color=T.CARD, corner_radius=10)
        caja_total.pack(fill="x", padx=12, pady=(8, 8))
        label(caja_total, "TOTAL A COBRAR", size=11, bold=True, muted=True).pack(
            anchor="w", padx=14, pady=(10, 0)
        )
        self.lbl_total = label(caja_total, "$ 0", size=26, bold=True)
        self.lbl_total.pack(anchor="w", padx=14, pady=(2, 2))
        self.lbl_detalle_total = label(caja_total, "", size=11, muted=True, wraplength=280)
        self.lbl_detalle_total.pack(anchor="w", padx=14, pady=(0, 10))

        label(der, "Nota (opcional)", size=12, muted=True).pack(anchor="w", padx=12, pady=(0, 2))
        self.nota = entry(der, "Ej.: Cliente, últ. 4 dígitos…", height=34)
        self.nota.pack(fill="x", padx=12, pady=(0, 10))
        self.nota.bind("<Return>", self._consumir_enter)
        self.nota.bind("<KP_Enter>", self._consumir_enter)

        for campo in (self.scan_entrada, self.desc_valor, self.recargo_pct, self.pagado, self.nota):
            campo.bind("<Control-Return>", self._cobrar_atajo)
            campo.bind("<Control-KP_Enter>", self._cobrar_atajo)

        self.arca_cobro_frame = ctk.CTkFrame(der, fg_color="transparent")
        self.chk_arca_cobrar = ctk.CTkCheckBox(
            self.arca_cobro_frame,
            text="⚡ Facturar en ARCA al cobrar",
            font=T.font(12),
            text_color=T.TEXT,
            fg_color=T.ACCENT,
        )
        self.chk_arca_cobrar.pack(anchor="w")

        self.btn_cobrar = button(der, "✓ Cobrar venta  (F9 / Ctrl+Enter)", self.cobrar, height=44)
        self.btn_cobrar.pack(fill="x", padx=12, pady=(0, 6))

        fila_ultimo = ctk.CTkFrame(der, fg_color="transparent")
        fila_ultimo.pack(fill="x", padx=12, pady=(0, 12))
        fila_ultimo.grid_columnconfigure(0, weight=1)
        self.btn_ultimo_ticket = button(
            fila_ultimo, "📄 Último ticket",
            self._abrir_ultimo_ticket, "ghost", height=32,
        )
        self.btn_ultimo_ticket.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.btn_ultimo_wa = button(
            fila_ultimo, "💬 WhatsApp",
            self._abrir_ultimo_whatsapp, "ghost", height=32, width=102,
        )
        self.btn_ultimo_wa.grid(row=0, column=1)
        self.btn_ultimo_arca = button(
            fila_ultimo, "⚡ ARCA",
            self._abrir_ultimo_arca, "ghost", height=32, width=76,
        )

        self._cargar_clientes_combo()
        self._al_cambiar_medio()

    def _pago_exacto(self):
        self.pagado.delete(0, "end")
        self._recalcular_totales()

    def _aplicar_billete(self, monto: int):
        decimales = int(self.app.db.ajuste("decimales"))
        m = self._calcular_montos(estricto=False)
        objetivo = m["efectivo_base"] if m["medio"] == "Mixto" else m["total"]
        actual = max(0.0, self._leer_numero_suave(self.pagado, 0.0))
        nuevo = redondear(actual + monto, decimales) if actual < objetivo else float(monto)
        self.pagado.delete(0, "end")
        self.pagado.insert(0, _a_texto_input(nuevo, decimales))
        self._recalcular_totales()

    def _actualizar_btn_ultimo_ticket(self):
        db = self.app.db
        self._ultima_venta_id = db.ultima_venta_id()
        if self._ultima_venta_id is not None:
            v_ult = db.venta_detalle(self._ultima_venta_id)
            tiene_cae = bool(v_ult and str(v_ult.get("arca_cae") or "").strip())
            self.btn_ultimo_ticket.configure(
                state="normal",
                text=(
                    f"📄 PDF fiscal — #{self._ultima_venta_id}"
                    if tiene_cae else f"📄 Ticket — Venta #{self._ultima_venta_id}"
                ),
            )
            self.btn_ultimo_wa.configure(state="normal")
            if (
                _arca_habilitado(db)
                and v_ult is not None
                and not v_ult.get("anulada")
                and not tiene_cae
            ):
                self.btn_ultimo_arca.grid(row=0, column=2, padx=(6, 0))
            else:
                self.btn_ultimo_arca.grid_forget()
        else:
            self.btn_ultimo_ticket.configure(
                state="disabled",
                text="📄 Ticket de última venta",
            )
            self.btn_ultimo_wa.configure(state="disabled")
            self.btn_ultimo_arca.grid_forget()

    def _actualizar_btn_espera(self):
        n = self.app.db.cantidad_ventas_espera()
        self.btn_espera.configure(text=f"📋 En espera ({n})")

    def _pausar_venta(self):
        if not self.carrito and not self.carrito_combos:
            toast(self.app, "Agregá al menos un producto o combo para pausar", "error")
            self._enfocar_scan_si_corresponde()
            return
        db = self.app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        m = self._calcular_montos(estricto=False)
        u_total = sum(i["cantidad"] for i in self.carrito.values()) + sum(
            c["cantidad"] for c in self.carrito_combos.values()
        )
        resumen_txt = (
            f"Carrito actual: {u_total} u. · Total estimado: "
            f"{formato_moneda(m['total'], simbolo, decimales)}"
        )
        PausarVentaDialog(
            self.app,
            self.nota.get().strip(),
            resumen_txt,
            self._confirmar_pausa,
        )

    def _confirmar_pausa(self, etiqueta: str):
        m = self._calcular_montos(estricto=False)
        try:
            espera_id = self.app.db.guardar_venta_espera(
                items=[
                    {
                        "producto_id": pid,
                        "cantidad": item["cantidad"],
                        "nombre": item["nombre"],
                    }
                    for pid, item in self.carrito.items()
                ],
                combos=[
                    {
                        "combo_id": cid,
                        "cantidad": c["cantidad"],
                        "nombre": c["nombre"],
                    }
                    for cid, c in self.carrito_combos.items()
                ],
                descuento_tipo=m["desc_tipo"],
                descuento_valor=m["desc_val"],
                nota=self.nota.get().strip(),
                etiqueta=etiqueta,
                total=m["total"],
                medio_pago=self.medio_pago.get(),
            )
        except ValueError as err:
            toast(self.app, str(err), "error")
            return
        self.vaciar_carrito(confirmar=False)
        self._actualizar_btn_espera()
        toast(self.app, f"Venta #{espera_id} guardada en espera")

    def _abrir_ventas_espera(self):
        if self.app.db.cantidad_ventas_espera() == 0:
            toast(self.app, "No hay ventas en espera en este momento")
            return
        VentasEsperaDialog(
            self.app,
            al_retomar=self._retomar_venta_espera,
            al_cambiar_lista=self._actualizar_btn_espera,
        )

    def _retomar_venta_espera(self, espera_id: int, padre_modal=None) -> bool:
        db = self.app.db
        espera = db.obtener_venta_espera(espera_id)
        if espera is None:
            toast(self.app, "Esa venta en espera ya no existe", "error")
            self._actualizar_btn_espera()
            return False

        if self.carrito or self.carrito_combos:
            destino_dlg = padre_modal if padre_modal is not None else self.app
            if not confirm(
                destino_dlg,
                "Reemplazar carrito actual",
                "Ya tenés productos en el carrito actual.\n"
                "¿Querés reemplazarlos por la venta en espera?",
                "Reemplazar",
            ):
                return False

        self.vaciar_carrito(confirmar=False)
        avisos: list[str] = []

        for it in espera.get("items") or []:
            pid = int(it["producto_id"])
            cant = int(it["cantidad"])
            p = db.producto(pid)
            if p is None or not p["disponible"]:
                avisos.append(f"«{it.get('nombre') or pid}» ya no está disponible")
                continue
            if p["stock"] is not None:
                if p["stock"] <= 0:
                    avisos.append(f"«{p['nombre']}» quedó sin stock")
                    continue
                if cant > p["stock"]:
                    cant = p["stock"]
                    avisos.append(f"«{p['nombre']}» ajustado a {cant} u. por stock")
            self.carrito[pid] = {
                "producto_id": pid,
                "codigo": p["codigo"],
                "nombre": p["nombre"],
                "precio": p["precio"],
                "stock": p["stock"],
                "cantidad": cant,
            }

        for cb in espera.get("combos") or []:
            cid = int(cb["combo_id"])
            ccant = int(cb["cantidad"])
            combo = db.combo(cid)
            if combo is None or not combo["activo"] or not combo["items"]:
                avisos.append(f"Combo «{cb.get('nombre') or cid}» ya no está activo")
                continue
            max_armables = ccant
            invalido = False
            for comp in combo["items"]:
                p = db.producto(comp["producto_id"])
                if p is None or not p["disponible"]:
                    invalido = True
                    break
                if p["stock"] is not None:
                    disponible_comp = max(0, p["stock"] - self._stock_reservado(p["id"]))
                    max_armables = min(max_armables, disponible_comp // comp["cantidad"])
            if invalido or max_armables <= 0:
                avisos.append(f"Combo «{combo['nombre']}» sin stock suficiente")
                continue
            if max_armables < ccant:
                avisos.append(f"Combo «{combo['nombre']}» ajustado a ×{max_armables}")
            combo["cantidad"] = max_armables
            self.carrito_combos[cid] = combo

        decimales = int(db.ajuste("decimales"))
        self.desc_tipo.set("$" if espera.get("descuento_tipo") == "monto" else "%")
        desc_v = float(espera.get("descuento_valor") or 0)
        if desc_v > 0:
            self.desc_valor.insert(0, _a_texto_input(desc_v, 2 if self.desc_tipo.get() == "%" else decimales))
        if espera.get("nota"):
            self.nota.insert(0, espera["nota"])
        medio = espera.get("medio_pago") or "Efectivo"
        if medio in MEDIOS_UI:
            self.medio_pago.set(medio)
            self._al_cambiar_medio()

        db.eliminar_venta_espera(espera_id)
        self._actualizar_btn_espera()
        self._dibujar_carrito()
        self.after(60, self._enfocar_scan_si_corresponde)
        if avisos:
            toast(self.app, f"Venta retomada con avisos: {'; '.join(avisos[:2])}", "warn")
        else:
            toast(self.app, f"Venta en espera #{espera_id} retomada")
        return True

    def _sincronizar_carrito_con_db(self) -> list[str]:
        """Actualiza precios, nombres y stock del carrito con la base; retira ítems inválidos."""
        if not self.carrito and not self.carrito_combos:
            return []
        db = self.app.db
        avisos: list[str] = []

        for pid in list(self.carrito.keys()):
            item = self.carrito[pid]
            p = db.producto(pid)
            if p is None or not p["disponible"]:
                self.carrito.pop(pid, None)
                fila = self._filas_carrito.pop(pid, None)
                if fila is not None:
                    fila.destroy()
                avisos.append(f"Se quitó «{item['nombre']}» (eliminado o no disponible)")
                continue
            item["nombre"] = p["nombre"]
            item["codigo"] = p["codigo"]
            item["precio"] = p["precio"]
            item["stock"] = p["stock"]
            if p["stock"] is not None and item["cantidad"] > p["stock"]:
                if p["stock"] <= 0:
                    self.carrito.pop(pid, None)
                    fila = self._filas_carrito.pop(pid, None)
                    if fila is not None:
                        fila.destroy()
                    avisos.append(f"Se quitó «{p['nombre']}» (sin stock)")
                else:
                    item["cantidad"] = p["stock"]
                    avisos.append(f"«{p['nombre']}» ajustado a {p['stock']} u.")

        for cid in list(self.carrito_combos.keys()):
            c_old = self.carrito_combos[cid]
            c_new = db.combo(cid)
            if c_new is None or not c_new["activo"] or not c_new["items"]:
                self.carrito_combos.pop(cid, None)
                fila_c = self._filas_combos.pop(cid, None)
                if fila_c is not None:
                    fila_c.destroy()
                avisos.append(f"Se quitó el combo «{c_old['nombre']}» (inactivo o eliminado)")
                continue
            cant_obj = c_old["cantidad"]
            max_arm = cant_obj
            invalido = False
            for comp in c_new["items"]:
                p = db.producto(comp["producto_id"])
                if p is None or not p["disponible"]:
                    invalido = True
                    break
                if p["stock"] is not None:
                    en_car_ind = self.carrito[p["id"]]["cantidad"] if p["id"] in self.carrito else 0
                    otros_c = sum(
                        it["cantidad"] * oc["cantidad"]
                        for oc_id, oc in self.carrito_combos.items()
                        if oc_id != cid
                        for it in oc["items"]
                        if it["producto_id"] == p["id"]
                    )
                    disp = max(0, p["stock"] - en_car_ind - otros_c)
                    max_arm = min(max_arm, disp // comp["cantidad"])
            if invalido or max_arm <= 0:
                self.carrito_combos.pop(cid, None)
                fila_c = self._filas_combos.pop(cid, None)
                if fila_c is not None:
                    fila_c.destroy()
                avisos.append(f"Se quitó el combo «{c_new['nombre']}» (sin stock)")
                continue
            if max_arm < cant_obj:
                avisos.append(f"Combo «{c_new['nombre']}» ajustado a ×{max_arm}")
            c_new["cantidad"] = max_arm
            self.carrito_combos[cid] = c_new

        return avisos

    def _abrir_promos(self):
        PromosDialog(self.app, al_cambiar=self._dibujar_carrito)

    def _abrir_combos(self):
        CombosDialog(
            self.app,
            al_cambiar=self._refrescar_carrito_sync,
            al_agregar_carrito=self.agregar_combo_al_carrito,
        )

    def _refrescar_carrito_sync(self):
        avisos = self._sincronizar_carrito_con_db()
        self._dibujar_carrito()
        if avisos:
            toast(self.app, avisos[0], "warn")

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
        self.cc_frame.pack_forget()
        self.mixto_frame.pack_forget()
        self.efectivo_frame.pack_forget()
        self._efectivo_visible = False
        self._cc_visible = False
        if medio == "Crédito":
            self.pagado.delete(0, "end")
            self.credito_frame.pack(fill="x")
        elif medio == MEDIO_CTA_CTE:
            self.cuotas.set("1")
            self.recargo_pct.delete(0, "end")
            self.pagado.delete(0, "end")
            self._cargar_clientes_combo()
            self.cc_frame.pack(fill="x")
            self._cc_visible = True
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
            self._cargar_clientes_combo()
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
            self._enfocar_scan_si_corresponde()
            return "break"

        encontrado = self.app.db.buscar_por_codigo(texto)
        if encontrado is not None:
            self.scan_entrada.delete(0, "end")
            self._sonar("ok" if self.agregar_al_carrito(encontrado["id"]) else "error")
            self.after(20, self._enfocar_scan_si_corresponde)
            return "break"

        combo_enc = self.app.db.buscar_combo_por_codigo(texto)
        if combo_enc is not None:
            self.scan_entrada.delete(0, "end")
            self._sonar("ok" if self.agregar_combo_al_carrito(combo_enc["id"]) else "error")
            self.after(20, self._enfocar_scan_si_corresponde)
            return "break"

        tokens = normalizar(texto).split()
        coincidencias = [
            p for p in self.app.db.productos()
            if p["disponible"]
            and all(
                t in normalizar(f"{p['nombre']} {p['codigo']} {p['categoria']}")
                for t in tokens
            )
        ]
        if len(coincidencias) == 1:
            self.scan_entrada.delete(0, "end")
            self._sonar("ok" if self.agregar_al_carrito(coincidencias[0]["id"]) else "error")
            self.after(20, self._enfocar_scan_si_corresponde)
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
            self.after(20, self._enfocar_scan_si_corresponde)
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
        self._enfocar_scan_si_corresponde()
        return "break"

    def _al_recibir_codigo_online(self, codigo: str, datos: dict | None):
        if not datos:
            self._sonar("error")
            toast(self.app, f"No se encontró: {codigo}", "error")
            self.scan_entrada.select_range(0, "end")
            self._enfocar_scan_si_corresponde()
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
            self._enfocar_scan_si_corresponde()

    def _agregar_si_creado(self, codigo: str):
        nuevo = self.app.db.buscar_por_codigo(codigo)
        if nuevo:
            self.scan_entrada.delete(0, "end")
            self.agregar_al_carrito(nuevo["id"])
        self.after(40, self._enfocar_scan_si_corresponde)

    def _abrir_buscador(self, inicial: str = ""):
        BuscarProductoDialog(self.app, self._desde_buscador, consulta_inicial=inicial)

    def _desde_buscador(self, pid: int):
        self.scan_entrada.delete(0, "end")
        self.agregar_al_carrito(pid)
        self.after(40, self._enfocar_scan_si_corresponde)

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
        if p is None or not p["disponible"]:
            self.quitar_item(pid)
            toast(self.app, f"«{item['nombre']}» ya no está disponible", "error")
            return
        item["nombre"] = p["nombre"]
        item["precio"] = p["precio"]
        item["stock"] = p["stock"]
        if delta > 0 and p["stock"] is not None and self._stock_reservado(pid) + delta > p["stock"]:
            toast(
                self.app,
                f"Stock máximo disponible para «{item['nombre']}»: {p['stock']}",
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
                    f"Stock insuficiente de «{it['nombre']}» para el combo (disp.: {p['stock']})",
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
                if p is None or not p["disponible"]:
                    self.quitar_combo(cid)
                    toast(self.app, f"«{it['nombre']}» ya no está disponible", "error")
                    return
                if p["stock"] is not None:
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
        tiene_items = bool(self.carrito or self.carrito_combos)
        if confirmar and not tiene_items:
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
        self.desc_tipo.set("%")
        self.desc_valor.delete(0, "end")
        self.cuotas.set("1")
        self.recargo_pct.delete(0, "end")
        self.pagado.delete(0, "end")
        self.nota.delete(0, "end")
        if self._legs_mixto:
            self._reset_tramos_mixto()
        self._dibujar_carrito()
        self._enfocar_scan_si_corresponde()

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
        tiene_cc = medio == MEDIO_CTA_CTE
        monto_cc = base if medio == MEDIO_CTA_CTE else 0.0
        cuotas_n = 1
        rec_pct = 0.0
        rec_monto = 0.0
        total = base
        monto_cuota = total

        if medio == "Mixto":
            pagos_payload = []
            tiene_efectivo = False
            efectivo_base = 0.0
            tiene_cc = False
            monto_cc = 0.0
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
                elif m_row == MEDIO_CTA_CTE:
                    tiene_cc = True
                    monto_cc = redondear(monto_cc + m_tot, decimales)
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
            "tiene_cc": tiene_cc,
            "monto_cc": monto_cc,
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
            self.lbl_ahorro_promos.pack(after=self.fila_sub, anchor="w", padx=12, pady=(0, 2))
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
            if m["tiene_cc"] and not self._cc_visible:
                self.cc_frame.pack(fill="x")
                self._cc_visible = True
            elif not m["tiene_cc"] and self._cc_visible:
                self.cc_frame.pack_forget()
                self._cc_visible = False
            if m["tiene_efectivo"] and not self._efectivo_visible:
                self.efectivo_frame.pack(fill="x")
                self._efectivo_visible = True
            elif not m["tiene_efectivo"] and self._efectivo_visible:
                self.pagado.delete(0, "end")
                self.efectivo_frame.pack_forget()
                self._efectivo_visible = False

        if m["tiene_cc"]:
            cid = self._cliente_seleccionado_id()
            cli = db.cliente(cid) if cid is not None else None
            if cli is None:
                self.lbl_cc_info.configure(
                    text="⚠ Creá o seleccioná un cliente para fiar esta venta.",
                    text_color=T.ESTADOS["sin"][2],
                )
            else:
                saldo = float(cli.get("saldo") or 0)
                lim = cli.get("limite")
                nuevo_saldo = redondear(saldo + m["monto_cc"], decimales)
                txt = f"Saldo actual: {formato_moneda(saldo, simbolo, decimales)}"
                if lim is None:
                    txt += f" · Sin límite · Quedará en {formato_moneda(nuevo_saldo, simbolo, decimales)}"
                    self.lbl_cc_info.configure(text=txt, text_color=T.MUTED)
                else:
                    disp = max(0.0, float(lim) - saldo)
                    txt += f" · Disp.: {formato_moneda(disp, simbolo, decimales)}"
                    if nuevo_saldo > float(lim):
                        txt += "  (⚠ supera el límite)"
                        self.lbl_cc_info.configure(text=txt, text_color=T.ESTADOS["sin"][2])
                    else:
                        self.lbl_cc_info.configure(text=txt, text_color=T.MUTED)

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
            self._enfocar_scan_si_corresponde()
            return
        self._promos_mapa = self.app.db.promos_activas_mapa()
        try:
            m = self._calcular_montos(estricto=True)
            cliente_id = self._cliente_seleccionado_id() if m["tiene_cc"] else None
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
                cliente_id=cliente_id,
            )
        except ValueError as error:
            toast(self.app, str(error), "error")
            return

        db = self.app.db
        emitir_arca = _arca_habilitado(db) and bool(self.chk_arca_cobrar.get())
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        total_txt = formato_moneda(venta["total"], simbolo, decimales)
        aviso = f"Venta #{venta['id']} cobrada: {total_txt}"
        if venta.get("cliente_nombre") and m["tiene_cc"]:
            aviso += f"  ·  Cta. Cte.: {venta['cliente_nombre']}"
        elif venta["vuelto"] > 0:
            aviso += f"  ·  Vuelto: {formato_moneda(venta['vuelto'], simbolo, decimales)}"
        elif venta["cuotas"] > 1:
            cuota_txt = formato_moneda(venta["monto_cuota"], simbolo, decimales)
            aviso += f"  ·  {venta['cuotas']}×{cuota_txt}"
        self.vaciar_carrito(confirmar=False)
        self._actualizar_btn_ultimo_ticket()
        self._refrescar_caja_y_arqueo()
        self._cargar_ventas()
        toast(self.app, aviso)

        if emitir_arca:
            EmitirARCADialog(
                self.app,
                venta["id"],
                al_emitir=lambda _v: self._al_cambiar_venta(),
            )

    # ---------- pestaña Ventas y Resumen ----------
    def _armar_ventas(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(3, weight=1)

        barra = ctk.CTkFrame(tab, fg_color="transparent")
        barra.grid(row=0, column=0, sticky="ew", padx=8, pady=(4, 8))
        self.periodo = segmented(barra, list(PERIODOS), lambda _v: self._cargar_ventas())
        self.periodo.set("Hoy")
        self.periodo.pack(side="left")

        button(barra, "Anular", self._anular_seleccionada,
               "danger", width=78).pack(side="right")
        button(barra, "↩ Devolver", self._devolver_seleccionada,
               "ghost", width=96).pack(side="right", padx=6)
        button(barra, "Ver detalle", self._ver_detalle_seleccionada,
               "ghost", width=90).pack(side="right")
        button(barra, "WhatsApp", self._whatsapp_seleccionada,
               "ghost", width=84).pack(side="right", padx=(6, 6))
        button(barra, "Ticket PDF", self._ticket_seleccionada,
               "ghost", width=86).pack(side="right")

        self.arca_ventas_box = ctk.CTkFrame(barra, fg_color="transparent")
        self.arca_ventas_box.pack(side="right", padx=(6, 6))
        self.btn_arca_ventas = button(
            self.arca_ventas_box, "⚡ ARCA", self._facturar_arca_seleccionada, "ghost", width=76
        )

        self.btn_por_dia = button(
            barra, "Por día", self._ver_resumen_diario, "ghost", width=72
        )
        self.btn_por_dia.pack(side="right", padx=(6, 0))
        button(
            barra, "Exportar",
            lambda: ExportarReportesDialog(self.app, modo_inicial="ventas"),
            "ghost", width=76,
        ).pack(side="right")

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
        if self._ultima_venta_id is None:
            self._actualizar_btn_ultimo_ticket()
        if self._ultima_venta_id is not None:
            TicketDialog(
                self.app, self._ultima_venta_id, al_cambiar=self._al_cambiar_venta
            )

    def _abrir_ultimo_whatsapp(self):
        if self._ultima_venta_id is None:
            self._actualizar_btn_ultimo_ticket()
        if self._ultima_venta_id is not None:
            WhatsAppVentaDialog(self.app, self._ultima_venta_id)

    def _abrir_ultimo_arca(self):
        if self._ultima_venta_id is None:
            self._actualizar_btn_ultimo_ticket()
        if self._ultima_venta_id is not None:
            EmitirARCADialog(
                self.app,
                self._ultima_venta_id,
                al_emitir=lambda _v: self._al_cambiar_venta(),
            )

    def _ticket_seleccionada(self):
        vid = self._venta_seleccionada_id()
        if vid is not None:
            TicketDialog(self.app, vid, al_cambiar=self._al_cambiar_venta)

    def _whatsapp_seleccionada(self):
        vid = self._venta_seleccionada_id()
        if vid is not None:
            WhatsAppVentaDialog(self.app, vid)

    def _facturar_arca_seleccionada(self):
        vid = self._venta_seleccionada_id()
        if vid is None:
            return
        EmitirARCADialog(
            self.app,
            vid,
            al_emitir=lambda _v: self._al_cambiar_venta(),
        )

    def _devolver_seleccionada(self):
        vid = self._venta_seleccionada_id()
        if vid is not None:
            DevolucionDialog(self.app, vid, al_guardar=self._al_cambiar_venta)

    def _programar_chequeo_dia(self):
        """Detecta automáticamente cuando pasa la medianoche y refresca 'Hoy'."""
        hoy = datetime.now().strftime("%Y-%m-%d")
        if hoy != self._dia_activo:
            self._dia_activo = hoy
            self._cargar_ventas()
        try:
            if self.winfo_exists():
                self._after_dia = self.after(30_000, self._programar_chequeo_dia)
        except TclError:
            pass

    def _cargar_ventas(self):
        db = self.app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        periodo_cod = PERIODOS[self.periodo.get()]
        ahora = datetime.now()
        hoy = ahora.strftime("%Y-%m-%d")
        mes = ahora.strftime("%Y-%m")
        self._dia_activo = hoy

        res = db.resumen_ventas(
            periodo=periodo_cod,
            referencia=hoy if periodo_cod == "dia" else (mes if periodo_cod == "mes" else None),
        )
        self._ultimo_resumen_mes = res if periodo_cod == "mes" else None

        if periodo_cod == "dia":
            lista = db.ventas(desde=hoy, hasta=hoy)
        elif periodo_cod == "mes":
            ultimo_dia = calendar.monthrange(ahora.year, ahora.month)[1]
            lista = db.ventas(desde=f"{mes}-01", hasta=f"{mes}-{ultimo_dia:02d}")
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
                recortar(medio, 22),
                desc,
                rec,
                formato_moneda(v["total"], simbolo, decimales),
                _estado_venta_tabla(v),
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

    def _al_cambiar_venta(self):
        self._cargar_ventas()
        self._actualizar_btn_ultimo_ticket()
        self._refrescar_caja_y_arqueo()

    def _ver_detalle_seleccionada(self):
        vid = self._venta_seleccionada_id()
        if vid is not None:
            VentaDetalleDialog(self.app, vid, self._al_cambiar_venta)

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
        if v.get("devoluciones"):
            toast(
                self.app,
                f"La venta #{vid} ya tiene devoluciones registradas; no se puede anular completa.",
                "error",
            )
            return
        aviso_fiscal = ""
        if str(v.get("arca_cae") or "").strip():
            aviso_fiscal = (
                "\n\n⚠ Atención: esta venta tiene CAE autorizado en ARCA. "
                "La anulación local reintegra stock pero NO emite Nota de Crédito en ARCA."
            )
        if not confirm(
            self, "Anular venta",
            f"¿Anular la venta #{vid}?\n"
            "Se reintegrará el stock (y si era Cuenta Corriente, se descontará del saldo del cliente)."
            f"{aviso_fiscal}",
            "Anular venta", True,
        ):
            return
        try:
            self.app.db.anular_venta(vid, motivo="Anulada desde Caja")
        except ValueError as error:
            toast(self.app, str(error), "error")
            return
        self._al_cambiar_venta()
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
        self.after(60, self._enfocar_scan_si_corresponde)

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
        self._actualizar_estado_arca()
        if self.pestanas.get() == self.COBRAR:
            avisos = self._sincronizar_carrito_con_db()
            self._cargar_clientes_combo()
            self._dibujar_carrito()
            self._actualizar_btn_espera()
            self._actualizar_btn_ultimo_ticket()
            self._actualizar_estado_caja()
            if avisos:
                toast(self.app, avisos[0], "warn")
            self._enfocar_scan_si_corresponde()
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
        avisos = self._sincronizar_carrito_con_db()
        self._cargar_clientes_combo()
        self._dibujar_carrito()
        self._actualizar_estado_arca()
        self._actualizar_btn_espera()
        self._actualizar_btn_ultimo_ticket()
        self._actualizar_estado_caja()
        self._cargar_ventas()
        if avisos:
            toast(self.app, avisos[0], "warn")
        if self.pestanas.get() == self.COBRAR and not getattr(self.app, "_navegando_teclado", False):
            self.after(120, self._enfocar_scan_si_corresponde)

    def destroy(self):
        if self._after_dia is not None:
            try:
                self.after_cancel(self._after_dia)
            except TclError:
                pass
            self._after_dia = None
        super().destroy()