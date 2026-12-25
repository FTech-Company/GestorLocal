"""Catálogo: búsqueda, escaneo de códigos/QR, filtros, promos y controles rápidos."""
import customtkinter as ctk

from database import estado, normalizar_codigo
from ui import theme as T
from ui.dialogs import PriceDialog, ProductDialog
from ui.historial import HistorialDialog
from ui.impresion import EtiquetasDialog
from ui.promos import PromosDialog
from ui.widgets import (Badge, button, confirm, entry, label, option_menu, segmented, toast)
from utils import formato_moneda, normalizar, recortar

try:
    from codigo_online import buscar_codigo_async
except Exception:
    buscar_codigo_async = None

POR_PAGINA = 20

# (título, ancho mínimo, peso)
COLUMNAS = [("Código", 72, 0), ("Nombre", 150, 1), ("Categoría", 84, 0),
            ("Precio", 84, 0), ("Costo", 80, 0), ("Margen", 66, 0),
            ("Stock", 104, 0), ("Estado", 98, 0), ("Venta", 48, 0), ("Acciones", 156, 0)]

FILTROS = {"Todos": None, "Disponibles": "ok", "Stock bajo": "bajo", "Sin stock": "sin"}
ORDENES = {
    "Nombre (A-Z)": (lambda p: normalizar(p["nombre"]), False),
    "Menor precio": (lambda p: p["precio"], False),
    "Mayor precio": (lambda p: p["precio"], True),
    "Menor stock": (lambda p: (p["stock"] is None, p["stock"] or 0), False),
    "Mayor stock": (lambda p: -1 if p["stock"] is None else p["stock"], True),
}


def configurar_columnas(marco):
    for n, (_, ancho, peso) in enumerate(COLUMNAS):
        marco.grid_columnconfigure(n, minsize=ancho, weight=peso)


class Fila(ctk.CTkFrame):
    def __init__(self, master, pagina):
        super().__init__(master, fg_color=T.CARD, corner_radius=8, height=48)
        self.pagina, self.pid, self._resaltada = pagina, None, False
        configurar_columnas(self)
        self.codigo = label(self, size=12, muted=True, width=62)
        self.nombre = label(self, size=14, width=146)
        self.categoria = label(self, size=12, muted=True, width=80)
        self.precio = label(self, size=14, bold=True, width=80)
        self.costo = label(self, size=12, muted=True, width=76)
        self.margen = label(self, size=12, width=62)
        for n, widget in enumerate((self.codigo, self.nombre, self.categoria,
                                    self.precio, self.costo, self.margen)):
            widget.grid(row=0, column=n, sticky="w", padx=(10 if n == 0 else 0, 0), pady=9)

        stock = ctk.CTkFrame(self, fg_color="transparent")
        stock.grid(row=0, column=6)
        self.menos = self._mini(stock, "−", lambda: pagina.sumar(self, -1))
        self.menos.pack(side="left")
        self.cantidad = label(stock, size=14, bold=True, width=42, anchor="center")
        self.cantidad.pack(side="left")
        self._mini(stock, "+", lambda: pagina.sumar(self, 1)).pack(side="left")

        self.badge = Badge(self)
        self.badge.grid(row=0, column=7)
        self.switch = ctk.CTkSwitch(self, text="", width=40, progress_color="#22C55E",
                                    command=lambda: pagina.alternar(self))
        self.switch.grid(row=0, column=8)

        acciones = ctk.CTkFrame(self, fg_color="transparent")
        acciones.grid(row=0, column=9, padx=(0, 6))
        self._mini(acciones, "🕒", lambda: pagina.historial(self.pid), ancho=26).pack(side="left", padx=1)
        self._mini(acciones, "🏷", lambda: pagina.promos(self.pid), ancho=26).pack(side="left", padx=1)
        self._mini(acciones, "✏", lambda: pagina.editar(self.pid), ancho=26).pack(side="left", padx=1)
        self._mini(acciones, "+", lambda: pagina.duplicar(self.pid), ancho=26).pack(side="left", padx=1)
        self._mini(acciones, "🗑", lambda: pagina.eliminar(self.pid), ancho=26).pack(side="left", padx=1)

    @staticmethod
    def _mini(master, texto, comando, ancho=28):
        return button(master, texto, comando, "ghost", width=ancho, height=28, font=T.font(13))

    def mostrar(
        self,
        p: dict,
        umbral: int,
        simbolo: str,
        decimales: int,
        resaltada: bool = False,
        tiene_promo: bool = False,
        es_dueno: bool = True,
    ):
        self.pid = p["id"]
        self.codigo.configure(text=recortar(p["codigo"], 9))
        nombre_txt = recortar(p["nombre"], 26 if tiene_promo else 30)
        if tiene_promo:
            nombre_txt = f"{nombre_txt}  🏷"
        self.nombre.configure(text=nombre_txt)
        self.categoria.configure(text=recortar(p["categoria"], 11))
        self.precio.configure(text=formato_moneda(p["precio"], simbolo, decimales))
        if not es_dueno:
            self.costo.configure(text="🔒")
            self.margen.configure(text="🔒", text_color=T.MUTED)
        else:
            costo = p.get("costo") or 0
            self.costo.configure(text=formato_moneda(costo, simbolo, decimales) if costo else "—")
            if not costo:
                self.margen.configure(text="—", text_color=T.MUTED)
            else:
                ganancia = p["precio"] - costo
                pct = (ganancia / costo) * 100
                color = T.ESTADOS["sin"][2] if ganancia < 0 else T.TEXT
                self.margen.configure(text=f"{pct:+.0f}%", text_color=color)
        self.cantidad.configure(text="—" if p["stock"] is None else str(p["stock"]))
        self.menos.configure(state="disabled" if not p["stock"] else "normal")
        situacion = estado(p, umbral)
        self.badge.set(situacion)
        self.switch.select() if situacion != "sin" else self.switch.deselect()
        if resaltada != self._resaltada:
            self._resaltada = resaltada
            if resaltada:
                self.configure(border_width=2, border_color=T.ACCENT)
            else:
                self.configure(border_width=0)


