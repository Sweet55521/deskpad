import sys; sys.dont_write_bytecode = True
import argparse, contextlib, hashlib, io, json, posixpath as pp, re, shutil, subprocess, tempfile
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as X
from zipfile import ZipFile
if __package__:
    from .flight_io import check_receipt, load_json, review_root, run_cli, workdir
else:
    from flight_io import check_receipt, load_json, review_root, run_cli, workdir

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


def verify_untouched_slides_sha256(before, after, changed=(), order=None):
    """按原页码核对每个未授权页的原始 XML 字节，接受路径或部件字典。"""
    src = before if isinstance(before, dict) else packets(before)
    dst = after if isinstance(after, dict) else packets(after)
    old = sequence(src)
    positions = old_positions(src, {} if order is None else {"order": list(order)})
    insist(set(changed) <= set(positions), "changed 必须是保留的原页号，例如 [1, 3]")
    insist(sequence(dst) == [old[i-1] for i in positions], "页序与 order 不符")
    frozen = {}
    for i in positions:
        if i not in changed:
            name = old[i-1]
            frozen[str(i)] = digest(src[name])
            insist(digest(dst[name]) == frozen[str(i)], f"未授权的第 {i} 页 XML 已变动")
    return frozen


def old_positions(before, job):
    count = len(sequence(before))
    positions = job.get("order", list(range(1, count+1)))
    insist(isinstance(positions, list) and positions and
           all(type(i) is int and 1 <= i <= count for i in positions)
           and len(positions) == len(set(positions)), "order 必须是非空、无重复的原页号列表")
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


