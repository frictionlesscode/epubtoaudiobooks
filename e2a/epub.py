"""Read an EPUB package: metadata, spine, table of contents, cover."""
import posixpath
import re
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import unquote

from lxml import etree, html

from e2a.model import BookMeta, TocEntry

NS = {"opf": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/",
      "c": "urn:oasis:names:tc:opendocument:xmlns:container", "x": "http://www.w3.org/1999/xhtml",
      "ncx": "http://www.daisy.org/z3986/2005/ncx/", "epub": "http://www.idpf.org/2007/ops"}
EPUB_TYPE = "{http://www.idpf.org/2007/ops}type"
IMAGE_EXTS = (".jpg", ".jpeg", ".png")


@dataclass
class Epub:
    meta: BookMeta
    spine: list[str]
    toc: list[TocEntry]
    cover: bytes | None
    zf: zipfile.ZipFile
    root: str  # OPF directory inside the zip, "" or "OEBPS/"

    def read(self, href: str) -> bytes:
        return self.zf.read(self.root + unquote(href))


def _text(el) -> str:
    return " ".join("".join(el.itertext()).split())


def _resolve(base_href: str, link: str) -> tuple[str, str | None]:
    path, _, frag = unquote(link).partition("#")
    full = posixpath.normpath(posixpath.join(posixpath.dirname(base_href), path)) if path else base_href
    return full, frag or None


def _valid_isbn(d: str) -> bool:
    if len(d) == 13 and d.isdigit():
        return sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(d)) % 10 == 0
    if len(d) == 10 and d[:9].isdigit() and (d[9].isdigit() or d[9] == "X"):
        return sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(d)) % 11 == 0
    return False


def isbn_from_filename(name: str) -> str | None:
    for m in re.finditer(r"(?<![\dX])(97[89][\d-]{10,14}|\d[\d-]{8,11}[\dX])(?![\dX])", name):
        d = m.group(1).replace("-", "")
        if _valid_isbn(d):
            return d
    return None


def meta_from_filename(name: str) -> dict[str, str]:
    """Long download-style names: "Title_Subtitle -- Author, Publisher -- Year -- ...". ":" is written as "_"."""
    stem = Path(name).stem
    if " -- " not in stem:
        # ponytail: "X - Y" is read as "Author - Title" (the usual download name); only used when the book has no metadata
        m = re.fullmatch(r"(.+?) - (.+)", stem)
        return {"title": m.group(2).strip(), "author": m.group(1).strip()} if m else {"title": stem}
    fields = [f.strip() for f in stem.split(" -- ")]
    parts = re.split(r"[:_]", fields[0], maxsplit=1)
    out = {"title": parts[0].strip()}
    if len(parts) > 1 and parts[1].strip():
        out["subtitle"] = parts[1].strip()
    author, _, publisher = fields[1].partition(",") if len(fields) > 1 else ("", "", "")
    if author.strip():
        out["author"] = author.strip()
    if publisher.strip():
        out["publisher"] = publisher.strip()
    year = next((f for f in fields[2:] if re.fullmatch(r"(19|20)\d\d", f)), None)
    if year:
        out["year"] = year
    return out


def fill_meta(meta: BookMeta, path: Path) -> BookMeta:
    """Fill empty metadata fields from the file name; never replace what the book says."""
    f = meta_from_filename(Path(path).name)
    same_book = not meta.title or meta.title == Path(path).stem or meta.title.lower() == f["title"].lower()
    return replace(meta,
                   title=f["title"] if not meta.title or meta.title == Path(path).stem else meta.title,
                   subtitle=meta.subtitle or (f.get("subtitle") if same_book else None),
                   authors=meta.authors or ([f["author"]] if "author" in f else []),
                   publisher=meta.publisher or f.get("publisher"),
                   year=meta.year or f.get("year"))


def _description(raw: str | None) -> str | None:
    if not raw or not raw.strip():
        return None
    frag = html.fragment_fromstring(raw, create_parent="div")
    blocks = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote"}
    paras = [_text(el) for el in frag.iter() if el.tag in blocks and not any(c.tag in blocks for c in el)]
    paras = [p for p in paras if p]
    return "\n\n".join(paras) if paras else (_text(frag) or None)


