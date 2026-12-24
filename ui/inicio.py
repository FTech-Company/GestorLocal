"""Pantalla principal: Inicio / Resumen del negocio y alertas de stock."""
import inspect
from datetime import date

import customtkinter as ctk

from ui import theme as T
from ui.widgets import button, entry, label, segmented

try:
    from utils import formato_moneda as _formato_moneda_ext
except Exception:
    _formato_moneda_ext = None


# Paleta adaptativa (claro, oscuro) para alto contraste sin encandilar
_BORDER = ("#E2E8F0", "#2A3140")
_BORDER_CAP = ("#BFDBFE", "#2C4C7E")
_SURFACE_SUB = ("#F1F5F9", "#171C26")
_ROW_BG = ("#F8FAFC", "#1B212C")
_ROW_HOVER = ("#EFF6FF", "#232B3A")
_MUTED = ("#64748B", "#94A3B8")
_TRACK = ("#E2E8F0", "#2B3342")

_OK = ("#15803D", "#4ADE80")
_OK_BG = ("#DCFCE7", "#142D20")
_WARN = ("#B45309", "#FBBF24")
_WARN_BG = ("#FEF3C7", "#332610")
_ERR = ("#B91C1C", "#F87171")
_ERR_BG = ("#FEE2E2", "#35171A")
_INFO = ("#1D4ED8", "#60A5FA")
_INFO_BG = ("#DBEAFE", "#17253D")

_BTN_SEC = ("#E2E8F0", "#252D3B")
_BTN_SEC_HOVER = ("#CBD5E1", "#313B4D")
_BTN_POS = ("#DCFCE7", "#173324")
_BTN_POS_HOVER = ("#BBF7D0", "#1E4630")

_PASO_ALERTAS = 25


def _es_oscuro() -> bool:
    try:
        return ctk.get_appearance_mode().lower() == "dark"
    except Exception:
        return True


def _resolver_color(color) -> str:
    if isinstance(color, (tuple, list)):
        return str(color[1] if _es_oscuro() else color[0])
    return str(color)


def _a_float(valor, default: float = 0.0) -> float:
    try:
        if valor is None or valor == "":
            return default
        return float(valor)
    except (TypeError, ValueError):
        return default


def _a_int(valor, default: int = 0) -> int:
    try:
        if valor is None or valor == "":
            return default
        return int(float(valor))
    except (TypeError, ValueError):
        return default


def _fmt_cant(valor) -> str:
    num = _a_float(valor, 0.0)
    if num.is_integer():
        return str(int(num))
    return f"{num:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def _dinero(valor, moneda: str = "$", decimales: int = 0) -> str:
    num = _a_float(valor, 0.0)
    if _formato_moneda_ext is not None:
        try:
            return str(_formato_moneda_ext(num, moneda, decimales))
        except Exception:
            pass
    dec = max(0, int(decimales))
    txt = f"{num:,.{dec}f}"
    txt = txt.replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{moneda} {txt}"


def _num_valido(dic: dict, *claves):
    for k in claves:
        if k in dic and dic[k] is not None:
            try:
                return float(dic[k])
            except (TypeError, ValueError):
                continue
    return None


