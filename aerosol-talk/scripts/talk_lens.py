import sys; sys.dont_write_bytecode = True
import argparse, colorsys, contextlib, hashlib, io, json, math, os, posixpath, re, shutil, subprocess
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED
from pathlib import Path
from xml.sax.saxutils import escape
if __package__:
    from . import plume_index as plume
    from .science_guard import QUANTITY, PRIOR, prior_only, credit_text, check_science
    from .chart_review import workbook, series_data, review_chart
    from .flight_io import air_space, read_text, load_json, run_cli, resolve_output_targets, review_root
else:
    import plume_index as plume
    from science_guard import QUANTITY, PRIOR, prior_only, credit_text, check_science
    from chart_review import workbook, series_data, review_chart
    from flight_io import air_space, read_text, load_json, run_cli, resolve_output_targets, review_root

try:
    from pptx import Presentation
    from pptx.oxml.ns import qn
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
except ImportError:
    Presentation = None

SKETCH = re.compile(r"\b(?:schematic|workflow|flowchart)\b|示意图|流程图",re.I)
LOCKED = ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")
COMMANDS = ("polish_and_audit_deck","audit_science_coverage")


def related(z, part):
    folder, leaf = posixpath.split(part)
    rels = posixpath.join(folder,"_rels",leaf+".rels")
    if rels not in z.namelist():
        return {}
    return {r.get("Id"):posixpath.normpath(posixpath.join(folder,r.get("Target"))).lstrip("/")
            for r in ET.fromstring(z.read(rels)) if r.get("TargetMode") != "External"}


def slide_order(z):
    root = ET.fromstring(z.read("ppt/presentation.xml"))
    links = related(z,"ppt/presentation.xml")
    rel_id = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    return [links[s.get(rel_id)] for s in root.findall("./{*}sldIdLst/{*}sldId")]


def spoken_parts(deck):
    with ZipFile(deck) as z:
        for i,part in enumerate(slide_order(z),1):
            refs = related(z,part).values()
            for file in [part]+[v for v in refs if v.startswith("ppt/notesSlides/")]:
                root = ET.fromstring(z.read(file))
                notes = file!=part
                for s in root.iterfind(".//{*}sp"):
                    ph = s.find(".//{*}ph")
                    if notes and ph is not None and ph.get("type")!="body":
                        continue
                    for p in s.iterfind("./{*}txBody/{*}p"):
                        text = compact("".join(t.text or "" for t in p.iterfind(".//{*}t")))
                        if text:
                            yield i,"notes" if notes else "body",text
                for row in root.iterfind(".//{*}tbl/{*}tr"):
                    text = " ".join("".join(t.text or "" for t in c.iterfind(".//{*}t")) for c in row)
                    yield i,"table",compact(text)


def science_fragments(text):
    """Only quote material present in source text. Keep qualifiers attached to values."""
    text = compact(text)
    for m in re.finditer(r"(?<![A-Za-z0-9_])(?:[A-Z]{2,}\d*(?:[.-]\d+)?|[A-Za-z]{1,6}[-_]\d+|"
                         r"[A-Za-z]+[₀-₉]+|[A-Za-z]+(?:-[A-Za-z]+)+)(?![A-Za-z0-9_])",text):
        yield "term",m[0]
    for m in re.finditer(r"(?<![A-Za-z])(?:[A-Za-z]{3,}(?:\s+[A-Za-z]{3,}){0,3})",text):
        term = re.sub(r"^(?:with|under|from|into|this|that|only|when|were|using|these|the)\s+","",m[0],flags=re.I)
        if not re.fullmatch(r"Figure|Table|Results?|However|Only|Under|From|With|When|Using|This|That|Were",term,re.I):
            yield "term",term
    for m in re.finditer(r"\b[a-zA-Z]{5,}\b",text):
        if not re.fullmatch(r"Using|This|That|These|Those|Under|Above|After|Before|During|About|Figure|Table|Results?|Their|Other|Which",m[0],re.I):
            yield "term",m[0]
    for m in re.finditer(r"(?:\b(?:only|under|during|within|without|except|after|before|above|below|at|for)\s+"
                         r"|仅(?:在|限)?|当|条件为|不含|低于|高于)[^。，；;,\n]{1,48}?(?=[，,。;；]|\.(?:\s|$)|$)",text,re.I):
        yield "qualifier",m[0]
    for m in QUANTITY.finditer(text):
        if m[2]:
            yield "quantity", m[0]
    for m in re.finditer(r"(?<![A-Za-z0-9._])(?:[nNpP]\s*)?(?:[=<>≤≥≈]{1,2}\s*)?"
                         r"[+−-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?:\s*±\s*\d+(?:\.\d+)?)?"
                         r"(?:\s*(?:%|°C|℃|K\b|[μµunm]?g/m[³3]|[μµunm]?mol(?:/m[²2])?(?:/s)?|"
                         r"pp[mb]\b|hPa\b|m/s|[mk]?m\b|nm\b|ms\b|s\b|[μµunm]?g\s+m[⁻-][³3]))?",text):
        yield "quantity",m[0]
    for phrase in re.split(r"(?<=[。！？；;])|\.\s+(?=[A-Z])",text):
        phrase = phrase.strip(" .。;；")
        if 4<=len(phrase)<=95 and (re.search(r"\d|[一-龥]",phrase) or 2<=len(phrase.split())<=10):
            yield "phrase",phrase


