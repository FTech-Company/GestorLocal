"""Gestión de promociones (N×M) y precios/descuentos por cantidad."""
import customtkinter as ctk

from database import calcular_linea_promo, etiqueta_promo
from ui import theme as T
from ui.widgets import (
    Modal, Tabla, button, card, confirm, entry, label, option_menu, segmented, toast,
)
from utils import formato_moneda, parse_entero, parse_numero, recortar

TIPOS_UI = {
    "N×M (2×1, 3×2)": "nxm",
    "Precio × cant.": "precio_cantidad",
    "% × cant.": "descuento_cantidad",
}


class PromosDialog(Modal):
    """Alta, activación/pausa y baja de promos por producto."""

    def __init__(self, app, al_cambiar=None, producto_id: int | None = None):
        super().__init__(app, "Promos y precio por cantidad")
        self.app = app
        self.al_cambiar = al_cambiar
        self._filtro_pid = producto_id
        self._productos_mapa: dict[str, int] = {}
        self._productos_obj: dict[int, dict] = {}
        self._filas_promos: list[dict] = []

        cabecera = ctk.CTkFrame(self, fg_color="transparent")
        cabecera.pack(fill="x", padx=20, pady=(16, 6))
        self.lbl_titulo = label(cabecera, "Promos y precio por cantidad", size=18, bold=True)
        self.lbl_titulo.pack(side="left")

        if producto_id is not None:
            self.ver_todas = ctk.CTkCheckBox(
                cabecera, text="Mostrar todos los productos",
                font=T.font(12), text_color=T.TEXT, fg_color=T.ACCENT,
                command=self._cargar_tabla,
            )
            self.ver_todas.pack(side="right")
        else:
            self.ver_todas = None

        # Formulario de alta
        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(4, 10))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=14, pady=12)

        fila1 = ctk.CTkFrame(cuerpo, fg_color="transparent")
        fila1.pack(fill="x", pady=(0, 8))
        label(fila1, "Producto:", size=12, muted=True).pack(side="left", padx=(0, 6))
        self.sel_prod = option_menu(
            fila1, ["—"], lambda _v: self._al_cambiar_producto(), width=290
        )
        self.sel_prod.pack(side="left", padx=(0, 12))
        label(fila1, "Nombre (opcional):", size=12, muted=True).pack(side="left", padx=(0, 6))
        self.nombre = entry(fila1, "Ej.: Mayorista, Findes…", width=180, height=32)
        self.nombre.pack(side="left", fill="x", expand=True)

        fila2 = ctk.CTkFrame(cuerpo, fg_color="transparent")
        fila2.pack(fill="x", pady=(0, 6))
        self.tipo = segmented(
            fila2, list(TIPOS_UI), lambda _v: self._cambiar_tipo(), width=340
        )
        self.tipo.set("N×M (2×1, 3×2)")
        self.tipo.pack(side="left", padx=(0, 14))

        self.campos_frame = ctk.CTkFrame(fila2, fg_color="transparent")
        self.campos_frame.pack(side="left", fill="x", expand=True)

        self.lbl_a = label(self.campos_frame, "Lleva:", size=12, muted=True)
        self.lbl_a.pack(side="left", padx=(0, 4))
        self.campo_a = entry(self.campos_frame, "3", width=62, height=32)
        self.campo_a.pack(side="left", padx=(0, 10))
        self.lbl_b = label(self.campos_frame, "Paga:", size=12, muted=True)
        self.lbl_b.pack(side="left", padx=(0, 4))
        self.campo_b = entry(self.campos_frame, "2", width=84, height=32)
        self.campo_b.pack(side="left", padx=(0, 10))
        button(fila2, "＋ Agregar promo", self._agregar, height=32, width=142).pack(side="right")

        for campo in (self.campo_a, self.campo_b, self.nombre):
            campo.bind("<KeyRelease>", lambda _e: self._actualizar_ejemplo())
            campo.bind("<Return>", lambda _e: self._agregar())

        self.lbl_ejemplo = label(cuerpo, "", size=12, muted=True)
        self.lbl_ejemplo.pack(anchor="w", pady=(2, 0))

        # Tabla de promos existentes
        self.tabla = Tabla(
            self,
            [("Producto", 230), ("Regla", 150), ("Nombre", 150), ("Estado", 84)],
            9,
        )
        self.tabla.pack(fill="both", expand=True, padx=20)

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(10, 16))
        button(pie, "Activar / Pausar", self._alternar_activa, "ghost", width=136).pack(side="left")
        button(pie, "Eliminar promo", self._eliminar, "danger", width=128).pack(side="left", padx=8)
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")

        self._cargar_productos(producto_id)
        self._actualizar_titulo()
        self._cambiar_tipo()
        self._cargar_tabla()

    def _cargar_productos(self, preselect_pid: int | None):
        self._productos_mapa.clear()
        self._productos_obj.clear()
        opciones = []
        preseleccion = None
        for p in self.app.db.productos():
            etiqueta = recortar(p["nombre"], 28)
            if p["codigo"]:
                etiqueta = f"{etiqueta} [{recortar(p['codigo'], 10)}]"
            if etiqueta in self._productos_mapa:
                etiqueta = f"{etiqueta} #{p['id']}"
            self._productos_mapa[etiqueta] = p["id"]
            self._productos_obj[p["id"]] = p
            opciones.append(etiqueta)
            if p["id"] == preselect_pid:
                preseleccion = etiqueta
        if not opciones:
            opciones = ["(Sin productos)"]
        self.sel_prod.configure(values=opciones)
        self.sel_prod.set(preseleccion or opciones[0])

    def _pid_seleccionado(self) -> int | None:
        return self._productos_mapa.get(self.sel_prod.get())

    def _actualizar_titulo(self):
        if self._filtro_pid is not None:
            p = self._productos_obj.get(self._filtro_pid) or self.app.db.producto(self._filtro_pid)
            if p:
                self.lbl_titulo.configure(text=f"Promos — {recortar(p['nombre'], 38)}")
                return
        self.lbl_titulo.configure(text="Promos y precio por cantidad")

    def _al_cambiar_producto(self):
        if self._filtro_pid is not None or (self.ver_todas is not None and not self.ver_todas.get()):
            self._filtro_pid = self._pid_seleccionado()
            self._actualizar_titulo()
            self._cargar_tabla()
        self._actualizar_ejemplo()

    def _cambiar_tipo(self):
        cod = TIPOS_UI[self.tipo.get()]
        self.campo_a.delete(0, "end")
        self.campo_b.delete(0, "end")
        if cod == "nxm":
            self.lbl_a.configure(text="Lleva:")
            self.lbl_b.configure(text="Paga:")
            self.campo_a.configure(placeholder_text="3")
            self.campo_b.configure(placeholder_text="2")
        elif cod == "precio_cantidad":
            self.lbl_a.configure(text="Desde u.:")
            self.lbl_b.configure(text="Precio u.:")
            self.campo_a.configure(placeholder_text="6")
            self.campo_b.configure(placeholder_text="900")
        else:
            self.lbl_a.configure(text="Desde u.:")
            self.lbl_b.configure(text="Dto. %:")
            self.campo_a.configure(placeholder_text="3")
            self.campo_b.configure(placeholder_text="15")
        self._actualizar_ejemplo()

    def _armar_datos_form(self) -> dict:
        cod = TIPOS_UI[self.tipo.get()]
        simbolo = self.app.db.ajuste("moneda")
        try:
            c_min = parse_entero(self.campo_a.get().strip())
        except ValueError:
            raise ValueError("La cantidad debe ser un número entero (ej.: 2, 3, 6)") from None
        datos = {
            "nombre": self.nombre.get().strip(),
            "tipo": cod,
            "cantidad_min": c_min,
            "activa": 1,
        }
        if cod == "nxm":
            try:
                datos["cantidad_paga"] = parse_entero(self.campo_b.get().strip())
            except ValueError:
                raise ValueError("En 'Paga' escribí un número entero (ej.: 1 o 2)") from None
        elif cod == "precio_cantidad":
            try:
                datos["precio_especial"] = parse_numero(self.campo_b.get().strip(), simbolo)
            except ValueError:
                raise ValueError("Escribí un precio especial válido") from None
        else:
            try:
                datos["descuento_pct"] = parse_numero(
                    self.campo_b.get().replace("%", "").strip(), simbolo
                )
            except ValueError:
                raise ValueError("Escribí un porcentaje válido") from None
        return datos

    def _actualizar_ejemplo(self):
        pid = self._pid_seleccionado()
        p = self._productos_obj.get(pid) if pid is not None else None
        if not p:
            self.lbl_ejemplo.configure(text="Creá un producto primero para cargar promos.")
            return
        try:
            datos = self._armar_datos_form()
            d_val = self.app.db._validar_promo(datos)
        except ValueError:
            self.lbl_ejemplo.configure(
                text="Completá los valores para ver cuánto ahorraría el cliente.",
                text_color=T.MUTED,
            )
            return
        db = self.app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        cant = d_val["cantidad_min"]
        res = calcular_linea_promo(p["precio"], cant, [d_val], decimales, simbolo)
        base_txt = formato_moneda(res["subtotal_base"], simbolo, decimales)
        final_txt = formato_moneda(res["subtotal_final"], simbolo, decimales)
        ahorro_txt = formato_moneda(res["descuento_promo"], simbolo, decimales)
        if res["descuento_promo"] > 0:
            self.lbl_ejemplo.configure(
                text=f"Ejemplo: llevando {cant} u. → {final_txt} en vez de {base_txt} "
                     f"(ahorro {ahorro_txt}).",
                text_color=T.ESTADOS["ok"][2],
            )
        else:
            self.lbl_ejemplo.configure(
                text=f"Aviso: con precio actual ({formato_moneda(p['precio'], simbolo, decimales)}) "
                     "esta regla no genera ahorro.",
                text_color=T.ESTADOS["bajo"][2],
            )

    def _agregar(self):
        pid = self._pid_seleccionado()
        if pid is None:
            toast(self, "Elegí un producto válido", "error")
            return
        try:
            datos = self._armar_datos_form()
            self.app.db.agregar_promo(pid, datos)
        except ValueError as error:
            toast(self, str(error), "error")
            return
        self.nombre.delete(0, "end")
        self.campo_a.delete(0, "end")
        self.campo_b.delete(0, "end")
        self._cargar_tabla()
        self._actualizar_ejemplo()
        toast(self, "Promo guardada")
        if self.al_cambiar:
            self.al_cambiar()

    def _cargar_tabla(self):
        db = self.app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        filtrar_pid = self._filtro_pid
        if self.ver_todas is not None and self.ver_todas.get():
            filtrar_pid = None
        self._filas_promos = db.promos(producto_id=filtrar_pid)
        filas = [
            (
                pr["producto_nombre"],
                etiqueta_promo(pr, simbolo, decimales),
                pr["nombre"] or "—",
                "Activa" if pr["activa"] else "Pausada",
            )
            for pr in self._filas_promos
        ]
        self.tabla.cargar(filas)

    def _promo_seleccionada(self) -> dict | None:
        sel = self.tabla.tree.selection()
        if not sel:
            toast(self, "Seleccioná una promo de la lista", "error")
            return None
        idx = self.tabla.tree.index(sel[0])
        if 0 <= idx < len(self._filas_promos):
            return self._filas_promos[idx]
        return None

    def _alternar_activa(self):
        pr = self._promo_seleccionada()
        if not pr:
            return
        nueva = not bool(pr["activa"])
        self.app.db.cambiar_promo_activa(pr["id"], nueva)
        self._cargar_tabla()
        toast(self, "Promo activada" if nueva else "Promo pausada")
        if self.al_cambiar:
            self.al_cambiar()

    def _eliminar(self):
        pr = self._promo_seleccionada()
        if not pr:
            return
        if not confirm(
            self,
            "Eliminar promo",
            f"¿Eliminar la promo de «{pr['producto_nombre']}»?",
            "Eliminar",
            True,
        ):
            self.grab_set()
            return
        self.grab_set()
        self.app.db.eliminar_promo(pr["id"])
        self._cargar_tabla()
        toast(self, "Promo eliminada")
        if self.al_cambiar:
            self.al_cambiar()