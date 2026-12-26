"""Colores (claro, oscuro) y tipografías."""
import sys

import customtkinter as ctk

BG = ("#F1F5F9", "#0F172A")
CARD = ("#FFFFFF", "#1E293B")
SIDEBAR = ("#E2E8F0", "#111C31")
BORDER = ("#CBD5E1", "#334155")
DIVIDER = ("#CBD5E1", "#263348")
INPUT = ("#F8FAFC", "#0F172A")
HOVER = ("#D4DCE7", "#334155")
TEXT = ("#0F172A", "#F1F5F9")
MUTED = ("#475569", "#94A3B8")
ACCENT = "#3B82F6"
ACCENT_HOVER = "#2563EB"
SELECTED = ("#BFDBFE", "#3B82F6")  # fondo de pestañas y filtros activos
SELECTED_HOVER = ("#93C5FD", "#2563EB")
DANGER = "#DC2626"
DANGER_HOVER = "#B91C1C"
INFO_BG = ("#DBEAFE", "#1E3A8A")
INFO_TEXT = ("#1E40AF", "#BFDBFE")

# estado: (texto, fondo, color del texto)
ESTADOS = {
    "ok": ("Disponible", ("#DCFCE7", "#14532D"), ("#166534", "#86EFAC")),
    "bajo": ("Stock bajo", ("#FEF3C7", "#57400B"), ("#92400E", "#FCD34D")),
    "sin": ("Sin stock", ("#FEE2E2", "#5F1D1D"), ("#991B1B", "#FCA5A5")),
}

# tipo de toast: (icono, fondo, color del texto, borde)
TOAST_ESTILOS = {
    "ok": ("✓", ("#DCFCE7", "#14532D"), ("#166534", "#86EFAC"), ("#86EFAC", "#166534")),
    "info": ("ℹ", INFO_BG, INFO_TEXT, ("#93C5FD", "#2563EB")),
    "warn": ("⚠", ("#FEF3C7", "#57400B"), ("#92400E", "#FCD34D"), ("#FCD34D", "#B45309")),
    "error": ("✕", ("#FEE2E2", "#5F1D1D"), ("#991B1B", "#FCA5A5"), ("#FCA5A5", "#B91C1C")),
}

FAMILY = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
if sys.platform == "win32":
    MONO_FAMILY = "Consolas"
elif sys.platform == "darwin":
    MONO_FAMILY = "Menlo"
else:
    MONO_FAMILY = "DejaVu Sans Mono"


def color(valor) -> str:
    """Resuelve un par (claro, oscuro) o un hex simple según el modo activo."""
    if isinstance(valor, (tuple, list)):
        try:
            modo = str(ctk.get_appearance_mode()).lower()
        except Exception:
            modo = "dark"
        idx = 1 if modo == "dark" else 0
        return valor[idx]
    return valor


def font(size: int = 13, bold: bool = False):
    return (FAMILY, size, "bold" if bold else "normal")


def font_mono(size: int = 11, bold: bool = False):
    return (MONO_FAMILY, size, "bold" if bold else "normal")