def audit_science_coverage(pptx_path, source_paths):
    """Return observed locations and missing source strings; a lexical check cannot validate causality."""
    paths = [source_paths] if isinstance(source_paths,(str,Path)) else list(source_paths)
    if not paths:
        raise ValueError("需要论文来源")
    lines = list(spoken_parts(Path(pptx_path)))
    if not lines:
        raise ValueError("成稿无正文、表格或讲稿可核对")
    items = {}
    for entry in paths:
        src = Path(entry)
        pages = page_text(src)
        if not any(p.strip() for p in pages):
            raise ValueError(f"{src.name} 无可提取文本，请先核对 OCR")
        for i,page in enumerate(pages,1):
            for raw in page.splitlines():
                for kind,value in science_fragments(raw):
                    if value not in items:
                        items[value] = {"kind":kind,"text":value,"source":src.name,"leaf":i}
    if not items:
        raise ValueError("原件无可核对的科学短语、术语或数值")
    gaps = []
    for value, item in items.items():
        edge = r"[a-zA-Z0-9_₀-₉]" if item["kind"]!="quantity" else r"[a-zA-Z0-9_.+−-]"
        pattern = r"(?<!"+edge+r")"+re.escape(value)+r"(?![a-zA-Z0-9_₀-₉]|\.\d)"
        if item["kind"] == "quantity":
            pattern = pattern.replace(r"\ ",r"\s*")
        found = re.compile(pattern)
        locations = list(dict.fromkeys((i,area) for i,area,line in lines if found.search(line)))
        item["matches"] = [{"slide":i,"area":area} for i,area in locations]
        if not locations:
            gaps.append(value)
    return {"missing":gaps,"checked":len(items),"items":list(items.values())}


def pdf_engine():
    try:
        with contextlib.redirect_stdout(sys.stderr):
            try:
                import pymupdf
            except ImportError:
                import fitz as pymupdf
        return pymupdf
    except ImportError:
        return None


def under(root, name):
    target = (root/name).resolve()
    if root.resolve() not in target.parents:
        raise ValueError("文件超出指定目录")
    return target


def page_text(paper):
    return plume.page_text(paper)


def compact(text):
    return " ".join(text.replace("−","-").replace("µ","μ").split())


def cells(row):
    marker = "[Schematic] " if row["role"] == "diagram" else ""
    credit = " · "+credit_text(row["credit"]) if row.get("credit") else ""
    en = row.get("language") == "en"
    fields = {"thesis":marker+row["point"],"observations":"\n".join(row.get("facts", [])),
              "locator":("Source · " if en else "来源 · ")+row["cite"]+credit,
              "clock":str(row["clock"])+(" s" if en else " 秒")}
    for index,text in enumerate(plume.indicators(row),1):
        fields["metric" if index==1 else f"metric{index}"] = text
    return fields


def citation_match(quote,page):
    """仅折叠排版断行和词内连字符。数字、符号、单位及引文其余内容必须连续吻合。"""
    def folded(s):
        s = s.replace("\u00ad","").replace("−","-").replace("µ","μ")
        s = re.sub(r"(?<=[A-Za-z])\s*[-‐‑]\s*(?=[A-Za-z])","",s)
        s = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])","",s)
        return " ".join(s.split())
    def found(q,p):
        if not q:
            return False
        left = r"(?<![\d.−+\-])" if q[0].isdigit() else ""
        right = r"(?!\d|\.\d)" if q[-1].isdigit() else ""
        return bool(re.search(left+re.escape(q)+right,p))
    if found(quote.strip(),page):
        return "exact"
    if found(folded(quote),folded(page)):
        return "layout"
    # 无连字符的单词中断也只能跨真实行尾连接，不去除数字、单位与相邻词之间的普通空格。
    def heal(text):
        return folded(re.sub(r"(?<=[A-Za-z])[ \t]*\r?\n[ \t]*(?=[A-Za-z])","",text))
    return "layout" if found(heal(quote),heal(page)) else None


# Chapter names and printed folios need not coincide with the PDF's physical page.
_LOCATOR = re.compile(r"(?<![A-Za-z])(fig(?:ure)?\.?|table|图|表)\s*([A-Z]?\d+[a-z]?)(?![A-Za-z0-9])",re.I)


def locators(text):
    return {("table" if k.lower() in ("table","表") else "figure",number.casefold())
            for k,number in _LOCATOR.findall(text)}


