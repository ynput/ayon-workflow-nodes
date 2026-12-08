""" A small PDF writer for reports: text in the standard Helvetica fonts,
lines, filled boxes and JPEG images. No dependency beyond the standard
library, so it runs on any runner.
"""
import datetime
import zlib
from typing import List, Optional, Tuple

PAGE_WIDTH, PAGE_HEIGHT = 595.0, 842.0  # A4 in points

# Helvetica glyph widths (1/1000 em) for the printable ASCII characters.
_WIDTHS = [
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333,
    278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278,
    584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278,
    500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944,
    667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556,
    278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500,
    278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
]


def text_width(text: str, size: float, bold: bool = False) -> float:
    """ The width of a text in points, close enough to wrap lines.
    """
    total = 0
    for char in text:
        code = ord(char)
        total += _WIDTHS[code - 32] if 32 <= code <= 126 else 556
    return total * size / 1000.0 * (1.06 if bold else 1.0)


def wrap(text: str, width: float, size: float, bold: bool = False,
         max_lines: Optional[int] = None) -> List[str]:
    """ Lines of a text that fit in a width, the last one cut with an
    ellipsis when there are more than max_lines.
    """
    lines: List[str] = []
    for paragraph in (text or "").splitlines() or [""]:
        line = ""
        for word in paragraph.split(" "):
            candidate = f"{line} {word}" if line else word
            if text_width(candidate, size, bold) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
            while text_width(word, size, bold) > width and len(word) > 1:
                cut = len(word)
                while cut > 1 and text_width(word[:cut], size, bold) > width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        lines.append(line)
    if max_lines is not None and len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and text_width(last + "...", size, bold) > width:
            last = last[:-1]
        lines[-1] = last + "..."
    return lines


def _escape(text: str) -> bytes:
    data = text.encode("cp1252", errors="replace")
    return (
        data.replace(b"\\", b"\\\\")
        .replace(b"(", b"\\(")
        .replace(b")", b"\\)")
        .replace(b"\r", b"").replace(b"\n", b" ")
    )


def jpeg_size(data: bytes) -> Optional[Tuple[int, int, int]]:
    """ (width, height, components) of a JPEG, None when it is not one.
    """
    if not data.startswith(b"\xff\xd8"):
        return None
    index = 2
    while index + 9 < len(data):
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            index += 2
            continue
        length = int.from_bytes(data[index + 2:index + 4], "big")
        # start of frame markers, not DHT (C4), JPG (C8) or DAC (CC)
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height = int.from_bytes(data[index + 5:index + 7], "big")
            width = int.from_bytes(data[index + 7:index + 9], "big")
            components = data[index + 9]
            return width, height, components
        index += 2 + length
    return None


