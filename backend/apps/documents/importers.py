"""Import TXT, MD, DOCX et PDF en mémoire : le fichier n'est jamais écrit ni conservé (RM-12)."""

import io
import re
import zipfile

from charset_normalizer import from_bytes

from apps.documents import segmentation
from apps.documents.blocks import block
from config.env import get_env
from core import errors

FORMATS = {".txt": "txt", ".md": "markdown", ".markdown": "markdown", ".docx": "docx", ".pdf": "pdf"}
MAX_UNCOMPRESSED = 50 * 1024 * 1024
MAX_ENTRIES = 1000


def decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        best = from_bytes(data, cp_isolation=["cp1252", "latin_1", "utf_16"]).best()
        if best is None:
            raise errors.FileUnreadable("Encodage du fichier non reconnu.") from None
        return str(best)


def import_file(filename: str, data: bytes) -> tuple[str, list[dict], list[str], int | None]:
    """Renvoie (format, blocs, avertissements, nombre de pages)."""
    env = get_env()
    if len(data) > env.max_upload_mb * 1024 * 1024:
        raise errors.FileTooLarge(max_mb=env.max_upload_mb)
    extension = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    fmt = FORMATS.get(extension)
    if not fmt:
        raise errors.UnsupportedFormat(accepted=sorted(FORMATS))
    warnings: list[str] = []
    pages = None
    if fmt in ("txt", "markdown"):
        if data.startswith((b"%PDF", b"PK\x03\x04", b"MZ", b"\x7fELF")) or (b"\x00" in data[:4096]
                                                                          and not data.startswith((b"\xff\xfe", b"\xfe\xff"))):
            raise errors.UnsupportedFormat("Le contenu du fichier ne correspond pas à son extension.")
        text = decode(data)
        blocks = segmentation.from_markdown(text) if fmt == "markdown" else segmentation.from_text(text)
        if fmt == "markdown" and re.search(r"<[a-zA-Z!][^>]*>", text):
            warnings.append("HTML intégré ignoré")
    elif fmt == "docx":
        blocks = _import_docx(data, warnings)
    else:
        blocks, pages = _import_pdf(data, warnings)
    if not any((b.get("text") or "").strip() or b.get("rows") for b in blocks):
        raise errors.EmptyDocument()
    return fmt, blocks, warnings, pages


