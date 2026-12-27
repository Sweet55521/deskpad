"""Read-only material indexing and display-coordinate figure localization."""
import csv
import io
import json
import re
from pathlib import Path

if __package__:
    from .flight_io import read_text, sha
else:
    from flight_io import read_text, sha

PAPER_EXTS = (".pdf", ".md", ".txt", ".tex", ".csv", ".tsv", ".json")
IMAGE_EXTS = (".png", ".jpg", ".jpeg")
FIG = re.compile(r"(?:\bFig(?:ure)?\.?|图)\s*([A-Z]?\d+)([a-z]?)", re.I)
LEGEND = re.compile(r"^\s*(?:Fig(?:ure)?\.?|Table|图|表)\s*[A-Z]?\d+", re.I)


def _engine():
    try:
        import pymupdf as pdf
    except ImportError:
        try:
            import fitz as pdf
        except ImportError:
            raise ValueError("缺少 PyMuPDF，PDF 有待核实") from None
    return pdf


def _lines(page, engine):
    """Extract individual lines so PDF blocks joining two columns cannot interleave them."""
    lines = []
    flags = getattr(engine, "TEXTFLAGS_TEXT", 3)
    for block in page.get_text("dict", flags=flags).get("blocks", ()):
        for line in block.get("lines", ()):
            text = "".join(span.get("text", "") for span in line["spans"]).strip()
            if text:
                lines.append((engine.Rect(line["bbox"]), text))
    # Find a central gutter with evidence on both sides. Spanning headings split
    # the page into successive regions, each read down the left then the right.
    bounds = page.rect * page.derotation_matrix
    def order(item):
        return item[0].y0, item[0].x0
    lines.sort(key=order)
    best = None
    for pct in range(35, 66):
        split = bounds.x0 + bounds.width * pct / 100
        left = [b for b, _ in lines if b.x1 <= split]
        right = [b for b, _ in lines if b.x0 >= split]
        spanning = len(lines) - len(left) - len(right)
        if min(len(left), len(right)) < 2 or spanning > max(2, len(lines) * .25):
            continue
        if min(left[-1].y1, right[-1].y1) < max(left[0].y0, right[0].y0):
            continue
        score = (min(len(left), len(right)) - spanning, -abs(pct - 50))
        if best is None or score > best[0]:
            best = (score, split)
    if best is None:
        return lines
    split = best[1]
    ordered, left, right = [], [], []
    for item in lines:
        rect = item[0]
        if rect.x1 <= split:
            left.append(item)
        elif rect.x0 >= split:
            right.append(item)
        else:
            ordered.extend(left + right + [item])
            left, right = [], []
    return ordered + left + right


def _vector_clusters(page, engine, bounds):
    """Merge neighboring paths, including horizontal/vertical (zero-area) axes."""
    paths = []
    for drawing in page.get_drawings():
        r = engine.Rect(drawing["rect"])
        if r.is_infinite or r.get_area() >= .94 * bounds.get_area():
            continue
        pad = max(.5, min(3, (drawing.get("width") or 0) / 2))
        r = (r + (-pad, -pad, pad, pad)) & bounds
        if not r.is_empty:
            paths.append(r)
    active, finished = [], []
    for rect in sorted(paths, key=lambda r: r.y0):
        remaining = []
        for existing in active:
            if existing.y1 + 7 < rect.y0:
                finished.append(existing)
            else:
                remaining.append(existing)
        active = remaining
        # The merged extent may touch another path processed before this one.
        while True:
            halo = rect + (-7, -7, 7, 7)
            hits = [other for other in active if halo.intersects(other)]
            if not hits:
                break
            active = [other for other in active if not halo.intersects(other)]
            for other in hits:
                rect |= other
        active.append(rect)
    return [r for r in finished + active if min(r.width, r.height) >= 3
            and 45 <= r.get_area() < .94 * bounds.get_area()]


def _bar_runs(boxes, captions):
    """Unconnected bars often share a baseline but no axes. Respect distinct captions."""
    def owner(box):
        matches = []
        for label, text in captions:
            gap = label.y0 - box.y1
            overlap = min(box.x1, label.x1) - max(box.x0, label.x0)
            if -5 <= gap <= max(90, box.height * .5) and overlap > 0:
                matches.append((abs(gap), abs(box.x0 - label.x0), text))
        return min(matches)[-1] if matches else ""

    for horizontal in (False, True):
        groups = []
        for box in sorted(boxes, key=lambda r: r.y0 if horizontal else r.x0):
            label = owner(box)
            for i in range(len(groups) - 1, -1, -1):
                prev, caption = groups[i]
                gap = box.y0 - prev.y1 if horizontal else box.x0 - prev.x1
                if gap < 0:
                    continue
                thick = box.height if horizontal else box.width
                if gap > min(78, max(32, thick * 3)):
                    continue
                if caption and label and caption != label:
                    continue
                if horizontal:
                    aligned = min(abs(box.x0 - prev.x0), abs(box.x1 - prev.x1)) <= 3
                else:
                    aligned = min(abs(box.y0 - prev.y0), abs(box.y1 - prev.y1)) <= 3
                if aligned:
                    groups[i] = (prev | box, caption or label)
                    break
            else:
                groups.append((box, label))
        boxes = [box for box, _ in groups]
    return [r for r in boxes if min(r.width, r.height) >= 10 and r.get_area() >= 350]


