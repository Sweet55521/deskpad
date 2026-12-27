import sys; sys.dont_write_bytecode = True
import io, json, re
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from xml.etree import ElementTree as ET
if __package__:
    from . import talk_lens as audit, plume_index as plume, flight_io as flight
    from .chart_review import series_data
    from .science_guard import measurements
    from .flight_io import air_space, publish_previews, read_text, load_json, contract, publish_guard, run_cli, auto_requested, auto_run, write_reproduction
else:
    import talk_lens as audit, plume_index as plume, flight_io as flight
    from chart_review import series_data
    from science_guard import measurements
    from flight_io import air_space, publish_previews, read_text, load_json, contract, publish_guard, run_cli, auto_requested, auto_run, write_reproduction
polish_and_audit_deck = audit.polish_and_audit_deck
audit_science_coverage = audit.audit_science_coverage

try:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE, XL_TICK_LABEL_POSITION, XL_LEGEND_POSITION, XL_MARKER_STYLE
    from pptx.enum.shapes import MSO_CONNECTOR
    from pptx.enum.text import MSO_AUTO_SIZE, MSO_ANCHOR, PP_ALIGN
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Pt
except ImportError:
    Presentation = None


def tint(slide):
    bg,_,_ = audit.canvas(slide)
    ink = "10202E" if audit.contrast_ratio("10202E",bg)>=4.5 else max(("FFFFFF","000000"),key=lambda c:audit.contrast_ratio(c,bg))
    return RGBColor.from_string(ink)


def table_rules(cell, index, count):
    """写入表头上、下沿和表底三道横线，显式关闭模板继承的纵线及内线。"""
    props = cell._tc.get_or_add_tcPr()
    for side in ("B","T","R","L"):
        line = OxmlElement("a:ln"+side)
        if (side=="T" and index==0) or (side=="B" and index in (0,count-1)):
            line.set("w",str(Pt(.8 if side=="B" and not index else 1.5)))
            color = OxmlElement("a:srgbClr")
            color.set("val","004F71")
            fill = OxmlElement("a:solidFill")
            fill.append(color)
            line.append(fill)
        else:
            line.append(OxmlElement("a:noFill"))
        props.insert(0,line)


def content_frame(prs, layout, profile):
    """Find a clear rectangle on this layout and its master, in slide EMUs."""
    w, h = prs.slide_width, prs.slide_height
    owners = {str(o.part.partname).lstrip("/") for o in (layout, layout.slide_master)}
    frames = [(0, 0, w, h)]
    gap = int(min(w, h) * .009)
    for item in (profile or {}).get("protected", []):
        if item.get("part") not in owners:
            continue
        x, y, u, v = item["emu"]
        # A full-bleed background is the canvas. Keep it visible through the slide.
        if x <= gap and y <= gap and x + u >= w - gap and y + v >= h - gap:
            continue
        a, b, c, d = x - gap, y - gap, x + u + gap, y + v + gap
        options = set()
        for l, t, r, f in frames:
            if c <= l or d <= t or a >= r or b >= f:
                options.add((l, t, r, f))
                continue
            for box in ((l, t, a, f), (c, t, r, f), (l, t, r, b), (l, d, r, f)):
                if box[2] > box[0] and box[3] > box[1]:
                    options.add(box)
        frames = []
        # Discard contained rectangles before processing the next decoration.
        for rect in sorted(options, key=lambda q: (-(q[2]-q[0])*(q[3]-q[1]), q)):
            l, t, r, f = rect
            if not any(left <= l and top <= t and right >= r and foot >= f
                       for left, top, right, foot in frames):
                frames.append(rect)
        if not frames:
            raise ValueError("所选版式没有能避开母版装饰的内容区")
    l, t, r, f = frames[0]
    return l, t, r - l, f - t


