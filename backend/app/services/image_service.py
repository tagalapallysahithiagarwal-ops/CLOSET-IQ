"""Local image inspection. Color extraction is real; categorization is user supplied."""
from io import BytesIO
from PIL import Image, ImageOps

def inspect_image(data: bytes) -> dict:
    image = ImageOps.exif_transpose(Image.open(BytesIO(data))).convert("RGB")
    width, height = image.size
    image.thumbnail((128, 128))
    colors = image.quantize(colors=5).convert("RGB").getcolors(128 * 128) or []
    colors.sort(reverse=True)
    palette = []
    for _, rgb in colors[:5]:
        hex_color = "#%02x%02x%02x" % rgb
        palette.append({"hex": hex_color, "rgb": list(rgb)})
    return {"width": width, "height": height, "dominant_colors": palette, "method": "Pillow 5-color quantization"}

def normalize_for_clothsy(data: bytes) -> bytes:
    """Orient, resize and encode an image to a metadata-free JPEG <= 4 MB."""
    image = ImageOps.exif_transpose(Image.open(BytesIO(data)))
    if image.mode in ("RGBA", "LA") or "transparency" in image.info:
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, "white")
        background.paste(rgba, mask=rgba.getchannel("A"))
        image = background
    else:
        image = image.convert("RGB")
    image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
    quality = 88
    output = BytesIO()
    while quality >= 60:
        output.seek(0); output.truncate(0)
        image.save(output, format="JPEG", quality=quality, optimize=True, progressive=True)
        if output.tell() <= 4 * 1024 * 1024:
            return output.getvalue()
        quality -= 7
    raise ValueError("The image could not be compressed below Clothsy's 4 MB limit.")
