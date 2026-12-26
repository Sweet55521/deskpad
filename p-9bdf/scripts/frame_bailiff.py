import sys; sys.dont_write_bytecode = True
import argparse, collections, colorsys, contextlib, hashlib, io, json, os, re, shutil, subprocess
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile
if __package__:
    from .flight_io import air_space, load_json, run_cli, resolve_output_targets
else:
    from flight_io import air_space, load_json, run_cli, resolve_output_targets

try:
    from pptx import Presentation
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx.oxml.ns import qn
except ImportError:
    Presentation = None

LOCK = ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")
AUTO = {"normAutofit", "spAutoFit"}


def sealed(path):
    with ZipFile(path) as z:
        return {n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()
                if n.startswith(LOCK) and n.endswith((".xml", ".rels"))}


def open_template(path):
    """POTX 只在内存中改主部件类型，模板本身始终只读。"""
    if Path(path).suffix.lower() != ".potx":
        return Presentation(path)
    buf = io.BytesIO()
    with ZipFile(path) as source, ZipFile(buf,"w") as target:
        for name in source.namelist():
            blob = source.read(name)
            if name=="[Content_Types].xml":
                blob = blob.replace(b"presentationml.template.main+xml",b"presentationml.presentation.main+xml")
            target.writestr(name,blob)
    buf.seek(0)
    return Presentation(buf)


def forbidden(path):
    with ZipFile(path) as z:
        return [n for n in z.namelist() if n.endswith(".xml") and any(
            el.tag.split("}")[-1] in AUTO for el in ET.fromstring(z.read(n)).iter())]


def archive_review(path):
    with ZipFile(path) as z:
        size = ET.fromstring(z.read("ppt/presentation.xml")).find("{*}sldSz")
        deck = {"extent":[int(size.get(k)) for k in ("cx","cy")],"pages":[], "marks":sealed(path),
                "autofit":forbidden(path)}
        for n in sorted(z.namelist()):
            if not re.fullmatch(r"ppt/slides/slide\d+\.xml",n):
                continue
            page = ET.fromstring(z.read(n))
            lines = ["".join(t.text or "" for t in p.iterfind(".//{*}t")) for p in page.iterfind(".//{*}p")]
            deck["pages"].append({"part":n,"text":"\n".join(lines),
                "values":re.findall(r"[+−-]?\d+(?:[.,]\d+)*(?:[Ee][+−-]?\d+)?%?", "\n".join(lines)),
                "charts":len(page.findall(".//{*}chart")), "tables":len(page.findall(".//{*}tbl"))})
    return deck


def bounds(obj):
    """Resolve offset and extent separately before replacing a placeholder's layout."""
    if not obj.is_placeholder:
        return tuple(int(x or 0) for x in (obj.left, obj.top, obj.width, obj.height))
    values = [None]*4
    layer = obj
    while layer is not None:
        for i, (kind,key) in enumerate((("off","x"),("off","y"),("ext","cx"),("ext","cy"))):
            parts = layer._element.xpath(f"./p:spPr/a:xfrm/a:{kind}|./p:xfrm/a:{kind}")
            if values[i] is None and parts and parts[0].get(key) is not None:
                values[i] = int(parts[0].get(key))
        if None not in values:
            break
        layer = getattr(layer,"_base_placeholder",None)
    if None in values:
        raise ValueError("占位符缺少可继承的几何信息 "+obj.name)
    return tuple(values)


def positioned(shapes, mapping=(1,1,0,0)):
    """Yield leaf objects in paint order and transform group child units into page EMUs."""
    sx,sy,dx,dy = mapping
    for shape in shapes:
        x,y,w,h = bounds(shape)
        box = (sx*x+dx,sy*y+dy,sx*w,sy*h)
        if not hasattr(shape,"shapes"):
            yield shape,box
            continue
        xf = shape._element.find(qn("p:grpSpPr")).find(qn("a:xfrm"))
        off,ext = xf.find(qn("a:chOff")),xf.find(qn("a:chExt"))
        ux,uy = box[2]/(int(ext.get("cx")) or 1),box[3]/(int(ext.get("cy")) or 1)
        yield from positioned(shape.shapes,(ux,uy,box[0]-ux*int(off.get("x")),box[1]-uy*int(off.get("y"))))


