import sys; sys.dont_write_bytecode = True
import argparse, contextlib, hashlib, io, json, os, posixpath as pp, re, shutil, subprocess
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as X
from zipfile import ZipFile
if __package__:
    from .flight_io import air_space, read_text, check_receipt, load_json, review_root, run_cli, workdir, publish_previews, verify_delivery, verify_status
else:
    from flight_io import air_space, read_text, check_receipt, load_json, review_root, run_cli, workdir, publish_previews, verify_delivery, verify_status

NS = dict(p="http://schemas.openxmlformats.org/presentationml/2006/main",
          a="http://schemas.openxmlformats.org/drawingml/2006/main",
          c="http://schemas.openxmlformats.org/drawingml/2006/chart",
          r="http://schemas.openxmlformats.org/officeDocument/2006/relationships",
          x="http://schemas.openxmlformats.org/spreadsheetml/2006/main",
          pr="http://schemas.openxmlformats.org/package/2006/relationships",
          ct="http://schemas.openxmlformats.org/package/2006/content-types")
for key, uri in NS.items():
    X.register_namespace(key, uri)
RID = "{%s}id" % NS["r"]
EMBED = "{%s}embed" % NS["r"]
PROTECTED = ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")


def insist(ok, problem):
    if not ok:
        raise ValueError(problem)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def packets(src):
    with ZipFile(src) as z:
        insist(len(set(z.namelist())) == len(z.namelist()), "重复 ZIP 成员")
        return {s: z.read(s) for s in z.namelist()}


def under(root, name):
    path = (root / name).resolve()
    insist(root.resolve() in path.parents, "越界路径")
    return path


def relfile(part):
    return pp.join(pp.dirname(part), "_rels", pp.basename(part) + ".rels")


def follow(pkg, part, rid):
    edge, = [e for e in X.fromstring(pkg[relfile(part)]) if e.get("Id") == rid]
    insist(edge.get("TargetMode") != "External", "不修改外链")
    return pp.normpath(pp.join(pp.dirname(part), edge.attrib["Target"])).lstrip("/")


def sequence(pkg):
    p = "ppt/presentation.xml"
    return [follow(pkg, p, row.attrib[RID])
            for row in X.fromstring(pkg[p]).findall("p:sldIdLst/p:sldId", NS)]


def related_part(pkg, part, kind):
    edges = [edge for edge in X.fromstring(pkg[relfile(part)]) if edge.get("Type","").endswith("/"+kind)]
    insist(len(edges)<=1,"重复关系 "+kind)
    return follow(pkg,part,edges[0].get("Id")) if edges else None


def verify_notes(pkg, part, expected):
    note = related_part(pkg,part,"notesSlide")
    insist(note and note in pkg and related_part(pkg,note,"slide")==part,"备注页与原幻灯片绑定失效")
    master = related_part(pkg,note,"notesMaster")
    insist(master and master in pkg and related_part(pkg,"ppt/presentation.xml","notesMaster")==master,
           "备注母版关系不符")
    root = X.fromstring(pkg[note])
    bodies = [s for s in root.findall(".//p:sp",NS) if s.find("p:nvSpPr/p:nvPr/p:ph[@type='body']",NS) is not None]
    insist(len(bodies)==1,"备注页需要唯一正文槽")
    actual = "\n".join(words(p) for p in bodies[0].findall("p:txBody/a:p",NS))
    insist(actual==str(expected),"演讲备注漂移")
    for run in bodies[0].findall(".//a:r",NS):
        if re.search(r"[\u3400-\u9fff]",words(run)):
            insist(run.find("a:rPr/a:ea",NS) is not None,"中文备注缺少东亚字体")


def reachable(pkg):
    """由包根和锁定模板遍历内部关系，循环引用只读一次。"""
    todo = [""] + [n for n in pkg if n.startswith(PROTECTED) and not n.endswith(".rels")]
    seen = set()
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        link = relfile(name)
        if link in pkg:
            seen.add(link)
            for edge in X.fromstring(pkg[link]):
                if edge.get("TargetMode") != "External":
                    todo.append(pp.normpath(pp.join(pp.dirname(name), edge.get("Target"))).lstrip("/"))
    return seen


def verify_template(before, after):
    lock = lambda pkg: {k:digest(v) for k, v in pkg.items() if k.startswith(PROTECTED)}
    insist(lock(before) == lock(after), "母版、版式、主题或其关系文件漂移")


def verify_untouched_slides_sha256(before, after, changed=(), order=None):
    """按原页码核对每个未授权页的原始 XML 字节，接受路径或部件字典。"""
    src = before if isinstance(before, dict) else packets(before)
    dst = after if isinstance(after, dict) else packets(after)
    verify_template(src, dst)
    old = sequence(src)
    positions = old_positions(src, {} if order is None else {"order": list(order)})
    insist(set(changed) <= set(positions), "changed 必须是保留的原页号，例如 [1, 3]")
    insist(sequence(dst) == [old[i-1] for i in positions], "页序与 order 不符")
    frozen = {}
    for i in positions:
        if i not in changed:
            name = old[i-1]
            insist(src.get(relfile(name)) == dst.get(relfile(name)), f"第 {i} 页关系漂移")
            frozen[str(i)] = digest(src[name])
            insist(digest(dst[name]) == frozen[str(i)], f"未授权的第 {i} 页 XML 已变动")
    return frozen