def check_slide(r,i,pages,case_id,warnings,seen):
    if not isinstance(r.get("point"),str):
        raise ValueError("缺少结论标题 point")
    title, speech, clock = r["point"].strip(), plume.notes(r), r["clock"]
    facts, kind, leaf = r.get("facts",[]), r.get("role"), r.get("leaf")
    if type(leaf) is not int or not 1 <= leaf <= len(pages):
        raise ValueError(f"第{i}页原文页号越界")
    if not all(isinstance(r.get(k),str) and r[k].strip() for k in ("quote","cite")):
        raise ValueError(f"第{i}页缺少连续引文 quote 或定位 cite")
    excerpt, citation = compact(r["quote"]), compact(r["cite"])
    raw = pages[leaf-1]
    match = citation_match(r["quote"],raw)
    if not match:
        raise ValueError(f"第{i}页引文与原文物理页 {leaf} 不符")
    if match == "layout":
        warnings.append(f"第{i}页引文与原文物理页 {leaf} 存在断行或连字符差异，归一后连续命中，数值仍按原文核验")
    if locators(citation) - locators(raw):
        warnings.append(f"第{i}页原文物理页 {leaf} 未识别定位中的图表编号，请复核 {citation}")
    if not title or len(title) > 94 or re.search(r"[。！？!?;；\n]|(?<!\bFig)\.\s+[A-Z]",title.rstrip("。.!?")):
        raise ValueError("标题只保留一个短结论")
    if not isinstance(facts,list) or len(facts) > 5 or any(not isinstance(f,str) or not f.strip() or "\n" in f for f in facts):
        raise ValueError("分解长段落，最多五条短语")
    if title in seen:
        raise ValueError("重复结论")
    seen.add(title)
    if kind not in ("result","diagram","prior","cover"):
        raise ValueError("未声明证据类型")
    if SKETCH.search(excerpt+" "+citation) and kind != "diagram":
        raise ValueError("示意图误作实测")
    if kind != "diagram" and "[Schematic]" in title:
        raise ValueError("图示类型不一致")
    if kind == "diagram" and r.get("bars"):
        raise ValueError("示意页不得混入实测柱图")
    plume.complementary(r,warnings,i)
    flow = r.get("flow_shape","crosswind")
    if flow not in ("crosswind","cloudbank","twin_sounding","peak_reading"):
        raise ValueError("未知的图文版式")
    metrics = plume.indicators(r)
    if ((flow=="peak_reading" and not metrics) or
        (metrics and flow in ("twin_sounding","cloudbank")) or
        (flow=="twin_sounding")!=("peer_crop" in r) or
        (flow in ("twin_sounding","cloudbank") and "crop" not in r)):
        raise ValueError("图件与版式不匹配")
    if flow=="twin_sounding" and r["crop"]==r["peer_crop"]:
        raise ValueError("双图必须来自不同的原始区域")
    if "air_limit" in r and not isinstance(r["air_limit"],str):
        raise ValueError("适用边界应为文字")
    if not isinstance(r.get("drift_math",[]),list):
        raise ValueError("drift_math 应为逐项计算的列表")
    confidence = "derived" if r.get("drift_math") else "direct"
    if r.get("confidence_band",confidence)!=confidence:
        raise ValueError("证据性质与算术声明不符")
    words = " ".join([title,*facts,*metrics])
    if sum(key in r for key in ("bars","crop","grid")) > 1:
        raise ValueError("右栏只选一种主证据图表，指标条可与它同页")
    if "grid" in r:
        grid = r["grid"]
        if (kind == "diagram" or not isinstance(grid,list) or not 2 <= len(grid) <= 8 or
            not all(isinstance(line,list) and 1 <= len(line) == len(grid[0]) <= 6 and
                    all(isinstance(v,str) and v.strip() and len(v)<=40 for v in line) for line in grid)):
            raise ValueError("原生表需短表头与等宽数据行")
        words += " "+" ".join(v for line in grid for v in line)
    cover = words+" "+cells(r)["locator"]
    if (i == 1 or kind=="cover") and ((case_id and str(case_id) in cover) or "case_id" in cover.lower()):
        raise ValueError("封面出现案例号")
    if type(clock) is not int or clock < 1 or not speech or compact(speech) in compact(words):
        raise ValueError("每页应补充可讲述的解读与秒数")
    utterance = r["speech"]
    spoken = utterance if isinstance(utterance,str) else " ".join(
        utterance[k] for k in plume.MODULES if k in utterance)
    # Exclude generated section headings and filler from both pacing and storyline checks.
    length = len(re.findall(r"[一-龥]|[a-zA-Z0-9]+",spoken))
    target = 6 if r.get("language") == "zh" else 3
    pace = dict(page=i,clock=clock,spoken_units=length,units_per_second=round(length/clock,2),
                suggested_seconds=max(1,math.ceil(length/target)),over_budget=length>clock*target)
    if pace["over_budget"]:
        warnings.append(f"第{i}页讲稿配速偏紧，建议至少 {pace['suggested_seconds']} 秒或精简讲稿")
    has_limit = bool(r.get("air_limit","").strip() or re.search(
            r"局限|限制|仅限|限于|尚未|未验证|未测试|仅在|外推|适用范围|"
            r"\b(?:limitation[s]?|limited to|only (?:in|at|under|for)|restrict\w*|untested|"
            r"not (?:evaluated|tested|validated)|generaliz\w*|cannot extrapolate)\b",
            words+" "+spoken,re.I))
    if "bars" in r:
        series_data(r["bars"])
    recalculation = check_science(r,pages,citation_match,metrics,warnings,i)
    if recalculation:
        r["recalculation"] = recalculation
    else:
        r.pop("recalculation",None)
    return pace,has_limit


def check_outline(plan, pages, case_id, warnings=None):
    warnings = [] if warnings is None else warnings
    plume.prepare_plan(plan,pages)
    rows = plan["slides"]
    pacing, limits = [], []
    seen = set()
    for i,r in enumerate(rows,1):
        try:
            pace,has_limit = check_slide(r,i,pages,case_id,warnings,seen)
            pacing.append(pace)
            if has_limit:
                limits.append(i)
        except ValueError as exc:
            if str(exc).startswith(f"第{i}页"):
                raise
            raise ValueError(f"第{i}页 {exc}") from exc
    plan["_pacing_audit"] = pacing
    plan["_storyline_audit"] = dict(slides=len(rows),has_limitations=bool(limits),limitation_pages=limits,
                                     needs_review=len(rows)>1 and not limits)
    if plan["_storyline_audit"]["needs_review"]:
        warnings.append(f"第{len(rows)}页前尚未说明适用边界或局限，请核对结论可推广范围")


def luminance(rgb):
    values = [int(rgb[k:k+2],16)/255 for k in (0,2,4)]
    return sum(w*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4)
               for v,w in zip(values,(.2126,.7152,.0722)))


def contrast_ratio(ink,paper):
    a,b = sorted((luminance(ink),luminance(paper)))
    return (b+.05)/(a+.05)


def pigment(fill,palette,base):
    if fill is None:
        return base
    for node in fill:
        key = node.get("lastClr") or node.get("val","")
        color = palette.get(key,key)
        if not re.fullmatch("[a-fA-F0-9]{6}",color):
            continue
        rgb = [int(color[k:k+2],16)/255 for k in (0,2,4)]
        alpha = 1
        for effect in node:
            kind = effect.tag.split("}")[-1]
            v = float(effect.get("val",100000))/100000
            if kind=="alpha":
                alpha = v
            elif kind in ("lumMod","lumOff"):
                h,l,s = colorsys.rgb_to_hls(*rgb)
                rgb = colorsys.hls_to_rgb(h,max(0,min(1,l*v if kind=="lumMod" else l+v)),s)
            elif kind in ("tint","shade"):
                rgb = [x*v+(1-v if kind=="tint" else 0) for x in rgb]
        return "".join(f"{round(255*v*alpha+int(base[k:k+2],16)*(1-alpha)):02X}" for v,k in zip(rgb,(0,2,4)))
    return base


