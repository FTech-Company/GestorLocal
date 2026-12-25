"""Carga rápida: uno por uno, escaneo para sumar stock (con búsqueda online) y pegado masivo."""
from datetime import datetime

import customtkinter as ctk

from database import normalizar_codigo
from importexport import parsear_pegado
from ui import theme as T
from ui.dialogs import ProductDialog
from ui.form import ProductForm
from ui.widgets import Tabla, button, card, confirm, entry, label, toast
from utils import formato_moneda, normalizar, parse_entero, recortar, reproducir_sonido

try:
    from codigo_online import buscar_codigo_async
except Exception:
    buscar_codigo_async = None


class CargaPage(ctk.CTkFrame):
    UNO = "Uno por uno"
    ESCANER = "Escaneo / Sumar stock"
    MASIVO = "Pegado masivo"

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app, self.cargados, self.items, self.texto_previsto = app, 0, [], None
        self.escaneos, self.unidades_sumadas = [], 0
        self._ultimo_codigo_no_encontrado = None
        self._datos_online_encontrados: dict | None = None

        label(self, "Carga rápida", size=24, bold=True).pack(anchor="w")
        self.pestanas = ctk.CTkTabview(
            self, fg_color=T.CARD, corner_radius=12, text_color=T.TEXT,
            segmented_button_fg_color=T.BG, segmented_button_unselected_color=T.BG,
            segmented_button_selected_color=T.SELECTED,
            segmented_button_selected_hover_color=T.SELECTED_HOVER, command=self._enfocar)
        self.pestanas.pack(fill="both", expand=True, pady=(8, 0))
        self._armar_uno(self.pestanas.add(self.UNO))
        self._armar_escaner(self.pestanas.add(self.ESCANER))
        self._armar_masivo(self.pestanas.add(self.MASIVO))

    def _sonar(self, tipo: str = "ok"):
        try:
            activo = self.app.db.ajuste("sonido_escaneo") != "0"
        except Exception:
            activo = True
        if activo:
            reproducir_sonido(tipo)

    # ---------- uno por uno ----------
    def _armar_uno(self, tab):
        zona = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        zona.pack(fill="both", expand=True)
        self.form = ProductForm(zona, self.app)
        self.form.pack(fill="x", padx=60)
        pie = ctk.CTkFrame(zona, fg_color="transparent")
        pie.pack(fill="x", padx=68, pady=18)
        button(pie, "Guardar producto  (Enter)", self.guardar, height=44, width=240).pack(side="left")
        button(pie, "Limpiar", self.limpiar, "ghost", height=44).pack(side="left", padx=10)
        self.mantener = ctk.CTkCheckBox(pie, text="Mantener la categoría", font=T.font(13),
                                        text_color=T.TEXT, fg_color=T.ACCENT)
        self.mantener.pack(side="left", padx=10)
        self.contador = label(zona, "Enter o Ctrl+S guarda y deja el cursor en Nombre.", muted=True)
        self.contador.pack(anchor="w", padx=68)

    def guardar(self):
        try:
            datos = self.form.get_data()
            self.app.db.agregar(datos, motivo="Carga rápida")
        except ValueError as error:
            toast(self.app, str(error), "error")
            return
        self.cargados += 1
        self.form.clear(conservar_categoria=bool(self.mantener.get()))
        self.form.set_categories(self.app.db.categorias())
        self.form.focus_name()
        self.contador.configure(text=f"Cargados en esta sesión: {self.cargados}. Último: {datos['nombre']}")
        toast(self.app, f"Guardado: {datos['nombre']}")

    def limpiar(self):
        self.form.clear()
        self.form.focus_name()

    # ---------- escaneo / sumar stock ----------
    def _armar_escaner(self, tab):
        label(
            tab,
            "Escaneá un código de barras o QR (lector USB HID + Enter) para encontrar el "
            "producto al instante y sumar stock. El campo se limpia y enfoca solo.",
            muted=True, wraplength=820, justify="left",
        ).pack(anchor="w", padx=10, pady=(2, 8))

        controles = card(tab, fg_color=T.BG, corner_radius=10)
        controles.pack(fill="x", padx=10, pady=(0, 10))
        fila = ctk.CTkFrame(controles, fg_color="transparent")
        fila.pack(fill="x", padx=14, pady=12)

        self.scan_codigo = entry(
            fila, "Escaneá o escribí el código / SKU / QR y presioná Enter",
            height=44, font=T.font(15),
        )
        self.scan_codigo.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self.scan_codigo.bind("<Return>", self.procesar_escaneo)
        self.scan_codigo.bind("<KP_Enter>", self.procesar_escaneo)

        label(fila, "Cantidad:", size=13, muted=True).pack(side="left", padx=(0, 6))
        self.scan_cantidad = entry(fila, "1", width=76, height=44, font=T.font(15))
        self.scan_cantidad.insert(0, "1")
        self.scan_cantidad.pack(side="left", padx=(0, 12))
        self.scan_cantidad.bind("<Return>", self.procesar_escaneo)
        self.scan_cantidad.bind("<KP_Enter>", self.procesar_escaneo)

        button(fila, "Sumar stock", self.procesar_escaneo, height=44, width=130).pack(side="left")

        estado_caja = card(tab, fg_color=T.BG, corner_radius=10)
        estado_caja.pack(fill="x", padx=10, pady=(0, 10))
        estado_fila = ctk.CTkFrame(estado_caja, fg_color="transparent")
        estado_fila.pack(fill="x", padx=14, pady=12)

        textos = ctk.CTkFrame(estado_fila, fg_color="transparent")
        textos.pack(side="left", fill="x", expand=True)
        self.scan_estado_titulo = label(
            textos, "Listo para escanear", size=16, bold=True, wraplength=680
        )
        self.scan_estado_titulo.pack(anchor="w")
        self.scan_estado_detalle = label(
            textos, "Cada lectura suma la cantidad indicada y queda registrada en Historial.",
            size=12, muted=True, wraplength=680,
        )
        self.scan_estado_detalle.pack(anchor="w", pady=(2, 0))

        self.scan_crear_btn = button(
            estado_fila, "＋ Crear producto", self._crear_desde_escaner, width=190, height=38
        )

        barra_tabla = ctk.CTkFrame(tab, fg_color="transparent")
        barra_tabla.pack(fill="x", padx=10, pady=(0, 6))
        self.scan_contador = label(barra_tabla, "Escaneos en esta sesión: 0 (+0 u.)", muted=True)
        self.scan_contador.pack(side="left")
        button(
            barra_tabla, "Limpiar registro", self._limpiar_registro_escaneos, "ghost", width=136
        ).pack(side="right")

        self.scan_tabla = Tabla(
            tab,
            [("Hora", 76), ("Código", 130), ("Producto", 230),
             ("Antes", 86), ("Sumado", 72), ("Stock nuevo", 94), ("Estado", 180)],
            8,
        )
        self.scan_tabla.pack(fill="both", expand=True, padx=10, pady=(0, 6))

    def procesar_escaneo(self, _evento=None):
        codigo = normalizar_codigo(self.scan_codigo.get())
        if not codigo:
            self.scan_codigo.delete(0, "end")
            self.scan_codigo.focus_set()
            return "break"

        txt_cant = self.scan_cantidad.get().strip() or "1"
        try:
            cantidad = parse_entero(txt_cant)
            if cantidad < 1:
                raise ValueError
        except ValueError:
            self._sonar("error")
            toast(self.app, "La cantidad debe ser un número entero mayor o igual a 1", "error")
            self.scan_cantidad.focus_set()
            self.scan_cantidad.select_range(0, "end")
            return "break"

        p = self.app.db.buscar_por_codigo(codigo)
        self.scan_codigo.delete(0, "end")
        hora = datetime.now().strftime("%H:%M:%S")

        if p is None:
            self._ultimo_codigo_no_encontrado = codigo
            self._datos_online_encontrados = None
            if buscar_codigo_async is not None and codigo.isdigit() and len(codigo) >= 8:
                self.scan_estado_titulo.configure(
                    text=f"Buscando en internet: {codigo}...", text_color=T.TEXT
                )
                self.scan_estado_detalle.configure(
                    text="No estaba en tu catálogo local. Consultando Open Food Facts..."
                )
                self.scan_crear_btn.pack_forget()
                toast(self.app, "Buscando código en internet...")
                buscar_codigo_async(
                    self,
                    codigo,
                    lambda datos: self._al_recibir_online_escaner(codigo, hora, datos),
                )
                self.after(20, self.scan_codigo.focus_set)
                return "break"

            self._sonar("error")
            self.scan_estado_titulo.configure(
                text=f"No encontrado: {codigo}", text_color=T.ESTADOS["sin"][2]
            )
            self.scan_estado_detalle.configure(
                text="No existe ningún producto con ese código. Usá el botón para darlo de alta."
            )
            self.scan_crear_btn.configure(text=f"＋ Crear «{recortar(codigo, 16)}»")
            self.scan_crear_btn.pack(side="right", padx=(10, 0))
            self._agregar_fila_escaneo((hora, codigo, "—", "—", "—", "—", "No encontrado"))
            toast(self.app, f"Código no encontrado: {codigo}", "error")
            self.after(20, self.scan_codigo.focus_set)
            return "break"

        antes_txt = "Sin conteo" if p["stock"] is None else str(p["stock"])
        self.app.db.cambiar_stock(
            p["id"], cantidad, motivo=f"Escaneo en Carga Rápida (+{cantidad})"
        )
        self._sonar("ok")
        actualizado = self.app.db.producto(p["id"])
        nuevo_txt = "Sin conteo" if actualizado["stock"] is None else str(actualizado["stock"])
        self.unidades_sumadas += cantidad
        self._ultimo_codigo_no_encontrado = None
        self._datos_online_encontrados = None
        self.scan_crear_btn.pack_forget()

        simbolo = self.app.db.ajuste("moneda")
        decimales = int(self.app.db.ajuste("decimales"))
        precio_txt = formato_moneda(actualizado["precio"], simbolo, decimales)
        aviso = "OK" if actualizado["disponible"] else "Sumado (no disp.)"
        extra = "" if actualizado["disponible"] else "   |   Marcado no disponible"

        self.scan_estado_titulo.configure(
            text=f"{actualizado['nombre']}   (+{cantidad})", text_color=T.ESTADOS["ok"][2]
        )
        self.scan_estado_detalle.configure(
            text=f"Código: {actualizado['codigo']}   |   Stock: {antes_txt} → {nuevo_txt}   "
                 f"|   Precio: {precio_txt}{extra}"
        )
        self._agregar_fila_escaneo(
            (hora, actualizado["codigo"], actualizado["nombre"],
             antes_txt, f"+{cantidad}", nuevo_txt, aviso)
        )
        toast(self.app, f"+{cantidad} a {actualizado['nombre']} (stock: {nuevo_txt})")
        self.after(20, self.scan_codigo.focus_set)
        return "break"

    def _al_recibir_online_escaner(self, codigo: str, hora: str, datos: dict | None):
        if datos and datos.get("nombre"):
            self._sonar("ok")
            self._datos_online_encontrados = datos
            nom = datos.get("nombre", "")
            cat = datos.get("categoria", "")
            extra_cat = f"   |   Categoría sugerida: {cat}" if cat else ""
            self.scan_estado_titulo.configure(
                text=f"Encontrado en internet: {nom}", text_color=T.ESTADOS["ok"][2]
            )
            self.scan_estado_detalle.configure(
                text=f"Código: {codigo}{extra_cat}. Tocá el botón para crearlo con estos datos."
            )
            self.scan_crear_btn.configure(text=f"＋ Crear «{recortar(codigo, 16)}»")
            self.scan_crear_btn.pack(side="right", padx=(10, 0))
            self._agregar_fila_escaneo((hora, codigo, nom, "—", "—", "—", "Encontrado online"))
            toast(self.app, f"Encontrado en internet: {nom}")
        else:
            self._sonar("error")
            self._datos_online_encontrados = None
            self.scan_estado_titulo.configure(
                text=f"No encontrado: {codigo}", text_color=T.ESTADOS["sin"][2]
            )
            self.scan_estado_detalle.configure(
                text="No existe en tu catálogo ni en Open Food Facts. Usá el botón para darlo de alta."
            )
            self.scan_crear_btn.configure(text=f"＋ Crear «{recortar(codigo, 16)}»")
            self.scan_crear_btn.pack(side="right", padx=(10, 0))
            self._agregar_fila_escaneo((hora, codigo, "—", "—", "—", "—", "No encontrado"))
            toast(self.app, f"No se encontró en internet: {codigo}", "error")

    def _agregar_fila_escaneo(self, fila: tuple):
        self.escaneos.insert(0, fila)
        if len(self.escaneos) > 200:
            self.escaneos.pop()
        self.scan_tabla.cargar(self.escaneos)
        self.scan_contador.configure(
            text=f"Escaneos en esta sesión: {len(self.escaneos)} (+{self.unidades_sumadas} u.)"
        )

    def _limpiar_registro_escaneos(self):
        self.escaneos = []
        self.unidades_sumadas = 0
        self.scan_tabla.cargar([])
        self.scan_contador.configure(text="Escaneos en esta sesión: 0 (+0 u.)")
        self.scan_codigo.focus_set()

    def _crear_desde_escaner(self):
        codigo = self._ultimo_codigo_no_encontrado
        if not codigo:
            return
        datos_on = self._datos_online_encontrados or {}
        base = {
            "codigo": codigo,
            "nombre": datos_on.get("nombre", ""),
            "categoria": datos_on.get("categoria", ""),
            "precio": 0,
            "costo": 0,
            "stock": None,
            "stock_min": None,
            "disponible": 1,
            "nota": "",
        }
        ProductDialog(self.app, self._al_crear_desde_escaner, base=base)

    def _al_crear_desde_escaner(self):
        self.form.set_categories(self.app.db.categorias())
        self._ultimo_codigo_no_encontrado = None
        self._datos_online_encontrados = None
        self.scan_crear_btn.pack_forget()
        self.scan_estado_titulo.configure(
            text="Producto creado. Ya podés escanearlo para sumar stock.",
            text_color=T.ESTADOS["ok"][2],
        )
        self.scan_estado_detalle.configure(text="")
        self.after(50, self.scan_codigo.focus_set)

    # ---------- pegado masivo ----------
    def _armar_masivo(self, tab):
        label(tab, "Una línea por producto:  Nombre; Precio; Stock; Categoría  (stock y categoría son "
                   "opcionales). También sirve separar con comas o pegar celdas desde Excel.",
              muted=True, wraplength=780, justify="left").pack(anchor="w", padx=10, pady=(2, 6))
        self.caja = ctk.CTkTextbox(tab, height=140, fg_color=T.INPUT, border_width=1,
                                   border_color=T.BORDER, text_color=T.TEXT, font=T.font(14))
        self.caja.pack(fill="x", padx=10)
        barra = ctk.CTkFrame(tab, fg_color="transparent")
        barra.pack(fill="x", padx=10, pady=8)
        button(barra, "Vista previa", self.previsualizar, "ghost").pack(side="left")
        button(barra, "Cargar todos", self.cargar_todos).pack(side="left", padx=10)
        self.omitir = ctk.CTkCheckBox(barra, text="Omitir los que ya existen", font=T.font(13),
                                      text_color=T.TEXT, fg_color=T.ACCENT,
                                      command=self.previsualizar)
        self.omitir.select()
        self.omitir.pack(side="left", padx=6)
        self.resumen = label(barra, muted=True)
        self.resumen.pack(side="right")
        self.tabla = Tabla(tab, [("Línea", 60), ("Nombre", 250), ("Precio", 110), ("Stock", 90),
                                 ("Categoría", 130), ("Resultado", 320)], 6)
        self.tabla.pack(fill="both", expand=True, padx=10, pady=(0, 6))

    def previsualizar(self):
        db = self.app.db
        texto = self.caja.get("1.0", "end-1c")
        simbolo, decimales = db.ajuste("moneda"), int(db.ajuste("decimales"))
        self.items = self._analizar(texto)
        filas = []
        for item in self.items:
            d = item["datos"]
            if d is None:
                filas.append((item["linea"], item["texto"], "", "", "", f"Error: {item['error']}"))
                continue
            stock = d["stock"] if d["stock"] is not None else ("Sin conteo" if d["disponible"] else "No disp.")
            resultado = "Se omite: ya existe" if item["omitir"] else (
                "Se agrega (nombre repetido)" if item["existe"] else "Se agrega")
            filas.append((item["linea"], d["nombre"], formato_moneda(d["precio"], simbolo, decimales),
                          stock, d["categoria"], resultado))
        self.tabla.cargar(filas)
        self.texto_previsto = texto
        errores = sum(1 for i in self.items if i["error"])
        self.resumen.configure(text=f"{len(self._validos())} para cargar, {errores} con error")

    def _analizar(self, texto):
        nombres = {normalizar(p["nombre"]) for p in self.app.db.productos()}
        items = parsear_pegado(texto, self.app.db.ajuste("moneda"))
        for item in items:
            item["existe"] = item["omitir"] = False
            if item["datos"]:
                clave = normalizar(item["datos"]["nombre"])
                item["existe"] = clave in nombres
                item["omitir"] = item["existe"] and bool(self.omitir.get())
                nombres.add(clave)
        return items

    def _validos(self):
        return [i for i in self.items if i["datos"] and not i["omitir"]]

    def cargar_todos(self):
        if self.caja.get("1.0", "end-1c") != self.texto_previsto:
            self.previsualizar()
            toast(self.app, "Revisá la vista previa y tocá Cargar todos de nuevo")
            return
        validos = self._validos()
        if not validos:
            toast(self.app, "No hay líneas válidas para cargar", "error")
            return
        con_error = [i for i in self.items if i["error"]]
        if con_error and not confirm(
                self.app, "Hay líneas con error",
                f"Se cargan {len(validos)} productos. Las {len(con_error)} líneas con error quedan "
                "en el cuadro para que las corrijas.", "Cargar las válidas"):
            return
        self.app.db.importar([i["datos"] for i in validos], [])
        self.caja.delete("1.0", "end")
        self.caja.insert("1.0", "\n".join(i["texto"] for i in con_error))
        self.previsualizar()
        self.form.set_categories(self.app.db.categorias())
        toast(self.app, f"Se cargaron {len(validos)} productos")

    # ---------- navegación ----------
    def _enfocar(self):
        if getattr(self.app, "_navegando_teclado", False):
            return
        actual = self.pestanas.get()
        if actual == self.UNO:
            self.form.focus_name()
        elif actual == self.ESCANER:
            self.scan_codigo.focus_set()
        else:
            self.caja.focus_set()

    def on_submit(self, _evento):
        actual = self.pestanas.get()
        if actual == self.UNO:
            self.guardar()
        elif actual == self.ESCANER:
            self.procesar_escaneo()

    def refresh(self):
        self.form.set_categories(self.app.db.categorias())
        if not getattr(self.app, "_navegando_teclado", False):
            self.after(120, self._enfocar)