def _figures(page, engine, lines, warnings=None):
    bounds = page.rect * page.derotation_matrix
    captions = [(r, s) for r, s in lines if FIG.match(s)]
    found = []
    try:
        pictures = {tuple(v["bbox"]) for v in page.get_image_info() if v["width"] * v["height"] >= 1024}
        for raw in sorted(pictures):
            rect = engine.Rect(raw) & bounds
            if not rect.is_empty:
                found.append(("raster", rect))
    except Exception as exc:
        if warnings is not None:
            warnings.append(f"第 {page.number + 1} 页光栅图读取失败（{type(exc).__name__}）")
    try:
        vectors = _bar_runs(_vector_clusters(page, engine, bounds), captions)
    except Exception as exc:
        vectors = []
        if warnings is not None:
            warnings.append(f"第 {page.number + 1} 页矢量图读取失败（{type(exc).__name__}）")
    for rect in vectors:
        # Include touching tick labels, but never absorb unrelated paragraphs or captions.
        halo = rect + (-18, -10, 18, 14)
        padded = rect + (-2, -2, 2, 2)
        for label, text in lines:
            if (not LEGEND.match(text) and len(text) <= 36 and label.width < rect.width * .8
                    and halo.intersects(label)):
                padded |= label
        found.append(("vector", padded & bounds))
    result = []
    for kind, rect in found:
        matches = []
        for caption, text in captions:
            overlap = min(rect.x1, caption.x1) - max(rect.x0, caption.x0)
            gap = caption.y0 - rect.y1
            if overlap >= .45 * min(rect.width, caption.width) and -5 <= gap <= max(90, rect.height * .5):
                matches.append((abs(gap), abs(rect.x0 - caption.x0), text))
        distance, _, label = min(matches) if matches else (float("inf"), 0, "")
        result.append((kind, rect * page.rotation_matrix, label, distance))
    return result


def figure_candidates(page, engine, lines=None, warnings=None):
    if lines is None:
        lines = _lines(page, engine)
    width, height = page.rect.width, page.rect.height
    result = []
    for kind, box, caption, _ in _figures(page, engine, lines, warnings):
        coords = [min(1, max(0, x / dim)) for x, dim in zip(box, (width, height, width, height))]
        result.append(dict(type=kind, crop=coords, caption=caption))
    return result


def figure_box(page, row, engine):
    found = _figures(page, engine, _lines(page, engine))
    if len(found) == 1:
        return found[0][1]
    target = FIG.search(row.get("cite", "")) or FIG.search(row.get("quote", ""))
    ranked = []
    for _, box, text, gap in found:
        label = FIG.match(text)
        if not label or not target or label[1].casefold() != target[1].casefold():
            continue
        if label[2] and target[2] and label[2].casefold() != target[2].casefold():
            continue
        ranked.append((gap, box))
    ranked.sort(key=lambda pair: pair[0])
    if not ranked or (len(ranked) > 1 and ranked[1][0] - ranked[0][0] < 2):
        raise ValueError("图像范围或同栏题注不唯一，请指定图框")
    return ranked[0][1]


def _pdf_pages(path, warnings, figures):
    engine = _engine()
    pages = []
    with engine.open(path) as document:
        if document.needs_pass:
            raise ValueError("加密 PDF 需解密后再核对")
        for number in range(len(document)):
            body, candidates = "", []
            try:
                page = document[number]
                lines = _lines(page, engine)
                body = "\n".join(text for _, text in lines)
                if figures:
                    candidates = figure_candidates(page, engine, lines, warnings)
            except Exception as exc:
                warnings.append(f"第 {number + 1} 页解析失败（{type(exc).__name__}）")
            if not body.strip():
                warnings.append(f"第 {number + 1} 页无文本层，可能为扫描页，待 OCR")
            pages.append(_record(number + 1, body, candidates))
    return pages


def _record(number, body, figures):
    return dict(leaf=number, body=body, captions=[s.strip() for s in body.splitlines() if LEGEND.match(s)],
                figure_candidates=figures)


def page_text(path):
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".pdf":
        return [p["body"] for p in _pdf_pages(path, [], False)]
    body = read_text(path)
    if ext == ".json":
        json.loads(body)
    return body.split("\f")


def image_png(path, info_only=False):
    """Decode only image attachments. Preserve the source pixels and orientation."""
    from PIL import Image, ImageOps
    if path.suffix.lower() not in IMAGE_EXTS:
        raise ValueError("独立图件须为 PNG 或 JPEG")
    with Image.open(path) as original:
        if original.format not in ("PNG", "JPEG"):
            raise ValueError("独立图件编码与扩展名不符")
        original.load()
        image = ImageOps.exif_transpose(original)
        if info_only:
            return dict(width=image.width, height=image.height, format=original.format)
        stream = io.BytesIO()
        if image.mode == "CMYK":
            image = image.convert("RGB")
        image.save(stream, format="PNG")
        return stream.getvalue()


def source_index(path, page_text=page_text):
    path = Path(path)
    ext = path.suffix.lower()
    warnings = []
    result = dict(paper=path.name, sha256=sha(path), pages=[], warnings=warnings)
    if ext in IMAGE_EXTS:
        result.update(image=image_png(path, True))
        result["pages"] = [_record(1, "", [dict(type="raster", crop=path.name, caption="")])]
    elif ext == ".pdf":
        result["pages"] = _pdf_pages(path, warnings, True)
    else:
        result["pages"] = [_record(i, body, []) for i, body in enumerate(page_text(path), 1)]
        if not any(p["body"].strip() for p in result["pages"]):
            warnings.append("原文无文本层，待 OCR，未推断页内证据")
        if ext in (".csv", ".tsv"):
            for page in result["pages"]:
                reader = csv.reader(io.StringIO(page["body"]), delimiter="," if ext == ".csv" else "\t", strict=True)
                page["columns"] = next(reader, [])
                page["data_rows"] = sum(1 for _ in reader)
    return result