def native_chart(slide, bounds, bars, ink):
    data = CategoryChartData()
    data.categories = bars["levels"]
    series = series_data(bars)
    kind = bars.get("type", "column")
    types = {"column": XL_CHART_TYPE.COLUMN_CLUSTERED, "bar": XL_CHART_TYPE.BAR_CLUSTERED,
             "line": XL_CHART_TYPE.LINE}
    for name, values in series:
        places = {-v.as_tuple().exponent for v in values}
        digits = next(iter(places)) if len(places) == 1 else 0
        fmt = "0." + "0" * digits if 0 < digits <= 15 else "General"
        data.add_series(name, values, number_format=fmt)
    chart = slide.shapes.add_chart(types[kind], *bounds, data).chart
    palette = (("56B4E9", "FFB65A", "57D9AE", "D8A6EA") if str(ink) == "FFFFFF"
               else ("0072B2", "BE5200", "007B61", "844693"))
    for item, color in zip(chart.series, palette):
        if kind == "line":
            item.format.line.color.rgb = RGBColor.from_string(color)
            item.format.line.width = Pt(2.25)
            if len(bars["levels"]) == 1:
                # A one-point series has no segment to draw.
                item.marker.style = XL_MARKER_STYLE.CIRCLE
                item.marker.size = 7
                item.marker.format.fill.solid()
                item.marker.format.fill.fore_color.rgb = RGBColor.from_string(color)
                item.marker.format.line.color.rgb = RGBColor.from_string(color)
        else:
            item.invert_if_negative = False
            item.format.fill.solid()
            item.format.fill.fore_color.rgb = RGBColor.from_string(color)
    chart.has_legend = len(series) > 1
    if chart.has_legend:
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.include_in_layout = False
        chart.legend.font.size = Pt(11)
        chart.legend.font.color.rgb = ink
    if any(min(values) < 0 for _, values in series):
        chart.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
        for axis in chart._element.xpath(".//c:catAx | .//c:valAx"):
            for node in axis.findall(qn("c:crossesAt")):
                axis.remove(node)
            crosses = axis.find(qn("c:crosses"))
            if crosses is None:
                crosses = OxmlElement("c:crosses")
                axis.insert(list(axis).index(axis.find(qn("c:crossAx"))) + 1, crosses)
            crosses.set("val", "autoZero")
    chart.value_axis.has_title = True
    chart.value_axis.axis_title.text_frame.text = bars["unit"]
    for axis in (chart.value_axis, chart.category_axis):
        axis.tick_labels.font.color.rgb = ink
        axis.tick_labels.font.size = Pt(12)
    chart.value_axis.axis_title.text_frame.paragraphs[0].font.color.rgb = ink


