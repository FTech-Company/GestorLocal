"""Historial de cambios de precio, costo, stock, venta y ajustes."""
from datetime import datetime

import customtkinter as ctk

from ui.widgets import Modal, Tabla, button, entry, label, option_menu, segmented
from utils import recortar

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

COLUMNAS = [
    ("Fecha y hora", 142),
    ("Producto", 200),
    ("Tipo", 78),
    ("Antes", 150),
    ("Después", 150),
    ("Motivo", 200),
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


class HistorialPage(ctk.CTkFrame):
    TODOS = "Todos los productos"

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._espera = None
        self._mapa_productos: dict[str, int] = {}

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        cabecera = ctk.CTkFrame(self, fg_color="transparent")
        cabecera.grid(row=0, column=0, sticky="ew")
        label(cabecera, "Historial de cambios", size=24, bold=True).pack(side="left")
        button(cabecera, "Actualizar", self.refresh, "ghost", width=110).pack(side="right")

        self.busqueda = entry(self, "Buscar por producto, valor o motivo...")
        self.busqueda.grid(row=1, column=0, sticky="ew", pady=(12, 8))
        self.busqueda.bind("<KeyRelease>", self._programar)

        filtros = ctk.CTkFrame(self, fg_color="transparent")
        filtros.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.tipo = segmented(filtros, list(FILTROS_TIPO), lambda _v: self.filtrar())
        self.tipo.set("Todos")
        self.tipo.pack(side="left")
        self.producto = option_menu(
            filtros, [self.TODOS], lambda _v: self.filtrar(), width=250
        )
        self.producto.pack(side="right")

        self.tabla = Tabla(self, COLUMNAS, alto=16)
        self.tabla.grid(row=3, column=0, sticky="nsew")

        self.info = label(self, "", size=12, muted=True)
        self.info.grid(row=4, column=0, sticky="w", pady=(8, 0))

    def _programar(self, _evento=None):
        if self._espera:
            self.after_cancel(self._espera)
        self._espera = self.after(200, self.filtrar)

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

    def destroy(self):
        if self._espera is not None:
            try:
                self.after_cancel(self._espera)
            except Exception:
                pass
            self._espera = None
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