def old_positions(before, job):
    count = len(sequence(before))
    all_pages = list(range(1, count+1))
    deleted = job.get("delete", [])
    if type(deleted) is int:
        deleted = [deleted]
    insist(isinstance(deleted, list) and all(type(i) is int and i in all_pages for i in deleted)
           and len(deleted) == len(set(deleted)), "delete 需为有效原页号，例如 [2]")
    remaining = [i for i in all_pages if i not in deleted]
    insist("order" not in job or not ({"delete", "reorder"} & job.keys()), "旧 order 不可与 delete/reorder 并用")
    positions = job.get("order", job.get("reorder", remaining))
    insist(isinstance(positions, list) and positions and
           all(type(i) is int and 1 <= i <= count for i in positions)
           and len(positions) == len(set(positions)), "order 必须是非空、无重复的原页号列表")
    insist("reorder" not in job or set(positions) == set(remaining), "reorder 须列出删页后全部保留的原页号")
    return positions


def relocation(before, job):
    n = len(sequence(before))
    kept = {} if job["route"] == "compose" else {k: i for i, k in enumerate(old_positions(before, job), 1)}
    return {str(k): kept.get(k) for k in range(1, n+1)}


def xml_integrity(pkg):
    mandatory = {"[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels"}
    insist(mandatory <= pkg.keys(), "缺少 OOXML 包级关系或演示文稿部件")
    root = X.fromstring(pkg["_rels/.rels"])
    insist(any(r.get("Type", "").endswith("/officeDocument") and
               r.get("Target", "").lstrip("/") == "ppt/presentation.xml" for r in root), "主文档关系错误")
    for part in sequence(pkg):
        insist(part in pkg and relfile(part) in pkg, "缺少页面或关系")
        insist(X.fromstring(pkg[part]).find("p:cSld/p:spTree", NS) is not None, "页面缺形状树")
        sheet, = [follow(pkg, part, e.get("Id")) for e in X.fromstring(pkg[relfile(part)])
                  if e.get("Type", "").endswith("/slideLayout")]
        insist(sheet in pkg and relfile(sheet) in pkg, "缺少真实版式")
        master, = [follow(pkg, sheet, e.get("Id")) for e in X.fromstring(pkg[relfile(sheet)])
                   if e.get("Type", "").endswith("/slideMaster")]
        insist(master in pkg, "版式找不到母版")
        for rel in X.fromstring(pkg[relfile(part)]):
            if rel.get("TargetMode") != "External":
                target = follow(pkg, part, rel.get("Id"))
                insist(target in pkg, "页面引用失效 " + target)


def reopen(path, count):
    try:
        from pptx import Presentation
    except ImportError:
        return "OOXML，未安装 python-pptx"
    slides = Presentation(str(path)).slides
    insist(len(slides) == count, "独立重开时页数不符")
    for page in slides:
        for shape in page.shapes:
            if shape.has_chart:
                for series in shape.chart.series:
                    tuple(series.values)
    return "python-pptx"