def paint(prs, row, img, face, seed_layout=None, profile=None):
    kind = "title" if row["role"] == "cover" else "obj"
    layout = seed_layout if seed_layout is not None else max(prs.slide_layouts,
        key=lambda x:(x._element.get("type")==kind,
                      bool(x._element.xpath(".//p:ph[@type='title' or @type='ctrTitle']"))))
    slide = prs.slides.add_slide(layout)
    cover = kind == "title" and seed_layout is None and not (profile or {}).get("source")
    if cover:
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = RGBColor.from_string("10202E")
    ink = tint(slide)
    left, top, w, h = content_frame(prs, layout, profile)
    def box(x,y,u,v):
        return left + round(x*w), top + round(y*h), round(u*w), round(v*h)
    held = slide.shapes.title
    for s in list(slide.placeholders):
        if s != held:
            s._element.getparent().remove(s._element)
    graphic = bool(img or row.get("bars") or row.get("grid"))
    form = row.get("flow_shape","crosswind")
    metrics = plume.indicators(row)
    card = form=="peak_reading" and not graphic and len(metrics)==1 and "peak_text" in row
    strip = bool(metrics) and not card
    zones = {"thesis":(.065,.085,.87,.19), "observations":(.065,.315,.34 if graphic or card else .87,.46),
             "locator":(.065,.865,.73,.085), "clock":(.812,.865,.12,.085)}
    if form in ("cloudbank","twin_sounding"):
        zones["observations"] = (.065,.71,.87,.135)
    if card:
        zones["metric"] = (.445,.375,.48,.235)
    if strip:
        zones["thesis"] = (.065,.055,.87,.18)
        zones["observations"] = (.065,.405,.34 if graphic else .87,.425)
        step = .885/len(metrics)
        for j in range(len(metrics)):
            zones["metric" if not j else f"metric{j+1}"] = (.065+j*step,.245,step-.015,.125)
    simple_cover = cover and not (graphic or metrics)
    if cover:
        if simple_cover:
            zones["thesis"] = (.065, .285, .87, .255)
            zones["observations"] = (.065, .565, .84, .24)
        x, y, length, _ = box(.075, .26 if simple_cover else .035, .18, 0)
        rule = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, x, y, x + length, y)
        rule.name = "cover-accent"
        rule.line.color.rgb = RGBColor.from_string("46C9DA")
        rule.line.width = Pt(2)
    for field, value in audit.cells(row).items():
        if not value:
            continue
        rect = box(*zones[field])
        if field == "thesis" and held is not None:
            s = held
            s.left,s.top,s.width,s.height = rect
        else:
            s = slide.shapes.add_textbox(*rect)
        s.name = field
        tf = s.text_frame
        tf.word_wrap = True
        tf.auto_size = MSO_AUTO_SIZE.NONE
        tf.text = value
        metric = field.startswith("metric")
        size = 29 if metric else {"thesis":26,"observations":17,"clock":11,"locator":11}[field]
        if simple_cover and field == "thesis":
            size = 34
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        color = ink
        if metric and strip:
            s.fill.solid()
            s.fill.fore_color.rgb = RGBColor.from_string("004F71")
            color = RGBColor.from_string("FFFFFF")
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf.margin_top = tf.margin_bottom = Pt(1)
            # 根据实际栏宽为中英文数字和单位留白，禁止隐式 AutoFit。
            em = sum(1 if ord(c)>255 else .56 for c in value)
            size = min(24,max(14,int((s.width.pt-16)/max(em,1))))
        if strip and field=="observations":
            size = 15
        for p in tf.paragraphs:
            if simple_cover:
                p.alignment = PP_ALIGN.LEFT
            if metric and strip:
                p.alignment = PP_ALIGN.CENTER
            if strip and field=="observations":
                style = p._p.get_or_add_pPr()
                style.set("marL",str(Pt(15)))
                style.set("indent",str(-Pt(15)))
                bullet = OxmlElement("a:buChar")
                bullet.set("char","•")
                style.append(bullet)
                p.space_after = Pt(5)
            for r in p.runs:
                r.font.color.rgb = color
                r.font.size = Pt(size)
                r.font.bold = field=="thesis" or metric
                if re.search("[一-龥]",r.text):
                    r.font.name = face
                    prop = r._r.get_or_add_rPr()
                    ea = OxmlElement("a:ea")
                    ea.set("typeface",face)
                    prop.append(ea)
    x,y,cw,ch = box(.435,.305,.50,.49) if row.get("facts") else box(.085,.305,.83,.49)
    if strip:
        x,y,cw,ch = box(.435,.405,.50,.425) if row.get("facts") else box(.065,.405,.87,.425)
    for j,blob in enumerate(img or []):
        if form=="cloudbank":
            x,y,cw,ch = box(.07,.29,.86,.395)
        elif form=="twin_sounding":
            x,y,cw,ch = box(.06+.46*j,.29,.42,.395)
        obj = slide.shapes.add_picture(io.BytesIO(blob),x,y)
        factor = min(cw/obj.width,ch/obj.height)
        obj.width,obj.height = round(obj.width*factor),round(obj.height*factor)
        obj.left += (cw-obj.width)//2
        obj.top += (ch-obj.height)//2
    if "grid" in row:
        grid = row["grid"]
        table = slide.shapes.add_table(len(grid),len(grid[0]),x,y,cw,ch).table
        for i,line in enumerate(grid):
            for j,text in enumerate(line):
                cell = table.cell(i,j)
                cell.text = text
                cell.fill.solid()
                cell.fill.fore_color.rgb = RGBColor.from_string("EAF4F9" if not i else "FFFFFF")
                table_rules(cell,i,len(grid))
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                for p in cell.text_frame.paragraphs:
                    for r in p.runs:
                        r.font.bold = not i
                        r.font.size = Pt(14)
                        r.font.color.rgb = RGBColor.from_string("004F71" if not i else "10202E")
                        if re.search("[一-龥]",r.text):
                            r.font.name = face
                            ea = OxmlElement("a:ea")
                            ea.set("typeface",face)
                            r._r.get_or_add_rPr().append(ea)
    if "bars" in row:
        native_chart(slide, (x,y,cw,ch), row["bars"], ink)
    slide.notes_slide.notes_text_frame.text = audit.cells(row)["clock"]+" · "+plume.notes(row)
    return slide.slide_layout.name