def ornaments(layout, w, h):
    blocks = []
    owners = [layout] if layout._element.get("showMasterSp") in ("0","false") else [layout.slide_master,layout]
    for owner in owners:
        for item in owner.shapes:
            if item.is_placeholder or item._element.xpath(".//p:cNvPr[@hidden='1']"):
                continue
            for obj,(x,y,u,v) in positioned([item]):
                if 0 < u*v < .87*w*h:
                    blocks.append((x,y,u,v))
    return blocks


def crosses(a, b, tolerance=0):
    return all(min(a[i]+a[i+2], b[i]+b[i+2])-max(a[i], b[i]) > tolerance for i in (0, 1))


def luma(rgb):
    parts = [int(rgb[k:k+2], 16)/255 for k in (0, 2, 4)]
    return sum(c*(p/12.92 if p <= .04045 else ((p+.055)/1.055)**2.4)
               for p, c in zip(parts, (.2126, .7152, .0722)))


def ratio(ink, base):
    a, b = sorted((luma(ink), luma(base)))
    return (b+.05)/(a+.05)


def pigment(el, palette, default):
    if el is None:
        return default
    for c in el:
        if c.tag == qn("a:srgbClr"):
            color = c.get("val")
        elif c.tag == qn("a:schemeClr"):
            color = palette[c.get("val")]
        elif c.tag == qn("a:sysClr"):
            color = c.get("lastClr")
        else:
            continue
        rgb = [int(color[i:i+2],16)/255 for i in (0,2,4)]
        for effect in c:
            kind = effect.tag.split("}")[-1]
            if kind not in ("lumMod","lumOff","tint","shade"):
                continue
            factor = float(effect.get("val"))/1e5
            if kind in ("lumMod","lumOff"):
                h,l,s = colorsys.rgb_to_hls(*rgb)
                light = l*factor if kind=="lumMod" else l+factor
                rgb = list(colorsys.hls_to_rgb(h,max(0,min(light,1)),s))
            else:
                rgb = [u*factor+(1-factor if kind=="tint" else 0) for u in rgb]
        color = "".join(f"{round(255*v):02X}" for v in rgb)
        alpha = c.find(qn("a:alpha"))
        if alpha is None:
            return color
        if default is None:
            return None
        f = int(alpha.get("val"))/100000
        return "".join("%02X" % round(int(color[i:i+2], 16)*f + int(default[i:i+2], 16)*(1-f))
                       for i in (0, 2, 4))
    return default


def canvas(slide):
    layout = slide.slide_layout
    master = layout.slide_master
    root = ET.fromstring(master.part.part_related_by(RT.THEME).blob)
    colors = {p.tag.split("}")[-1]: pigment(p, {}, "FFFFFF")
              for p in root.find(".//"+qn("a:clrScheme"))}
    mapping = master._element.find(qn("p:clrMap"))
    if mapping is not None:
        colors.update({k:colors[v] for k, v in mapping.items() if v in colors})
    base = colors.get("bg1", "FFFFFF")
    for owner in (master, layout, slide):
        bg = owner._element.find("./"+qn("p:cSld")+"/"+qn("p:bg"))
        if bg is not None:
            base = pigment(bg.find(qn("p:bgRef")), colors, base)
            base = pigment(bg.find(".//"+qn("a:solidFill")), colors, base)
            if bg.find(".//"+qn("a:blipFill")) is not None or bg.find(".//"+qn("a:gradFill")) is not None:
                raise ValueError("背景色不均匀，需局部取色")
    return base, colors


def leaves(shapes):
    for s in shapes:
        if hasattr(s, "shapes"):
            yield from leaves(s.shapes)
        else:
            yield s


class Substrate(str):
    """A paint layer with per-cell sampling for transparent tables."""
    def __new__(cls, color, box, cards, paper):
        obj = super().__new__(cls, color)
        obj.box, obj.cards, obj.paper = box, list(cards), paper
        return obj


def color_at(x,y,cards,paper):
    return next((ink for a,b,u,v,ink in reversed(cards) if a<=x<a+u and b<=y<b+v),paper)