def canvas(slide):
    layout = slide.slide_layout
    master = layout.slide_master
    theme = ET.fromstring(master.part.part_related_by(RT.THEME).blob)
    colors = {n.tag.split("}")[-1]:pigment(n,{},"FFFFFF") for n in theme.find(".//"+qn("a:clrScheme"))}
    mapping = master._element.find(qn("p:clrMap"))
    if mapping is not None:
        colors.update({k:colors[v] for k,v in mapping.items() if v in colors})
    bg,complex_fill = colors.get("bg1","FFFFFF"),False
    for owner in (master,layout,slide):
        for fill in owner._element.xpath("./p:cSld/p:bg/p:bgRef | ./p:cSld/p:bg/p:bgPr/*"):
            if fill.tag in (qn("a:solidFill"),qn("p:bgRef")):
                bg,complex_fill = pigment(fill,colors,bg),False
            elif fill.tag in (qn("a:gradFill"),qn("a:blipFill")):
                complex_fill = True
    return bg,colors,complex_fill


def contrast_audit(prs):
    """从磁盘回读正文、表格及原生坐标轴的可解析实色，复杂底图单列人工核查。"""
    measured,issues,warnings = [],[],[]
    for number,slide in enumerate(prs.slides,1):
        bg,palette,complex_fill = canvas(slide)
        if complex_fill:
            warnings.append(f"第{number}页含渐变或图片底色，需按实际投影复查对比度")
        def measure(label,ink,paper):
            ratio = contrast_ratio(ink,paper)
            measured.append(ratio)
            if ratio<4.5:
                issues.append(f"第{number}页 {label} 对比度 {ratio:.2f}:1 低于 4.5:1")
        for obj in slide.shapes:
            frames = []
            if obj.has_text_frame:
                frames.append((obj.text_frame,pigment(obj._element.find("./{*}spPr/{*}solidFill"),palette,bg)))
            if obj.has_table:
                frames.extend((c.text_frame,pigment(c._tc.find("./{*}tcPr/{*}solidFill"),palette,bg))
                              for c in obj.table.iter_cells() if not c.is_spanned)
            for frame,paper in frames:
                for para in frame.paragraphs:
                    inherited = pigment(para._p.find("./{*}pPr/{*}defRPr/{*}solidFill"),palette,palette.get("tx1","000000"))
                    for run in para.runs:
                        if run.text.strip():
                            fill = run._r.find("./{*}rPr/{*}solidFill")
                            ink = pigment(fill,palette,paper) if fill is not None else inherited
                            measure(obj.name,ink,paper)
            if obj.has_chart:
                chart = obj.chart._element
                paper = pigment(chart.find("./{*}spPr/{*}solidFill"),palette,bg)
                for fill in chart.xpath(".//c:catAx//a:solidFill | .//c:valAx//a:solidFill"):
                    if fill.getparent().tag in (qn("a:rPr"),qn("a:defRPr")):
                        measure(obj.name+" 轴标",pigment(fill,palette,paper),paper)
    return dict(threshold=4.5,checked=len(measured),min_ratio=min(measured,default=None),
                failures=list(dict.fromkeys(issues)),warnings=warnings)


def speaker_book(prs,language=None):
    blocks = []
    for i,slide in enumerate(prs.slides,1):
        text = slide.notes_slide.notes_text_frame.text
        lang = language or ("zh" if any(t in text for t in plume.TITLES) else "en")
        heading = f"Slide {i}" if lang=="en" else f"第 {i} 页"
        blocks.append(f"## {heading}\n\n{text}\n")
    return "\n".join(blocks)


def evidence_map(prs,plan,index):
    rows = plume.links(plan,index)
    for row,slide in zip(rows,prs.slides):
        row["shapes"] = [{"id":s.shape_id,"name":s.name,"kind":"chart" if s.has_chart else "table" if s.has_table
                          else "text" if s.has_text_frame else "figure"} for s in slide.shapes]
        row["notes_sha256"] = hashlib.sha256(slide.notes_slide.notes_text_frame.text.encode()).hexdigest()
    return rows


def notes_book(plan):
    return "\n".join(f'## {i} · {cells(r)["clock"]}\n{plume.notes(r)}\n' for i,r in enumerate(plan["slides"],1))


def figure_box(page, row, engine):
    return plume.figure_box(page,row,engine)


def crop_png(paper, row, inp=None):
    focus = row.get("crop")
    if isinstance(focus,str) and focus != "auto":
        if Path(focus).suffix.lower() not in (".png",".jpg",".jpeg") or Path(focus).is_absolute():
            raise ValueError("独立图件须用输入目录内 PNG 或 JPEG 相对路径")
        return plume.image_png(under(inp or paper.parent,focus))
    engine = pdf_engine()
    if not engine or paper.suffix.lower() != ".pdf":
        raise ValueError("裁图需要 PDF 和 PyMuPDF")
    with engine.open(paper) as doc:
        page = doc[row["leaf"]-1]
        focus = row["crop"]
        if focus == "auto":
            clip = figure_box(page, row, engine)
        else:
            a,b,c,d = focus
            if not (0 <= a < c <= 1 and 0 <= b < d <= 1):
                raise ValueError("图框坐标非法")
            w,h = page.rect.width,page.rect.height
            clip = engine.Rect(a*w,b*h,c*w,d*h)
        if clip.is_empty or not page.rect.contains(clip):
            raise ValueError("图框超出原页")
        # 方案使用显示页坐标。先反算到论文原始坐标，再撤销整页旋转。
        if page.rotation:
            clip = clip * page.derotation_matrix
            page.set_rotation(0)
        scale = engine.Matrix(300/72,300/72)
        edges = (clip*scale).irect
        if page.rect.get_area()*(300/72)**2<=26000000:
            full = page.get_pixmap(dpi=300,alpha=False)
            pix = engine.Pixmap(engine.csRGB,edges,False)
            pix.copy(full,edges)
            pix.set_dpi(300,300)
        else:
            pix = page.get_pixmap(clip=clip,dpi=300,alpha=False)
        if pix.is_unicolor:
            raise ValueError("图框无有效内容")
        return pix.tobytes("png")