def preview(path, p, job, *, probe=False):
    engine = shutil.which("soffice") or shutil.which("libreoffice")
    if not engine:
        return {"mode": "xml-only", "reason": "未找到 LibreOffice，未执行实际渲染"}
    work = workdir(p.job, p.inbox, p.out)
    with air_space() as temp:
        area = Path(temp)
        root = getattr(p,"render_root",area)
        cache = root/(digest(path.read_bytes())+".pdf")
        pdf = area / (path.stem + ".pdf")
        if cache.is_file():
            shutil.copyfile(cache,pdf)
        else:
            cmd = [engine,"-env:UserInstallation="+(root/"profile").as_uri(),"--headless","--norestore","--nolockcheck",
                   "--nodefault","--nologo","--nofirststartwizard","--convert-to","pdf:impress_pdf_Export","--outdir",str(area),str(path)]
            try:
                proc = subprocess.run(cmd,capture_output=True,timeout=int(os.environ.get("SOFFICE_TIMEOUT", "90")))
            except (OSError,subprocess.TimeoutExpired) as error:
                return {"mode":"xml-only","reason":f"无法导出 PDF，{error}"}
            if proc.returncode or not pdf.is_file() or not pdf.read_bytes().startswith(b"%PDF-"):
                return {"mode":"xml-only","reason":"LibreOffice 导出失败，未核验像素"}
            if root!=area:
                shutil.copyfile(pdf,cache)
        view = dict(mode="PDF", sha256=digest(pdf.read_bytes()),warnings=[])
        try:
            with contextlib.redirect_stdout(sys.stderr):
                import pymupdf
        except (ImportError, OSError):
            view["reason"] = "已导出 PDF，缺 PyMuPDF，未检查像素"
        else:
            pkg = packets(path)
            shown = [part for part in sequence(pkg) if X.fromstring(pkg[part]).get("show") not in ("0", "false")]
            pages = []
            with contextlib.redirect_stdout(sys.stderr), pymupdf.open(pdf) as doc:
                if len(doc)!=len(shown):
                    return {"mode":"xml-only","reason":"PDF 页数与可见页不符，已隔离该预览"}
                for page, part in zip(doc, shown):
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(.75, .75), colorspace=pymupdf.csGRAY)
                    samples = pix.samples
                    spread = max(samples)-min(samples)
                    if words(X.fromstring(pkg[part])).strip():
                        if spread<8:
                            view["warnings"].append("文字页可能渲染为空白 "+part)
                    blocks = [b[:4] for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
                    clipped = sum(x0 < -.5 or y0 < -.5 or x1 > page.rect.width+.5 or y1 > page.rect.height+.5
                                  for x0, y0, x1, y1 in blocks)
                    if clipped:
                        view["warnings"].append("PDF 文字可能越界 "+part)
                    overlap = 0
                    for j, (a,b,c,d) in enumerate(blocks):
                        for e,f,g,h in blocks[j+1:]:
                            area_overlap = max(0, min(c,g)-max(a,e))*max(0, min(d,h)-max(b,f))
                            overlap += area_overlap > .3*min((c-a)*(d-b), (g-e)*(h-f))
                    border = samples[:pix.width]+samples[-pix.width:]+samples[::pix.width]+samples[pix.width-1::pix.width]
                    pages.append(dict(slide=part, ink_range=spread, text_blocks=len(blocks),
                                      edge_range=max(border)-min(border), overlap_candidates=overlap,
                                      clipped=clipped, text_chars=len(page.get_text().strip())))
            view.update(mode="PDF+pixels", checks=pages)
        if probe:
            return view
        destination = work / (digest(path.read_bytes()) + ".pdf")
        shutil.copyfile(pdf,destination)
        name = job.get("pdf","proof.pdf")
        case = load_json(p.inbox/"case.json")
        view["warnings"].extend(publish_previews(pdf,p.out,case,name))
        if under(p.out,name).is_file():
            view["file"] = name
        return view


def locate(tree, op):
    nodes = [s for s in tree.iter() if s.tag.rsplit("}", 1)[-1] in ("sp", "graphicFrame", "pic")
             and s.find("./*/p:cNvPr", NS) is not None
             and s.find("./*/p:cNvPr", NS).get("id") == str(op["shape"])]
    insist(len(nodes) == 1, f"shape={op['shape']} 未唯一找到，请用 inspect 查看该页形状 ID")
    shape, = nodes
    if "cell" in op:
        i, j = op["cell"]
        insist(i > 0 and j > 0, "表坐标从 1 起算")
        return shape.findall(".//a:tr", NS)[i-1].findall("a:tc", NS)[j-1]
    return shape


def words(node):
    return "".join(x.text or "" for x in node.findall(".//a:t", NS))


def run_groups(node):
    pieces = []
    for i, paragraph in enumerate(node.findall(".//a:p", NS), 1):
        runs = []
        for element in [*paragraph, None]:
            if element is not None and element.tag == "{%s}r" % NS["a"]:
                runs.append(element)
            elif runs:
                phrase = "".join(r.findtext("a:t", "", NS) for r in runs)
                if phrase:
                    pieces.append((i, runs, phrase))
                runs = []
    return pieces


def fragments(node):
    return [s for _, _, s in run_groups(node)]


def match_text(groups, op):
    """按段落和连续静态文本定位，拒绝重复、跨域、跨换行的选择。"""
    old = op.get("seek", op.get("old"))
    n = op.get("paragraph")
    insist(n is None or type(n) is int and n > 0, "paragraph 从 1 起")
    insist(old is None or isinstance(old, str) and old, "原文应为非空字符串，整段替换可省略 old")
    matches = []
    for i, (para, _, phrase) in enumerate(groups):
        if n is not None and n != para or not phrase:
            continue
        needle = old or phrase
        start = phrase.find(needle)
        if start >= 0:
            insist(phrase.find(needle, start + 1) < 0, "片段有歧义")
            matches.append((i, start, needle))
    insist(len(matches) == 1, "未唯一命中静态文字，指定 paragraph 与 old，禁止跨域或跨段")
    return matches[0]


def ghost(node):
    tag = node.find("p:nvSpPr/p:nvPr/p:ph", NS)
    return tag is not None and not words(node).strip() and node.find(".//a:fld", NS) is None


def address(pkg, part, node, op):
    chart = follow(pkg, part, node.find(".//c:chart", NS).attrib[RID])
    plot = X.fromstring(pkg[chart])
    k, n = op["series"] - 1, op["point"] - 1
    insist(k >= 0 and n >= 0, "系列和点从 1 起算")
    series = plot.findall(".//c:ser", NS)[k]
    ref = series.find("c:val/c:numRef", NS)
    if ref is None:
        ref = series.find("c:yVal/c:numRef", NS)
    insist(ref is not None, "要求原生数值系列")
    pt, = [e for e in ref.findall("c:numCache/c:pt", NS) if int(e.get("idx")) == n]
    book = follow(pkg, chart, plot.find("c:externalData", NS).attrib[RID])
    parts = packets(io.BytesIO(pkg[book]))
    sheet, span = ref.findtext("c:f", namespaces=NS).rsplit("!", 1)
    sheet = sheet.strip("'").replace("''", "'")
    wb = "xl/workbook.xml"
    tab, = [s for s in X.fromstring(parts[wb]).findall(".//x:sheet", NS) if s.get("name") == sheet]
    path = follow(parts, wb, tab.attrib[RID])
    grid = X.fromstring(parts[path])
    start, *end = span.replace("$", "").split(":")
    def indices(cell):
        col, row = re.fullmatch(r"([A-Z]+)(\d+)", cell).groups()
        v = 0
        for ch in col:
            v = v * 26 + ord(ch) - 64
        return v, int(row)
    x, y = indices(start)
    u, v = indices(end[0] if end else start)
    insist(len(end) <= 1 and (x == u or y == v) and x <= u and y <= v and n <= u-x+v-y,
           "仅支持正向连续行或列")
    aim = (x + (n if x < u else 0), y + (n if y < v else 0))
    cell, = [e for e in grid.findall(".//x:c", NS) if indices(e.get("r")) == aim]
    val = cell.find("x:v",NS)
    insist(cell.get("t","n")=="n" and cell.find("x:f",NS) is None and val is not None and
           val.text and not val.text.lstrip().startswith("="),"保护公式及非数值格 "+cell.get("r"))
    insist(Decimal(val.text).is_finite(),"工作簿数值无效 "+cell.get("r"))
    return chart, plot, pt.find("c:v", NS), book, parts, path, grid, val


def page_inventory(pkg):
    """按播放页和形状 ID 编号，表格坐标、系列及点均从 1 起。"""
    pages = []
    books = sorted(k for k in pkg if k.endswith(".xlsx"))
    for n,path in enumerate(sequence(pkg),1):
        page = X.fromstring(pkg[path])
        shapes = []
        table_no = chart_no = 0
        for shape in page.iter():
            ident = shape.find("./*/p:cNvPr",NS)
            kind = shape.tag.split("}")[-1]
            if ident is None or kind not in ("sp","pic","graphicFrame","grpSp","cxnSp"):
                continue
            sid = int(ident.get("id"))
            item = dict(id=sid,shape=sid,name=ident.get("name"),kind=kind,
                        text=words(shape)[:160],paragraphs=len(shape.findall(".//a:p",NS)))
            if (ph:=shape.find("./*/p:nvPr/p:ph",NS)) is not None:
                item["placeholder"] = dict(idx=int(ph.get("idx","0")),type=ph.get("type","obj"))
            if kind=="pic":
                item["cropped"] = shape.find("p:blipFill/a:srcRect",NS) is not None
            if kind=="graphicFrame" and shape.find(".//a:tbl",NS) is not None:
                table_no += 1
                rows = [[words(cell) for cell in tr.findall("a:tc",NS)] for tr in shape.findall(".//a:tr",NS)]
                item.update(table=table_no,rows=len(rows),columns=len(rows[0]) if rows else 0,
                            cells=[dict(cell=[i,j],text=v[:100]) for i,row in enumerate(rows,1) for j,v in enumerate(row,1)])
            if kind=="graphicFrame" and (ref:=shape.find(".//c:chart",NS)) is not None:
                chart_no += 1
                part = follow(pkg,path,ref.get(RID))
                chart = X.fromstring(pkg[part])
                series = []
                for i,node in enumerate(chart.findall(".//c:ser",NS),1):
                    values = node.find("c:val",NS)
                    if values is None:
                        values = node.find("c:yVal",NS)
                    series.append(dict(series=i,name=node.findtext("c:tx//c:v","",NS),
                        range=values.findtext(".//c:f","",NS) if values is not None else "",
                        points=[dict(point=int(v.get("idx"))+1,value=v.findtext("c:v","",NS))
                                for v in values.findall(".//c:pt",NS)] if values is not None else []))
                item.update(chart=part,chart_no=chart_no,series=len(series),series_info=series,
                            text=" ".join(v.text or "" for v in chart.findall(".//c:v",NS))[:160])
                if (ext:=chart.find("c:externalData",NS)) is not None and relfile(part) in pkg:
                    if any(e.get("Id")==ext.get(RID) and e.get("TargetMode")!="External" for e in X.fromstring(pkg[relfile(part)])):
                        book = follow(pkg,part,ext.get(RID))
                        if book in books:
                            item.update(xlsx=book,xlsx_no=books.index(book)+1,xlsx_sha256=digest(pkg[book]))
            shapes.append(item)
        pages.append(dict(page=n,part=path,layout=related_part(pkg,path,"slideLayout"),shapes=shapes,
                          sha256=digest(pkg[path]),notes=related_part(pkg,path,"notesSlide")))
    return pages


def contrast_ratio(foreground,background):
    """WCAG 相对亮度，参数为六位 sRGB。"""
    def luminance(rgb):
        channels = [n/255 for n in bytes.fromhex(rgb.lstrip("#"))]
        return sum(w*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4)
                   for w,v in zip((.2126,.7152,.0722),channels))
    a,b = map(luminance,(foreground,background))
    return (max(a,b)+.05)/(min(a,b)+.05)


