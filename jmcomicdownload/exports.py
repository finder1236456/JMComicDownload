"""Ordered exports. Only publish complete files, even after an interrupted run."""

from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from struct import pack
import zlib


@contextmanager
def atomic_file(target: Path):
    # Keep the image suffix so the original JM client chooses the right encoder.
    from tempfile import NamedTemporaryFile

    with NamedTemporaryFile(
        prefix=f".{target.stem}.",
        suffix=f".part{target.suffix}",
        dir=target.parent,
        delete=False,
    ) as handle:
        temp = Path(handle.name)
    try:
        yield temp
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def rgb_page(path):
    from PIL import Image

    with Image.open(path) as src:
        if "A" in src.getbands() or "transparency" in src.info:
            rgba = src.convert("RGBA")
            page = Image.new("RGB", src.size, "white")
            page.paste(rgba, mask=rgba.getchannel("A"))
            return page
        return src.convert("RGB")


def make_zip(target, pages, progress):
    from PIL import Image
    from zipfile import ZipFile

    with ZipFile(target, "w") as archive:
        for i, path in enumerate(pages):
            progress(i)
            name = f"{path.parent.name}/{path.stem}.png"
            with Image.open(path) as src:
                if src.format == "PNG":
                    archive.write(path, name)
                    continue
                # Encode directly into the archive, keeping the original file untouched.
                alpha = "A" in src.getbands() or "transparency" in src.info
                with src.convert("RGBA" if alpha else "RGB") as page:
                    with archive.open(name, "w") as out:
                        page.save(out, format="PNG", compress_level=3)


def make_pdf(target, pages, progress):
    from PIL import Image
    from reportlab.pdfgen.canvas import Canvas

    doc = Canvas(str(target), pageCompression=1)
    doc.setTitle(target.stem.strip(".").split(".")[0])
    for i, path in enumerate(pages):
        progress(i)
        # Pass a JPEG stream to ReportLab so page streams stay compact on large albums.
        stream = BytesIO()
        with Image.open(path) as src:
            if src.format == "JPEG" and src.mode in {"RGB", "L"}:
                stream.write(path.read_bytes())
            else:
                with rgb_page(path) as rgb:
                    rgb.save(stream, "JPEG", quality=95, subsampling=0)
        stream.seek(0)
        with Image.open(stream) as page:
            w, h = page.size
            scale = min(0.75, 14400 / max(w, h))
            size = (w * scale, h * scale)
            doc.setPageSize(size)
            doc.drawInlineImage(page, 0, 0, *size)
            doc.showPage()
    doc.save()


def chunk(out, kind, data):
    out.write(pack(">I", len(data)))
    out.write(kind)
    out.write(data)
    out.write(pack(">I", zlib.crc32(data, zlib.crc32(kind))))


def make_png(target, pages, progress):
    """Stream RGB scanlines in a single PNG zlib stream, with no full-size canvas."""
    from PIL import Image

    width = height = 0
    for path in pages:
        with Image.open(path) as src:
            width = max(width, src.width)
            height += src.height
    if max(width, height) > 0x7FFFFFFF:
        raise ValueError("长图超出 PNG 尺寸上限")
    compressor = zlib.compressobj(3)
    with target.open("wb") as out:
        out.write(b"\x89PNG\r\n\x1a\n")
        chunk(out, b"IHDR", pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        for index, path in enumerate(pages):
            progress(index)
            with rgb_page(path) as page:
                margin = width - page.width
                left = b"\0" + b"\xff" * (3 * (margin // 2))
                right = b"\xff" * (3 * (margin - margin // 2))
                stride = 3 * page.width
                for y in range(0, page.height, 64):
                    strip = page.crop(
                        (0, y, page.width, min(y + 64, page.height))
                    ).tobytes()
                    rows = b"".join(
                        left + strip[p : p + stride] + right
                        for p in range(0, len(strip), stride)
                    )
                    data = compressor.compress(rows)
                    if data:
                        chunk(out, b"IDAT", data)
        chunk(out, b"IDAT", compressor.flush())
        chunk(out, b"IEND", b"")


WRITERS = {"zip": make_zip, "pdf": make_pdf, "png": make_png}
