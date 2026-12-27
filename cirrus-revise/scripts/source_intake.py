"""原件只读。版式编号直接取自 OOXML，裁图坐标为 PDF 点，原点在左上。"""
import argparse, csv, io, json, math, re
from pathlib import Path
from xml.etree import ElementTree as X
from zipfile import ZipFile

if __package__:
    from .flight_io import atomic_write, load_json, read_text
    from .part_witness import NS, digest, insist, under
else:
    from flight_io import atomic_write, load_json, read_text
    from part_witness import NS, digest, insist, under


def _order(inbox):
    path = under(inbox, "artifacts/slide-workorder.json")
    return load_json(path) if path.is_file() and not path.is_symlink() else {}


def _fields(data, prefix=""):
    if isinstance(data, dict):
        for key, item in data.items():
            yield from _fields(item, prefix+"."+key.lower())
    elif isinstance(data, list):
        for item in data:
            yield from _fields(item, prefix)
    else:
        yield prefix, str(data)


def target_seconds(inbox):
    """只对工单中标明单位的目标时长做换算。"""
    for key, value in _fields(_order(inbox)):
        if not re.search(r"duration|tim(e|ing)|talk|minutes|seconds|时长|用时|分钟|秒", key):
            continue
        if hit := re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(min(?:ute)?s?|m|分钟?|s(?:ec(?:ond)?s?)?|秒)?\s*", value, re.I):
            unit = (hit[2] or key).lower()
            if re.search(r"min|分钟?|^m$", unit):
                return float(hit[1])*60
            if re.search(r"sec|秒|^s$", unit):
                return float(hit[1])


def compose_hint(case, task, inbox, decks):
    """模板适配时区分目标与参考稿，普通修订仍由原定位逻辑处理。"""
    result = dict(route="compose", leaves=[])
    if not decks:
        return result
    order = _order(inbox)
    fields = [*_fields(order), *_fields(case)]
    def named(role):
        return [d for d in decks if any(re.search(role, k) and
                v.replace("\\", "/").removeprefix("/input/") in (d, Path(d).name) for k, v in fields)]
    targets = named(r"template|模板|母版|target_deck")
    originals = named(r"original|source|starting|reference|原稿|参考稿")
    if not targets:
        targets = [d for d in decks if re.search(r"template|模板|母版|\.potx$", Path(d).name, re.I)]
    if len(targets) != 1 and len(originals) == 1 and len(decks) == 2:
        targets = [d for d in decks if d not in originals]
    brief = str(task)+" "+json.dumps(order, ensure_ascii=False)
    if len(targets) != 1 or case.get("route") == "revise":
        return None
    use = (case.get("route") == "compose" or len(decks) == 1 and targets[0].lower().endswith(".potx")
           or named(r"template|模板|母版|target_deck")
           or re.search(r"套版|套用|适配|重构|迁移|换版|按.{0,30}模板|基于.{0,30}模板|套入|迁入|rebuild|adapt|"
                        r"restyle|migrat|reformat|compose|(?:use|apply|using).{0,50}template", brief, re.I))
    if not use or re.search(r"(?:不|无需|禁止)(?:使用|套用|更换|用)?模板|不用套版|without (?:a )?template", brief, re.I):
        return None
    result["basis"] = targets[0]
    candidates = [d for d in (originals or decks) if d not in targets and d.lower().endswith(".pptx")]
    if len(candidates) == 1:
        result["reference_deck"] = candidates[0]
    return result


def _pdf():
    try:
        import pymupdf as pdf
    except ImportError:
        import fitz as pdf
    return pdf


def _size(w, h):
    return dict(width=w, height=h, aspect_ratio=round(w/h, 6))


def _images(page):
    seen = set()
    for xref, _, w, h, *_ in page.get_images(full=True):
        if xref and xref not in seen:
            seen.add(xref)
            yield dict(xref=xref, **_size(w, h))