def audit_contrast(pkg):
    """只读核对可解析的文字与底色；不改写原有 Run 色彩或冻结页。"""
    checks,unknown = [],0
    for n,path in enumerate(sequence(pkg),1):
        root = X.fromstring(pkg[path])
        layout = related_part(pkg,path,"slideLayout")
        master = related_part(pkg,layout,"slideMaster")
        theme = related_part(pkg,master,"theme") if relfile(master) in pkg else None
        palette = {"lt1":"FFFFFF","dk1":"000000"}
        if theme in pkg:
            scheme = X.fromstring(pkg[theme]).find(".//a:clrScheme",NS)
            for slot in list(scheme) if scheme is not None else []:
                if len(slot):
                    palette[slot.tag.split("}")[-1]] = slot[0].get("lastClr") or slot[0].get("val")
        base = X.fromstring(pkg[master])
        mapping = base.find("p:clrMap",NS)
        aliases = mapping.attrib if mapping is not None else {"bg1":"lt1","tx1":"dk1"}
        def color(props,default):
            if props is None:
                return default
            if any(props.find("a:"+tag,NS) is not None for tag in ("blipFill","gradFill","pattFill")):
                return None
            solid = props.find("a:solidFill",NS)
            if solid is None or not len(solid):
                return default
            entry = solid[0]
            value = entry.get("lastClr") or entry.get("val","")
            if entry.tag.endswith("}schemeClr"):
                value = palette.get(aliases.get(value,value))
            if not value or not re.fullmatch("[0-9A-Fa-f]{6}",value) or any(not tag.tag.endswith("}alpha") for tag in entry):
                return None
            alpha = entry.find("a:alpha",NS)
            if alpha is not None:
                if default is None:
                    return None
                k = int(alpha.get("val"))/100000
                return bytes(round(a*k+b*(1-k)) for a,b in zip(bytes.fromhex(value),bytes.fromhex(default))).hex()
            return value
        canvas = palette.get(aliases.get("bg1","lt1"))
        for level in (base,X.fromstring(pkg[layout]),root):
            bg = level.find("p:cSld/p:bg",NS)
            if bg is not None:
                ref = bg.find("p:bgRef",NS)
                if ref is not None and len(ref):
                    key = ref[0].get("val")
                    canvas = palette.get(aliases.get(key,key),canvas)
                canvas = color(bg.find("p:bgPr",NS),canvas)
        for shape in root.iter():
            ident = shape.find("./*/p:cNvPr",NS)
            if ident is None or shape.tag.split("}")[-1] not in ("sp","graphicFrame"):
                continue
            fill = color(shape.find("p:spPr",NS),canvas)
            for cell in shape.findall(".//a:tc",NS) or [shape]:
                bg = color(cell.find("a:tcPr",NS),fill)
                for par in cell.findall(".//a:p",NS):
                    default = color(par.find("a:pPr/a:defRPr",NS),palette.get(aliases.get("tx1","dk1")))
                    for run in par.findall("a:r",NS):
                        if not words(run).strip():
                            continue
                        fg = color(run.find("a:rPr",NS),default)
                        if not fg or not bg:
                            unknown += 1
                            continue
                        ratio = contrast_ratio(fg,bg)
                        checks.append(dict(page=n,shape=int(ident.get("id")),text=words(run)[:50],
                                      foreground=fg,background=bg,ratio=round(ratio,3),passed=ratio>=4.5))
    return dict(threshold=4.5,checked=len(checks),unresolved=unknown,
                minimum=min((v["ratio"] for v in checks),default=None),below=[v for v in checks if not v["passed"]])