def layers(shapes, paper, palette):
    cards = []
    for s,box in positioned(shapes):
        x,y,w,h = box
        base = color_at(x+w/2,y+h/2,cards,paper)
        pr = s._element.find(qn("p:spPr"))
        if pr is not None and pr.find(qn("a:noFill")) is None:
            fill = pr.find(qn("a:solidFill"))
            if fill is None:
                fill = s._element.find("./"+qn("p:style")+"/"+qn("a:fillRef"))
                if fill is not None and fill.get("idx")=="0":
                    fill = None
            if fill is not None:
                base = pigment(fill,palette,base)
                cards.append((x,y,w,h,base))
        yield s,Substrate(base,box,cards,paper) if s.has_table else base


def strokes(s, base, palette):
    bodies = []
    if s.has_text_frame:
        bodies.append((s.text_frame,base))
    if s.has_table:
        table = s.table
        x,y,w,h = getattr(base,"box",bounds(s))
        cols,rows = [c.width for c in table.columns],[r.height for r in table.rows]
        for i,row in enumerate(table.rows):
            for j,c in enumerate(row.cells):
                if c.is_spanned:
                    continue
                bg = base
                if isinstance(base,Substrate):
                    cx = x+w*(sum(cols[:j])+sum(cols[j:j+c.span_width])/2)/sum(cols)
                    cy = y+h*(sum(rows[:i])+sum(rows[i:i+c.span_height])/2)/sum(rows)
                    bg = color_at(cx,cy,base.cards,base.paper)
                pr = c._tc.find(qn("a:tcPr"))
                fill = pr.find(qn("a:solidFill")) if pr is not None else None
                bodies.append((c.text_frame,pigment(fill,palette,bg)))
    for tf,bg in bodies:
        for p in tf.paragraphs:
            for r in p.runs:
                if r.text.strip():
                    yield r,bg


def chart_fonts(s, base, palette):
    chart = s.chart
    ink_base = pigment(chart._element.find("./"+qn("c:spPr")+"/"+qn("a:solidFill")), palette, base)
    if chart.has_legend:
        yield chart.legend.font, ink_base
    if chart.has_title and chart.chart_title.has_text_frame:
        for p in chart.chart_title.text_frame.paragraphs:
            yield p.font, ink_base
            for r in p.runs:
                yield r.font, ink_base
    for label in ("category_axis","value_axis"):
        try:
            axis = getattr(chart, label)
        except ValueError:
            continue
        yield axis.tick_labels.font, ink_base
        if axis.has_title and axis.axis_title.has_text_frame:
            for p in axis.axis_title.text_frame.paragraphs:
                yield p.font, ink_base
                for r in p.runs:
                    yield r.font, ink_base


def aspect(s):
    w, h = s.image.size
    return w*(1-s.crop_left-s.crop_right)/(h*(1-s.crop_top-s.crop_bottom))


def vacant(s):
    if not s.has_text_frame or s._element.xpath(".//a:fld"):
        return False
    if not s.is_placeholder:
        return not s.text.strip() and bool(re.fullmatch(r"(?:Title|标题)\s*\d+",s.name,re.I))
    ph = s._element.xpath(".//p:ph")[0]
    text = s.text.strip()
    return not text or bool(re.fullmatch(
        r"(?:单击(?:此处)?(?:以)?添加(?:标题|副标题|文本|正文|内容)?|Click (?:here )?to add (?:title|subtitle|text|content))",
        text,re.I))


def words(page):
    return "\n".join("".join(t.text or "" for t in p.iter(qn("a:t")))
                     for p in page._element.iter(qn("a:p")))


def figures(page):
    text = words(page)
    if page.has_notes_slide:
        text += "\n"+words(page.notes_slide)
    for shape in leaves(page.shapes):
        if shape.has_chart:
            text += "\n"+"\n".join(t.text or "" for t in shape.chart._element.iter(qn("c:v")))
    return collections.Counter(re.findall(r"[+−-]?\d+(?:[.,]\d+)*(?:[Ee][+−-]?\d+)?%?", text))


