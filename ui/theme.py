"""Colores (claro, oscuro) y tipografías."""
BG = ("#F1F5F9", "#0F172A")
CARD = ("#FFFFFF", "#1E293B")
SIDEBAR = ("#E2E8F0", "#111C31")
BORDER = ("#CBD5E1", "#334155")
INPUT = ("#F8FAFC", "#0F172A")
HOVER = ("#E2E8F0", "#334155")
TEXT = ("#0F172A", "#F1F5F9")
MUTED = ("#475569", "#94A3B8")
ACCENT = "#3B82F6"
ACCENT_HOVER = "#2563EB"
SELECTED = ("#BFDBFE", "#3B82F6")  # fondo de pestañas y filtros activos
SELECTED_HOVER = ("#93C5FD", "#2563EB")
DANGER = "#DC2626"
DANGER_HOVER = "#B91C1C"

# estado: (texto, fondo, color del texto)
ESTADOS = {
    "ok": ("Disponible", ("#DCFCE7", "#14532D"), ("#166534", "#86EFAC")),
    "bajo": ("Stock bajo", ("#FEF3C7", "#57400B"), ("#92400E", "#FCD34D")),
    "sin": ("Sin stock", ("#FEE2E2", "#5F1D1D"), ("#991B1B", "#FCA5A5")),
}

FAMILY = "Segoe UI"


def font(size: int = 13, bold: bool = False):
    return (FAMILY, size, "bold" if bold else "normal")
