"""Lecture des pages scannées avec la reconnaissance de texte intégrée à Windows : tout reste sur l'ordinateur."""
import asyncio
import re

import pypdfium2.raw as pdfium_c

LANGUAGE = "fr-FR"
DPI = 220
MIN_WORDS = 5  # en dessous, on essaie de tourner la page
GOOD_SHARE = 0.75
# Mesuré sur des scans de plus en plus mauvais : 95 % de mots justes à 150 ppp, 82 % à 130, 56 % ou moins à 110
MIN_DPI = 145
MIN_QUALITY = 0.9  # en dessous, la page est ignorée : le texte serait trompeur
WORD = re.compile(r"^[«(\"'’]*[A-Za-zÀ-ÿœŒ]{2,}([-'’][A-Za-zÀ-ÿœŒ]+)*[»)\"'’.,;:!?]*$")
NUMBER = re.compile(r"^[«(]*[\d.,/%€°:-]+[»).,;:]*$|^[àaày&]$", re.I)

try:
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter
except ImportError:  # autre système que Windows
    OcrEngine = None


def is_available() -> bool:
    return OcrEngine is not None and OcrEngine.is_language_supported(Language(LANGUAGE))


def quality(text: str) -> float:
    """Part des mots qui ressemblent à de vrais mots ou à des nombres : un scan mal lu donne des suites de signes."""
    words = text.split()
    return sum(bool(WORD.match(w) or NUMBER.match(w)) for w in words) / len(words) if words else 0.0


def _read_image(image) -> str:
    limit = OcrEngine.max_image_dimension
    if max(image.size) > limit:
        image.thumbnail((limit, limit))
    writer = DataWriter()
    writer.write_bytes(image.convert("RGBA").tobytes("raw", "BGRA"))
    bitmap = SoftwareBitmap.create_copy_with_alpha_from_buffer(
        writer.detach_buffer(), BitmapPixelFormat.BGRA8, image.width, image.height, BitmapAlphaMode.IGNORE)

    async def recognize():
        return await OcrEngine.try_create_from_language(Language(LANGUAGE)).recognize_async(bitmap)

    return "\n".join(line.text for line in asyncio.run(recognize()).lines)


def page_dpi(page) -> float:
    """Résolution de la plus grande image de la page, en points par pouce."""
    best = 0.0
    for item in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE], max_depth=3):
        left, bottom, right, top = item.get_bounds()
        width, height = item.get_px_size()
        if right - left > page.get_width() / 3:  # pas un logo ni une signature
            best = max(best, max(width, height) / max(right - left, top - bottom) * 72)
    return best


def read_page(page) -> str:
    return read_image(page.render(scale=DPI / 72).to_pil())


def read_image(image) -> str:
    """Texte d'une image. Une page scannée de côté ou à l'envers est redressée."""
    image = image.convert("RGB")
    best = _read_image(image)
    if len(best.split()) < MIN_WORDS or quality(best) < GOOD_SHARE:
        for angle in (90, 270, 180):
            text = _read_image(image.rotate(angle, expand=True))
            if len(text.split()) * quality(text) > len(best.split()) * quality(best):
                best = text
    return best