def linked_values(page):
    result = []
    for s in leaves(page.shapes):
        if not s.has_chart:
            continue
        embedded = s.chart.part.chart_workbook.xlsx_part
        cache = [(v.tag, v.text) for v in s.chart._element.iter() if v.tag in {qn("c:v"),qn("c:f")}]
        result.append((cache, hashlib.sha256(embedded.blob).hexdigest() if embedded else None))
    return result


def inspect_file(skin, deck, tag, old=None, warnings=None, strict=False):
    faults = []
    expected,actual = sealed(skin),sealed(deck)
    if expected != actual:
        faults.append("母版、主题或版式字节变化")
    for n in forbidden(deck):
        if strict or n not in expected or expected[n]!=actual.get(n):
            faults.append("Autofit "+n)
        elif warnings is not None:
            warnings.append("保留模板原有 Autofit，已锁定原始部件 "+n)
    if Presentation is None:
        pages = archive_review(deck)["pages"]
        if not pages or str(tag) in next((p["text"] for p in pages if p["part"].endswith("/slide1.xml")),""):
            faults.append("无可用页或封面含案例号")
        if old:
            before = archive_review(old)["pages"]
            if len(before)!=len(pages) or any(collections.Counter(a["values"])-collections.Counter(b["values"])
                    for a,b in zip(before,pages)):
                faults.append("原页或数值丢失")
        return faults + ["缺少 python-pptx，已核对 XML，未检查几何"]
    p = Presentation(deck)
    width, height = p.slide_width, p.slide_height
    reference = open_template(skin)
    if (width,height) != (reference.slide_width,reference.slide_height):
        faults.append("画幅与目标模板不符")
    prior = Presentation(old) if old else None
    if not len(p.slides) or (prior and len(p.slides) != len(prior.slides)):
        faults.append("页数异常")
    for i, slide in enumerate(p.slides):
        label = f"第{i+1}页 "
        if not i and (str(tag) in words(slide) or "case_id" in words(slide).lower()):
            faults.append(label+"案例号泄漏")
        if prior and i < len(prior.slides):
            lost = figures(prior.slides[i]) - figures(slide)
            if lost:
                faults.append(label+"数字缺失 "+"、".join(f"{k} × {v}" for k,v in lost.items()))
            if linked_values(prior.slides[i]) != linked_values(slide):
                faults.append(label+"图表缓存、公式或内嵌工作簿变化")
        base, palette = canvas(slide)
        zones = ornaments(slide.slide_layout, width, height)
        for s,box in positioned(slide.shapes):
            if min(box) < 0 or box[0]+box[2] > width+3 or box[1]+box[3] > height+3:
                faults.append(label+s.name+" 出界")
            if any(crosses(box, z) for z in zones):
                faults.append(label+s.name+" 覆盖装饰")
        for s,substrate in layers(slide.shapes,base,palette):
            if vacant(s):
                faults.append(label+"空占位符")
            if s._element.tag == qn("p:pic") and (not s.height or abs(s.width/s.height/aspect(s)-1) > .02):
                faults.append(label+s.name+" 图片变形")
            for r, bg in strokes(s, substrate, palette):
                ink = pigment(r._r.find(".//"+qn("a:solidFill")), palette, None)
                if not ink or ratio(ink, bg) < 4.5:
                    faults.append(label+s.name+" 对比不足")
            if s.has_chart:
                for font, bg in chart_fonts(s, substrate, palette):
                    ink = pigment(font._rPr.find(qn("a:solidFill")), palette, None)
                    if ratio(ink or palette.get("tx1","000000"),bg) < 4.5:
                        faults.append(label+s.name+" 图表对比不足")
    return faults