def _paper(path):
    with _pdf().open(path) as doc:
        pages = []
        for i, page in enumerate(doc, 1):
            text = page.get_text()
            headings = [line.strip() for line in text.splitlines() if len(line) < 100 and re.match(
                r"^(?:\d+(?:\.\d+)*[ .、]+\D|摘要|引言|结论|结果|讨论|abstract|introduction|methods|results|discussion|conclusion)", line, re.I)]
            pages.append(dict(page=i, headings=headings, summary=" ".join(text.split())[:200], images=list(_images(page))))
        return dict(page_count=len(doc), toc=doc.get_toc(), pages=pages)


def _deck(path):
    layouts = []
    with ZipFile(path) as z:
        for key in z.namelist():
            if hit := re.fullmatch(r"ppt/slideLayouts/slideLayout(\d+)\.xml", key):
                root = X.fromstring(z.read(key))
                content = root.find("p:cSld", NS)
                name = content.get("name") if content is not None else None
                placeholders = [dict(idx=int(ph.get("idx", 0)), type=ph.get("type", "obj"))
                                for ph in root.findall(".//p:ph", NS)]
                layouts.append(dict(layout=int(hit[1]), name=name or root.get("matchingName", ""), placeholders=placeholders))
        return dict(layouts=sorted(layouts, key=lambda row: row["layout"]),
                    media=sorted(k for k in z.namelist() if k.startswith("ppt/media/") and not k.endswith("/")))


def _columns(header, second=()):
    names, units = [], {}
    for cell in header:
        if isinstance(cell, dict):
            name = str(cell.get("name", cell.get("label", cell.get("key", ""))))
            if cell.get("unit"):
                units[name] = cell["unit"]
        else:
            name = str(cell if cell is not None else "").strip()
        names.append(name)
        if hit := re.search(r"[（(\[]([^()（）\[\]]+)[）)\]]$|[/／]\s*([^\s]+)$", name):
            units.setdefault(name, hit[1] or hit[2])
    if second and str(second[0]).strip().lower() in ("单位", "unit", "units"):
        units.update((k, str(v)) for k, v in zip(names[1:], second[1:]) if v)
    return dict(headers=names, units=units)


def _data(path):
    ext = path.suffix.lower()
    if ext == ".xlsx":
        from openpyxl import load_workbook
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            return dict(sheets={s.title: _columns(*list(s.iter_rows(max_row=2, values_only=True)))
                                for s in book if s.max_row})
        finally:
            book.close()
    if ext in (".csv", ".tsv"):
        rows = csv.reader(io.StringIO(read_text(path)), delimiter="\t" if ext == ".tsv" else ",")
        return _columns(next(rows, []), next(rows, []))
    data = load_json(path)
    obj = data if isinstance(data, dict) else {}
    rows = obj.get("data", obj.get("rows", obj.get("records", data)))
    first = rows[0] if isinstance(rows, list) and rows else obj
    header = obj.get("headers", obj.get("columns", first if isinstance(first, (dict, list)) else []))
    info = _columns(header or [])
    if "units" in obj:
        info["units"] = obj["units"]
    if path.name == "slide-workorder.json":
        info["workorder"] = data
    return info


def _write(path, obj):
    insist(not path.is_symlink() and not (path.exists() and path.stat().st_nlink > 1), "工作区存在链接 "+path.name)
    atomic_write(path, (json.dumps(obj, ensure_ascii=False, indent=2)+"\n").encode())


def _files(inbox):
    for path in sorted(inbox.rglob("*")):
        if path.is_file() and not path.is_symlink() and inbox in path.resolve().parents and not path.name.startswith("~$"):
            yield path, path.relative_to(inbox).as_posix(), path.suffix.lower()


def inventory(inbox, work):
    """保留原 shape_index 的按页数组，另按相对路径索引材料。"""
    docs, lines = {}, ["", "## 研究材料与模板（material_index.json）"]
    for path, name, ext in _files(inbox):
        try:
            if ext == ".pdf":
                row = _paper(path)
            elif ext in (".pptx", ".potx"):
                row = _deck(path)
            elif ext in (".png", ".jpg", ".jpeg"):
                from PIL import Image
                with Image.open(path) as im:
                    row = _size(*im.size)
            elif ext in (".csv", ".tsv", ".xlsx", ".json"):
                row = _data(path)
            else:
                continue
        except Exception as exc:
            row = dict(error=f"{type(exc).__name__}: {exc}")
        docs[name] = row
        lines.append("### "+name)
        for key, value in row.items():
            for item in (value if key in ("pages", "layouts", "media") else [value]):
                lines.append(f"- {key} " + json.dumps(item, ensure_ascii=False))
    _write(work/"material_index.json", docs)
    return lines


