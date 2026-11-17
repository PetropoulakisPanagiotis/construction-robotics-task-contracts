import os
import math
import fitz  # PyMuPDF
from PIL import Image, ImageFilter, ImageOps, ImageDraw


def render_pdf_page(pdf_path, page_number=0, zoom=2.5):
    """
    Render one PDF page to a PIL image.
    page_number is 0-based.
    """
    doc = fitz.open(pdf_path)
    if page_number < 0 or page_number >= len(doc):
        raise ValueError(f"Page {page_number} out of range. PDF has {len(doc)} pages.")

    page = doc.load_page(page_number)
    mat = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    mode = "RGB"
    img = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
    return img


def make_rounded_mask(size, radius=16):
    """
    Rounded rectangle alpha mask.
    """
    w, h = size
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, w, h), radius=radius, fill=255)
    return mask


def make_floating_paper(
    page_img,
    rotation_deg=-3,
    shadow_blur=20,
    shadow_offset=(18, 22),
    shadow_opacity=90,
    margin=80,
    rounded_corners=10
):
    """
    Create a transparent PNG of the page with shadow and slight rotation.
    """
    page_img = page_img.convert("RGBA")

    # Optional rounded corners
    if rounded_corners > 0:
        mask = make_rounded_mask(page_img.size, radius=rounded_corners)
        page_img.putalpha(mask)
    else:
        alpha = Image.new("L", page_img.size, 255)
        page_img.putalpha(alpha)

    # Rotate page
    rotated_page = page_img.rotate(rotation_deg, expand=True, resample=Image.Resampling.BICUBIC)

    # Create shadow from page alpha
    alpha = rotated_page.getchannel("A")
    shadow = Image.new("RGBA", rotated_page.size, (0, 0, 0, 0))
    shadow_layer = Image.new("RGBA", rotated_page.size, (0, 0, 0, shadow_opacity))
    shadow.putalpha(alpha)
    shadow = Image.composite(shadow_layer, Image.new("RGBA", rotated_page.size, (0, 0, 0, 0)), alpha)
    shadow = shadow.filter(ImageFilter.GaussianBlur(shadow_blur))

    # Canvas size
    w, h = rotated_page.size
    canvas_w = w + abs(shadow_offset[0]) + margin * 2
    canvas_h = h + abs(shadow_offset[1]) + margin * 2
    canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))

    # Positions
    page_x = margin
    page_y = margin
    shadow_x = page_x + shadow_offset[0]
    shadow_y = page_y + shadow_offset[1]

    # Paste shadow then page
    canvas.alpha_composite(shadow, (shadow_x, shadow_y))
    canvas.alpha_composite(rotated_page, (page_x, page_y))

    # Crop tightly around visible content
    bbox = canvas.getbbox()
    if bbox:
        canvas = canvas.crop(bbox)

    return canvas


def create_soft_gradient_background(size, top=(245, 247, 250), bottom=(225, 230, 238)):
    """
    Create a subtle vertical gradient background.
    """
    w, h = size
    bg = Image.new("RGB", size, top)
    draw = ImageDraw.Draw(bg)

    for y in range(h):
        t = y / max(h - 1, 1)
        r = int(top[0] * (1 - t) + bottom[0] * t)
        g = int(top[1] * (1 - t) + bottom[1] * t)
        b = int(top[2] * (1 - t) + bottom[2] * t)
        draw.line((0, y, w, y), fill=(r, g, b))

    return bg


def place_on_slide(
    floating_png,
    slide_size=(1920, 1080),
    scale=0.82,
    align="center"
):
    """
    Place the transparent floating page onto a 16:9 slide background.
    align options: 'center', 'right'
    """
    bg = create_soft_gradient_background(slide_size).convert("RGBA")
    fg = floating_png.convert("RGBA")

    # Resize while preserving aspect ratio
    max_w = int(slide_size[0] * scale)
    max_h = int(slide_size[1] * scale)

    fg.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)

    if align == "right":
        x = int(slide_size[0] * 0.56)
        y = (slide_size[1] - fg.height) // 2
    else:
        x = (slide_size[0] - fg.width) // 2
        y = (slide_size[1] - fg.height) // 2

    bg.alpha_composite(fg, (x, y))
    return bg.convert("RGB")


def export_snapshot(
    pdf_path,
    page_number,
    out_transparent,
    out_slide,
    zoom=2.8,
    rotation_deg=-3
):
    """
    Full pipeline:
    - render PDF page
    - make transparent floating PNG
    - make slide-ready 16:9 image
    """
    page_img = render_pdf_page(pdf_path, page_number=page_number, zoom=zoom)

    floating = make_floating_paper(
        page_img,
        rotation_deg=rotation_deg,
        shadow_blur=22,
        shadow_offset=(18, 22),
        shadow_opacity=95,
        margin=100,
        rounded_corners=10,
    )

    floating.save(out_transparent)

    slide = place_on_slide(
        floating,
        slide_size=(1920, 1080),
        scale=0.78,
        align="center",  # change to "right" if you want it on the right side
    )
    slide.save(out_slide)

    print(f"Saved transparent floating PNG: {out_transparent}")
    print(f"Saved slide-ready image:       {out_slide}")


if __name__ == "__main__":
    # -------------------------
    # EDIT THESE VALUES
    # -------------------------
    pdf_path = "/home/tubvcms-re-ws05/Downloads/expose_final.pdf"   # your PDF
    page_number = 0                 # 0 = first page, 1 = second page, etc.

    out_transparent = "first_page_floating_transparent.png"
    out_slide = "first_page_slide_ready.png"

    export_snapshot(
        pdf_path=pdf_path,
        page_number=page_number,
        out_transparent=out_transparent,
        out_slide=out_slide,
        zoom=2.8,
        rotation_deg=-3
    )