def quote_form(text):
    """合并字母间的排版连字符。保留负号、指数、小数点和单位大小写。"""
    text = text.replace("\u00ad","").replace("−","-").replace("µ","μ")
    text = re.sub(r"(?<=[A-Za-z])\s*[-‐‑]\s*(?=[A-Za-z])","",text)
    text = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])","",text)
    return " ".join(text.split())


def source_excerpt(haystack,quote):
    """数字必须完整匹配，不能把 2.5、-2 或 12 误作 2。"""
    def valid(text,needle):
        if not needle:
            return False
        for match in re.finditer(re.escape(needle),text):
            a,b = match.span()
            if needle[0].isdigit() and a and text[a-1] in "0123456789.−+-":
                continue
            if needle[-1].isdigit() and re.match(r"(?:\d|\.\d|[eE][+\-]?\d)",text[b:]):
                continue
            return True
        return False
    if valid(haystack,quote):
        return "exact"
    if valid(quote_form(haystack),quote_form(quote)):
        return "line_wrap"
    def joined(text):
        return quote_form(re.sub(r"(?<=[A-Za-z])[ \t]*\r?\n[ \t]*(?=[A-Za-z])","",text))
    if valid(joined(haystack),joined(quote)):
        return "line_wrap"
    return None


def audit_quotes(job,inbox):
    """逐条从指定文本或 PDF 页取证，断词归一只影响匹配，不替换交付内容。"""
    found,cache = [],{}
    def visit(node,source=None,page=None):
        if not isinstance(node,dict):
            return
        source = node.get("source") or node.get("source_file") or node.get("source_pdf") or source
        page = node.get("source_page",page)
        quote = node.get("quote")
        if isinstance(quote,dict):
            source = quote.get("source",quote.get("path",source))
            page = quote.get("page",page)
            quote = quote.get("text") or quote.get("quote")
            insist(quote,"引文缺少 text")
        if "quote" in node:
            insist(isinstance(quote,str) and quote.strip() and isinstance(source,str) and source,
                   "引文需给出非空 quote 和 source 文件名")
            path = under(inbox,source)
            if path not in cache:
                insist(path.is_file(),"缺引文来源 "+source)
                if path.suffix.lower()==".pdf":
                    try:
                        import pymupdf
                    except ImportError as exc:
                        raise ValueError("核验 PDF 引文需要 PyMuPDF") from exc
                    with pymupdf.open(path) as doc:
                        contents = [p.get_text("text") for p in doc]
                else:
                    insist(path.suffix.lower() in (".txt",".md",".csv",".json"),"引文需引用 PDF 或文本文件")
                    contents = [read_text(path)]
                cache[path] = contents,digest(path.read_bytes())
            contents,sha = cache[path]
            insist(page is None or type(page) is int and 1<=page<=len(contents),"引文 source_page 超界")
            candidates = [(source_excerpt(content,quote),n) for n,content in enumerate(contents,1)
                          if page is None or n==page]
            match = next(((level,n) for level in ("exact","line_wrap") for code,n in candidates if code==level),None)
            insist(match,f"引文或数值与来源不符 {source} {quote[:80]}")
            numbers = r"[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
            claims = [node[key] for key in ("value","put","words") if key in node]
            if node.get("op")=="add_chart":
                claims.extend(v for s in node["series"] for v in s["values"])
            if node.get("op")=="add_table":
                claims.extend(v for row in node["rows"][1:] for v in row)
            source_values = {Decimal(v.replace("−","-")) for v in re.findall(numbers,quote)}
            for claim in claims:
                for number in re.findall(numbers,str(claim)):
                    insist(Decimal(number.replace("−","-")) in source_values,f"修订数值 {number} 缺少指定引文依据")
            found.append(dict(source=source,sha256=sha,source_page=match[1],quote=quote,match=match[0]))
        for key in ("leaves","patches","slots","additions","quotes"):
            for item in node.get(key,[]):
                visit(item,source,page)
    visit(job)
    return found


