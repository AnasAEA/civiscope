"""Small PDFs built in code for the PDF tests (the repository does not accept PDF files).

Each page is a list of lines set in Helvetica with WinAnsi encoding, so French accents survive.
An empty string leaves a blank line, which ends a paragraph. A page given as None has no text
layer at all, like a scan.
"""

import io

from pypdf import PdfReader, PdfWriter


def _string(line: str) -> bytes:
    raw = line.encode("cp1252")
    out = bytearray(b"(")
    for byte in raw:
        if byte in b"\\()":
            out += b"\\" + bytes([byte])
        elif byte > 126 or byte < 32:
            out += b"\\%03o" % byte
        else:
            out.append(byte)
    return bytes(out + b")")


def _content(lines: list[str] | None) -> bytes:
    if lines is None:
        return b"0.5 g 72 72 400 600 re f"  # a grey rectangle: an image-like page, no text
    stream = bytearray(b"BT /F1 11 Tf 14 TL 72 760 Td\n")
    for line in lines:
        stream += (_string(line) + b" Tj T*\n") if line else b"T*\n"
    return bytes(stream + b"ET")


def build_pdf(
    pages: list[list[str] | None],
    *,
    title: str | None = None,
    created: str | None = None,
    lang: str | None = None,
) -> bytes:
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog = add(b"")  # filled once the page tree number is known
    tree = add(b"")
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    kids = []
    for lines in pages:
        content = _content(lines)
        stream = add(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        kids.append(
            add(
                b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 595 842] "
                b"/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>"
                % (tree, font, stream)
            )
        )
    language = b" /Lang %s" % _string(lang) if lang else b""
    objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R%s >>" % (tree, language)
    refs = b" ".join(b"%d 0 R" % kid for kid in kids)
    objects[tree - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (refs, len(kids))
    info_entries = b""
    if title:
        info_entries += b" /Title " + _string(title)
    if created:
        info_entries += b" /CreationDate " + _string(created)
    info = add(b"<<%s >>" % info_entries) if info_entries else None

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    trailer = b"<< /Size %d /Root %d 0 R" % (len(objects) + 1, catalog)
    if info:
        trailer += b" /Info %d 0 R" % info
    out += b"trailer\n" + trailer + b" >>\nstartxref\n%d\n%%%%EOF\n" % xref
    return bytes(out)


def encrypted(pdf: bytes) -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
    writer.encrypt(user_password="reader", owner_password="owner", algorithm="RC4-128")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()