def preserve(prs, deck, skin):
    locked = {}
    if skin:
        with ZipFile(skin) as z:
            locked = {k:z.read(k) for k in z.namelist() if k.startswith(audit.LOCKED) and k.endswith((".xml", ".rels"))}
        for rel in list(prs.part.package.iter_rels()):
            if rel.reltype == RT.THEME and str(rel.target_part.partname).lstrip("/") not in locked:
                rel._target = prs.slide_master.part.part_related_by(RT.THEME)
                for key in ("target_part", "target_partname", "target_ref"):
                    rel.__dict__.pop(key,None)
    buf = io.BytesIO()
    prs.save(buf)
    with ZipFile(buf) as raw, ZipFile(deck,"w",ZIP_DEFLATED) as out:
        for k in raw.namelist():
            content = raw.read(k)
            if k in locked:
                content = locked[k]
            elif k.endswith(".xml"):
                content = re.sub(rb'<([\w.-]+:)?(normAutofit|spAutoFit)\b[^>]*(?:/>|>\s*</(?:[\w.-]+:)?\2>)',
                                 rb'<\1noAutofit/>',content)
            out.writestr(k,content)
        for k in sorted(locked.keys() - set(raw.namelist())):
            out.writestr(k,locked[k])


def assemble(plan, inp, out, profile=None):
    brief = audit.under(out,plan.get("briefing","briefing.md"))
    brief.parent.mkdir(parents=True,exist_ok=True)
    brief.write_bytes(audit.notes_book(plan).encode())
    if not Presentation:
        raise RuntimeError("缺少 python-pptx，已保留核对过的逐页讲稿")
    paper = audit.under(inp, plan["paper"])
    base = plan.get("skin") or plan.get("seed_deck")
    if profile is None and base:
        profile = plume.portrait(audit.under(inp,base), plan.get("face","Noto Sans CJK SC"))
    prs = plume.read_skin(audit.under(inp,base) if base else None,Presentation)
    changes = plan["_track"] = []
    history = []
    if plan.get("seed_deck"):
        seed = plume.read_skin(audit.under(inp,plan["seed_deck"]),Presentation)
        history = [(s.slide_layout.name,s.shapes.title.text if s.shapes.title is not None else "") for s in seed.slides]
    order = prs.slides._sldIdLst
    for item in list(order):
        prs.part.rels.pop(item.rId)
        order.remove(item)
    for i,row in enumerate(plan["slides"],1):
        requested = row.get("seed_leaf",i if i<=len(history) else None)
        inherited = None
        old = ""
        if requested is not None:
            if not 1<=requested<=len(history):
                raise ValueError("起始稿原页号越界")
            layout_name,old = history[requested-1]
            inherited = next((x for x in prs.slide_layouts if x.name==layout_name),None)
        images = [audit.crop_png(paper,dict(row,crop=row[k]),inp) for k in ("crop","peer_crop") if k in row]
        layout = paint(prs,row,images,plan.get("face","Noto Sans CJK SC"),inherited,profile)
        changes.append([i,requested or "",old,row["point"],layout,"改编" if requested else "新建"])
    for i,(layout,title) in enumerate(history,1):
        if not any(row[1]==i for row in changes):
            changes.append(["",i,title,"",layout,"未选用"])
    deck = audit.under(out,plan.get("product","talk.pptx"))
    if deck.suffix.lower() != ".pptx":
        raise ValueError("输出稿件必须是 PPTX")
    deck.parent.mkdir(parents=True,exist_ok=True)
    preserve(prs,deck,audit.under(inp,base) if base else None)
    notes = audit.under(out,plan.get("speaker_notes","speaker_notes.md"))
    notes.parent.mkdir(parents=True,exist_ok=True)
    notes.write_bytes(audit.speaker_book(prs,plan.get("language","zh")).encode())
    return deck


def structured_limits(case):
    """Only typed case fields can impose an exact count, cap, or total duration."""
    def find(*keys):
        for section in (case, *(case.get(k) for k in ("output_contract","constraints","presentation","requirements"))):
            if isinstance(section, dict):
                for key in keys:
                    value = section.get(key)
                    if type(value) is int and value > 0:
                        return key, value * (60 if key == "duration_minutes" else 1)
        return "", None
    kind, count = find("slide_count", "num_slides", "page_count", "max_slides", "slides")
    _, duration = find("seconds", "duration_seconds", "talk_seconds", "duration_minutes")
    return count, kind == "max_slides", duration