def extract(argv):
    parser = argparse.ArgumentParser(description="原件只读，PDF 裁框为左上起算的 x y 宽 高，单位为点")
    for key, default in (("input", "/input"), ("work", "/app/work"), ("output", "/app/output")):
        parser.add_argument("--"+key, type=Path, default=Path(default))
    parser.add_argument("--pdf")
    parser.add_argument("--page", type=int)
    parser.add_argument("--rect", nargs=4, type=float)
    parser.add_argument("--dpi", type=int, default=240)
    opts = parser.parse_args(argv)
    inbox, work, out = (p.resolve() for p in (opts.input, opts.work, opts.output))
    insist(inbox.is_dir() and not any(work.is_relative_to(p) or p.is_relative_to(work) for p in (inbox, out)),
           "请将工作区与输入、交付目录分开")
    folder = work/"figures"
    insist(not folder.is_symlink() and folder.resolve().parent == work, "提图目录越界")
    manifest = folder/"manifest.json"
    insist(not manifest.is_symlink(), "清单不可为链接")
    data = load_json(manifest)["figures"] if manifest.is_file() else []
    items = {item["path"]: item for item in data}
    crop = opts.rect is not None or opts.page is not None
    insist(not crop or (opts.pdf and opts.page and opts.rect and opts.dpi > 0), "裁图须给出 --pdf --page --rect 和有效 dpi")
    selected = under(inbox, opts.pdf) if opts.pdf else None
    if selected:
        insist(selected.suffix.lower() == ".pdf" and selected.is_file(), "未找到指定 PDF")
    folder.mkdir(parents=True, exist_ok=True)
    def save(kind, source, raw, suffix, **info):
        key = digest(json.dumps([source, kind, info], sort_keys=True).encode())[:16]
        ext = suffix.lower().lstrip(".")
        insist(re.fullmatch(r"[a-z0-9]+", ext), "媒体扩展名无效")
        name = f"figures/{kind}-{key}.{ext}"
        dest = work/name
        insist(not dest.is_symlink(), "不能覆盖链接")
        atomic_write(dest, raw)
        items[name] = dict(kind=kind, source=source, path=name, sha256=digest(raw), **info)
    for path, name, ext in _files(inbox):
        if selected and path.resolve() != selected:
            continue
        if ext == ".pdf":
            pdf = _pdf()
            with pdf.open(path) as doc:
                if crop:
                    insist(1 <= opts.page <= len(doc), "PDF 页号超界")
                    page = doc[opts.page-1]
                    x, y, w, h = opts.rect
                    box = pdf.Rect(x, y, x+w, y+h)
                    insist(all(map(math.isfinite, opts.rect)) and min(w, h) > 0 and page.rect.contains(box), "PDF 裁框超界")
                    pix = page.get_pixmap(dpi=opts.dpi, clip=box, alpha=False)
                    save("crop", name, pix.tobytes("png"), "png", page=opts.page, rect=opts.rect,
                         dpi=opts.dpi, **_size(pix.width, pix.height))
                else:
                    for number, page in enumerate(doc, 1):
                        for image in _images(page):
                            raw = doc.extract_image(image["xref"])
                            save("pdf", name, raw["image"], raw["ext"], page=number, **image)
        elif ext in (".pptx", ".potx"):
            with ZipFile(path) as z:
                for part in sorted(z.namelist()):
                    if part.startswith("ppt/media/") and not part.endswith("/"):
                        save("media", name, z.read(part), Path(part).suffix or "bin", part=part)
    _write(manifest, dict(figures=list(items.values())))
    print(f"共 {len(items)} 项，见 {manifest}")
    return 0
