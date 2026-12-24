"""Gestión de combos y packs con descuento de stock por componente."""
import customtkinter as ctk

from ui import theme as T
from ui.widgets import (
    Modal, Tabla, button, card, confirm, entry, label, option_menu, toast,
)
from utils import formato_moneda, parse_numero, recortar, redondear


class CombosDialog(Modal):
    """Alta, administración y envío al carrito de combos / packs."""

    def __init__(self, app, al_cambiar=None, al_agregar_carrito=None):
        super().__init__(app, "Combos y packs")
        self.app = app
        self.al_cambiar = al_cambiar
        self.al_agregar_carrito = al_agregar_carrito
        self._combos: list[dict] = []
        self._componentes: list[dict] = []
        self._prod_mapa: dict[str, dict] = {}

        label(self, "Combos y packs", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(14, 2)
        )
        label(
            self,
            "Al vender un combo se cobra su precio especial y se descuenta stock de cada producto.",
            size=12,
            muted=True,
        ).pack(anchor="w", padx=20, pady=(0, 8))

        self.tabla = Tabla(
            self,
            [
                ("Código", 80),
                ("Combo", 160),
                ("Contenido", 200),
                ("Lista", 78),
                ("Precio", 84),
                ("Ahorro", 78),
                ("Disp.", 58),
                ("Estado", 68),
            ],
            alto=6,
        )
        self.tabla.pack(fill="both", expand=True, padx=20)
        if self.al_agregar_carrito is not None:
            self.tabla.tree.bind("<Double-1>", lambda _e: self._enviar_a_caja())

        acciones = ctk.CTkFrame(self, fg_color="transparent")
        acciones.pack(fill="x", padx=20, pady=(6, 10))
        if self.al_agregar_carrito is not None:
            button(
                acciones,
                "🛒 Agregar al carrito",
                self._enviar_a_caja,
                width=164,
                height=32,
            ).pack(side="left", padx=(0, 8))
        button(
            acciones, "Activar / Pausar", self._alternar_estado, "ghost", width=132, height=32
        ).pack(side="left")
        button(
            acciones, "Eliminar", self._eliminar_seleccionado, "danger", width=98, height=32
        ).pack(side="right")

        # Formulario para nuevo combo
        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(0, 10))
        f = ctk.CTkFrame(caja, fg_color="transparent")
        f.pack(fill="x", padx=14, pady=10)

        label(f, "Nuevo combo / pack", size=13, bold=True).pack(anchor="w", pady=(0, 6))

        fila_datos = ctk.CTkFrame(f, fg_color="transparent")
        fila_datos.pack(fill="x", pady=(0, 6))
        self.inp_nombre = entry(fila_datos, "Nombre (ej.: Pack Asado)", height=32)
        self.inp_nombre.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.inp_codigo = entry(fila_datos, "Código (opc.)", width=124, height=32)
        self.inp_codigo.pack(side="left", padx=(0, 6))
        self.inp_precio = entry(fila_datos, "Precio combo", width=124, height=32)
        self.inp_precio.pack(side="left")
        self.inp_precio.bind("<KeyRelease>", lambda _e: self._actualizar_resumen())

        fila_comp = ctk.CTkFrame(f, fg_color="transparent")
        fila_comp.pack(fill="x", pady=(0, 6))

        prods = self.app.db.productos()
        for p in prods:
            etiqueta = f"{p['nombre']} ({p['codigo'] or '#' + str(p['id'])})"
            self._prod_mapa[etiqueta] = p
        opciones = list(self._prod_mapa.keys()) or ["(Sin productos)"]

        self.sel_prod = option_menu(fila_comp, opciones, lambda _v: None, width=320)
        self.sel_prod.set(opciones[0])
        self.sel_prod.pack(side="left", fill="x", expand=True, padx=(0, 6))

        label(fila_comp, "Cant.:", size=12, muted=True).pack(side="left", padx=(0, 4))
        self.inp_cant = entry(fila_comp, "1", width=56, height=32)
        self.inp_cant.insert(0, "1")
        self.inp_cant.pack(side="left", padx=(0, 6))

        btn_sumar = button(
            fila_comp, "＋ Sumar", self._sumar_componente, "ghost", width=88, height=32
        )
        btn_sumar.pack(side="left")
        if not prods:
            btn_sumar.configure(state="disabled")

        self.lista_comp = ctk.CTkScrollableFrame(f, fg_color=T.BG, height=78, corner_radius=8)
        self.lista_comp.pack(fill="x", pady=(0, 6))

        fila_guardar = ctk.CTkFrame(f, fg_color="transparent")
        fila_guardar.pack(fill="x")
        self.lbl_resumen = label(
            fila_guardar, "Agregá productos para armar el combo.", size=12, muted=True
        )
        self.lbl_resumen.pack(side="left")
        button(
            fila_guardar, "Guardar combo", self._guardar_combo, width=136, height=32
        ).pack(side="right")

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=20, pady=(0, 14))
        button(pie, "Cerrar  (Esc)", self.destroy, "ghost").pack(side="right")

        self._pintar_componentes()
        self._cargar()

    def _cargar(self):
        db = self.app.db
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        self._combos = db.combos(solo_activos=False)
        filas = []
        for c in self._combos:
            lista = sum(i["precio"] * i["cantidad"] for i in c["items"])
            ahorro = max(0.0, lista - c["precio"])
            contenido = ", ".join(f"{i['cantidad']}×{i['nombre']}" for i in c["items"]) or "Sin items"
            max_disp, _mot = db.stock_disponible_combo(c)
            disp_txt = "∞" if max_disp is None else str(max_disp)
            filas.append((
                c["codigo"] or "—",
                recortar(c["nombre"], 24),
                recortar(contenido, 32),
                formato_moneda(lista, simbolo, decimales),
                formato_moneda(c["precio"], simbolo, decimales),
                formato_moneda(ahorro, simbolo, decimales) if ahorro > 0 else "—",
                disp_txt,
                "Activo" if c["activo"] else "Pausado",
            ))
        self.tabla.cargar(filas)

    def _sumar_componente(self):
        p = self._prod_mapa.get(self.sel_prod.get())
        if p is None:
            return
        try:
            cant = int(self.inp_cant.get().strip() or "1")
        except ValueError:
            toast(self, "La cantidad debe ser un número entero", "error")
            return
        if cant < 1:
            toast(self, "La cantidad debe ser al menos 1", "error")
            return

        for comp in self._componentes:
            if comp["producto_id"] == p["id"]:
                comp["cantidad"] += cant
                break
        else:
            self._componentes.append({
                "producto_id": p["id"],
                "nombre": p["nombre"],
                "precio": p["precio"],
                "costo": p.get("costo") or 0.0,
                "cantidad": cant,
            })
        self.inp_cant.delete(0, "end")
        self.inp_cant.insert(0, "1")
        self._pintar_componentes()

    def _quitar_componente(self, pid: int):
        self._componentes = [c for c in self._componentes if c["producto_id"] != pid]
        self._pintar_componentes()

    def _pintar_componentes(self):
        for w in self.lista_comp.winfo_children():
            w.destroy()
        if not self._componentes:
            label(
                self.lista_comp,
                "Todavía no agregaste productos a este combo.",
                size=11,
                muted=True,
            ).pack(anchor="w", padx=8, pady=6)
            self._actualizar_resumen()
            return

        simbolo = self.app.db.ajuste("moneda")
        decimales = int(self.app.db.ajuste("decimales"))
        for comp in self._componentes:
            fila = ctk.CTkFrame(self.lista_comp, fg_color="transparent")
            fila.pack(fill="x", padx=6, pady=2)
            sub = formato_moneda(comp["precio"] * comp["cantidad"], simbolo, decimales)
            label(
                fila, f"{comp['cantidad']}×  {comp['nombre']}  ({sub})", size=12
            ).pack(side="left")
            button(
                fila,
                "✕",
                lambda pid=comp["producto_id"]: self._quitar_componente(pid),
                "ghost",
                width=24,
                height=24,
                font=T.font(11),
            ).pack(side="right")
        self._actualizar_resumen()

    def _actualizar_resumen(self):
        if not self._componentes:
            self.lbl_resumen.configure(
                text="Agregá productos para armar el combo.", text_color=T.MUTED
            )
            return
        simbolo = self.app.db.ajuste("moneda")
        decimales = int(self.app.db.ajuste("decimales"))
        lista = redondear(
            sum(c["precio"] * c["cantidad"] for c in self._componentes), decimales
        )
        costo = redondear(
            sum(c["costo"] * c["cantidad"] for c in self._componentes), decimales
        )
        texto = f"Lista: {formato_moneda(lista, simbolo, decimales)}"
        if costo > 0:
            texto += f"  ·  Costo est.: {formato_moneda(costo, simbolo, decimales)}"
        raw_p = self.inp_precio.get().strip()
        if raw_p:
            try:
                p_combo = redondear(parse_numero(raw_p, simbolo), decimales)
                if p_combo < lista and lista > 0:
                    ahorro = redondear(lista - p_combo, decimales)
                    pct = (ahorro / lista) * 100
                    texto += (
                        f"  ·  Ahorro: {formato_moneda(ahorro, simbolo, decimales)} "
                        f"(−{pct:.0f}%)"
                    )
            except ValueError:
                pass
        self.lbl_resumen.configure(text=texto, text_color=T.TEXT)

    def _guardar_combo(self):
        nombre = self.inp_nombre.get().strip()
        codigo = self.inp_codigo.get().strip()
        raw_precio = self.inp_precio.get().strip()
        if not raw_precio:
            toast(self, "Ingresá el precio final del combo", "error")
            return
        try:
            precio = parse_numero(raw_precio, self.app.db.ajuste("moneda"))
            self.app.db.agregar_combo(
                nombre=nombre,
                precio=precio,
                items=self._componentes,
                codigo=codigo,
            )
        except ValueError as err:
            toast(self, str(err), "error")
            return

        self.inp_nombre.delete(0, "end")
        self.inp_codigo.delete(0, "end")
        self.inp_precio.delete(0, "end")
        self._componentes.clear()
        self._pintar_componentes()
        self._cargar()
        if self.al_cambiar:
            self.al_cambiar()
        toast(self, f"Combo «{nombre}» guardado")

    def _combo_seleccionado(self) -> dict | None:
        sel = self.tabla.tree.selection()
        if not sel:
            toast(self, "Seleccioná un combo de la lista", "error")
            return None
        idx = self.tabla.tree.index(sel[0])
        if 0 <= idx < len(self._combos):
            return self._combos[idx]
        return None

    def _enviar_a_caja(self):
        if self.al_agregar_carrito is None:
            return
        c = self._combo_seleccionado()
        if c is None:
            return
        if not c["activo"]:
            toast(self, "Ese combo está pausado", "error")
            return
        if self.al_agregar_carrito(c["id"]):
            self.destroy()

    def _alternar_estado(self):
        c = self._combo_seleccionado()
        if c is None:
            return
        self.app.db.cambiar_combo_activo(c["id"], not bool(c["activo"]))
        self._cargar()
        if self.al_cambiar:
            self.al_cambiar()

    def _eliminar_seleccionado(self):
        c = self._combo_seleccionado()
        if c is None:
            return
        if not confirm(
            self,
            "Eliminar combo",
            f"¿Eliminar el combo «{c['nombre']}»?\nNo afecta a los productos individuales.",
            "Eliminar",
            True,
        ):
            self.grab_set()
            return
        self.app.db.eliminar_combo(c["id"])
        self._cargar()
        self.grab_set()
        if self.al_cambiar:
            self.al_cambiar()
        toast(self, f"Combo «{c['nombre']}» eliminado")