def check_limits(case, plan):
    count, maximum, duration = structured_limits(case)
    n = len(plan["slides"])
    if count and (n > count if maximum else n != count):
        raise ValueError("逐页方案与结构化页数约束不符")
    if duration and plan["seconds"] != duration:
        raise ValueError("逐页方案与结构化总时长约束不符")


def claim_segments(line, pattern):
    """Never split an author list, interval, or abbreviation inside parentheses."""
    start = depth = 0
    for found in re.finditer(r"[（(\[【）)\]】]|"+pattern,line):
        token = found[0]
        if token and token in "（([【":
            depth += 1
        elif token and token in "）)]】":
            depth = max(0,depth-1)
        elif not depth:
            yield line[start:found.start()]
            start = found.end()
    yield line[start:]


def infer_plan(case,task,inbox):
    """Infer an extractive outline from an actual paper. Never use task text as observed data."""
    inbox = Path(inbox)
    sources = sorted(p.relative_to(inbox).as_posix() for p in inbox.rglob("*")
                     if p.is_file() and not p.is_symlink() and p.name.lower() not in ("task.md","readme.md","case.json")
                     and inbox.resolve() in p.resolve().parents)
    meta = dict(case)
    for key in ("materials","inputs","requirements","constraints","presentation"):
        if isinstance(case.get(key),dict):
            meta.update(case[key])
    def select(keys, extensions, optional=False):
        choices = [p for p in sources if Path(p).suffix.lower() in extensions and p!=meta.get("seed_deck")]
        explicit = next((meta[k] for k in keys if isinstance(meta.get(k),str)),None)
        if explicit:
            name = explicit.removeprefix("/input/")
            if name not in choices:
                raise ValueError("缺少指定附件 "+name)
            return name
        matching = [p for p in choices if re.search(r"template|模板" if optional else r"paper|article|manuscript|论文|原文",Path(p).stem,re.I)]
        if optional:
            choices = [p for p in choices if plume.valid_skin(inbox/p)]
            pool = [p for p in choices if p in matching] or choices
            return pool[0] if len(pool)==1 else None
        if len(choices) > 1:
            usable = []
            for name in choices:
                try:
                    if any(t.strip() for t in audit.page_text(audit.under(inbox,name))):
                        usable.append(name)
                except Exception:
                    # inventory records the reason for each unreadable attachment.
                    continue
            choices = usable
        primary = [p for p in choices if Path(p).suffix.lower() in (".pdf",".txt",".tex",".md")]
        pool = primary or choices
        pool = [p for p in pool if p in matching] or pool
        if len(pool)!=1:
            raise ValueError("论文原件缺失或有多个候选，请在 case 指定 "+keys[0])
        return pool[0]
    paper = select(("paper","paper_path","source_pdf","article","article_path","source_paper"),plume.PAPER_EXTS)
    skin = select(("skin","template","template_path","canvas"),(".pptx",".potx"),True)
    plan = {"paper":paper}
    for k in ("seed_deck","face","product","briefing","bind","strict_autofit"):
        if k in meta:
            plan[k] = meta[k]
    if skin:
        plan["skin"] = skin
    pages = audit.page_text(audit.under(inbox,paper))
    if not any(s.strip() for s in pages):
        raise ValueError("论文没有可读正文，请提供文本或完成 OCR")
    count, maximum, duration = structured_limits(case)
    hints = plume.brief_constraints(task)
    plan["language"] = plume.case_language(case) or plume.detect_language(task, pages)
    step = hints.get("seconds_per_slide", 40)
    if isinstance(meta.get("slides"),list) and meta["slides"] and all(isinstance(r,dict) and "quote" in r for r in meta["slides"]):
        plan.update(slides=[dict(row) for row in meta["slides"]])
        fixed = sum(r.get("clock", 0) for r in plan["slides"])
        missing = sum("clock" not in r for r in plan["slides"])
        suggested = hints.get("seconds", 0)
        if not missing or suggested < fixed + missing:
            suggested = fixed + step * missing
        plan["seconds"] = duration or suggested
        check_limits(case, plan)
        plan.update(audit.names(plan,case,inbox.parent/"output"))
        plan.setdefault("bind",{}).update({k:"product" for k in contract(case)[0] if k in ("pptx","deck_path","presentation","pptx_path")})
        audit.check_outline(plan,pages,case["case_id"])
        return plan
    selected,seen = [],set()
    for leaf,raw in enumerate(pages,1):
        joined = re.sub(r"(?<=[A-Za-z])[-‐‑]\s*\n\s*(?=[A-Za-z])","",raw.replace("\u00ad",""))
        if paper.lower().endswith(".pdf"):
            joined = re.sub(r"(?<![。！？；.!?;])\n(?!\s*(?:Fig(?:ure)?\.?|Table|图|表)\s*\d)"," ",joined)
        for line in joined.splitlines():
            line = re.sub(r"^\s*(?:#+|[-*])\s*","",line).strip()
            for fragment in claim_segments(line,r"(?<=[。！？；;])|(?<!\bFig\.)(?<!\bet al\.)(?<=[.!?])\s+(?=[A-Z])"):
                quote = audit.compact(fragment)
                if not re.search("[a-zA-Z一-龥]",quote) or len(quote)<5 or len(quote)>270:
                    continue
                if str(case["case_id"]) in quote or "case_id" in quote.casefold() or re.match(r"https?://",quote):
                    continue
                loc = re.match(r"(?i)(?:fig(?:ure)?\.?|table|图|表)\s*[A-Z]?\d+[A-Za-z]?",quote)
                cite = loc[0] if loc else f"p. {leaf}"
                claim = quote[loc.end():].strip(" :.-。") if loc else quote.rstrip(".;！!。；")
                # Leave the complete bibliography in quote, not in the conclusion title.
                claim = re.sub(r"[（(][^()（）]*(?:et al\.|等[，,]\s*(?:19|20)\d\d)[^()（）]*[）)]","",claim,flags=re.I).strip()
                parts = [part.strip() for part in claim_segments(claim,r"[,，:：]\s*") if part.strip()]
                if not parts:
                    continue
                if len(parts)>1 and re.search(r"^(?:compared (?:with|to)|relative to|versus|based on)\b|(?:相比|相较|对比)$",
                                              parts[0],re.I):
                    parts[0],parts[1] = parts[1],parts[0]
                point = parts[0]
                if len(point)>94:
                    words = point[:91].rsplit(" ",1)[0].rstrip(",，-")
                    point,parts = words,[words]
                if not 4<=len(point)<=94 or point in seen or not re.search(r"[A-Za-z一-龥]",point):
                    continue
                row = dict(point=point,leaf=leaf,cite=cite,quote=quote,role="result")
                if audit.prior_only(quote):
                    owner = re.search(r"[A-Z][A-Za-z-]+\s+et al\.",quote)
                    row.update(role="prior",credit=(owner or audit.PRIOR.search(quote))[0])
                if audit.SKETCH.search(quote):
                    row["role"] = "diagram"
                if loc and paper.lower().endswith(".pdf") and re.match(r"(?i)fig|图",cite):
                    try:
                        audit.crop_png(inbox/paper,dict(row,crop="auto"))
                        row["crop"] = "auto"
                    except ValueError:
                        pass
                zh = plan["language"] == "zh"
                facts = [v.strip() for v in parts[1:] if v.strip()] if point!=claim else []
                if len(facts)>5 or any(len(v)>90 for v in facts):
                    continue
                if not facts and "crop" not in row:
                    facts = measurements(claim)[:3]
                row["facts"] = facts
                if row["role"]=="diagram":
                    row["speech"] = "按图说明步骤与连接，示意关系不代表实测大小。" if zh else "Trace the sequence, without interpreting the drawing as measured magnitudes."
                elif row["role"]=="prior":
                    row["speech"] = "先介绍原作者的比较条件，再讨论可比性。" if zh else "Attribute this comparison to the cited work and check comparability."
                elif facts:
                    row["speech"] = "结合原文核对单位与适用条件，避免向其他样本外推。" if zh else "Read the units and conditions together before extrapolating to other samples."
                else:
                    row["speech"] = "先交代原文讨论的范围，再解释下一步需要的证据。" if zh else "Define the scope of this statement and the evidence needed to interpret it."
                row["speech"] = dict(launch="先说明材料范围。" if zh else "Locate the source and its scope.",
                                     signal=row["speech"],
                                     horizon="保留原始观测条件。" if zh else "Keep the stated observation limits in view.",
                                     questions="若问可推广性，请回到样本边界。" if zh else "If asked about transferability, revisit sampling limits.")
                # 单条无正文、纯栏目名或不合规摘要不能挤掉后续可溯源的证据。
                try:
                    audit.check_outline(dict(slides=[dict(row,clock=60)],seconds=60,language=plan["language"]),pages,case["case_id"])
                except ValueError:
                    continue
                selected.append(row)
                seen.add(point)
    if not selected:
        raise ValueError("未找到可核验的短结论，请提供含正文的原件或明确逐页证据")
    total = count if count and not maximum else min(len(selected), count or len(selected),
                                                     hints.get("slide_count", count or 8))
    if duration and (not count or maximum):
        total = min(total, duration)
    if total<=0 or len(selected)<total:
        raise ValueError(f"需要 {total} 页，仅找到 {len(selected)} 条独立证据，需补充原文或逐页规划")
    if len(selected)>total:
        selected = [selected[i] for i in sorted(sorted(range(len(selected)),key=lambda i:
                    (bool(selected[i].get("crop")),bool(selected[i]["facts"]),bool(re.search(r"\d",selected[i]["point"]))),reverse=True)[:total])]
    seconds = duration or max(total, hints.get("seconds", step*total))
    for i,row in enumerate(selected):
        row["clock"] = seconds//total + int(i < seconds%total)
    plan.update(slides=selected, seconds=seconds)
    keys,_ = contract(case)
    plan["bind"] = {k:"product" for k in keys if k in {"pptx","presentation","presentation_path","deck","deck_path","pptx_path"}}
    plan.update(audit.names(plan,case,inbox.parent/"output"))
    audit.check_outline(plan,pages,case["case_id"])
    return plan