class _FilaAlerta(ctk.CTkFrame):
    """Fila reutilizable (pooled) para evitar destroy/create en cada filtro."""

    def __init__(self, master, on_stock, on_editar):
        super().__init__(
            master,
            fg_color=_ROW_BG,
            corner_radius=10,
            border_width=1,
            border_color=_BORDER,
        )
        self._on_stock = on_stock
        self._on_editar = on_editar
        self.pid = None
        self.nombre_actual = ""
        self._visible = False
        self._ultima_firma = None

        self.grid_columnconfigure(1, weight=1)
        self.grid_columnconfigure(2, minsize=124)
        self.grid_columnconfigure(3, minsize=96)

        # Barra lateral de severidad
        self.franja = ctk.CTkFrame(self, width=4, corner_radius=2, fg_color=_ERR)
        self.franja.grid(row=0, column=0, sticky="ns", padx=(8, 10), pady=8)

        # Nombre y metadatos
        info = ctk.CTkFrame(self, fg_color="transparent")
        info.grid(row=0, column=1, sticky="ew", pady=7)
        info.grid_columnconfigure(0, weight=1)

        self.lbl_nombre = ctk.CTkLabel(
            info,
            text="",
            font=T.font(13, True),
            text_color=T.TEXT,
            anchor="w",
        )
        self.lbl_nombre.grid(row=0, column=0, sticky="w")

        self.lbl_meta = ctk.CTkLabel(
            info,
            text="",
            font=T.font(11),
            text_color=_MUTED,
            anchor="w",
        )
        self.lbl_meta.grid(row=1, column=0, sticky="w")

        # Indicador visual de nivel de stock
        medidor = ctk.CTkFrame(self, fg_color="transparent")
        medidor.grid(row=0, column=2, sticky="e", padx=(8, 12), pady=7)

        self.badge = ctk.CTkLabel(
            medidor,
            text="",
            font=T.font(11, True),
            corner_radius=6,
            padx=8,
            pady=2,
        )
        self.badge.pack(anchor="e")

        self.barra = ctk.CTkProgressBar(
            medidor,
            width=96,
            height=5,
            corner_radius=3,
            fg_color=_TRACK,
            progress_color=_ERR,
        )
        self.barra.set(0.0)
        self.barra.pack(anchor="e", pady=(4, 0))

        # Precio unitario
        self.lbl_precio = ctk.CTkLabel(
            self,
            text="",
            font=T.font(12, True),
            text_color=T.TEXT,
            anchor="e",
        )
        self.lbl_precio.grid(row=0, column=3, sticky="e", padx=(0, 12), pady=7)

        # Acciones rápidas inline
        self.acciones = ctk.CTkFrame(self, fg_color="transparent")
        self.acciones.grid(row=0, column=4, sticky="e", padx=(0, 10), pady=7)

        ctk.CTkButton(
            self.acciones,
            text="-",
            width=28,
            height=26,
            corner_radius=6,
            fg_color=_BTN_SEC,
            hover_color=_BTN_SEC_HOVER,
            text_color=T.TEXT,
            font=T.font(12, True),
            command=lambda: self._on_stock(self.pid, -1),
        ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(
            self.acciones,
            text="+1",
            width=34,
            height=26,
            corner_radius=6,
            fg_color=_BTN_POS,
            hover_color=_BTN_POS_HOVER,
            text_color=_OK,
            font=T.font(11, True),
            command=lambda: self._on_stock(self.pid, 1),
        ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(
            self.acciones,
            text="+5",
            width=34,
            height=26,
            corner_radius=6,
            fg_color=_BTN_POS,
            hover_color=_BTN_POS_HOVER,
            text_color=_OK,
            font=T.font(11, True),
            command=lambda: self._on_stock(self.pid, 5),
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            self.acciones,
            text="Editar",
            width=58,
            height=26,
            corner_radius=6,
            fg_color=_BTN_SEC,
            hover_color=_BTN_SEC_HOVER,
            text_color=T.TEXT,
            font=T.font(11, True),
            command=lambda: self._on_editar(self.pid, self.nombre_actual),
        ).pack(side="left")

        self.bind("<Enter>", lambda _e: self.configure(fg_color=_ROW_HOVER))
        self.bind("<Leave>", lambda _e: self.configure(fg_color=_ROW_BG))

    def actualizar(
        self,
        item: dict,
        moneda: str,
        decimales: int,
        es_vendedor: bool,
    ):
        self.pid = item.get("id")
        nombre = str(item.get("nombre") or "Sin nombre")
        self.nombre_actual = nombre
        stock = _a_float(item.get("stock"), 0.0)
        stock_min = _a_float(item.get("_min_efectivo"), 0.0)
        precio = _a_float(item.get("precio"), 0.0)
        disponible = bool(item.get("_disponible", True))

        partes_meta = []
        if item.get("codigo"):
            partes_meta.append(f"Cód: {item['codigo']}")
        if item.get("categoria"):
            partes_meta.append(str(item["categoria"]))
        if not disponible:
            partes_meta.append("Pausado")
        meta = "  ·  ".join(partes_meta) if partes_meta else "Requiere reposición"

        if stock <= 0:
            estado_txt = "Agotado"
            color_txt = _ERR
            color_bg = _ERR_BG
            progreso = 0.0
        else:
            min_txt = _fmt_cant(stock_min) if stock_min > 0 else "—"
            estado_txt = f"{_fmt_cant(stock)} / mín. {min_txt}"
            color_txt = _WARN
            color_bg = _WARN_BG
            progreso = (stock / stock_min) if stock_min > 0 else 0.0

        progreso = max(0.0, min(1.0, progreso))
        precio_txt = _dinero(precio, moneda, decimales)

        firma = (
            self.pid,
            nombre,
            meta,
            estado_txt,
            round(progreso, 3),
            precio_txt,
            es_vendedor,
            stock <= 0,
        )
        if firma == self._ultima_firma:
            return
        self._ultima_firma = firma

        self.lbl_nombre.configure(text=nombre)
        self.lbl_meta.configure(text=meta)
        self.franja.configure(fg_color=color_txt)
        self.badge.configure(
            text=estado_txt,
            text_color=color_txt,
            fg_color=color_bg,
        )
        self.barra.configure(progress_color=color_txt)
        self.barra.set(progreso)
        self.lbl_precio.configure(text=precio_txt)

        if es_vendedor:
            self.acciones.grid_remove()
        else:
            self.acciones.grid()

    def mostrar_en(self, fila_idx: int):
        if not self._visible:
            self.grid(row=fila_idx, column=0, sticky="ew", pady=(0, 6))
            self._visible = True
        else:
            info = self.grid_info()
            if int(info.get("row", -1)) != fila_idx:
                self.grid(row=fila_idx, column=0, sticky="ew", pady=(0, 6))

    def ocultar(self):
        if self._visible:
            self.grid_remove()
            self._visible = False


class InicioPage(ctk.CTkFrame):
    """Dashboard principal optimizado: KPIs, capital, salud, accesos y alertas."""

    def __init__(self, master, app=None):
        super().__init__(master, fg_color="transparent")
        self.app = app if app is not None else master

        self._schema_conn_id = None
        self._cols_productos: set[str] = set()
        self._meta_ventas: dict | None = None
        self._firma_estado = None

        self._alertas_raw: list[dict] = []
        self._alertas_filtradas: list[dict] = []
        self._limite_visibles = _PASO_ALERTAS
        self._moneda = "$"
        self._decimales = 0
        self._es_vendedor = False

        self._pool_filas: list[_FilaAlerta] = []
        self._debounce_id = None
        self._toast_id = None
        self._cerrado = False
        self._salud_actual = (0, 0, 0)
        self._barra_firma = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        self._construir_header()
        self._construir_kpis()
        self._construir_salud()
        self._construir_accesos()
        self._construir_alertas()

    # ------------------------------------------------------------------
    # Construcción de UI
    # ------------------------------------------------------------------

    def _construir_header(self):
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        header.grid_columnconfigure(0, weight=1)

        izq = ctk.CTkFrame(header, fg_color="transparent")
        izq.grid(row=0, column=0, sticky="w")

        fila_tit = ctk.CTkFrame(izq, fg_color="transparent")
        fila_tit.pack(anchor="w")

        self.titulo = label(fila_tit, "Inicio", size=24, bold=True)
        self.titulo.pack(side="left")

        self.pill_ventas = ctk.CTkLabel(
            fila_tit,
            text="",
            font=T.font(11, True),
            fg_color=_INFO_BG,
            text_color=_INFO,
            corner_radius=8,
            padx=9,
            pady=2,
        )

        self.pill_respaldo = ctk.CTkLabel(
            fila_tit,
            text="",
            font=T.font(11, True),
            fg_color=_OK_BG,
            text_color=_OK,
            corner_radius=8,
            padx=9,
            pady=2,
        )

        self.subtitulo = label(
            izq,
            "Resumen general del inventario y alertas de reposición",
            size=12,
            muted=True,
        )
        self.subtitulo.pack(anchor="w", pady=(2, 0))

        # Acciones principales (cabecera derecha)
        der = ctk.CTkFrame(header, fg_color="transparent")
        der.grid(row=0, column=1, sticky="e")

        self.btn_nuevo = ctk.CTkButton(
            der,
            text="+ Nuevo producto",
            height=34,
            width=142,
            corner_radius=8,
            fg_color=T.ACCENT,
            text_color="#FFFFFF",
            font=T.font(12, True),
            command=self._accion_nuevo_producto,
        )
        self.btn_nuevo.pack(side="left", padx=(0, 8))

        self.btn_combos = ctk.CTkButton(
            der,
            text="Combos",
            height=34,
            width=86,
            corner_radius=8,
            fg_color=_BTN_SEC,
            hover_color=_BTN_SEC_HOVER,
            text_color=T.TEXT,
            font=T.font(12, True),
            command=self._accion_combos,
        )

        self.btn_exportar = ctk.CTkButton(
            der,
            text="Exportar",
            height=34,
            width=88,
            corner_radius=8,
            fg_color=_BTN_SEC,
            hover_color=_BTN_SEC_HOVER,
            text_color=T.TEXT,
            font=T.font(12, True),
            command=self._accion_exportar,
        )
        self.btn_exportar.pack(side="left", padx=(0, 6))

        button(
            der,
            "↻  Actualizar",
            lambda: self.refresh(forzar=True),
            "ghost",
            width=112,
        ).pack(side="left")

    def _construir_kpis(self):
        self.tarjetas = ctk.CTkFrame(self, fg_color="transparent")
        self.tarjetas.grid(row=1, column=0, sticky="ew", pady=(0, 12))

        self._definicion_kpi = [
            ("total", "PRODUCTOS", T.ACCENT),
            ("disponibles", "DISPONIBLES", _OK),
            ("bajo", "STOCK BAJO", _WARN),
            ("sin_stock", "SIN STOCK", _ERR),
        ]

        self.valores: dict[str, ctk.CTkLabel] = {}
        self.subvalores: dict[str, ctk.CTkLabel] = {}

        for n, (clave, titulo_kpi, color) in enumerate(self._definicion_kpi):
            self.tarjetas.grid_columnconfigure(n, weight=1, uniform="kpi")
            c = ctk.CTkFrame(
                self.tarjetas,
                fg_color=T.CARD,
                corner_radius=12,
                border_width=1,
                border_color=_BORDER,
            )
            c.grid(
                row=0,
                column=n,
                sticky="nsew",
                padx=(0 if n == 0 else 8, 0),
            )

            ctk.CTkFrame(
                c, height=3, corner_radius=2, fg_color=color
            ).pack(fill="x", padx=14, pady=(10, 0))

            body = ctk.CTkFrame(c, fg_color="transparent")
            body.pack(fill="both", expand=True, padx=14, pady=(8, 12))

            ctk.CTkLabel(
                body,
                text=titulo_kpi,
                font=T.font(10, True),
                text_color=_MUTED,
                anchor="w",
            ).pack(anchor="w")

            lbl_val = ctk.CTkLabel(
                body,
                text="0",
                font=T.font(26, True),
                text_color=color,
                anchor="w",
            )
            lbl_val.pack(anchor="w", pady=(2, 0))

            lbl_sub = ctk.CTkLabel(
                body,
                text="",
                font=T.font(11),
                text_color=_MUTED,
                anchor="w",
            )
            lbl_sub.pack(anchor="w", pady=(2, 0))

            self.valores[clave] = lbl_val
            self.subvalores[clave] = lbl_sub

        # Tarjeta destacada: Capital al costo y ganancia potencial
        col_cap = len(self._definicion_kpi)
        self.tarjetas.grid_columnconfigure(col_cap, weight=2)
        self.capital_card = ctk.CTkFrame(
            self.tarjetas,
            fg_color=T.CARD,
            corner_radius=12,
            border_width=1,
            border_color=_BORDER_CAP,
        )
        self.capital_card.grid(
            row=0,
            column=col_cap,
            sticky="nsew",
            padx=(10, 0),
        )

        ctk.CTkFrame(
            self.capital_card, height=3, corner_radius=2, fg_color=T.ACCENT
        ).pack(fill="x", padx=16, pady=(10, 0))

        cap_body = ctk.CTkFrame(self.capital_card, fg_color="transparent")
        cap_body.pack(fill="both", expand=True, padx=16, pady=(8, 12))

        ctk.CTkLabel(
            cap_body,
            text="CAPITAL AL COSTO",
            font=T.font(10, True),
            text_color=_MUTED,
            anchor="w",
        ).pack(anchor="w")

        self.capital_valor = ctk.CTkLabel(
            cap_body,
            text="$ 0",
            font=T.font(24, True),
            text_color=T.TEXT,
            anchor="w",
        )
        self.capital_valor.pack(anchor="w", pady=(2, 0))

        self.capital_detalle = label(cap_body, "", size=11, muted=True)
        self.capital_detalle.pack(anchor="w", pady=(2, 0))

        self.capital_extra = ctk.CTkLabel(
            cap_body,
            text="",
            font=T.font(11),
            text_color=_MUTED,
            anchor="w",
        )
        self.capital_extra.pack(anchor="w", pady=(1, 0))

    def _construir_salud(self):
        marco = ctk.CTkFrame(
            self,
            fg_color=T.CARD,
            corner_radius=12,
            border_width=1,
            border_color=_BORDER,
        )
        marco.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        marco.grid_columnconfigure(0, weight=1)

        sup = ctk.CTkFrame(marco, fg_color="transparent")
        sup.grid(row=0, column=0, sticky="ew", padx=16, pady=(10, 6))
        sup.grid_columnconfigure(0, weight=1)

        label(sup, "Salud del inventario", size=12, bold=True).grid(
            row=0, column=0, sticky="w"
        )
        self.lbl_salud_leyenda = ctk.CTkLabel(
            sup,
            text="",
            font=T.font(11),
            text_color=_MUTED,
            anchor="e",
        )
        self.lbl_salud_leyenda.grid(row=0, column=1, sticky="e")

        self.canvas_salud = ctk.CTkCanvas(
            marco,
            height=9,
            highlightthickness=0,
            bd=0,
            bg=_resolver_color(T.CARD),
        )
        self.canvas_salud.grid(
            row=1, column=0, sticky="ew", padx=16, pady=(0, 12)
        )
        self.canvas_salud.bind("<Configure>", self._redibujar_barra_salud)

    def _construir_accesos(self):
        self.barra_accesos = ctk.CTkFrame(self, fg_color="transparent")
        self.barra_accesos.grid(row=3, column=0, sticky="ew", pady=(0, 12))

        ctk.CTkLabel(
            self.barra_accesos,
            text="ACCESOS RÁPIDOS",
            font=T.font(10, True),
            text_color=_MUTED,
        ).pack(side="left", padx=(2, 10))

        # Mapa flexible para coincidir con las claves reales de ui/app.py
        self._candidatos_nav = [
            ("caja", "Caja / Ventas"),
            ("ventas", "Ventas"),
            ("productos", "Productos"),
            ("carga_rapida", "Carga rápida"),
            ("carga", "Carga rápida"),
            ("combos", "Combos"),
            ("promos", "Promos"),
            ("historial", "Historial"),
            ("importar", "Importar / Exportar"),
            ("etiquetas", "Etiquetas"),
            ("ajustes", "Ajustes"),
        ]
        self._botones_nav: list[tuple[str, ctk.CTkButton]] = []
        for clave, texto in self._candidatos_nav:
            btn = ctk.CTkButton(
                self.barra_accesos,
                text=texto,
                height=30,
                corner_radius=15,
                fg_color=_SURFACE_SUB,
                hover_color=_BTN_SEC_HOVER,
                text_color=T.TEXT,
                border_width=1,
                border_color=_BORDER,
                font=T.font(11, True),
                command=lambda c=clave: self._ir_si_existe(c),
            )
            self._botones_nav.append((clave, btn))

    def _construir_alertas(self):
        contenedor = ctk.CTkFrame(
            self,
            fg_color=T.CARD,
            corner_radius=12,
            border_width=1,
            border_color=_BORDER,
        )
        contenedor.grid(row=4, column=0, sticky="nsew")
        contenedor.grid_columnconfigure(0, weight=1)
        contenedor.grid_rowconfigure(1, weight=1)

        barra_sup = ctk.CTkFrame(contenedor, fg_color="transparent")
        barra_sup.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 8))
        barra_sup.grid_columnconfigure(1, weight=1)

        tit_frame = ctk.CTkFrame(barra_sup, fg_color="transparent")
        tit_frame.grid(row=0, column=0, sticky="w")

        self.lbl_alertas = label(
            tit_frame, "Alertas de reposición", size=15, bold=True
        )
        self.lbl_alertas.pack(side="left")

        self.badge_alertas = ctk.CTkLabel(
            tit_frame,
            text="0",
            font=T.font(11, True),
            fg_color=_ERR_BG,
            text_color=_ERR,
            corner_radius=8,
            padx=8,
            pady=1,
        )
        self.badge_alertas.pack(side="left", padx=(8, 0))

        self.lbl_toast = ctk.CTkLabel(
            barra_sup,
            text="",
            font=T.font(11, True),
            text_color=_OK,
            anchor="w",
        )
        self.lbl_toast.grid(row=0, column=1, sticky="w", padx=(14, 0))

        controles = ctk.CTkFrame(barra_sup, fg_color="transparent")
        controles.grid(row=0, column=2, sticky="e")

        self.filtro_seg = segmented(
            controles,
            ["Todas", "Sin stock", "Stock bajo"],
            lambda _v: self._al_cambiar_filtro(),
        )
        self.filtro_seg.set("Todas")
        self.filtro_seg.pack(side="left", padx=(0, 8))

        self.buscar_entry = entry(
            controles, "Buscar producto o código...", height=30
        )
        self.buscar_entry.configure(width=205)
        self.buscar_entry.pack(side="left")
        self.buscar_entry.bind("<KeyRelease>", lambda _e: self._programar_filtro())

        # Lista scrollable con pool de filas
        self.lista_alertas = ctk.CTkScrollableFrame(
            contenedor,
            fg_color="transparent",
        )
        self.lista_alertas.grid(
            row=1, column=0, sticky="nsew", padx=12, pady=(0, 6)
        )
        self.lista_alertas.grid_columnconfigure(0, weight=1)

        self._lbl_vacio = label(
            self.lista_alertas,
            "Todo el catálogo está por encima del stock mínimo.",
            size=12,
            muted=True,
        )

        # Pie compacto de paginado
        pie = ctk.CTkFrame(contenedor, fg_color="transparent")
        pie.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 10))
        pie.grid_columnconfigure(0, weight=1)

        self.lbl_pie = ctk.CTkLabel(
            pie,
            text="",
            font=T.font(11),
            text_color=_MUTED,
            anchor="w",
        )
        self.lbl_pie.grid(row=0, column=0, sticky="w")

        self.btn_ver_mas = ctk.CTkButton(
            pie,
            text="Mostrar más",
            height=26,
            width=112,
            corner_radius=6,
            fg_color=_BTN_SEC,
            hover_color=_BTN_SEC_HOVER,
            text_color=T.TEXT,
            font=T.font(11, True),
            command=self._mostrar_mas,
        )

    # ------------------------------------------------------------------
    # Acciones y navegación segura
    # ------------------------------------------------------------------

    def _paginas(self) -> dict:
        p = getattr(self.app, "paginas", {})
        return p if isinstance(p, dict) else {}

    def _ir_si_existe(self, clave: str):
        if clave in self._paginas() and hasattr(self.app, "ir"):
            self.app.ir(clave)

    def _actualizar_accesos(self):
        paginas = self._paginas()
        mostrado_ventas = False
        for clave, btn in self._botones_nav:
            btn.pack_forget()
        for clave, btn in self._botones_nav:
            if clave not in paginas:
                continue
            if clave == "ventas" and mostrado_ventas:
                continue
            if clave in ("caja", "ventas"):
                mostrado_ventas = True
            btn.pack(side="left", padx=(0, 6))

        # Mostrar/ocultar botón Combos según páginas disponibles
        if "combos" in paginas:
            self.btn_combos.configure(text="Combos")
            self.btn_combos.pack(side="left", padx=(0, 6), before=self.btn_exportar)
        elif "promos" in paginas:
            self.btn_combos.configure(text="Promos")
            self.btn_combos.pack(side="left", padx=(0, 6), before=self.btn_exportar)
        else:
            self.btn_combos.pack_forget()

    def _accion_nuevo_producto(self):
        paginas = self._paginas()
        if "productos" in paginas:
            self._ir_si_existe("productos")
            pag = paginas["productos"]
            for metodo in ("nuevo", "abrir_nuevo", "crear", "agregar"):
                fn = getattr(pag, metodo, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
                    return
        else:
            self._mostrar_toast("Módulo de productos no disponible", error=True)

    def _accion_combos(self):
        paginas = self._paginas()
        if "combos" in paginas:
            self._ir_si_existe("combos")
        elif "promos" in paginas:
            self._ir_si_existe("promos")

    def _accion_exportar(self):
        if hasattr(self.app, "exportar") and callable(self.app.exportar):
            try:
                self.app.exportar()
                return
            except Exception:
                pass

        paginas = self._paginas()
        if "importar" in paginas:
            self._ir_si_existe("importar")
            return

        # Intento seguro sobre ui.importar.exportar_con_dialogo
        try:
            from ui.importar import exportar_con_dialogo

            sig = inspect.signature(exportar_con_dialogo)
            params = list(sig.parameters.values())
            if len(params) == 0:
                exportar_con_dialogo()
            elif len(params) == 1:
                nombre = params[0].name.lower()
                exportar_con_dialogo(self.app.db if "db" in nombre else self.app)
            else:
                p2 = params[1]
                if p2.default is inspect.Parameter.empty and (
                    "db" in p2.name.lower() or "base" in p2.name.lower()
                ):
                    exportar_con_dialogo(self.app, self.app.db)
                else:
                    exportar_con_dialogo(self.app)
        except Exception:
            if "ajustes" in paginas:
                self._ir_si_existe("ajustes")
            else:
                self._mostrar_toast("Abrí Importar/Exportar para bajar reportes", error=True)

    def _on_editar_producto(self, pid, nombre: str):
        if pid is None:
            return
        paginas = self._paginas()
        if "productos" not in paginas:
            return
        pag = paginas["productos"]
        self._ir_si_existe("productos")

        for metodo in ("editar_id", "editar_producto", "editar"):
            fn = getattr(pag, metodo, None)
            if callable(fn):
                try:
                    sig = inspect.signature(fn)
                    if len(sig.parameters) == 1:
                        fn(pid)
                        return
                except Exception:
                    pass

        # Respaldo: prellenar el buscador de la vista Productos
        for attr in ("buscar", "buscar_entry", "entry_buscar"):
            widget = getattr(pag, attr, None)
            if widget is not None and hasattr(widget, "delete"):
                try:
                    widget.delete(0, "end")
                    widget.insert(0, nombre)
                    if hasattr(pag, "filtrar"):
                        pag.filtrar()
                    return
                except Exception:
                    pass

    def _on_ajustar_stock(self, pid, delta: int):
        if pid is None:
            return
        db = self.app.db
        actualizado = False

        if hasattr(db, "cambiar_stock"):
            try:
                res = db.cambiar_stock(pid, delta)
                actualizado = True if res is None else bool(res)
            except ValueError:
                # Respaldo ante el bug de validación parcial en database.py
                actualizado = self._update_stock_directo(db, pid, delta)
            except Exception:
                actualizado = self._update_stock_directo(db, pid, delta)
        else:
            actualizado = self._update_stock_directo(db, pid, delta)

        if actualizado:
            signo = f"+{delta}" if delta > 0 else str(delta)
            self._mostrar_toast(f"✓ Stock actualizado ({signo})")
            self.refresh(forzar=True)
        else:
            self._mostrar_toast("No se pudo actualizar el stock", error=True)

    def _update_stock_directo(self, db, pid, delta: int) -> bool:
        conn = getattr(db, "conn", None)
        if conn is None or "stock" not in self._cols_productos:
            return False
        try:
            row = conn.execute(
                "SELECT stock FROM productos WHERE id = ?", (pid,)
            ).fetchone()
            if row is None:
                return False
            actual = _a_float(row[0], 0.0)
            nuevo = max(0, actual + delta)
            if isinstance(actual, float) and not actual.is_integer():
                nuevo_val = round(nuevo, 3)
            else:
                nuevo_val = int(round(nuevo))

            if "actualizado" in self._cols_productos:
                conn.execute(
                    "UPDATE productos SET stock = ?, actualizado = datetime('now', 'localtime') WHERE id = ?",
                    (nuevo_val, pid),
                )
            else:
                conn.execute(
                    "UPDATE productos SET stock = ? WHERE id = ?",
                    (nuevo_val, pid),
                )
            conn.commit()
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Caché de esquema y lectura optimizada de datos
    # ------------------------------------------------------------------

    def _asegurar_schema(self, db):
        conn = getattr(db, "conn", None)
        if conn is None:
            return
        cid = id(conn)
        if self._schema_conn_id == cid:
            return

        self._schema_conn_id = cid
        self._cols_productos = set()
        self._meta_ventas = None

        try:
            info = conn.execute("PRAGMA table_info(productos)").fetchall()
            self._cols_productos = {str(r[1]) for r in info}
        except Exception:
            self._cols_productos = set()

        # Auto-detección segura de tabla de ventas para el KPI del día
        try:
            tablas = {
                str(r[0]).lower(): str(r[0])
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            for cand in ("ventas", "tickets", "movimientos_venta"):
                if cand not in tablas:
                    continue
                real = tablas[cand]
                cols = {
                    str(r[1]).lower(): str(r[1])
                    for r in conn.execute(f"PRAGMA table_info({real})").fetchall()
                }
                col_total = next(
                    (cols[k] for k in ("total", "monto", "importe") if k in cols),
                    None,
                )
                col_fecha = next(
                    (
                        cols[k]
                        for k in ("fecha", "creado", "created_at", "fecha_hora")
                        if k in cols
                    ),
                    None,
                )
                if col_total and col_fecha:
                    col_estado = cols.get("estado")
                    col_anulada = cols.get("anulada") or cols.get("cancelada")
                    self._meta_ventas = {
                        "tabla": real,
                        "total": col_total,
                        "fecha": col_fecha,
                        "estado": col_estado,
                        "anulada": col_anulada,
                    }
                    break
        except Exception:
            self._meta_ventas = None

    def _obtener_ventas_hoy(self, db):
        if not self._meta_ventas:
            return None
        conn = getattr(db, "conn", None)
        if conn is None:
            return None
        m = self._meta_ventas
        hoy = date.today().isoformat()
        conds = [f"{m['fecha']} LIKE ?"]
        params: list = [f"{hoy}%"]
        if m["estado"]:
            conds.append(f"LOWER(COALESCE({m['estado']}, '')) NOT IN ('anulada', 'cancelada')")
        if m["anulada"]:
            conds.append(f"COALESCE({m['anulada']}, 0) = 0")
        where = " AND ".join(conds)
        try:
            row = conn.execute(
                f"SELECT COUNT(*), COALESCE(SUM({m['total']}), 0) FROM {m['tabla']} WHERE {where}",
                params,
            ).fetchone()
            if row is not None:
                return int(row[0] or 0), float(row[1] or 0.0)
        except Exception:
            return None
        return None

    def _obtener_info_respaldos(self, db):
        for metodo in ("listar_copias_todas", "listar_copias"):
            fn = getattr(db, metodo, None)
            if callable(fn):
                try:
                    copias = fn()
                    if isinstance(copias, (list, tuple)):
                        return len(copias)
                except Exception:
                    return None
        return None

    def _cargar_datos(self, db):
        self._asegurar_schema(db)

        umbral_def = 5
        try:
            umbral_def = max(0, _a_int(db.ajuste("umbral"), 5))
        except Exception:
            pass

        resumen_ext = {}
        if hasattr(db, "resumen"):
            try:
                res = db.resumen()
                if isinstance(res, dict):
                    resumen_ext = res
            except Exception:
                resumen_ext = {}

        conn = getattr(db, "conn", None)
        sel = [
            c
            for c in (
                "id",
                "nombre",
                "codigo",
                "categoria",
                "precio",
                "costo",
                "stock",
                "stock_min",
                "disponible",
            )
            if c in self._cols_productos
        ]

        filas = []
        if conn is not None and sel:
            try:
                where = (
                    "WHERE COALESCE(eliminado, 0) = 0"
                    if "eliminado" in self._cols_productos
                    else ""
                )
                sql = f"SELECT {', '.join(sel)} FROM productos {where}"
                for row in conn.execute(sql).fetchall():
                    filas.append(dict(zip(sel, row)))
            except Exception:
                filas = []

        total_calc = len(filas)
        disp_calc = 0
        bajo_calc = 0
        sin_calc = 0
        salud_ok = 0
        unidades = 0.0
        valor_venta = 0.0
        valor_costo = 0.0
        venta_con_costo = 0.0
        con_costo_cant = 0
        alertas: list[dict] = []

        for p in filas:
            stock = _a_float(p.get("stock"), 0.0)
            raw_min = p.get("stock_min")
            stock_min = (
                umbral_def
                if raw_min in (None, "")
                else _a_float(raw_min, umbral_def)
            )
            raw_disp = p.get("disponible")
            disponible = True if raw_disp is None else bool(raw_disp)
            precio = _a_float(p.get("precio"), 0.0)
            costo = _a_float(p.get("costo"), 0.0)

            p["_min_efectivo"] = stock_min
            p["_disponible"] = disponible

            if disponible and stock > 0:
                disp_calc += 1

            if stock <= 0:
                sin_calc += 1
                p["_severidad"] = 0
                alertas.append(p)
            elif stock <= stock_min:
                bajo_calc += 1
                p["_severidad"] = 1
                alertas.append(p)
            else:
                salud_ok += 1

            if costo > 0:
                con_costo_cant += 1

            if stock > 0:
                unidades += stock
                valor_venta += precio * stock
                if costo > 0:
                    valor_costo += costo * stock
                    venta_con_costo += precio * stock

        alertas.sort(
            key=lambda x: (
                x.get("_severidad", 1),
                _a_float(x.get("stock"), 0.0),
                str(x.get("nombre") or "").lower(),
            )
        )

        ext_total = _num_valido(resumen_ext, "total", "productos")
        ext_disp = _num_valido(resumen_ext, "disponibles", "activos")
        ext_bajo = _num_valido(resumen_ext, "bajo", "stock_bajo", "bajos")
        ext_sin = _num_valido(resumen_ext, "sin_stock", "agotados")
        ext_valor = _num_valido(resumen_ext, "valor", "capital")
        ext_costo = _num_valido(resumen_ext, "costo", "capital_costo", "valor_costo")
        ext_ganancia = _num_valido(resumen_ext, "ganancia", "ganancia_potencial")
        ext_con_costo = _num_valido(resumen_ext, "con_costo")

        costo_final = valor_costo if ext_costo is None else ext_costo
        venta_final = valor_venta if ext_valor is None else ext_valor
        ganancia_final = (
            (venta_con_costo - valor_costo)
            if ext_ganancia is None
            else ext_ganancia
        )
        base_margen = venta_con_costo if ext_costo is None else (costo_final + ganancia_final)
        margen_pct = (
            (ganancia_final / costo_final * 100.0)
            if costo_final > 0 and base_margen >= 0
            else 0.0
        )

        hay_costos = (
            con_costo_cant > 0
            or (ext_con_costo is not None and ext_con_costo > 0)
            or costo_final > 0
        )

        datos = {
            "total": int(ext_total) if ext_total is not None else total_calc,
            "disponibles": int(ext_disp) if ext_disp is not None else disp_calc,
            "bajo": int(ext_bajo) if ext_bajo is not None else bajo_calc,
            "sin_stock": int(ext_sin) if ext_sin is not None else sin_calc,
            "salud_ok": salud_ok,
            "valor": venta_final,
            "costo": costo_final,
            "ganancia": ganancia_final,
            "margen_pct": margen_pct,
            "hay_costos": hay_costos,
            "unidades": unidades,
            "con_costo": int(ext_con_costo) if ext_con_costo is not None else con_costo_cant,
            "ventas_hoy": self._obtener_ventas_hoy(db),
            "copias": self._obtener_info_respaldos(db),
        }
        return datos, alertas

    # ------------------------------------------------------------------
    # Refresco diferencial, barra de salud y filtrado pooled
    # ------------------------------------------------------------------

    def refresh(self, forzar: bool = False):
        if self._cerrado:
            return
        db = self.app.db
        self._actualizar_accesos()

        try:
            nombre_local = db.ajuste("nombre_local") or "Mi Local"
        except Exception:
            nombre_local = "Mi Local"
        try:
            moneda = db.ajuste("moneda") or "$"
        except Exception:
            moneda = "$"
        try:
            decimales = _a_int(db.ajuste("decimales"), 0)
        except Exception:
            decimales = 0

        es_vendedor = getattr(self.app, "perfil", "dueno") == "vendedor"
        modo_tema = "dark" if _es_oscuro() else "light"

        datos, alertas = self._cargar_datos(db)

        firma_alertas = tuple(
            (
                p.get("id"),
                p.get("nombre"),
                p.get("codigo"),
                p.get("categoria"),
                p.get("stock"),
                p.get("_min_efectivo"),
                p.get("precio"),
                p.get("_disponible"),
            )
            for p in alertas
        )
        firma = (
            nombre_local,
            moneda,
            decimales,
            es_vendedor,
            modo_tema,
            datos["total"],
            datos["disponibles"],
            datos["bajo"],
            datos["sin_stock"],
            round(datos["valor"], 2),
            round(datos["costo"], 2),
            round(datos["ganancia"], 2),
            datos["hay_costos"],
            round(datos["unidades"], 2),
            datos["ventas_hoy"],
            datos["copias"],
            firma_alertas,
        )

        if not forzar and firma == self._firma_estado:
            return

        self._firma_estado = firma
        self._moneda = moneda
        self._decimales = decimales
        self._es_vendedor = es_vendedor
        self._alertas_raw = alertas

        self.titulo.configure(text=nombre_local)

        # Badges opcionales en header (ventas hoy / respaldos)
        if datos["ventas_hoy"] is not None:
            cant_v, total_v = datos["ventas_hoy"]
            self.pill_ventas.configure(
                text=f"Hoy: {cant_v} venta{'s' if cant_v != 1 else ''} · {_dinero(total_v, moneda, decimales)}"
            )
            self.pill_ventas.pack(side="left", padx=(10, 0))
        else:
            self.pill_ventas.pack_forget()

        if datos["copias"] is not None and not es_vendedor:
            n_copias = datos["copias"]
            if n_copias > 0:
                self.pill_respaldo.configure(
                    text=f"● {n_copias} respaldo{'s' if n_copias != 1 else ''}",
                    fg_color=_OK_BG,
                    text_color=_OK,
                )
            else:
                self.pill_respaldo.configure(
                    text="● Sin respaldos",
                    fg_color=_WARN_BG,
                    text_color=_WARN,
                )
            self.pill_respaldo.pack(side="left", padx=(8, 0))
        else:
            self.pill_respaldo.pack_forget()

        # Ocultar alta rápida si es perfil vendedor
        if es_vendedor:
            self.btn_nuevo.pack_forget()
        elif not self.btn_nuevo.winfo_manager():
            self.btn_nuevo.pack(side="left", padx=(0, 8), before=self.btn_exportar)

        # KPIs principales
        total = max(0, datos["total"])
        pct = lambda n: f"{(n / total * 100):.0f}% del catálogo" if total > 0 else "Catálogo vacío"

        self.valores["total"].configure(text=str(total))
        self.subvalores["total"].configure(
            text=f"{_fmt_cant(datos['unidades'])} unidades en stock"
        )
        self.valores["disponibles"].configure(text=str(datos["disponibles"]))
        self.subvalores["disponibles"].configure(text=pct(datos["disponibles"]))
        self.valores["bajo"].configure(text=str(datos["bajo"]))
        self.subvalores["bajo"].configure(
            text="Por debajo del mínimo" if datos["bajo"] > 0 else "Todo en orden"
        )
        self.valores["sin_stock"].configure(text=str(datos["sin_stock"]))
        self.subvalores["sin_stock"].configure(
            text="Requieren reposición" if datos["sin_stock"] > 0 else "Sin agotados"
        )

        # Visibilidad dinámica de Capital al costo (grid_remove cuando no hay costos o es vendedor)
        col_cap = len(self._definicion_kpi)
        if datos["hay_costos"] and not es_vendedor:
            self.tarjetas.grid_columnconfigure(col_cap, weight=2)
            self.capital_card.grid()
            self.capital_valor.configure(
                text=_dinero(datos["costo"], moneda, decimales)
            )
            gan_txt = _dinero(datos["ganancia"], moneda, decimales)
            self.capital_detalle.configure(
                text=f"Ganancia potencial: {gan_txt} ({datos['margen_pct']:.1f}%)"
            )
            venta_txt = _dinero(datos["valor"], moneda, decimales)
            self.capital_extra.configure(
                text=f"Valor a precio de venta: {venta_txt}"
            )
        else:
            self.tarjetas.grid_columnconfigure(col_cap, weight=0)
            self.capital_card.grid_remove()

        # Barra de salud del inventario
        self._salud_actual = (
            datos["salud_ok"],
            datos["bajo"],
            datos["sin_stock"],
        )
        self.lbl_salud_leyenda.configure(
            text=(
                f"● Óptimo: {datos['salud_ok']}   "
                f"● Stock bajo: {datos['bajo']}   "
                f"● Sin stock: {datos['sin_stock']}"
            )
        )
        self._barra_firma = None
        self._redibujar_barra_salud()

        # Re-aplicar filtro y actualizar filas pooled
        self._aplicar_filtro()

    def _redibujar_barra_salud(self, _event=None):
        if self._cerrado:
            return
        w = max(0, int(self.canvas_salud.winfo_width()))
        h = max(6, int(self.canvas_salud.winfo_height()))
        modo = "dark" if _es_oscuro() else "light"
        firma = (w, h, modo, self._salud_actual)
        if w < 10 or firma == self._barra_firma:
            return
        self._barra_firma = firma

        self.canvas_salud.configure(bg=_resolver_color(T.CARD))
        self.canvas_salud.delete("all")

        ok, bajo, sin = self._salud_actual
        total = ok + bajo + sin
        if total <= 0:
            self.canvas_salud.create_rectangle(
                0, 0, w, h, fill=_resolver_color(_TRACK), outline=""
            )
            return

        x = 0.0
        for cant, color in ((ok, _OK), (bajo, _WARN), (sin, _ERR)):
            if cant <= 0:
                continue
            ancho = w * (cant / total)
            self.canvas_salud.create_rectangle(
                x, 0, x + ancho, h, fill=_resolver_color(color), outline=""
            )
            x += ancho

    def _al_cambiar_filtro(self):
        self._limite_visibles = _PASO_ALERTAS
        self._aplicar_filtro()

    def _programar_filtro(self):
        if self._debounce_id is not None:
            try:
                self.after_cancel(self._debounce_id)
            except Exception:
                pass
        self._debounce_id = self.after(150, self._ejecutar_filtro_debounced)

    def _ejecutar_filtro_debounced(self):
        self._debounce_id = None
        if self._cerrado:
            return
        self._limite_visibles = _PASO_ALERTAS
        self._aplicar_filtro()

    def _mostrar_mas(self):
        self._limite_visibles += _PASO_ALERTAS
        self._renderizar_filas()

    def _aplicar_filtro(self):
        modo = self.filtro_seg.get()
        texto = self.buscar_entry.get().strip().lower()

        filtradas = []
        for p in self._alertas_raw:
            sev = p.get("_severidad", 1)
            if modo == "Sin stock" and sev != 0:
                continue
            if modo == "Stock bajo" and sev != 1:
                continue
            if texto:
                nom = str(p.get("nombre") or "").lower()
                cod = str(p.get("codigo") or "").lower()
                cat = str(p.get("categoria") or "").lower()
                if texto not in nom and texto not in cod and texto not in cat:
                    continue
            filtradas.append(p)

        self._alertas_filtradas = filtradas
        total_raw = len(self._alertas_raw)
        self.badge_alertas.configure(
            text=str(total_raw),
            fg_color=_ERR_BG if total_raw > 0 else _OK_BG,
            text_color=_ERR if total_raw > 0 else _OK,
        )
        self._renderizar_filas()

    def _renderizar_filas(self):
        visibles = self._alertas_filtradas[: self._limite_visibles]
        n = len(visibles)

        if n == 0:
            for fila in self._pool_filas:
                fila.ocultar()
            msg = (
                "No hay alertas que coincidan con el filtro."
                if self._alertas_raw
                else "Todo el catálogo está por encima del stock mínimo."
            )
            self._lbl_vacio.configure(text=msg)
            self._lbl_vacio.grid(row=0, column=0, sticky="w", padx=8, pady=14)
            self.lbl_pie.configure(text="")
            self.btn_ver_mas.grid_remove()
            return

        self._lbl_vacio.grid_remove()

        while len(self._pool_filas) < n:
            nueva = _FilaAlerta(
                self.lista_alertas,
                on_stock=self._on_ajustar_stock,
                on_editar=self._on_editar_producto,
            )
            self._pool_filas.append(nueva)

        for i in range(n):
            fila = self._pool_filas[i]
            fila.actualizar(
                visibles[i], self._moneda, self._decimales, self._es_vendedor
            )
            fila.mostrar_en(i)

        for i in range(n, len(self._pool_filas)):
            self._pool_filas[i].ocultar()

        total_f = len(self._alertas_filtradas)
        self.lbl_pie.configure(
            text=f"Mostrando {n} de {total_f} producto{'s' if total_f != 1 else ''}"
        )
        if n < total_f:
            self.btn_ver_mas.configure(
                text=f"Mostrar más ({min(_PASO_ALERTAS, total_f - n)})"
            )
            self.btn_ver_mas.grid(row=0, column=1, sticky="e")
        else:
            self.btn_ver_mas.grid_remove()

    def _mostrar_toast(self, texto: str, error: bool = False):
        if self._cerrado:
            return
        if self._toast_id is not None:
            try:
                self.after_cancel(self._toast_id)
            except Exception:
                pass
        self.lbl_toast.configure(
            text=texto,
            text_color=_ERR if error else _OK,
        )
        self._toast_id = self.after(2600, self._limpiar_toast)

    def _limpiar_toast(self):
        self._toast_id = None
        if not self._cerrado:
            try:
                if self.winfo_exists():
                    self.lbl_toast.configure(text="")
            except Exception:
                pass

    def destroy(self):
        self._cerrado = True
        for attr in ("_debounce_id", "_toast_id"):
            tid = getattr(self, attr, None)
            if tid is not None:
                try:
                    self.after_cancel(tid)
                except Exception:
                    pass
                setattr(self, attr, None)
        super().destroy()