def preview(path, p, job):
    engine = shutil.which("soffice") or shutil.which("libreoffice")
    if not engine:
        return {"mode": "xml-only", "reason": "未找到 LibreOffice，未执行实际渲染"}
    work = workdir(p.job, p.inbox, p.out)
    with tempfile.TemporaryDirectory(dir=work) as temp:
        area = Path(temp)
        cmd = [engine, "-env:UserInstallation=" + (area/"profile").as_uri(), "--headless",
               "--convert-to", "pdf:impress_pdf_Export", "--outdir", str(area), str(path)]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as error:
            return {"mode": "xml-only", "reason": f"无法导出 PDF，{error}"}
        pdf = area / (path.stem + ".pdf")
        insist(proc.returncode == 0 and pdf.is_file() and pdf.read_bytes().startswith(b"%PDF-"),
               "实际导出失败，请核对演示稿和字体")
        view = dict(mode="PDF", sha256=digest(pdf.read_bytes()))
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
                insist(len(doc) == len(shown), "PDF 页数与可见页不符")
                for page, part in zip(doc, shown):
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(.75, .75), colorspace=pymupdf.csGRAY)
                    samples = pix.samples
                    spread = max(samples)-min(samples)
                    if words(X.fromstring(pkg[part])).strip():
                        insist(spread >= 8, "文字页渲染为空白")
                    blocks = [b[:4] for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
                    clipped = sum(x0 < -.5 or y0 < -.5 or x1 > page.rect.width+.5 or y1 > page.rect.height+.5
                                  for x0, y0, x1, y1 in blocks)
                    insist(not clipped, "PDF 文字有越界")
                    overlap = 0
                    for j, (a,b,c,d) in enumerate(blocks):
                        for e,f,g,h in blocks[j+1:]:
                            area_overlap = max(0, min(c,g)-max(a,e))*max(0, min(d,h)-max(b,f))
                            overlap += area_overlap > .3*min((c-a)*(d-b), (g-e)*(h-f))
                    border = samples[:pix.width]+samples[-pix.width:]+samples[::pix.width]+samples[pix.width-1::pix.width]
                    pages.append(dict(slide=part, ink_range=spread, text_blocks=len(blocks),
                                      edge_range=max(border)-min(border), overlap_candidates=overlap))
            view.update(mode="PDF+pixels", checks=pages)
        destination = work / (digest(path.read_bytes()) + ".pdf")
        if "pdf" in job:
            destination = under(p.out, job["pdf"])
            insist(destination.suffix.lower() == ".pdf", "PDF 文件名无效")
            destination.parent.mkdir(parents=True, exist_ok=True)
            view["file"] = job["pdf"]
        shutil.copyfile(pdf, destination)
        return view


def locate(tree, op):
    nodes = [s for s in tree.iter() if s.tag.rsplit("}", 1)[-1] in ("sp", "graphicFrame")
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


def fragments(node):
    pieces = []
    for paragraph in node.findall(".//a:p", NS):
        current = ""
        for element in paragraph:
            if element.tag == "{%s}r" % NS["a"]:
                current += element.findtext("a:t", "", NS)
            elif current:
                pieces.append(current)
                current = ""
        if current:
            pieces.append(current)
    return pieces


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
    insist(cell.get("t", "n") == "n" and cell.find("x:f", NS) is None, "保护公式及非数值格")
    return chart, plot, pt.find("c:v", NS), book, parts, path, grid, cell.find("x:v", NS)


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
    protected = ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")
    frozen = {k for k in before if k.startswith(protected)}
    if job["route"] == "revise":
        old = sequence(before)
        positions = old_positions(before, job)
        verify_untouched_slides_sha256(before, after, listed, positions)
        insist(all(k not in after for k in set(old)-set(leaves)), "被删页仍留在包内")
        frozen.update(k for i, k in zip(positions, leaves) if i not in listed)
        for i, k in zip(positions, leaves):
            frozen.add(relfile(k))
            for edge in X.fromstring(before[relfile(k)]):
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
        insist(not any(ghost(s) for s in page.findall(".//p:sp", NS)), f"第{i}页有空占位")
        entry = listed[i]
        for tag in ("normAutofit", "spAutoFit"):
            targets = [page] if job["route"] == "compose" or not entry.get("patches") else [
                locate(page, op) for op in entry["patches"]]
            insist(not any(s.find(f".//a:{tag}", NS) is not None for s in targets), "授权区域有自动伸缩")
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
        for op in entry.get("patches", []):
            obj = locate(page, op)
            if "series" in op:
                _, chart, a, _, _, _, _, b = address(after, name, obj, op)
                insist(Decimal(a.text) == Decimal(b.text) == Decimal(str(op["value"])), "图表与工作簿不符")
                series = chart.findall(".//c:ser", NS)[op["series"]-1]
                if Decimal(a.text) < 0 and series in chart.findall(".//c:barChart/c:ser", NS):
                    flag = series.find("c:invertIfNegative", NS)
                    insist(flag is not None and flag.get("val") in ("0", "false"), "负柱颜色可能翻转")
            else:
                old = locate(X.fromstring(before[name]), op)
                pieces = expected.setdefault(obj, fragments(old))
                match, = [j for j,t in enumerate(pieces) if op["seek"] in t]
                pieces[match] = pieces[match].replace(op["seek"], op["put"], 1)
                for query in (".//a:fld", ".//a:rPr/a:solidFill"):
                    insist([X.tostring(t) for t in old.findall(query, NS)] ==
                           [X.tostring(t) for t in obj.findall(query, NS)], "域或色彩改变")
                for oldrun, run in zip(old.findall(".//a:r", NS), obj.findall(".//a:r", NS)):
                    attrs = oldrun.find("a:rPr", NS)
                    if attrs is not None:
                        props = run.find("a:rPr", NS)
                        insist(props is not None and attrs.attrib.items() <= props.attrib.items(), "字形属性改变")
        for obj, pieces in expected.items():
            insist(fragments(obj) == list(filter(None, pieces)), "文字回读失败")
    index = json.loads((p.out / "content_map.json").read_bytes())
    insist(index["old_to_new"] == relocation(before, job), "页码映射漂移")
    insist(index["pages"] == [digest(after[k]) for k in leaves] and index["job"] == job, "清单不符")
    insist(index["base_sha"] == digest(source.read_bytes()) and index["deck_sha"] == digest(delivered.read_bytes()), "文件漂移")
    for key in ("base_sha", "deck_sha"):
        insist(digest((p.out / "versions" / (index[key] + ".pptx")).read_bytes()) == index[key], "版本不符")
    for item in ("reproduce.sh", "change_log.md"):
        insist((p.out / item).stat().st_size, item)
    return index


def inspect_saved():
    if sys.argv[1:2] and sys.argv[1] in ("inspect", "verify", "sha256"):
        parser = argparse.ArgumentParser(prog=f"part_witness.py {sys.argv[1]}")
        parser.add_argument("source", type=Path)
        if sys.argv[1] == "inspect":
            src = packets(parser.parse_args(sys.argv[2:]).source)
            for n, path in enumerate(sequence(src), 1):
                root = X.fromstring(src[path])
                print(json.dumps({"page":n, "shapes":[{"id":int(v.get("id")), "name":v.get("name"),
                      "text":words(s)[:160]} for s in root.iter()
                      if (v := s.find("./*/p:cNvPr", NS)) is not None]}, ensure_ascii=False))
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
    p.out = review_root(p.job, p.inbox, p.out)
    job = resolved_job(load_json(p.job), case, p.out)
    index = proof(job, p, case)
    report = load_json(p.out / "result.json")
    check_receipt(case, p.out, report)
    insist(report["revision"] == index["deck_sha"] and report["page_map"] == index["old_to_new"],
           "成稿与结果记录不符")
    path = under(p.out, job.get("file", "talk.pptx"))
    reopen(path, len(index["pages"]))
    view = report["preview"]
    if view.get("file"):
        insist(digest(under(p.out, view["file"]).read_bytes()) == view["sha256"], "PDF 变动")
    print(index["deck_sha"])
    return report["status"] == "completed"


if __name__ == "__main__":
    sys.exit(run_cli(inspect_saved))