def refit_overflow(deck,prs,plan,inp,out,work,risks):
    """只试调投影明确标出的文字框。不能消除问题则恢复原稿字节。"""
    affected = {(int(n),label) for issue in risks
                for n,label in re.findall(r"第(\d+)页 (\w+) 文本框溢出或缺字",issue)}
    if not affected:
        return risks,"无需试调"
    original = deck.read_bytes()
    improved = False
    try:
        for page,slide in enumerate(prs.slides,1):
            for obj in slide.shapes:
                if (page,obj.name) not in affected or not obj.has_text_frame:
                    continue
                floor = 14 if obj.name.startswith("metric") else {"thesis":20,"observations":14}.get(obj.name,10)
                for para in obj.text_frame.paragraphs:
                    for run in para.runs:
                        size = run.font.size
                        if size and size.pt>floor:
                            run.font.size = Pt(max(floor,size.pt-1))
        template = plan.get("skin") or plan.get("seed_deck")
        preserve(prs,deck,audit.under(inp,template) if template else None)
        check = audit.disk_review(plan,inp,out)
        with air_space() as trial:
            mode,after = audit.projection(deck,check,trial)
            if mode=="pdf" and not after and (trial/"proof.pdf").is_file():
                for image in [*trial.glob("screen-*.png"),trial/"proof.pdf"]:
                    (work/image.name).write_bytes(image.read_bytes())
                improved = True
                return [],"投影溢出已消除，相关文字缩小 1pt"
    except Exception as exc:
        return risks,"试调失败，原稿已回退："+str(exc)
    finally:
        if not improved:
            deck.write_bytes(original)
    return risks,"投影未改善，原稿已逐字节回退"