def physical(deck, work):
    app = shutil.which("soffice") or shutil.which("libreoffice")
    if not app:
        return ["无 soffice，未检查渲染"]
    work.mkdir(parents=True, exist_ok=True)
    with air_space() as temp:
        job = Path(temp).resolve()
        try:
            subprocess.run([app, "-env:UserInstallation="+(job/"office").as_uri(), "--headless", "--norestore", "--nolockcheck",
                            "--convert-to", "pdf", "--outdir", str(job), str(deck.resolve())],
                           check=True, capture_output=True, timeout=int(os.environ.get("SOFFICE_TIMEOUT", "90")))
        except (OSError,subprocess.SubprocessError) as exc:
            return ["LibreOffice 导出未完成（"+type(exc).__name__+"），未检查渲染"]
        pdf = job/(deck.stem+".pdf")
        if not pdf.is_file() or not pdf.read_bytes().startswith(b"%PDF-"):
            return ["LibreOffice 未生成有效 PDF，未检查渲染"]
        try:
            with contextlib.redirect_stdout(sys.stderr):
                import pymupdf
        except ImportError:
            shutil.copyfile(pdf,work/"projection.pdf")
            return ["无 PyMuPDF，未检查渲染"]
        result = []
        prs = Presentation(deck)
        with pymupdf.open(pdf) as doc:
            if len(doc) != len(prs.slides):
                return ["渲染页数不符"]
            for i, page in enumerate(doc):
                sw, sh = prs.slide_width, prs.slide_height
                slide = prs.slides[i]
                pix = page.get_pixmap(dpi=120)
                pix.save(work/f"screen-{i+1}.png")
                if pix.is_unicolor:
                    result.append(f"第{i+1}页 PDF 空白")
                blocks = [tuple(n/(sw if k%2 == 0 else sh)*(page.rect.width if k%2 == 0 else page.rect.height)
                                for k, n in enumerate(b)) for b in ornaments(slide.slide_layout, sw, sh)]
                decor = {re.sub(r"\s+","",obj.text) for owner in (slide.slide_layout.slide_master,slide.slide_layout)
                         for obj in leaves(owner.shapes) if obj.has_text_frame and not obj.is_placeholder}
                seen = []
                for line in (ln for b in page.get_text("dict",flags=0)["blocks"] for ln in b.get("lines",[])):
                    x,y,right,bottom = line["bbox"]
                    box = (x, y, right-x, bottom-y)
                    if x < -1 or y < -1 or right > page.rect.width+1 or bottom > page.rect.height+1:
                        result.append(f"第{i+1}页 PDF 文本越界")
                    value = re.sub(r"\s+","","".join(span["text"] for span in line.get("spans",[])))
                    if value and value in decor and any(crosses(box,b) for b in blocks):
                        continue
                    if any(crosses(box, b, min(box[3],b[3])*.35) for b in seen) or any(crosses(box,b,2) for b in blocks):
                        result.append(f"第{i+1}页 PDF 字块交叠或压到装饰")
                    seen.append(box)
                if words(slide).strip() and not seen:
                    result.append(f"第{i+1}页 PDF 无可读文字")
                for obj in slide.shapes:
                    if not obj.has_text_frame or not obj.text.strip() or obj.rotation:
                        continue
                    x,y,w,h = bounds(obj)
                    sx,sy = page.rect.width/sw,page.rect.height/sh
                    rect = pymupdf.Rect(sx*x-4,sy*y-4,sx*(x+w)+4,sy*(y+h)+4)
                    if re.sub(r"\s+","",obj.text) not in re.sub(r"\s+","",page.get_textbox(rect)):
                        result.append(f"第{i+1}页 {obj.name} 溢框或文字未渲染")
        shutil.copyfile(pdf, work/"projection.pdf")
        return result


def projection_faults(problems,pdf,profile,warnings):
    """装饰相交只提示。局部框未命中时从整页复查，真实裁边、空白或缺字仍拒收。"""
    readable = pdf.is_file() and not any(s.endswith("未检查渲染") for s in problems)
    faults = []
    for message in problems:
        if message.endswith(("未检查渲染","PDF 字块交叠或压到装饰")) or (
                readable and message.endswith(("溢框或文字未渲染","仍有溢框，请精简对应文字"))):
            warnings.append(message)
        else:
            faults.append(message)
    if readable:
        faults.extend(visible_text(pdf,profile))
    return faults


