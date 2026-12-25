from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

# Toma el color de acento real de tu tema (si falla, usa azul oscuro de respaldo)
color = "#2563EB"
try:
    from ui import theme as T
    acento = getattr(T, "ACCENT", None)
    if isinstance(acento, (tuple, list)) and len(acento) >= 2:
        color = acento[1]
    elif isinstance(acento, str):
        color = acento
except Exception:
    pass

size = 1024
img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
draw = ImageDraw.Draw(img)

# Cuadrado redondeado con la misma proporción que el badge 34x34 (radio 8)
draw.rounded_rectangle(
    [0, 0, size - 1, size - 1],
    radius=int(size * 0.235),
    fill=color,
)

font = None
for ruta in (r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf"):
    if Path(ruta).exists():
        font = ImageFont.truetype(ruta, int(size * 0.44))
        break
if font is None:
    font = ImageFont.load_default(size=int(size * 0.44))

draw.text((size // 2, size // 2), "GL", font=font, fill="#FFFFFF", anchor="mm")

# Redimensionado suave y guardado multi-tamaño para Windows (.ico)
img_256 = img.resize((256, 256), Image.Resampling.LANCZOS)
img_256.save(
    "icono.ico",
    format="ICO",
    sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
)
print(f"Listo: icono.ico generado con color {color}")