# --- DOCX ---------------------------------------------------------------------
def _check_zip(data: bytes):
    if not data.startswith(b"PK\x03\x04"):
        raise errors.UnsupportedFormat("Le contenu du fichier ne correspond pas à son extension.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ENTRIES or sum(i.file_size for i in infos) > MAX_UNCOMPRESSED:
                raise errors.FileUnreadable("Archive DOCX anormalement volumineuse.")
            names = {i.filename for i in infos}
    except zipfile.BadZipFile as exc:
        raise errors.FileUnreadable() from exc
    if "word/document.xml" not in names:
        raise errors.UnsupportedFormat("Ce fichier n'est pas un document Word.")
    return names


def _import_docx(data: bytes, warnings: list[str]) -> list[dict]:
    import docx
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    names = _check_zip(data)
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:  # python-docx lève des types variés sur un fichier corrompu
        raise errors.FileUnreadable() from exc

    images = sum(n.startswith("word/media/") for n in names)
    if images:
        warnings.append(f"{images} image(s) ignorée(s)")
    if "word/comments.xml" in names:
        warnings.append("Commentaires ignorés")
    if any(n.startswith(("word/header", "word/footer")) for n in names):
        warnings.append("En-têtes et pieds de page ignorés")
    if any(n in names for n in ("word/footnotes.xml", "word/endnotes.xml")):
        warnings.append("Notes ignorées")

    hidden = 0
    blocks: list[dict] = []

    def paragraph_text(paragraph) -> str:
        nonlocal hidden
        parts = []
        for run in paragraph._p.iter(qn("w:r")):
            properties = run.find(qn("w:rPr"))
            vanish = properties.find(qn("w:vanish")) if properties is not None else None
            if vanish is not None and vanish.get(qn("w:val")) not in ("0", "false"):
                hidden += 1
                continue
            for node in run:
                if node.tag == qn("w:t"):
                    parts.append(node.text or "")
                elif node.tag in (qn("w:tab"), qn("w:br")):
                    parts.append(" ")
        return segmentation.normalize_text("".join(parts)).strip()

    for element in document.element.body.iterchildren():
        if element.tag == qn("w:p"):
            paragraph = Paragraph(element, document)
            text = paragraph_text(paragraph)
            if not text:
                continue
            style = (paragraph.style.name if paragraph.style is not None else "") or ""
            lower = style.lower()
            heading = re.match(r"(?:heading|titre) ?(\d)", lower)
            numbered = element.pPr is not None and element.pPr.find(qn("w:numPr")) is not None
            bullet = re.match(r"^[-•]\s+(.*)$", text)
            if lower in ("title", "titre"):
                blocks.append(block("heading", text, level=1))
            elif heading:
                blocks.append(block("heading", text, level=min(3, max(1, int(heading[1])))))
            elif "list" in lower or "liste" in lower or numbered:
                blocks.append(block("list_item", text, level=0, ordered="number" in lower or "numéro" in lower))
            elif bullet:
                blocks.append(block("list_item", bullet[1], level=0, ordered=False))
            elif "quote" in lower or "citation" in lower:
                blocks.append(block("quote", text))
            else:
                blocks.append(block("paragraph", text))
        elif element.tag == qn("w:tbl"):
            table = Table(element, document)
            rows = [[" ".join(paragraph_text(p) for p in cell.paragraphs).strip() for cell in row.cells]
                    for row in table.rows]
            if rows:
                blocks.append(block("table", rows=rows))
                warnings.append("Tableau importé en lecture seule")
    if hidden:
        warnings.append("Texte masqué exclu de l'import")
    return segmentation.promote_title(blocks)


# --- PDF ------------------------------------------------------------------------
def _import_pdf(data: bytes, warnings: list[str]) -> tuple[list[dict], int]:
    from pypdf import PdfReader

    if not data.startswith(b"%PDF"):
        raise errors.UnsupportedFormat("Le contenu du fichier ne correspond pas à son extension.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise errors.FileUnreadable("PDF protégé par mot de passe.")
        count = len(reader.pages)
        if count > get_env().max_pdf_pages:
            raise errors.FileTooLarge(f"PDF de plus de {get_env().max_pdf_pages} pages.")
        pages = [page.extract_text() or "" for page in reader.pages]
    except errors.AppError:
        raise
    except Exception as exc:
        raise errors.FileUnreadable() from exc
    if len("".join(pages).strip()) < 10:
        raise errors.PdfNoText()

    # En-têtes et pieds répétés sur plus de la moitié des pages (heuristique)
    if count > 2:
        edges: dict[str, int] = {}
        for page in pages:
            lines = [line.strip() for line in page.split("\n") if line.strip()]
            for line in set(lines[:1] + lines[-1:]):
                edges[line] = edges.get(line, 0) + 1
        repeated = {line for line, n in edges.items() if n > count / 2}
        if repeated:
            pages = ["\n".join(line for line in p.split("\n") if line.strip() not in repeated) for p in pages]
            warnings.append("En-têtes et pieds de page répétés supprimés")

    text = "\n\n".join(pages)
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # césures de fin de ligne
    # Une ligne vide ou une fin de phrase termine le paragraphe ; les puces commencent un bloc.
    paragraphs: list[str] = []
    current = ""
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            if current:
                paragraphs.append(current)
            current = ""
        elif re.match(r"^([-•*]|\d{1,3}[.)])\s", line):
            if current:
                paragraphs.append(current)
            current = line
        elif current and (current[-1] in ".!?:" or (len(current) < 60 and line[:1].isupper())):
            paragraphs.append(current)
            current = line
        else:
            current = f"{current} {line}".strip()
    if current:
        paragraphs.append(current)
    warnings.append("Ordre de lecture reconstitué automatiquement : à vérifier")
    return segmentation.from_text("\n\n".join(paragraphs)), count