def evidence_map(pkg,index):
    contrast = audit_contrast(pkg)
    warnings = [f"第 {v['page']} 页形状 {v['shape']} 对比度 {v['ratio']} 低于 4.5" for v in contrast["below"]]
    if contrast["unresolved"]:
        warnings.append(f"有 {contrast['unresolved']} 段文字底色或主题变换需实读")
    warnings.extend(index["job"].get("planning_warnings",[]))
    for row in index["quotes"]:
        if row["match"]=="line_wrap":
            warnings.append(f"来源 {row['source']} 第 {row['source_page']} 页引文按断行或断词归一核对，数值未变")
    return dict(source=index["job"]["basis"],quotes=index["quotes"],source_sha256=index["base_sha"],presentation=index["job"]["file"],
                sha256=index["deck_sha"],page_map=index["old_to_new"],edits=index["job"]["leaves"],
                pages=page_inventory(pkg),contrast=contrast,warnings=list(dict.fromkeys(warnings)))


def verify_native(pkg,part,tree,items):
    frames = tree.findall("p:cSld/p:spTree/p:graphicFrame",NS)
    insist(len(frames)>=len(items),"缺少原生图表或表格")
    for obj,spec in zip(frames[-len(items):],items):
        if spec["op"]=="add_table":
            rows = obj.findall(".//a:tr",NS)
            insist([[words(c) for c in row.findall("a:tc",NS)] for row in rows]==spec["rows"],"三线表内容漂移")
            for i,row in enumerate(rows):
                for cell in row.findall("a:tc",NS):
                    for side in ("L","R","T","B"):
                        on = side=="T" and i==0 or side=="B" and i in (0,len(rows)-1)
                        rule = "solidFill" if on else "noFill"
                        insist(cell.find(f"a:tcPr/a:ln{side}/a:{rule}",NS) is not None,"三线表边线漂移")
        else:
            chart = X.fromstring(pkg[follow(pkg,part,obj.find(".//c:chart",NS).get(RID))])
            series = chart.findall(".//c:ser",NS)
            insist(len(series)==len(spec["series"]),"图表系列数不符")
            for i,(source,row) in enumerate(zip(spec["series"],series),1):
                insist(row.findtext("c:tx//c:v","",NS)==source["name"],"图表系列名不符")
                insist([v.text for v in row.findall("c:cat//c:pt/c:v",NS)]==spec["categories"],"图表类别不符")
                for j,value in enumerate(source["values"],1):
                    _,_,a,_,_,_,_,b = address(pkg,part,obj,dict(series=i,point=j))
                    insist(Decimal(a.text)==Decimal(b.text)==Decimal(str(value)),"新增图表与工作簿不符")


def get_inputs():
    parser = argparse.ArgumentParser(description="处理或只读核验演示稿。编辑子命令 replace、chart、strip-autofit；验收子命令 inspect、verify。")
    for label, default in [("job", "/app/work/suture.json"), ("inbox", "/input"), ("out", "/app/output")]:
        parser.add_argument(label, type=Path, nargs="?", default=Path(default))
    p = parser.parse_args()
    insist(p.inbox.resolve() not in [p.out.resolve(), *p.out.resolve().parents], "输入目录只读")
    case = load_json(p.inbox / "case.json")
    return p, case


def save_json(path, obj):
    path.write_bytes((json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2)+"\n").encode())