def locks(path):
    with ZipFile(path) as z:
        return {k:hashlib.sha256(z.read(k)).hexdigest() for k in z.namelist()
                if k.startswith(LOCKED) and k.endswith((".xml", ".rels"))}


def envelope(deck, skin=None, warnings=None, strict=False):
    protected = locks(skin) if skin else {}
    if skin and protected != locks(deck):
        raise ValueError("母版、版式或主题的字节已变化")
    with ZipFile(deck) as z:
        for k in z.namelist():
            if not k.endswith(".xml"):
                continue
            root = ET.fromstring(z.read(k))
            if any(e.tag.split("}")[-1] in {"normAutofit","spAutoFit"} for e in root.iter()):
                if k not in protected or strict:
                    raise ValueError("Autofit 与锁定要求冲突，检查 "+k)
                if warnings is not None:
                    warnings.append("保留模板原有 Autofit，已锁定原始部件 "+k)


def names(plan,case,out):
    names = resolve_output_targets(case,out,{"product":plan.get("product","talk.pptx"),
                                            "briefing":plan.get("briefing","briefing.md"),
                                            "plume_brief":"plume_brief.md", "speaker_notes":"speaker_notes.md",
                                            "evidence_map":"evidence_map.json"})
    if names["briefing"]==names["speaker_notes"]:
        names["briefing"] = "briefing.md"
    if names["briefing"]=="plume_brief.md":
        raise ValueError("独立讲稿与核查报告不可重名")
    return {k:names[k] for k in ("product","briefing","speaker_notes","evidence_map")}


def disk_review(plan, inp, out, warnings=None):
    paper = under(inp, plan["paper"])
    case = load_json(inp/"case.json")
    pages = page_text(paper)
    task = read_text(inp/"task.md") if (inp/"task.md").is_file() else ""
    plume.prepare_case(plan,pages,case,task)
    check_outline(plan,pages,case["case_id"])
    targets = names(plan,case,out)
    deck = under(out,targets["product"])
    skin = plan.get("skin") or plan.get("seed_deck")
    envelope(deck,under(inp,skin) if skin else None,warnings,plan.get("strict_autofit",False))
    prs = Presentation(deck)
    if len(prs.slides) != len(plan["slides"]):
        raise ValueError("页数不符")
    if under(out,targets["briefing"]).read_text(encoding="utf-8") != notes_book(plan):
        raise ValueError("外附演讲备注漂移")
    for i, (s,r) in enumerate(zip(prs.slides, plan["slides"]),1):
        expected = {k:v for k,v in cells(r).items() if v}
        actual = [obj for obj in s.shapes if obj.has_text_frame]
        if len(actual) != len(expected) or {obj.name:obj.text for obj in actual} != expected:
            raise ValueError(f"第{i}页标题、证据、来源或计时漂移")
        if not s.has_notes_slide or s.notes_slide.notes_text_frame.text != expected["clock"]+" · "+plume.notes(r):
            raise ValueError(f"第{i}页备注漂移")
        pictures = [v for v in s.shapes if v._element.tag == qn("p:pic")]
        crops = [crop_png(paper,dict(r,crop=r[k]),inp) for k in ("crop","peer_crop") if k in r]
        if [v.image.blob for v in pictures]!=crops:
            raise ValueError("原图和裁图区域不符")
        grids = [[[cell.text for cell in line.cells] for line in obj.table.rows] for obj in s.shapes if obj.has_table]
        if grids != ([r["grid"]] if "grid" in r else []):
            raise ValueError(f"第{i}页原生表格漂移")
        for obj in s.shapes:
            if not obj.has_table:
                continue
            rows = obj.table.rows
            for j,line in enumerate(rows):
                edges = {"lnT","lnB"} if j==0 else {"lnB"} if j==len(rows)-1 else set()
                for cell in line.cells:
                    visible = {node.tag.rsplit("}",1)[-1] for node in cell._tc.xpath("./a:tcPr/*[a:solidFill]")
                               if node.tag.rsplit("}",1)[-1].startswith("ln")}
                    if edges!=visible:
                        raise ValueError(f"第{i}页原生表格三线边框漂移")
        charts = [v.chart for v in s.shapes if v.has_chart]
        if len(charts) != int("bars" in r):
            raise ValueError("原生图数量不符")
        if charts:
            review_chart(charts[0],r["bars"])
    if under(out,targets["speaker_notes"]).read_text("utf-8")!=speaker_book(prs,plan.get("language")):
        raise ValueError("外附四段讲稿与逐页备注漂移")
    return prs


def paper_geometry(p, engine, slide=None, dimensions=None):
    notes, seen = [], []
    for block in p.get_text("dict",flags=0)["blocks"]:
        for line in block.get("lines",[]):
            rect = engine.Rect(line["bbox"])
            if not p.rect.contains(rect):
                notes.append(f"第{p.number+1}页投影越界")
            for prev in seen:
                shared = rect & prev
                if shared.width > 2 and shared.height > min(rect.height,prev.height)*.35:
                    notes.append(f"第{p.number+1}页投影文字交叠")
            seen.append(rect)
    if slide is not None:
        sx,sy = p.rect.width/dimensions[0],p.rect.height/dimensions[1]
        for obj in slide.shapes:
            if not obj.has_text_frame or not obj.text.strip():
                continue
            bounds = engine.Rect(obj.left*sx-3,obj.top*sy-3,(obj.left+obj.width)*sx+3,(obj.top+obj.height)*sy+3)
            visible = p.get_textbox(bounds)
            flat = lambda t: re.sub(r"\s+", "",compact(t))
            if obj.name=="observations":
                visible = visible.replace("•","")
            if flat(obj.text) not in flat(visible):
                notes.append(f"第{p.number+1}页 {obj.name} 文本框溢出或缺字")
    return list(dict.fromkeys(notes))