def second_pass():
    """Re-open the original paper/deck, check the delivered native objects, then render anew."""
    if __package__:
        from . import sounding_atlas as atlas
        from .flight_io import verify_delivery,verify_status,artifact_path
    else:
        import sounding_atlas as atlas
        from flight_io import verify_delivery,verify_status,artifact_path
    parser = argparse.ArgumentParser(description="复查内容来源、对象、模板和实际投影")
    parser.add_argument("--sonde-return",action="store_true")
    parser.add_argument("--drift-plan",type=Path)
    for key,default in (("input","/input"),("work","/app/work"),("output","/app/output")):
        parser.add_argument("--"+key,default=Path(default),type=Path)
    p = parser.parse_args()
    case = load_json(p.input/"case.json")
    packet = verify_delivery(case,p.input,p.output,p.work)
    plan = p.drift_plan or p.work/"fit.json"
    if atlas.digest(plan.read_bytes())!=packet["delivery_audit"].get("plan_sha256"):
        raise ValueError("换版方案与签收时不符")
    design = load_json(plan)
    deck = atlas.source_path(p.output,packet["product"])
    template = atlas.source_path(p.input,design["canvas"])
    prior = atlas.source_path(p.input,design["prior"]) if design.get("prior") else None
    warnings = []
    faults = inspect_file(template,deck,case["case_id"],prior,warnings,design.get("strict_autofit",False))
    profile = atlas.compare(design,p.input,deck)
    if profile!=load_json(artifact_path(case,p.output,p.work,packet["evidence_map"])):
        faults.append("证据文件与逐页文字或对象指纹不符")
    if atlas.speaker_book(profile).encode()!=artifact_path(case,p.output,p.work,packet["speaker_notes"]).read_bytes():
        faults.append("外附讲稿与备注不符")
    if profile!=packet.get("sounding_trace"):
        faults.append("逐页文字或对象指纹与来源不符")
    with air_space() as temp:
        projected = physical(deck,Path(temp))
        faults.extend(projection_faults(projected,Path(temp)/"projection.pdf",profile,warnings))
    print(json.dumps({"slides":len(profile),"warnings":warnings,"uncertainty":faults},ensure_ascii=False))
    if faults:
        raise ValueError("、".join(faults))
    return verify_status(case,packet)


def visible_text(pdf,profile):
    try:
        with contextlib.redirect_stdout(sys.stderr):
            import pymupdf
    except ImportError:
        return ["无 PyMuPDF，未核实投影文字"]
    def compact(s):
        return re.sub(r"\s+","",s).replace("−","-").replace("\u00ad","")
    faults = []
    with pymupdf.open(pdf) as rendered:
        if len(rendered)!=len(profile):
            return ["渲染页数不符"]
        for n,(page,row) in enumerate(zip(rendered,profile),1):
            text = compact(page.get_text("text"))
            for phrase in sorted(row["air_text"],key=len,reverse=True):
                target = compact(phrase)
                if target not in text:
                    faults.append(f"第{n}页可见文本缺失 "+phrase[:50])
                else:
                    text = text.replace(target,"",1)
    return faults


def review_cli():
    cli = argparse.ArgumentParser(description="从成稿回查母版、几何、对比度和旧稿数值")
    for key in ("skin", "deck", "case"):
        cli.add_argument(key, type=Path)
    cli.add_argument("old", type=Path, nargs="?")
    cli.add_argument("--project", type=Path, help="在工作目录真实渲染")
    cmd = cli.parse_args()
    case = load_json(cmd.case)
    if cmd.deck.is_dir():
        name = resolve_output_targets(case,cmd.deck,{"product":"fitted.pptx"})["product"]
        resolved = (cmd.deck/name).resolve()
        if cmd.deck.resolve() not in resolved.parents:
            raise ValueError("成稿不能越出交付目录")
        cmd.deck = resolved
    warnings = []
    failures = inspect_file(cmd.skin,cmd.deck,case["case_id"],cmd.old,warnings,case.get("strict_autofit",False))
    if cmd.project and Presentation:
        warnings.extend(physical(cmd.deck,cmd.project))
    print(json.dumps({"uncertainty":failures,"warnings":warnings},ensure_ascii=False))
    return 2 if failures else 0


if __name__ == "__main__":
    sys.exit(run_cli(second_pass if "--sonde-return" in sys.argv else review_cli))