def proof(job, p, case):
    source = under(p.inbox, job["basis"])
    delivered = under(p.out, job.get("file", "talk.pptx"))
    before, after = packets(source), packets(delivered)
    xml_integrity(after)
    leaves = sequence(after)
    cover = words(X.fromstring(after[leaves[0]])) if leaves else ""
    insist(leaves and str(case["case_id"]) not in cover and "case_id" not in cover.lower(), "检查封面编号")
    listed = {row["at"]: row for row in job["leaves"]}
    verify_template(before, after)
    frozen = set()
    if job["route"] == "revise":
        old = sequence(before)
        positions = old_positions(before, job)
        verify_untouched_slides_sha256(before, after, listed, positions)
        insist(all(k not in after for k in set(old)-set(leaves)), "被删页仍留在包内")
        if len(positions) != len(old) or any("image" in op for row in listed.values() for op in row["patches"]):
            stale = reachable(before) - reachable(after)
            insist(not stale.intersection(after), "仍有本次操作产生的孤立部件")
            claims = X.fromstring(after["[Content_Types].xml"])
            insist(not any(t.get("PartName", "").lstrip("/") in stale for t in claims), "已删部件仍有类型声明")
        frozen.update(k for i, k in zip(positions, leaves) if i not in listed)
        for i, k in zip(positions, leaves):
            pictures = [op for op in listed.get(i, {}).get("patches", []) if "image" in op]
            chart_ids = set()
            new_charts = sum(op["op"]=="add_chart" for op in listed.get(i,{}).get("additions",[]))
            if new_charts:
                prior_ids = {e.get("Id") for e in X.fromstring(before[relfile(k)])}
                chart_ids = {e.get("Id") for e in X.fromstring(after[relfile(k)])
                             if e.get("Id") not in prior_ids and e.get("Type","").endswith("/chart")}
                insist(len(chart_ids)==new_charts,"图表新增关系不符")
            if "notes" in listed.get(i,{}) or new_charts:
                def stable_edges(pkg):
                    return {e.get("Id"):e.attrib for e in X.fromstring(pkg[relfile(k)])
                            if e.get("Id") not in chart_ids and not ("notes" in listed[i] and e.get("Type","").endswith("/notesSlide")) and
                            not (pictures and e.get("Type","").endswith("/image"))}
                insist(stable_edges(before)==stable_edges(after),"非备注关系漂移")
            elif not pictures:
                frozen.add(relfile(k))
            if pictures:
                original = X.fromstring(before[k])
                edited = X.fromstring(after[k])
                edges = lambda data: {e.get("Id"): e.attrib for e in X.fromstring(data[relfile(k)])
                                      if e.get("Id") not in chart_ids and not ("notes" in listed[i] and e.get("Type","").endswith("/notesSlide"))}
                was, now = edges(before), edges(after)
                def image_ids(tree):
                    return {locate(tree, op).find("p:blipFill/a:blip", NS).get(EMBED) for op in pictures}
                old_ids, new_ids = image_ids(original), image_ids(edited)
                referenced = {el.get(EMBED) for el in edited.iter()}
                insist({rid:v for rid,v in was.items() if rid not in old_ids or rid in referenced} ==
                       {rid:v for rid,v in now.items() if rid not in new_ids}, "非替图关系漂移")
            for edge in X.fromstring(before[relfile(k)]):
                if edge.get("Type", "").endswith("/image") and edge.get("TargetMode") != "External":
                    target = follow(before, k, edge.get("Id"))
                    if not pictures or edge.get("Id") in now:
                        frozen.add(target)
                if edge.get("Type", "").endswith("/chart") and i not in listed:
                    chart = follow(before, k, edge.get("Id"))
                    frozen.add(chart)
                    if relfile(chart) in before:
                        for related in X.fromstring(before[relfile(chart)]):
                            if related.get("TargetMode") != "External":
                                frozen.add(follow(before, chart, related.get("Id")))
    else:
        positions = list(range(1, len(leaves)+1))
        insist(len(leaves) == len(listed), "新稿页数异常")
    for k in frozen:
        insist(digest(before[k]) == digest(after[k]), "锁定件改变 " + k)
    for i, name in zip(positions, leaves):
        page = X.fromstring(after[name])
        if i not in listed:
            continue
        entry = listed[i]
        if entry.get("additions"):
            verify_native(after,name,page,entry["additions"])
        if "notes" in entry:
            verify_notes(after,name,entry["notes"])
        if job["route"] == "compose" or before[name] != after[name] or not entry.get("patches"):
            insist(not any(ghost(s) for s in page.findall(".//p:sp", NS)), f"第{i}页有空占位")
            for tag in ("normAutofit", "spAutoFit"):
                insist(page.find(f".//a:{tag}", NS) is None, "授权页有自动伸缩")
        if job["route"] == "revise":
            for tag in ("hlinkClick", "hlinkMouseOver", "fld"):
                query = ".//a:"+tag
                insist([X.tostring(n) for n in X.fromstring(before[name]).findall(query, NS)] ==
                       [X.tostring(n) for n in page.findall(query, NS)], "超链接或动态域漂移")
        for slot in entry.get("slots", []):
            targets = [s for s in page.findall(".//p:sp", NS)
                       if (ph := s.find(".//p:ph", NS)) is not None
                       and int(ph.get("idx", "0")) == slot["idx"]]
            insist(len(targets) == 1 and words(targets[0]) == slot["words"], "槽位不符")
        expected = {}
        patches = entry.get("patches", [])
        last = {(op["shape"],op["series"],op["point"]):idx for idx,op in enumerate(patches) if "series" in op}
        for idx,op in enumerate(patches):
            obj = locate(page, op)
            if "image" in op:
                fill = obj.find("p:blipFill", NS)
                rid = fill.find("a:blip", NS).attrib[EMBED]
                image = follow(after, name, rid)
                insist(after[image] == under(p.inbox, op["image"]).read_bytes(), "替换图片与原料不符")
                insist(fill.find("a:srcRect", NS) is None, "新图仍带旧裁切")
            elif "series" in op:
                if last[op["shape"],op["series"],op["point"]]!=idx:
                    continue
                _, chart, a, _, _, _, _, b = address(after, name, obj, op)
                insist(Decimal(a.text) == Decimal(b.text) == Decimal(str(op["value"])), "图表与工作簿不符")
                series = chart.findall(".//c:ser", NS)[op["series"]-1]
                if Decimal(a.text) < 0 and series in chart.findall(".//c:barChart/c:ser", NS):
                    flag = series.find("c:invertIfNegative", NS)
                    insist(flag is not None and flag.get("val") in ("0", "false"), "负柱颜色可能翻转")
            else:
                old = locate(X.fromstring(before[name]), op)
                pieces = expected.setdefault(obj, run_groups(old))
                match, _, needle = match_text(pieces, op)
                para, runs, phrase = pieces[match]
                pieces[match] = (para, runs, phrase.replace(needle, str(op["put"]), 1))
                insist(len(old.findall(".//a:r", NS)) == len(obj.findall(".//a:r", NS)), "Run 数量改变")
                for query in (".//a:fld", ".//a:rPr/a:solidFill"):
                    insist([X.tostring(t) for t in old.findall(query, NS)] ==
                           [X.tostring(t) for t in obj.findall(query, NS)], "域或色彩改变")
                for oldrun, run in zip(old.findall(".//a:r", NS), obj.findall(".//a:r", NS)):
                    attrs = oldrun.find("a:rPr", NS)
                    if attrs is not None:
                        props = run.find("a:rPr", NS)
                        insist(props is not None and attrs.attrib.items() <= props.attrib.items(), "字形属性改变")
        for obj, pieces in expected.items():
            insist(fragments(obj) == [s for _, _, s in pieces if s], "文字回读失败")
    index = json.loads((p.out / "content_map.json").read_bytes())
    insist(index["old_to_new"] == relocation(before, job), "页码映射漂移")
    insist(index.get("quotes")==audit_quotes(job,p.inbox),"引文来源或引用页变化")
    if index.get("outcome") == "unchanged_verified":
        insist(source.read_bytes() == delivered.read_bytes(), "空改动必须保持整包字节一致")
    insist(index["pages"] == [digest(after[k]) for k in leaves] and index["job"] == job, "清单不符")
    insist(index["base_sha"] == digest(source.read_bytes()) and index["deck_sha"] == digest(delivered.read_bytes()), "文件漂移")
    for key in ("base_sha", "deck_sha"):
        insist(digest((p.out / "versions" / (index[key] + ".pptx")).read_bytes()) == index[key], "版本不符")
    insist(load_json(p.out/"evidence_map.json")==evidence_map(after,index),"逐页证据或对比度记录漂移")
    for item in ("reproduce.sh", "reproduce.py", "change_log.md"):
        insist((p.out / item).stat().st_size, item)
    return index