class PdfDocument:
    """ Pages of drawing commands, written as a PDF file.

    Coordinates are in points from the top left corner of the page.
    """

    def __init__(self, title: str = ""):
        self.title = title
        self._pages: List[List[bytes]] = []
        self._images: List[Tuple[bytes, int, int, int]] = []
        self._page_images: List[set] = []
        self.new_page()

    def new_page(self):
        self._pages.append([])
        self._page_images.append(set())

    @property
    def _ops(self) -> List[bytes]:
        return self._pages[-1]

    def text(self, x: float, y: float, text: str, size: float = 10,
             bold: bool = False,
             color: Tuple[float, float, float] = (0, 0, 0)):
        font = b"/F2" if bold else b"/F1"
        r, g, b = color
        self._ops.append(
            b"BT %s %.2f Tf %.3f %.3f %.3f rg %.2f %.2f Td (%s) Tj ET" % (
                font, size, r, g, b, x, PAGE_HEIGHT - y - size, _escape(text)
            )
        )

    def rect(self, x: float, y: float, width: float, height: float,
             fill: Tuple[float, float, float] = (0.9, 0.9, 0.9)):
        r, g, b = fill
        self._ops.append(b"%.3f %.3f %.3f rg %.2f %.2f %.2f %.2f re f" % (
            r, g, b, x, PAGE_HEIGHT - y - height, width, height
        ))

    def line(self, x1: float, y1: float, x2: float, y2: float,
             gray: float = 0.8, width: float = 0.5):
        self._ops.append(b"%.3f G %.2f w %.2f %.2f m %.2f %.2f l S" % (
            gray, width, x1, PAGE_HEIGHT - y1, x2, PAGE_HEIGHT - y2
        ))

    def image(self, x: float, y: float, width: float, height: float,
              jpeg: bytes) -> bool:
        """ Draw a JPEG fitted in the box, False when it is not a JPEG.
        """
        size = jpeg_size(jpeg)
        if size is None:
            return False
        pixel_width, pixel_height, components = size
        if not pixel_width or not pixel_height:
            return False
        scale = min(width / pixel_width, height / pixel_height)
        draw_w, draw_h = pixel_width * scale, pixel_height * scale
        left = x + (width - draw_w) / 2
        top = y + (height - draw_h) / 2
        self._images.append((jpeg, pixel_width, pixel_height, components))
        number = len(self._images)
        self._page_images[-1].add(number)
        self._ops.append(b"q %.2f 0 0 %.2f %.2f %.2f cm /Im%d Do Q" % (
            draw_w, draw_h, left, PAGE_HEIGHT - top - draw_h, number
        ))
        return True

    def save(self, path: str):
        objects: List[bytes] = []

        def add(data: bytes) -> int:
            objects.append(data)
            return len(objects)

        catalog = add(b"")  # filled once the pages are known
        pages_id = add(b"")
        font_regular = add(
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
            b"/Encoding /WinAnsiEncoding >>"
        )
        font_bold = add(
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold "
            b"/Encoding /WinAnsiEncoding >>"
        )
        image_ids = []
        for jpeg, width, height, components in self._images:
            colorspace = {1: b"/DeviceGray", 4: b"/DeviceCMYK"}.get(
                components, b"/DeviceRGB"
            )
            decode = b" /Decode [1 0 1 0 1 0 1 0]" if components == 4 else b""
            image_ids.append(add(
                b"<< /Type /XObject /Subtype /Image /Width %d /Height %d "
                b"/ColorSpace %s /BitsPerComponent 8 /Filter /DCTDecode%s "
                b"/Length %d >>\nstream\n" % (
                    width, height, colorspace, decode, len(jpeg)
                ) + jpeg + b"\nendstream"
            ))

        page_ids = []
        for ops, images in zip(self._pages, self._page_images):
            content = zlib.compress(b"\n".join(ops))
            content_id = add(
                b"<< /Length %d /Filter /FlateDecode >>\nstream\n"
                % len(content) + content + b"\nendstream"
            )
            xobjects = b" ".join(
                b"/Im%d %d 0 R" % (n, image_ids[n - 1]) for n in sorted(images)
            )
            page_ids.append(add(
                b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] "
                b"/Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> "
                b"/XObject << %s >> >> /Contents %d 0 R >>" % (
                    pages_id, PAGE_WIDTH, PAGE_HEIGHT, font_regular,
                    font_bold, xobjects, content_id,
                )
            ))

        objects[pages_id - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
            b" ".join(b"%d 0 R" % i for i in page_ids), len(page_ids)
        )
        objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id
        stamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        info = add(b"<< /Title (%s) /Producer (AYON Workflow) "
                   b"/CreationDate (D:%s) >>" % (
                       _escape(self.title), stamp.encode()))

        output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for number, data in enumerate(objects, start=1):
            offsets.append(len(output))
            output += b"%d 0 obj\n" % number + data + b"\nendobj\n"
        xref = len(output)
        output += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
        for offset in offsets:
            output += b"%010d 00000 n \n" % offset
        output += (
            b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\n"
            b"startxref\n%d\n%%%%EOF\n" % (
                len(objects) + 1, catalog, info, xref
            )
        )
        with open(path, "wb") as stream:
            stream.write(bytes(output))