WIRE_NOTICE = "仅提供 WIREFRAME ONLY 线框预览，未核验实际投影。请在展示环境确认字体与遮挡。"


def serious(issue):
    return bool(re.search(r"PDF 页数有异|无有效图文|投影越界|页出界|越出画幅",issue))


_REPAIRS = (
    (r"页数有异|无有效图文", "projection", "核对导出页数、空白页和隐藏页，修订后重新导出。"),
    (r"出界|越界|越出画幅", "bounds", "将超界对象移回画布安全区，再复核投影。"),
    (r"溢出|缺字|交叠|重叠|字体", "typography", "核对替代字体、换行和边距，必要时精简文本。"),
    (r"配速", "pacing", "按建议时长调整各页分配，或缩短口头说明。"),
    (r"过密|拆页|要点超过", "density", "拆分长要点，把解释移入讲稿。"),
    (r"局限|适用边界", "storyline", "从论文中补入适用条件与未验证范围。"),
    (r"对比度", "contrast", "核对实际底色与字号，调整前景色后复测。"),
    (r"缺件|缺交", "contract", "核对合同必交件和导出状态，补齐后重新签收。"),
    (r"计算|推导|混算|翻倍", "calculation", "复查各操作数的原页、单位、统计口径和舍入精度。"),
    (r"Autofit|模板", "template", "保留锁定部件，核对母版和正文框的自动调整设置。"),
    (r"线框|投影稿", "wireframe", "在具备 LibreOffice 的环境导出并逐页检查真实投影。"),
)


def repair_plan(warnings,page_count=1,errors=()):
    result = []
    for issue in dict.fromkeys([*warnings,*errors]):
        if issue==WIRE_NOTICE and any(w!=WIRE_NOTICE and "线框" in w for w in warnings):
            continue
        category, action = next(((cat,fix) for pattern,cat,fix in _REPAIRS if re.search(pattern,issue)),
                                ("evidence","对照对应物理页的原文、题注和附件复核。"))
        if "线框" in issue:
            category, action = _REPAIRS[-1][1:]
        match = re.search(r"第\s*(\d+)\s*页",issue)
        # Source folios in attachment warnings are not presentation slide numbers.
        pages = [int(match[1])] if match and issue.startswith("第") and int(match[1])<=page_count else [None]
        if category=="wireframe":
            pages = range(1,page_count+1)
        for page in pages:
            result.append(dict(page=page,severity="error" if issue in errors or serious(issue) else "warning",
                               category=category,detail=issue,suggested_action=action))
    return result