def inspect_saved():
    if sys.argv[1:2] and sys.argv[1] in ("inspect", "verify", "sha256"):
        parser = argparse.ArgumentParser(prog=f"part_witness.py {sys.argv[1]}")
        parser.add_argument("source", type=Path)
        if sys.argv[1] == "inspect":
            src = packets(parser.parse_args(sys.argv[2:]).source)
            for item in page_inventory(src):
                print(json.dumps(item,ensure_ascii=False))
        else:
            parser.add_argument("target", type=Path)
            parser.add_argument("--changed", nargs="*", type=int, default=[])
            parser.add_argument("--order", nargs="+", type=int)
            a = parser.parse_args(sys.argv[2:])
            print(json.dumps(verify_untouched_slides_sha256(a.source, a.target, a.changed, a.order)))
        return True
    if __package__:
        from .slide_suture import resolved_job
    else:
        from slide_suture import resolved_job
    p, case = get_inputs()
    verify_delivery(case,p.inbox,p.out,workdir(p.job,p.inbox,p.out))
    p.out = review_root(p.job, p.inbox, p.out)
    job = resolved_job(load_json(p.job), case, p.out)
    index = proof(job, p, case)
    report = load_json(p.out / "result.json")
    check_receipt(case, p.out, report)
    insist(report.get("outcome") == index.get("outcome") and report["revision"] == index["deck_sha"] and report["page_map"] == index["old_to_new"],
           "成稿与结果记录不符")
    path = under(p.out, job.get("file", "talk.pptx"))
    reopen(path, len(index["pages"]))
    view = report["preview"]
    if view.get("file"):
        insist(digest(under(p.out, view["file"]).read_bytes()) == view["sha256"], "PDF 变动")
    print(index["deck_sha"])
    return verify_status(case,report)


if __name__ == "__main__":
    sys.exit(run_cli(inspect_saved))
