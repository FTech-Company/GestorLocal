"""Formulario de producto, compartido por Carga Rápida y por la edición."""
import math

import customtkinter as ctk

from ui import theme as T
from ui.widgets import entry, label, option_menu
from utils import formato_moneda, numero_a_texto, parse_entero, parse_numero, recortar, redondear


class ProductForm(ctk.CTkFrame):
    SIN_PROVEEDOR = "(Sin proveedor)"

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._recalculando = False
        self._mapa_proveedores: dict[str, int] = {}
        self.grid_columnconfigure((0, 1), weight=1, uniform="col")

        self.nombre = self._campo("Nombre", entry(self, "Ej.: Yerba mate 1 kg", height=46,
                                                  font=T.font(17)), 0, 0, span=2)
        self.precio = self._campo("Precio de venta", entry(self, "Ej.: 1500 o 1500,50"), 1, 0)
        self.costo = self._campo("Precio de costo (opcional)", entry(self, "Ej.: 900"), 1, 1)
        self.margen_pct = self._campo("Margen % (opcional: completa el precio solo)",
                                      entry(self, "Ej.: 30"), 2, 0)
        self.margen_txt = label(self, "Ganancia: —", size=13, muted=True, anchor="w")
        self._campo("Margen de ganancia", self.margen_txt, 2, 1)

        self.categoria = self._campo("Categoría (elegí o escribí una nueva)", ctk.CTkComboBox(
            self, values=[""], height=38, corner_radius=8, border_width=1,
            border_color=T.BORDER, fg_color=T.INPUT, button_color=T.BORDER,
            button_hover_color=T.ACCENT, text_color=T.TEXT, font=T.font(14)), 3, 0)
        self.stock = self._campo("Stock (vacío = no contar unidades)", entry(self, "Ej.: 12"), 3, 1)
        self.stock_min = self._campo("Stock mínimo (vacío = general)", entry(self, "Ej.: 3"), 4, 0)
        self.codigo = self._campo("Código / SKU (opcional)", entry(self, "Ej.: ALM001"), 4, 1)
        self.disponible = ctk.CTkSwitch(self, text="Disponible", font=T.font(14),
                                        text_color=T.TEXT, progress_color=T.ACCENT)
        self._campo("¿Está a la venta?", self.disponible, 5, 0)
        self.proveedor = self._campo(
            "Proveedor (opcional)",
            option_menu(self, [self.SIN_PROVEEDOR], width=240, height=38),
            5, 1,
        )
        self.nota = self._campo("Nota (opcional)", entry(self, "Ubicación, marca, observaciones..."), 6, 0, span=2)
        self._cargar_proveedores()
        self.clear()

        for campo in (self.precio, self.costo, self.margen_pct):
            campo.bind("<KeyRelease>", self._al_escribir)
            campo.bind("<FocusOut>", self._actualizar_margen)

    def _campo(self, titulo, widget, fila, columna, span=1):
        label(self, titulo, size=12, muted=True).grid(
            row=fila * 2, column=columna, columnspan=span, sticky="w", padx=8, pady=(8, 2))
        widget.grid(row=fila * 2 + 1, column=columna, columnspan=span, sticky="ew", padx=8)
        return widget

    def _cargar_proveedores(self, seleccionar_id: int | None = None):
        actual_id = seleccionar_id
        if actual_id is None and hasattr(self, "proveedor"):
            actual_id = self._mapa_proveedores.get(self.proveedor.get())
        self._mapa_proveedores = {}
        opciones = [self.SIN_PROVEEDOR]
        etq_sel = self.SIN_PROVEEDOR
        try:
            provs = self.app.db.proveedores() if hasattr(self.app.db, "proveedores") else []
        except Exception:
            provs = []
        for pr in provs:
            base = recortar(pr["nombre"], 28)
            etq = base
            if etq in self._mapa_proveedores:
                etq = f"{base} [#{pr['id']}]"
            self._mapa_proveedores[etq] = int(pr["id"])
            opciones.append(etq)
            if actual_id is not None and int(pr["id"]) == int(actual_id):
                etq_sel = etq
        self.proveedor.configure(values=opciones)
        self.proveedor.set(etq_sel)

    def set_categories(self, categorias):
        actual = self.categoria.get()
        self.categoria.configure(values=categorias or [""])
        self.categoria.set(actual)
        self._cargar_proveedores()

    @staticmethod
    def _poner(campo, texto):
        campo.delete(0, "end")
        if texto:
            campo.insert(0, texto)

    def clear(self, conservar_categoria=False):
        for campo in (self.nombre, self.precio, self.costo, self.margen_pct,
                      self.stock, self.stock_min, self.codigo, self.nota):
            self._poner(campo, "")
        if not conservar_categoria:
            self.categoria.set("")
        self.proveedor.set(self.SIN_PROVEEDOR)
        self.disponible.select()
        self._actualizar_margen()

    def set_data(self, p: dict):
        self._poner(self.nombre, p["nombre"])
        self._poner(self.precio, numero_a_texto(p["precio"]))
        self._poner(self.costo, numero_a_texto(p["costo"]) if p.get("costo") else "")
        self._poner(self.margen_pct, "")
        self.categoria.set(p["categoria"])
        self._poner(self.stock, "" if p["stock"] is None else str(p["stock"]))
        self._poner(self.stock_min, "" if p["stock_min"] is None else str(p["stock_min"]))
        self._poner(self.codigo, p["codigo"])
        self._poner(self.nota, p["nota"])
        self._cargar_proveedores(seleccionar_id=p.get("proveedor_id"))
        self.disponible.select() if p["disponible"] else self.disponible.deselect()
        self._actualizar_margen()

    def get_data(self) -> dict:
        """Valida y devuelve los datos; ante un error enfoca el campo y lanza ValueError."""
        def leer(campo, nombre, conversor, obligatorio=False):
            texto = campo.get().strip()
            try:
                if not texto:
                    if obligatorio:
                        raise ValueError("es obligatorio")
                    return None
                valor = conversor(texto)
                if isinstance(valor, (int, float)) and not isinstance(valor, bool):
                    if not math.isfinite(valor):
                        raise ValueError("debe ser un número válido")
                    if valor < 0:
                        raise ValueError("no puede ser negativo")
                return valor
            except ValueError as error:
                campo.focus_set()
                raise ValueError(f"{nombre}: {error}") from None

        simbolo = self.app.db.ajuste("moneda")
        return {
            "nombre": leer(self.nombre, "Nombre", str, True),
            "precio": leer(self.precio, "Precio", lambda t: parse_numero(t, simbolo), True),
            "costo": leer(self.costo, "Costo", lambda t: parse_numero(t, simbolo)) or 0,
            "categoria": self.categoria.get().strip(),
            "stock": leer(self.stock, "Stock", parse_entero),
            "stock_min": leer(self.stock_min, "Stock mínimo", parse_entero),
            "codigo": self.codigo.get().strip(),
            "nota": self.nota.get().strip(),
            "disponible": self.disponible.get(),
            "proveedor_id": self._mapa_proveedores.get(self.proveedor.get()),
        }

    def focus_name(self):
        self.nombre.focus_set()

    # ---------- margen en vivo ----------
    def _al_escribir(self, event=None):
        """Si el user toca el %, recalcula precio; si toca precio/costo, solo muestra."""
        if self._recalculando:
            return
        if event is not None and event.widget in (
            self.margen_pct,
            getattr(self.margen_pct, "_entry", None),
        ):
            self._calcular_precio_desde_margen()
        else:
            self._actualizar_margen()

    def _parsear(self, campo) -> float | None:
        texto = campo.get().strip()
        if not texto:
            return None
        try:
            valor = parse_numero(texto, self.app.db.ajuste("moneda"))
            return valor if math.isfinite(valor) else None
        except ValueError:
            return None

    def _actualizar_margen(self, _event=None):
        simbolo = self.app.db.ajuste("moneda")
        decimales = int(self.app.db.ajuste("decimales"))
        precio = self._parsear(self.precio)
        costo = self._parsear(self.costo)
        if precio is None or not costo or costo <= 0:
            self.margen_txt.configure(text="Ganancia: —", text_color=T.MUTED)
            return
        ganancia = precio - costo
        margen = (ganancia / costo) * 100
        color = T.ESTADOS["sin"][2] if ganancia < 0 else T.TEXT
        self.margen_txt.configure(
            text=f"{formato_moneda(ganancia, simbolo, decimales)}  ({margen:+.1f} % sobre costo)",
            text_color=color,
        )

    def _calcular_precio_desde_margen(self):
        """El user escribió el %: calculo precio de venta a partir del costo."""
        porcentaje = self._parsear(self.margen_pct)
        costo = self._parsear(self.costo)
        if porcentaje is None or not costo or costo <= 0:
            self._actualizar_margen()
            return
        nuevo = redondear(costo * (1 + porcentaje / 100), int(self.app.db.ajuste("decimales")))
        self._recalculando = True
        self._poner(self.precio, numero_a_texto(nuevo))
        self._recalculando = False
        self._actualizar_margen()