def wire_png(slide,width,height,number,target):
    """Label a structural preview unambiguously even when PDF export is unavailable."""
    from PIL import Image, ImageDraw, ImageFont, PngImagePlugin
    scale = min(1456/width,1000/height)
    w,h = round(width*scale),round(height*scale)
    pad,header = 24,66
    image = Image.new("RGB",(w+2*pad,h+pad+header),"#e7eef3")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0,0,image.width,header-10),fill="#10202E")
    draw.rectangle((pad,header,pad+w,header+h),fill="white",outline="#93a8b6",width=2)
    def label(x,y,text,size,color):
        try:
            font = ImageFont.load_default(size=size)
        except TypeError:  # Older Pillow versions have a fixed-size built-in font.
            stamp = Image.new("L",(max(1,len(text))*7,13))
            ImageDraw.Draw(stamp).text((0,0),text,font=ImageFont.load_default(),fill=255)
            factor = max(1,size//10)
            mask = stamp.resize((stamp.width*factor,stamp.height*factor))
            image.paste(color,(x,y,x+mask.width,y+mask.height),mask)
        else:
            draw.text((x,y),text,font=font,fill=color)
    notice = f"WIREFRAME ONLY   /   SLIDE {number:03d}"
    label(pad,14,notice,24,"#ffffff")
    for i,obj in enumerate(slide.shapes,1):
        x,y = round(obj.left*scale)+pad,round(obj.top*scale)+header
        dx,dy = round(obj.width*scale),round(obj.height*scale)
        fill = "#e4f4f8" if obj.has_text_frame else "#d8eee9"
        draw.rectangle((x,y,x+dx,y+dy),fill=fill,outline="#126177",width=2)
        name = re.sub(r"[^\x20-\x7e]","?",obj.name)
        if dy>18 and dx>30:
            label(x+6,y+4,(f"{i:02d}  "+name)[:max(2,(dx-12)//10)],16,"#10202E")
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Description",notice)
    buffer = io.BytesIO()
    image.save(buffer,format="PNG",pnginfo=meta)
    target.write_bytes(buffer.getvalue())


def projection(deck, prs, work, wire=False):
    work.mkdir(parents=True, exist_ok=True)
    width, height = prs.slide_width, prs.slide_height
    notes = []
    for page, slide in enumerate(prs.slides, 1):
        shapes,boxes = [],[]
        for s in slide.shapes:
            x,y,w,h = s.left,s.top,s.width,s.height
            if min(x,y) < 0 or x+w > width or y+h > height:
                notes.append(f"第{page}页出界")
            if any(min(x+w,a+c)>max(x,a)+12700 and min(y+h,b+d)>max(y,b)+12700 for a,b,c,d in boxes):
                notes.append(f"第{page}页图文重叠")
            boxes.append((x,y,w,h))
            shapes.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" stroke="teal" stroke-width="11000"/><text x="{x}" y="{y+140000}" font-size="123000">{escape(s.name)}</text>')
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 -270000 {width} {height+270000}">'
               f'<text x="30000" y="-55000" font-size="175000">WIREFRAME ONLY / SLIDE {page:03d}</text>'
               +''.join(shapes)+'</svg>')
        (work/f"wire-{page}.svg").write_bytes(svg.encode())
    def fallback(reason=None):
        if reason:
            notes.append(reason)
        folder = work/"previews"
        folder.mkdir(exist_ok=True)
        for i,slide in enumerate(prs.slides,1):
            wire_png(slide,width,height,i,under(work,f"previews/slide-{i:03d}.png"))
        return "wire",list(dict.fromkeys(notes))
    office = None if wire else shutil.which("soffice.com") or shutil.which("soffice") or shutil.which("libreoffice")
    engine = None if wire else pdf_engine()
    if wire:
        return fallback()
    if not office or not engine:
        return fallback("缺少 LibreOffice 或 PyMuPDF，已降级为线框预览")
    with air_space() as temp:
        directory = Path(temp).resolve()
        try:
            subprocess.run([office,"-env:UserInstallation="+(directory/"profile").as_uri(),"--headless","--norestore","--nolockcheck","--convert-to",
                            "pdf","--outdir",str(directory),str(deck.resolve())],
                           timeout=int(os.environ.get("SOFFICE_TIMEOUT", "90")),capture_output=True,check=True)
        except subprocess.TimeoutExpired:
            return fallback("LibreOffice 导出超时，已降级为线框预览")
        except (OSError,subprocess.SubprocessError):
            return fallback("LibreOffice 导出失败，已降级为线框预览")
        pdf = directory/(deck.stem+".pdf")
        if not pdf.is_file() or not pdf.read_bytes().startswith(b"%PDF-"):
            return fallback("未得到有效投影稿，已降级为线框预览")
        try:
            with engine.open(pdf) as doc:
                if len(doc) != len(prs.slides):
                    notes.append("PDF 页数有异")
                for p in doc:
                    pixels = p.get_pixmap(dpi=120)
                    pixels.save(work/f"screen-{p.number+1}.png")
                    if pixels.is_unicolor:
                        notes.append(f"第{p.number+1}页无有效图文")
                    slide = prs.slides[p.number] if p.number < len(prs.slides) else None
                    notes.extend(paper_geometry(p,engine,slide,(width,height)))
        except (RuntimeError,ValueError,OSError) as exc:
            return fallback(f"无法读取投影稿，已降级为线框预览（{exc}）")
        shutil.copyfile(pdf,work/"proof.pdf")
    return "pdf",list(dict.fromkeys(notes))


def dimensions(deck):
    with ZipFile(deck) as z:
        size = ET.fromstring(z.read("ppt/presentation.xml")).find("{*}sldSz")
        return [int(size.get(k)) for k in ("cx","cy")]


def polish_and_audit_deck(pptx_path, template_path, work_dir):
    """Strip mutable auto-sizing tags in a work copy. Never overwrite an input or mask template drift."""
    src, skin, work = map(Path,(pptx_path,template_path,work_dir))
    work.mkdir(parents=True,exist_ok=True)
    dst = work/(src.stem+".polished.pptx")
    if dst.is_symlink() or dst.resolve() in (src.resolve(),skin.resolve()):
        raise ValueError("修订副本不可覆盖源稿或模板")
    reference, before = locks(skin), locks(src)
    problems,blocked = [],[]
    removed = 0
    with air_space() as scratch:
        draft = Path(scratch)/"repacked.pptx"
        with ZipFile(src) as original, ZipFile(draft,"w",ZIP_DEFLATED) as target:
            for name in original.namelist():
                data = original.read(name)
                if name.endswith(".xml") and re.search(br"normAutofit|spAutoFit",data):
                    if name in reference:
                        blocked.append(name)
                    else:
                        data,n = re.subn(rb'<([\w.-]+:)?(normAutofit|spAutoFit)\b[^>]*?(?:/>|>.*?</(?:[\w.-]+:)?\2\s*>)',
                                         rb'<\1noAutofit/>',data,flags=re.S)
                        removed += n
                        ET.fromstring(data)
                target.writestr(name,data)
        shutil.copyfile(draft,dst)
    after = locks(dst)
    drift = sorted(k for k in reference.keys()|after.keys() if reference.get(k)!=after.get(k))
    if drift or not reference or before!=after:
        problems.append("母版、主题或版式哈希不符")
    inherited = sorted(set(blocked) - set(drift))
    frame = dimensions(dst)
    if frame != dimensions(skin) or min(frame)<=0:
        problems.append("画幅与模板不符")
    with ZipFile(dst) as z:
        remaining = [k for k in z.namelist() if k.endswith(".xml") and any(
            node.tag.split("}")[-1] in {"normAutofit","spAutoFit"} for node in ET.fromstring(z.read(k)).iter())]
        parts = slide_order(z)
        if not parts:
            problems.append("演示稿没有可见页")
        bounds = []
        for i,k in enumerate(parts,1):
            tree = ET.fromstring(z.read(k)).find("./{*}cSld/{*}spTree")
            for s in tree:
                xfrm = s.find("./{*}spPr/{*}xfrm")
                if xfrm is None:
                    xfrm = s.find("./{*}xfrm")
                if xfrm is None:
                    xfrm = s.find("./{*}grpSpPr/{*}xfrm")
                if xfrm is None:
                    continue
                offset,extent = xfrm.find("{*}off"),xfrm.find("{*}ext")
                if offset is None or extent is None:
                    continue
                x,y,w,h = [int(v) for v in (offset.get("x"),offset.get("y"),extent.get("cx"),extent.get("cy"))]
                if min(x,y,w,h)<0 or x+w>frame[0] or y+h>frame[1]:
                    bounds.append({"slide":i,"box":[x,y,w,h]})
    if bounds:
        problems.append("存在越出画幅的对象")
    if set(remaining)-set(inherited):
        problems.append("仍存在自动调整标记")
    mode = "xml"
    advisory,contrast = ["保留模板原有 Autofit，已锁定原始部件 "+k for k in inherited],{}
    if Presentation:
        try:
            presentation = Presentation(dst)
            contrast = contrast_audit(presentation)
            advisory.extend(contrast["warnings"]+contrast["failures"])
            mode, warnings = projection(dst,presentation,work)
            problems.extend(s for s in warnings if serious(s))
            advisory.extend(s for s in warnings if not serious(s))
            if mode=="wire":
                advisory.append(WIRE_NOTICE)
        except Exception as exc:
            advisory.append("实投未完成 "+str(exc))
    else:
        advisory.append("缺少 python-pptx，仅检查显式几何")
    return {"status":"partial" if problems else "completed","path":str(dst),"removed":removed,
            "remaining":remaining,"template_sha256":reference,"deck_sha256":after,"drift":drift,
            "size":frame,"overflow":bounds,"view":mode,"contrast":contrast,"warnings":advisory,
            "repair_plan":repair_plan(advisory+problems,len(parts)),"uncertainty":list(dict.fromkeys(problems))}


def command_tool():
    parser = argparse.ArgumentParser(description="独立修订和科学内容核对")
    subs = parser.add_subparsers(dest="action",required=True)
    polish = subs.add_parser(COMMANDS[0],aliases=["polish-and-audit-deck"])
    for arg in ("pptx_path","template_path","work_dir"):
        polish.add_argument(arg,type=Path)
    science = subs.add_parser(COMMANDS[1],aliases=["audit-science-coverage"])
    science.add_argument("pptx_path",type=Path)
    science.add_argument("source_paths",type=Path,nargs="+")
    params = vars(parser.parse_args())
    action = params.pop("action").replace("-","_")
    result = (polish_and_audit_deck if action==COMMANDS[0] else audit_science_coverage)(**params)
    print(json.dumps(result,ensure_ascii=False))
    return 2 if result.get("uncertainty") or result.get("missing") else 0


def options():
    parser = argparse.ArgumentParser(description="论文汇报的证据与版面核对",epilog="构建入口支持 --auto --input 目录 --work 目录 --output 目录。子命令 "+" / ".join(COMMANDS))
    for key,default in (("job","/app/work/talk.json"),("inp","/input"),("work","/app/work"),("out","/app/output")):
        parser.add_argument(key,nargs="?",type=Path,default=Path(default))
    parser.add_argument("--wire",action="store_true",help="仅检查线框，仍须满足合同要求的投影件")
    return parser.parse_args()


def revisit(args):
    if __package__:
        from .flight_io import verify_delivery,verify_status
    else:
        from flight_io import verify_delivery,verify_status
    original = args.out
    case = load_json(args.inp/"case.json")
    args.out = review_root(args.job,args.inp,args.out,args.work)
    outline = load_json(args.job)
    deck = under(args.out,names(outline,load_json(args.inp/"case.json"),args.out)["product"])
    if not Presentation:
        envelope(deck,under(args.inp,outline["skin"]) if outline.get("skin") else None)
        print(json.dumps({"warnings":["已核对母版与 Autofit，缺 python-pptx，图表和排版未复验"]},ensure_ascii=False))
        return verify_status(case,verify_delivery(case,args.inp,original,args.work))
    inherited = []
    presentation = disk_review(outline,args.inp,args.out,inherited)
    index = plume.inventory(args.inp,outline)
    if index!=load_json(args.out/"column_air.json") or plume.links(outline,index)!=load_json(args.out/"plume_links.json"):
        raise ValueError("源文索引或逐页科学证据漂移")
    if evidence_map(presentation,outline,index)!=load_json(under(args.out,names(outline,case,args.out)["evidence_map"])):
        raise ValueError("逐页科学证据与图表或讲稿漂移")
    packet = verify_delivery(case,args.inp,original,args.work)
    if hashlib.sha256(args.job.read_bytes()).hexdigest()!=packet["delivery_audit"]["plan_sha256"]:
        raise ValueError("核定方案已变化")
    verified = {"pacing_audit":outline["_pacing_audit"],"storyline_audit":outline["_storyline_audit"],
                "recalculation":[dict(page=i,calculations=r["recalculation"])
                                 for i,r in enumerate(outline["slides"],1) if r.get("recalculation")]}
    if any(packet.get(k)!=v for k,v in verified.items()):
        raise ValueError("配速、适用边界或推导复算记录漂移")
    contrast = contrast_audit(presentation)
    with air_space() as preview:
        mode, risks = projection(deck,presentation,preview,args.wire)
    warnings = inherited+contrast["warnings"]+contrast["failures"]+risks+([WIRE_NOTICE] if mode=="wire" else [])
    check_outline(outline,[p["body"] for p in index["pages"]],case["case_id"],warnings)
    warnings = list(dict.fromkeys(warnings + index.get("warnings",[])))
    print(json.dumps({"view":mode,"warnings":warnings,"contrast":contrast,
                      "repair_plan":repair_plan(warnings,len(outline["slides"])),
                      "pacing_audit":outline["_pacing_audit"],"storyline_audit":outline["_storyline_audit"]},ensure_ascii=False))
    if any(serious(issue) for issue in risks):
        return 2
    return verify_status(case,packet)


if __name__ == "__main__":
    if len(sys.argv)>1 and sys.argv[1].replace("-","_") in COMMANDS:
        sys.exit(run_cli(command_tool))
    sys.exit(run_cli(revisit,args=options()))
