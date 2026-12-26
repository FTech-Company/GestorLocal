"""Ventanas: edición de producto, actualización de stock y ajuste masivo de precios."""
from tkinter import TclError

import customtkinter as ctk

from ui.form import ProductForm
from ui.widgets import Modal, Tabla, button, confirm, entry, label, option_menu, toast
from utils import formato_moneda, parse_entero, parse_numero, redondear


def _recuperar_grab(win):
    if getattr(win, "_cerrado", False):
        return
    try:
        if win.winfo_exists():
            win.lift()
            win.grab_set()
    except TclError:
        pass


class ProductDialog(Modal):
    """pid=None crea un producto; 'base' precarga los campos (duplicar)."""

    def __init__(self, app, al_guardar, pid=None, base=None):
        super().__init__(app, "Editar producto" if pid else "Nuevo producto")
        self.app, self.pid, self.al_guardar = app, pid, al_guardar
        self.form = ProductForm(self, app)
        self.form.pack(padx=16, pady=(10, 4))
        self.form.grid_columnconfigure((0, 1), minsize=310)
        self.form.set_categories(app.db.categorias())
        datos = app.db.producto(pid) if pid else base
        if datos:
            self.form.set_data(datos)

        botones = ctk.CTkFrame(self, fg_color="transparent")
        botones.pack(fill="x", padx=24, pady=16)
        button(botones, "Guardar  (Enter)", self.guardar).pack(side="right")
        button(botones, "Cancelar", self.destroy, "ghost").pack(side="right", padx=10)
        for tecla in ("<Return>", "<KP_Enter>", "<Control-s>", "<Control-S>"):
            self.bind(tecla, lambda _e: self.guardar())

    def al_mostrar(self):
        if self._cerrado:
            return
        self.focus_force()
        self.form.focus_name()

    def guardar(self):
        try:
            datos = self.form.get_data()
            if self.pid:
                self.app.db.actualizar(self.pid, datos, motivo="Edición de producto")
            else:
                self.app.db.agregar(datos, motivo="Alta de producto")
        except ValueError as error:
            toast(self, str(error), "error")
            return
        self.destroy()
        toast(self.app, f"Guardado: {datos['nombre']}")
        self.al_guardar()


class StockDialog(Modal):
    def __init__(self, app, pid, al_guardar):
        super().__init__(app, "Actualizar disponibilidad")
        self.app, self.pid, self.al_guardar = app, pid, al_guardar
        self._invalido = False
        p = app.db.producto(pid)
        if p is None:
            self._invalido = True
            toast(app, "El producto ya no existe", "error")
            self.after(0, self.destroy)
            return
        label(self, p["nombre"], size=17, bold=True, wraplength=420).pack(anchor="w", padx=24, pady=(20, 8))
        label(self, "Cantidad actual en el local", muted=True).pack(anchor="w", padx=24)
        self.cantidad = entry(self, "Ej.: 24", width=420)
        self.cantidad.pack(padx=24, pady=(4, 12))
        if p["stock"] is not None:
            self.cantidad.insert(0, str(p["stock"]))
        button(self, "Guardar cantidad  (Enter)", self.guardar).pack(fill="x", padx=24)
        button(self, "Disponible, sin contar unidades",
               lambda: self._aplicar({"stock": None, "disponible": 1}, "Cambio a sin conteo"),
               "ghost").pack(fill="x", padx=24, pady=8)
        button(self, "Marcar como no disponible",
               lambda: self._aplicar({"disponible": 0}, "Marcado no disponible"),
               "ghost").pack(fill="x", padx=24, pady=(0, 20))
        self.bind("<Return>", lambda _e: self.guardar())
        self.bind("<KP_Enter>", lambda _e: self.guardar())

    def al_mostrar(self):
        if self._invalido or self._cerrado:
            return
        self.focus_force()
        self.cantidad.focus_set()
        self.cantidad.select_range(0, "end")

    def guardar(self):
        try:
            cantidad = parse_entero(self.cantidad.get())
        except ValueError:
            toast(self, "Escribí un número entero, 0 o mayor", "error")
            return
        self._aplicar({"stock": cantidad, "disponible": 1}, "Actualización de stock")

    def _aplicar(self, cambios, motivo: str = "Actualización de disponibilidad"):
        try:
            self.app.db.actualizar(self.pid, cambios, motivo=motivo)
        except ValueError as err:
            toast(self, str(err), "error")
            return
        self.destroy()
        toast(self.app, "Disponibilidad actualizada")
        self.al_guardar()