def _meta(opf) -> BookMeta:
    md = opf.find("opf:metadata", NS)
    first = lambda tag: next((_text(e) for e in md.findall(f"dc:{tag}", NS) if _text(e)), None)
    full_title = first("title") or "Untitled"
    title, _, subtitle = full_title.partition(": ")
    roles = {m.get("refines", "").lstrip("#"): m.text for m in md.findall("opf:meta[@property='role']", NS)}
    authors = [_text(c) for c in md.findall("dc:creator", NS)
               if (c.get(f"{{{NS['opf']}}}role") or roles.get(c.get("id"), "aut")) == "aut" and _text(c)]
    isbn = None
    for e in md.findall("dc:identifier", NS):
        d = re.sub(r"^(urn:)?isbn:", "", _text(e), flags=re.I).replace("-", "")
        if _valid_isbn(d):
            isbn = d
            break
    date = first("date")
    year = m.group(0) if date and (m := re.search(r"\d{4}", date)) else None
    raw_desc = next((e.text for e in md.findall("dc:description", NS) if e.text), None)
    genres = [s for s in (_text(e) for e in md.findall("dc:subject", NS)) if s and not s.endswith(":")]
    return BookMeta(title.strip(), subtitle.strip() or None, authors, first("publisher"), year,
                    _description(raw_desc), isbn, first("language"), genres)


def _nav_toc(doc, nav_href: str) -> list[TocEntry]:
    out: list[TocEntry] = []
    nav = next((n for n in doc.iter("{%s}nav" % NS["x"]) if "toc" in (n.get(EPUB_TYPE) or "").split()), None)
    if nav is None:
        return out

    def walk(ol, depth, parent):
        for li in ol.findall("x:li", NS):
            a = li.find("x:a", NS)
            label = a if a is not None else li.find("x:span", NS)
            idx = parent
            if a is not None and a.get("href"):
                href, frag = _resolve(nav_href, a.get("href"))
                out.append(TocEntry(_text(label), href, frag, depth, parent))
                idx = len(out) - 1
            sub = li.find("x:ol", NS)
            if sub is not None:
                walk(sub, depth + 1, idx)

    ol = nav.find("x:ol", NS)
    if ol is not None:
        walk(ol, 0, None)
    return out


def _ncx_toc(doc, ncx_href: str) -> list[TocEntry]:
    out: list[TocEntry] = []

    def walk(el, depth, parent):
        for np_ in el.findall("ncx:navPoint", NS):
            href, frag = _resolve(ncx_href, np_.find("ncx:content", NS).get("src"))
            out.append(TocEntry(_text(np_.find("ncx:navLabel", NS)), href, frag, depth, parent))
            walk(np_, depth + 1, len(out) - 1)

    walk(doc.find("ncx:navMap", NS), 0, None)
    return out


def load_epub(path: Path) -> Epub:
    zf = zipfile.ZipFile(path)
    try:
        container = etree.fromstring(zf.read("META-INF/container.xml"))
        opf_path = container.find(".//c:rootfile", NS).get("full-path")
        root = posixpath.dirname(opf_path)
        root = root + "/" if root else ""
        opf = etree.fromstring(zf.read(opf_path))
        items = {i.get("id"): i for i in opf.find("opf:manifest", NS)}
        spine = [unquote(items[r.get("idref")].get("href")) for r in opf.find("opf:spine", NS) if r.get("idref") in items]
        parser = etree.XMLParser(recover=True)
        read = lambda href: etree.fromstring(zf.read(root + unquote(href)), parser)

        toc: list[TocEntry] = []
        nav = next((i for i in items.values() if "nav" in (i.get("properties") or "").split()), None)
        if nav is not None:
            toc = _nav_toc(read(nav.get("href")), unquote(nav.get("href")))
        if not toc:
            ncx = next((i for i in items.values() if i.get("media-type") == "application/x-dtbncx+xml"), None)
            if ncx is not None:
                toc = _ncx_toc(read(ncx.get("href")), unquote(ncx.get("href")))

        cover_item = next((i for i in items.values() if "cover-image" in (i.get("properties") or "").split()), None)
        if cover_item is None:
            m = opf.find("opf:metadata/opf:meta[@name='cover']", NS)
            cover_item = items.get(m.get("content")) if m is not None else None
        cover = None
        if cover_item is not None:
            try:
                cover = zf.read(root + unquote(cover_item.get("href")))
            except KeyError:
                cover = None
        return Epub(_meta(opf), spine, toc, cover, zf, root)
    except BaseException:
        zf.close()   # don't keep a broken book's file locked
        raise


def find_cover(cover: bytes | None, meta: BookMeta, epub_path: Path) -> tuple[bytes | None, str]:
    if cover:
        return cover, "epub"
    folder = Path(epub_path).parent
    images = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS)
    title = meta.title.lower()
    stem = Path(epub_path).stem.lower()
    for match in (lambda p: p.stem.lower() in ("cover", "folder"),
                  lambda p: p.stem.lower() == stem or p.stem.lower().startswith(title)):
        hit = next((p for p in images if match(p)), None)
        if hit:
            return hit.read_bytes(), f"folder: {hit.name}"
    return None, "missing"