@publish_guard
def deliver(job, inp, work, out, wire=False):
    if any(inp.resolve() in (p.resolve(),*p.resolve().parents) for p in (work,out)):
        raise ValueError("禁止写入原始材料目录")
    case = load_json(inp/"case.json")
    keys,files = contract(case)
    keys -= {"all_present","delivery_audit"}
    work.mkdir(parents=True,exist_ok=True)
    out.mkdir(parents=True,exist_ok=True)
    plan = {}
    receipt = dict.fromkeys(keys)
    receipt.update(case_id=case["case_id"], status="partial", uncertainty=["尚未完成证据审查"])
    def flush():
        (out/"result.json").write_bytes((json.dumps(receipt,ensure_ascii=False,indent=2)+"\n").encode())
    flush()
    try:
        for n in ("task.md","environment/resources.yaml"):
            if (inp/n).is_file():
                read_text(inp/n)
        plan = load_json(job)
        plan.update(audit.names(plan,case,out))
        receipt["source_files"] = [plan[k] for k in ("paper","skin","seed_deck") if plan.get(k)]
        index,profile = plume.station_scan(plan,inp,work,audit)
        check_limits(case,plan)
        receipt["warnings"] = list(index.get("warnings",[]))
        audit.check_outline(plan,[r["body"] for r in index["pages"]],case["case_id"],receipt["warnings"])
        receipt["pacing_audit"] = plan["_pacing_audit"]
        receipt["storyline_audit"] = plan["_storyline_audit"]
        receipt["recalculation"] = [dict(page=i, calculations=r["recalculation"])
                                    for i,r in enumerate(plan["slides"],1) if r.get("recalculation")]
        receipt["evidence"] = [{k:r[k] for k in ("leaf","cite","quote","point","role","clock")} for r in plan["slides"]]
        flush()
        deck = assemble(plan, inp, out, profile)
        for filename,data in plume.itinerary(plan,index,profile,plan["_track"]).items():
            (out/filename).write_bytes(data)
        reproduce = write_reproduction(out,"claim_stage.py",job,inp,True,"talk_lens.py","reproduce.py")
        legacy = "plume_return.py" if "plume_return.py" in files else reproduce
        if legacy!=reproduce:
            write_reproduction(out,"claim_stage.py",job,inp,True,"talk_lens.py",legacy)
        receipt.update(plume_links="plume_links.json",plume_brief="plume_brief.md",flight_changes="flight_changes.csv",
                       plume_return=legacy,reproduce=reproduce,speaker_notes=plan["speaker_notes"],evidence_map=plan["evidence_map"])
        receipt.update(product=deck.relative_to(out.resolve()).as_posix(), briefing=plan["briefing"], seconds=plan["seconds"],
                       uncertainty=["成稿已保存，等待磁盘回读和渲染"])
        flush()
        prs = audit.disk_review(plan,inp,out,receipt["warnings"])
        receipt["view"], risks = audit.projection(deck,prs,work,wire)
        if receipt["view"]=="wire":
            receipt["warnings"].append(audit.WIRE_NOTICE)
            flight.publish_wire(work,out,case,len(prs.slides))
        else:
            if risks:
                risks,receipt["font_review"] = refit_overflow(deck,prs,plan,inp,out,work,risks)
            receipt["warnings"].extend(publish_previews(work/"proof.pdf",out,case))
        final = Presentation(deck)
        contrast = receipt["contrast"] = audit.contrast_audit(final)
        receipt["warnings"].extend(contrast["warnings"]+contrast["failures"])
        mapping = audit.under(out,plan["evidence_map"])
        mapping.parent.mkdir(parents=True,exist_ok=True)
        mapping.write_bytes(plume.packed(audit.evidence_map(final,plan,index)))
        for alias, key in plan.get("bind", {}).items():
            if alias in ("case_id", "status", "uncertainty") or key not in ("product","briefing","seconds","evidence","view","evidence_map","speaker_notes","reproduce","contrast"):
                raise ValueError("合同映射无效 "+alias)
            receipt[alias] = receipt[key]
        receipt["warnings"].extend(risks)
        receipt["warnings"] = list(dict.fromkeys(receipt["warnings"]))
        receipt["uncertainty"] = ["缺件 "+n for n in files if not audit.under(out,n.removeprefix("/app/output/")).is_file()]
        receipt["uncertainty"].extend(issue for issue in risks if audit.serious(issue))
        if not receipt["uncertainty"]:
            receipt["status"] = "completed"
    except Exception as exc:
        receipt["uncertainty"] = [str(exc)]
    rows = plan.get("slides") if isinstance(plan,dict) else None
    receipt["repair_plan"] = audit.repair_plan(receipt.get("warnings") or [],len(rows) if isinstance(rows,list) else 0,
                                               receipt["uncertainty"])
    flush()
    return 0 if receipt["status"] == "completed" else 2


if __name__ == "__main__":
    if __package__:
        from .flight_io import entry_tools
    else:
        from flight_io import entry_tools
    entry_tools(infer_plan)
    if sys.argv[1:2]==["transect"]:
        sys.exit(run_cli(plume.transect,audit))
    if len(sys.argv)>1 and sys.argv[1].replace("-","_") in audit.COMMANDS:
        sys.exit(run_cli(audit.command_tool))
    if auto_requested():
        sys.exit(auto_run(deliver,"talk.json",infer_plan))
    sys.exit(run_cli(deliver,**vars(audit.options())))