class PriceDialog(Modal):
    TODO = "Todo el catálogo"
    REDONDEOS = {"Sin redondeo": 0, "Redondear a 10": 10, "Redondear a 50": 50, "Redondear a 100": 100}

    def __init__(self, app, al_guardar):
        super().__init__(app, "Aumento o descuento de precios")
        self.app, self.al_guardar = app, al_guardar
        self.cambios, self.firma, self._pct_aplicado = [], None, 0.0

        fila = ctk.CTkFrame(self, fg_color="transparent")
        fila.pack(fill="x", padx=20, pady=(20, 10))
        self.porcentaje = entry(fila, "Ej.: +10 o -5", width=140)
        self.porcentaje.pack(side="left")
        label(fila, "%", size=15, bold=True).pack(side="left", padx=(6, 14))
        self.categoria = option_menu(fila, [self.TODO] + app.db.categorias(), width=180)
        self.categoria.pack(side="left")
        self.redondeo = option_menu(fila, list(self.REDONDEOS), width=170)
        self.redondeo.pack(side="left", padx=10)
        button(fila, "Vista previa", self.previsualizar).pack(side="left")

        self.tabla = Tabla(self, [("Producto", 300), ("Precio actual", 140), ("Precio nuevo", 140)], 10)
        self.tabla.pack(fill="both", expand=True, padx=20)
        self.resumen = label(self, "Indicá el porcentaje y mirá la vista previa antes de aplicar.", muted=True)
        self.resumen.pack(anchor="w", padx=20, pady=8)
        botones = ctk.CTkFrame(self, fg_color="transparent")
        botones.pack(fill="x", padx=20, pady=(0, 18))
        button(botones, "Aplicar cambios", self.aplicar).pack(side="right")
        button(botones, "Cancelar", self.destroy, "ghost").pack(side="right", padx=10)
        self.bind("<Return>", lambda _e: self.previsualizar())
        self.bind("<KP_Enter>", lambda _e: self.previsualizar())

    def al_mostrar(self):
        if self._cerrado:
            return
        self.focus_force()
        self.porcentaje.focus_set()

    def _firma(self):
        return self.porcentaje.get(), self.categoria.get(), self.redondeo.get()

    def previsualizar(self):
        raw = self.porcentaje.get().strip().replace("%", "").replace(" ", "")
        try:
            if not raw or any(doble in raw for doble in ("++", "--", "+-", "-+")):
                raise ValueError
            pct = parse_numero(raw)
            if pct <= -100 or pct == 0:
                raise ValueError
        except ValueError:
            toast(self, "Escribí un porcentaje válido distinto de 0 y mayor que -100", "error")
            return
        db = self.app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        multiplo = self.REDONDEOS[self.redondeo.get()]
        categoria = self.categoria.get()
        self.cambios, filas = [], []
        for p in db.productos():
            if categoria != self.TODO and p["categoria"] != categoria:
                continue
            nuevo = p["precio"] * (1 + pct / 100)
            if multiplo:
                nuevo = redondear(nuevo / multiplo, 0) * multiplo
            nuevo = redondear(nuevo, decimales)
            self.cambios.append((p["id"], nuevo))
            filas.append((p["nombre"], formato_moneda(p["precio"], simbolo, decimales),
                          formato_moneda(nuevo, simbolo, decimales)))
        self.tabla.cargar(filas)
        self.firma = self._firma()
        self._pct_aplicado = pct
        self.resumen.configure(text=f"Se van a modificar {len(filas)} productos ({pct:+g} %).")

    def aplicar(self):
        if not self.cambios or self.firma != self._firma():
            self.previsualizar()
            toast(self, "Revisá la vista previa y volvé a tocar Aplicar", "error")
            return
        ceros = sum(1 for _, nuevo in self.cambios if nuevo <= 0)
        aviso_cero = (
            f"\n\n⚠ Atención: {ceros} producto(s) quedarían con precio $ 0 por el redondeo/descuento."
            if ceros > 0 else ""
        )
        if not confirm(
            self,
            "Confirmar cambio de precios",
            f"Se cambiará el precio de {len(self.cambios)} productos.\n"
            f"Antes se guarda una copia de seguridad.{aviso_cero}",
            "Aplicar",
        ):
            _recuperar_grab(self)
            return
        self.app.db.crear_copia("antes_de_precios")
        self.app.db.aplicar_precios(
            self.cambios, motivo=f"Ajuste masivo ({self._pct_aplicado:+g} %)"
        )
        self.destroy()
        toast(self.app, f"Precios actualizados: {len(self.cambios)} productos")
        self.al_guardar()