class ProductosPage(ctk.CTkFrame):
    TODAS = "Todas las categorías"

    def nuevo(self):
        self.app.con_dueno(
            "crear un producto",
            lambda: ProductDialog(self.app, self.refresh),
        )

    def editar_id(self, pid):
        self.editar(pid)

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app, self.pagina_actual, self.resultado, self._espera = app, 0, [], None
        self._resaltado_pid = None
        self._pids_con_promo: set[int] = set()
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        cabecera = ctk.CTkFrame(self, fg_color="transparent")
        cabecera.grid(row=0, column=0, sticky="ew")
        label(cabecera, "Productos y precios", size=24, bold=True).pack(side="left")
        button(cabecera, "＋ Nuevo producto",
               lambda: app.con_dueno("crear un producto", lambda: ProductDialog(app, self.refresh))).pack(side="right")
        button(cabecera, "Ajustar precios %",
               lambda: app.con_dueno("ajustar precios", lambda: PriceDialog(app, self.refresh)), "ghost").pack(side="right", padx=10)
        button(cabecera, "🏷 Promos",
               lambda: app.con_dueno("gestionar promos", lambda: PromosDialog(app, al_cambiar=self.refresh)), "ghost", width=110).pack(side="right")

        self.busqueda = entry(self, "Buscar o escanear código/QR, nombre o categoría  (Ctrl+F)")
        self.busqueda.grid(row=1, column=0, sticky="ew", pady=(12, 8))
        self.busqueda.bind("<KeyRelease>", self._programar)
        self.busqueda.bind("<Return>", self._al_escanear)
        self.busqueda.bind("<KP_Enter>", self._al_escanear)

        filtros = ctk.CTkFrame(self, fg_color="transparent")
        filtros.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.filtro = segmented(filtros, list(FILTROS), lambda _v: self.filtrar())
        self.filtro.set("Todos")
        self.filtro.pack(side="left")
        self.orden = option_menu(filtros, list(ORDENES), lambda _v: self.filtrar(), width=150)
        self.orden.pack(side="right")
        self.categoria = option_menu(filtros, [self.TODAS], lambda _v: self.filtrar(), width=190)
        self.categoria.pack(side="right", padx=10)

        titulos = ctk.CTkFrame(self, fg_color="transparent")
        titulos.grid(row=3, column=0, sticky="ew", padx=(6, 24))
        configurar_columnas(titulos)
        for n, (titulo, ancho, _) in enumerate(COLUMNAS):
            centrado = n >= 4
            label(titulos, titulo, size=12, muted=True, width=ancho - 8,
                  anchor="center" if centrado else "w").grid(
                row=0, column=n, sticky="" if centrado else "w", padx=(10 if n == 0 else 0, 0))

        self.lista = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.lista.grid(row=4, column=0, sticky="nsew")
        self.lista.grid_columnconfigure(0, weight=1)
        self.filas = []
        self.vacio = label(self.lista, "No hay productos con ese criterio.", muted=True, anchor="center")

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.grid(row=5, column=0, sticky="ew", pady=(8, 0))
        self.anterior = button(pie, "‹ Anterior", lambda: self._paginar(-1), "ghost", width=100)
        self.anterior.pack(side="left")
        self.siguiente = button(pie, "Siguiente ›", lambda: self._paginar(1), "ghost", width=100)
        self.siguiente.pack(side="right")
        self.info = label(pie, muted=True, anchor="center")
        self.info.pack(side="left", expand=True, fill="x")

    def refresh(self):
        """Relee categorías, promos activas y datos, conservando la página."""
        categorias = [self.TODAS] + self.app.db.categorias()
        self.categoria.configure(values=categorias)
        if self.categoria.get() not in categorias:
            self.categoria.set(self.TODAS)
        self._pids_con_promo = set(self.app.db.promos_activas_mapa().keys())
        self.filtrar(volver_al_inicio=False)

    def _programar(self, evento=None):
        if evento is not None and evento.keysym in ("Return", "KP_Enter"):
            return
        self._resaltado_pid = None
        if self._espera:
            self.after_cancel(self._espera)
        self._espera = self.after(200, self.filtrar)

    def _reenfocar_busqueda(self):
        if not self.winfo_exists() or not self.busqueda.winfo_exists():
            return
        self.busqueda.focus_set()
        self.busqueda.select_range(0, "end")
        self.busqueda.icursor("end")

    def _abrir_nuevo_con_datos(self, codigo: str, nombre: str = "", categoria: str = ""):
        base = {
            "codigo": codigo,
            "nombre": nombre,
            "categoria": categoria,
            "precio": 0,
            "costo": 0,
            "stock": None,
            "stock_min": None,
            "disponible": 1,
            "nota": "",
        }
        self.app.con_dueno(
            "crear un producto",
            lambda: ProductDialog(self.app, lambda: self._despues_de_crear(codigo), base=base),
        )

    def _preguntar_crear(self, codigo: str, datos_online: dict | None = None):
        if not self.winfo_exists():
            return
        if datos_online:
            nom = datos_online.get("nombre", "")
            cat = datos_online.get("categoria", "")
            extra = f"\nCategoría sugerida: {cat}" if cat else ""
            if confirm(
                self.app,
                "Producto encontrado en internet",
                f"No estaba en tu catálogo, pero se encontró:\n\n"
                f"Código: {codigo}\n"
                f"Nombre: {nom}{extra}\n\n"
                "¿Querés crearlo con estos datos? (solo falta precio y stock)",
                "Crear producto",
            ):
                self._abrir_nuevo_con_datos(codigo, nom, cat)
                return
        elif confirm(
            self.app,
            "Código no encontrado",
            f"No existe ningún producto con el código:\n«{codigo}»\n\n"
            "¿Querés crear un producto nuevo con este código precargado?",
            "Nuevo producto",
        ):
            self._abrir_nuevo_con_datos(codigo)
            return
        self.after(20, self._reenfocar_busqueda)

    def _al_escanear(self, _evento=None):
        """Resuelve Enter de un lector USB HID o búsqueda manual."""
        if self._espera:
            self.after_cancel(self._espera)
            self._espera = None
        crudo = self.busqueda.get()
        codigo = normalizar_codigo(crudo)
        if crudo != codigo:
            self.busqueda.delete(0, "end")
            self.busqueda.insert(0, codigo)
        if not codigo:
            self._resaltado_pid = None
            self.filtrar()
            return "break"

        encontrado = self.app.db.buscar_por_codigo(codigo)
        if encontrado is not None:
            self.filtro.set("Todos")
            self.categoria.set(self.TODAS)
            self._resaltado_pid = encontrado["id"]
            self.filtrar(volver_al_inicio=True)
            ids = [p["id"] for p in self.resultado]
            if encontrado["id"] not in ids:
                self.resultado = [encontrado]
                self.pagina_actual = 0
                self._dibujar()
            else:
                idx = ids.index(encontrado["id"])
                self.pagina_actual = idx // POR_PAGINA
                self._dibujar()
                vis_idx = idx % POR_PAGINA
                total_vis = min(POR_PAGINA, len(self.resultado) - self.pagina_actual * POR_PAGINA)
                if total_vis > 0 and hasattr(self.lista, "_parent_canvas"):
                    try:
                        self.lista.update_idletasks()
                        self.lista._parent_canvas.yview_moveto(vis_idx / total_vis)
                    except Exception:
                        pass
            toast(self.app, f"Encontrado: {encontrado['nombre']}")
            self.after(20, self._reenfocar_busqueda)
            return "break"

        self._resaltado_pid = None
        self.filtrar(volver_al_inicio=True)
        if not self.resultado:
            if buscar_codigo_async is not None and codigo.isdigit() and len(codigo) >= 8:
                toast(self.app, "No está en el catálogo. Buscando en internet...")
                buscar_codigo_async(
                    self,
                    codigo,
                    lambda datos: self._preguntar_crear(codigo, datos),
                )
                return "break"
            self._preguntar_crear(codigo, None)
            return "break"
        self.after(20, self._reenfocar_busqueda)
        return "break"

    def _despues_de_crear(self, codigo: str):
        nuevo = self.app.db.buscar_por_codigo(codigo)
        self._resaltado_pid = nuevo["id"] if nuevo else None
        self.refresh()
        self.after(50, self._reenfocar_busqueda)

    def filtrar(self, volver_al_inicio=True):
        self._espera = None
        if not self.winfo_exists():
            return
        umbral = self.app.db.umbral
        texto = normalizar(self.busqueda.get())
        buscado = FILTROS[self.filtro.get()]
        categoria = self.categoria.get()
        lista = [
            p for p in self.app.db.productos()
            if (not buscado or estado(p, umbral) == buscado)
            and (categoria == self.TODAS or p["categoria"] == categoria)
            and all(t in normalizar(f"{p['nombre']} {p['codigo']} {p['categoria']}") for t in texto.split())
        ]
        clave, inverso = ORDENES[self.orden.get()]
        self.resultado = sorted(lista, key=clave, reverse=inverso)
        if volver_al_inicio:
            self.pagina_actual = 0
        self._dibujar()

    def _paginar(self, paso):
        self.pagina_actual += paso
        self._dibujar()
        self.lista._parent_canvas.yview_moveto(0)

    def _dibujar(self):
        total = len(self.resultado)
        paginas = max(1, -(-total // POR_PAGINA))
        self.pagina_actual = min(max(self.pagina_actual, 0), paginas - 1)
        inicio = self.pagina_actual * POR_PAGINA
        visibles = self.resultado[inicio:inicio + POR_PAGINA]
        datos = self._formato()
        es_dueno = self.app.es_dueno() if hasattr(self.app, "es_dueno") else True
        while len(self.filas) < len(visibles):
            self.filas.append(Fila(self.lista, self))
        for n, fila in enumerate(self.filas):
            if n < len(visibles):
                item = visibles[n]
                fila.mostrar(
                    item, *datos,
                    resaltada=(item["id"] == self._resaltado_pid),
                    tiene_promo=(item["id"] in self._pids_con_promo),
                    es_dueno=es_dueno,
                )
                fila.grid(row=n, column=0, sticky="ew", pady=3, padx=(0, 4))
            else:
                fila.grid_forget()
        if visibles:
            self.vacio.grid_forget()
        else:
            self.vacio.grid(row=0, column=0, pady=40)
        self.info.configure(text=f"Página {self.pagina_actual + 1} de {paginas}  ({total} productos)")
        self.anterior.configure(state="normal" if self.pagina_actual else "disabled")
        self.siguiente.configure(state="normal" if self.pagina_actual < paginas - 1 else "disabled")

    def _formato(self):
        db = self.app.db
        return db.umbral, db.ajuste("moneda"), int(db.ajuste("decimales"))

    def _actualizar_fila(self, fila):
        p = self.app.db.producto(fila.pid)
        if p:
            es_dueno = self.app.es_dueno() if hasattr(self.app, "es_dueno") else True
            fila.mostrar(
                p, *self._formato(),
                resaltada=(p["id"] == self._resaltado_pid),
                tiene_promo=(p["id"] in self._pids_con_promo),
                es_dueno=es_dueno,
            )

    def sumar(self, fila, delta):
        self.app.con_dueno(
            "modificar el stock",
            lambda: self._aplicar_stock(fila, delta),
        )

    def _aplicar_stock(self, fila, delta):
        res = self.app.db.cambiar_stock(fila.pid, delta, motivo=f"Botón rápido ({delta:+d})")
        if res is False:
            return
        self._actualizar_fila(fila)

    def alternar(self, fila):
        nuevo = bool(fila.switch.get())
        if not self.app.es_dueno():
            self._actualizar_fila(fila)
            self.app.con_dueno(
                "cambiar la disponibilidad",
                lambda: self._aplicar_disponible(fila, nuevo),
            )
            return
        self._aplicar_disponible(fila, nuevo)

    def _aplicar_disponible(self, fila, nuevo: bool):
        if self.app.db.cambiar_disponible(
            fila.pid, nuevo, motivo="Switch de venta"
        ):
            toast(self.app, "Disponible sin contar unidades (usá + para volver a contar)")
        self._actualizar_fila(fila)

    def historial(self, pid):
        p = self.app.db.producto(pid)
        if p:
            HistorialDialog(self.app, pid, p["nombre"])

    def promos(self, pid):
        self.app.con_dueno(
            "gestionar promos",
            lambda: PromosDialog(self.app, al_cambiar=self.refresh, producto_id=pid),
        )

    def editar(self, pid):
        self.app.con_dueno(
            "editar un producto",
            lambda: ProductDialog(self.app, self.refresh, pid=pid),
        )

    def duplicar(self, pid):
        self.app.con_dueno("duplicar un producto", lambda: self._ejecutar_duplicar(pid))

    def _ejecutar_duplicar(self, pid):
        base = self.app.db.producto(pid)
        if not base:
            toast(self.app, "El producto ya no existe", "error")
            self.refresh()
            return
        base.update(nombre=f"{base['nombre']} (copia)", codigo="")
        ProductDialog(self.app, self.refresh, base=base)

    def destroy(self):
        if self._espera is not None:
            try:
                self.after_cancel(self._espera)
            except Exception:
                pass
            self._espera = None
        super().destroy()

    def eliminar(self, pid):
        self.app.con_dueno("eliminar un producto", lambda: self._ejecutar_eliminar(pid))

    def _ejecutar_eliminar(self, pid):
        p = self.app.db.producto(pid)
        if p and confirm(self.app, "Eliminar producto",
                         f"¿Eliminar «{p['nombre']}»? No se puede deshacer.", "Eliminar", True):
            self.app.db.eliminar(pid, motivo="Eliminado desde Productos")
            toast(self.app, "Producto eliminado")
            self.refresh()