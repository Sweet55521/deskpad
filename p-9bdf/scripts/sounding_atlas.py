import sys; sys.dont_write_bytecode = True
import contextlib, hashlib, io, math, re
from xml.etree import ElementTree as ET
from pathlib import Path
from zipfile import ZipFile
if __package__:
    from . import frame_bailiff as gate
else:
    import frame_bailiff as gate
try:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE, XL_TICK_LABEL_POSITION
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Pt
except ImportError:
    Presentation = None


def pdf_engine():
    try:
        with contextlib.redirect_stdout(sys.stderr):
            import pymupdf
    except ImportError as exc:
        raise ValueError("论文抽取和二次核验需要 PyMuPDF") from exc
    return pymupdf


def require(check, message):
    if not check:
        raise ValueError(message)


def source_path(inp, name):
    path = (Path(inp)/name).resolve()
    require(Path(inp).resolve() in path.parents and path.is_file(),"来源文件越界或不存在 "+str(name))
    return path


def normalize(s):
    return " ".join(s.split())


def pages(path):
    with pdf_engine().open(path) as doc:
        require(not doc.needs_pass,"论文已加密，需要可读版本")
        texts = [page.get_text("text",sort=True).strip() for page in doc]
    require(any(texts),"论文无可抽取文本，须提供经核对的文字层")
    return texts


def infer_schedule(path,case):
    """从每个物理页选原文短句。保留原始换行以便复查，不推断数字或结论。"""
    article = pages(path)
    rows,seen = [],set()
    for leaf,raw in enumerate(article,1):
        cleaned = re.sub(r"(?<=[A-Za-z])[-‐‑]\s*\n\s*(?=[A-Za-z])","",raw.replace("\u00ad",""))
        for line in re.split(r"(?<=[。！？；])|(?<=[.!?;])\s+|\n\s*\n",cleaned):
            excerpt = normalize(line)
            if (not 8<=len(excerpt)<=160 or excerpt in seen or not re.search("[a-zA-Z一-龥]",excerpt)
                    or str(case["case_id"]) in excerpt or "case_id" in excerpt.lower()):
                continue
            zh = bool(re.search("[一-龥]",excerpt))
            heading = ("研究问题与观测范围" if zh else "Observational context") if not rows else (
                      "论文中的观测证据" if zh else "Evidence from the paper")
            item = dict(pressure_level=leaf,core_sample=excerpt,airframe="cloudbase" if not rows else "isopleth",
                        heading=heading,thermals=[excerpt])
            validate(item,article,len(rows)+1)
            rows.append(item)
            seen.add(excerpt)
    require(rows,"论文缺少可复核的短句，请提供逐页原文摘录")
    limit = next((o[k] for o in (case,case.get("output_contract"),case.get("constraints")) if isinstance(o,dict)
                  for k in ("slide_count","page_count","num_slides","max_slides")
                  if type(o.get(k)) is int and o[k]>0),min(8,len(rows)))
    return rows[:limit]


def crop(path, level, rect):
    engine = pdf_engine()
    with engine.open(path) as doc:
        require(1<=level<=len(doc),"真图物理页越界")
        page = doc[level-1]
        box = engine.Rect(rect)
        require(box in page.rect and box.get_area()>0,"裁图框超出可见页面")
        pix = page.get_pixmap(dpi=300,clip=box,alpha=False)
        require(not pix.is_unicolor,"论文裁剪结果为空白")
        return pix.tobytes("png"),pix.width/pix.height


NUMBER = r"(?<![\d.])[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+−-]?\d+)?"
UNIT = (r"(?<![A-Za-z])(?:[µμumnkM]?g(?:/m[23²³]|\s*m⁻[²³])|[µμumnk]?mol(?:/m[²2]/s|\s*m⁻²\s*s⁻¹)"
        r"|[mk]?W(?:/m[²2]|\s*m⁻²)?|[km]?Pa|hPa|ppm|ppb|°C|℃|K|%|m/s|[kmµμun]?m|[mµμ]?s|kg|dB|Hz)(?![a-zA-Z])")
FACT = re.compile(r"(?:Fig(?:ure)?\.?|Table|图|表)\s*\d+[a-zA-Z]?|"+NUMBER+r"(?:\s*"+UNIT+r")?|"+UNIT)


def verify_tokens(content, excerpt):
    def tokens(value):
        return {re.sub(r"\s+","",s.group()).replace("−","-") for s in FACT.finditer(value)}
    missing = tokens(content)-tokens(excerpt)
    require(not missing,"原文连续摘录未支持数字、单位或图号 "+"、".join(sorted(missing)))


def chart_data(spec):
    """接受单组 values 或多组 series。分类与数据等长，拒收缺测、非有限值和公式文本。"""
    require(isinstance(spec,dict),"chart 需指定 categories、values、unit 或 series")
    labels = spec.get("categories",spec.get("levels"))
    groups = spec.get("series")
    if groups is None:
        groups = [dict(name=spec.get("name") or spec.get("unit"),values=spec.get("values"))]
    if isinstance(groups,dict):
        groups = [dict(name=k,values=v) for k,v in groups.items()]
    def title(s):
        return isinstance(s,str) and bool(s.strip()) and not s.lstrip().startswith("=")
    require(isinstance(labels,list) and labels and all(map(title,labels)) and len(labels)==len(set(labels)),
            "原生柱图需要非空且唯一的分类名")
    require(isinstance(groups,list) and groups,"原生柱图缺少数据系列")
    for item in groups:
        require(isinstance(item,dict) and title(item.get("name")) and isinstance(item.get("values"),list)
                and len(item["values"])==len(labels) and all(type(x) in (int,float) and math.isfinite(x)
                for x in item["values"]),"柱图系列须有名称，每个分类对应一个有限数值")
    return labels,groups


def low_axis(chart):
    if chart._element.xpath(".//c:barChart/c:barDir[@val='col']") and any(
            v is not None and v<0 for series in chart.series for v in series.values):
        chart.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW


def add_chart(slide,spec,rect):
    labels,groups = chart_data(spec)
    data = CategoryChartData()
    data.categories = labels
    for group in groups:
        data.add_series(group["name"],group["values"])
    chart = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED,*rect,data).chart
    for series in chart.series:
        series.invert_if_negative = False
    if spec.get("unit"):
        chart.value_axis.has_title = True
        chart.value_axis.axis_title.text_frame.text = spec["unit"]
    chart.has_legend = len(groups)>1
    low_axis(chart)
    return chart


def check_chart(slide,spec):
    labels,groups = chart_data(spec)
    charts = [s.chart for s in slide.shapes if s.has_chart]
    require(len(charts)==1,"原生图表数量漂移")
    chart = charts[0]
    require(chart._element.xpath(".//c:barChart/c:barDir[@val='col']") and
            [c.label for c in chart.plots[0].categories]==labels and
            [(s.name,list(s.values)) for s in chart.series]==[(g["name"],g["values"]) for g in groups],
            "柱图分组或数据缓存漂移")
    if spec.get("unit"):
        require(chart.value_axis.has_title and chart.value_axis.axis_title.text_frame.text==spec["unit"],"柱图单位漂移")
    if any(min(g["values"])<0 for g in groups):
        require(chart.category_axis.tick_label_position==XL_TICK_LABEL_POSITION.LOW,"负柱分类轴标签须置于低位")
    book = chart.part.chart_workbook.xlsx_part
    require(book is not None,"缺少图表内嵌工作簿")
    with ZipFile(io.BytesIO(book.blob)) as z:
        strings = ["".join(x.itertext()) for x in ET.fromstring(z.read("xl/sharedStrings.xml"))]
        grid = {}
        for cell in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iterfind(".//{*}c"):
            raw = cell.findtext("{*}v")
            require(cell.find("{*}f") is None,"新建图表工作簿含未授权公式")
            if raw is not None:
                grid[cell.get("r")] = strings[int(raw)] if cell.get("t")=="s" else float(raw)
    actual = {f"A{i}":name for i,name in enumerate(labels,2)}
    for j,group in enumerate(groups,2):
        col,k = "",j
        while k:
            k,r = divmod(k-1,26)
            col = chr(65+r)+col
        actual[col+"1"] = group["name"]
        actual.update({col+str(i):v for i,v in enumerate(group["values"],2)})
    require(actual==grid,"图表工作簿与方案漂移")


def speaker_book(rows):
    return "\n".join(f"## 第 {row['level']} 页\n\n{row['wind_note'] or '原稿未提供讲稿。'}\n" for row in rows)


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


def validate(row, texts, number, warnings=None):
    level = row["pressure_level"]
    quote = row.get("core_sample") or row.get("quote","")
    excerpt = normalize(quote)
    match = citation_match(quote,texts[level-1]) if type(level) is int and 1<=level<=len(texts) else None
    require(match,f"第{number}页未命中论文连续原文")
    if match=="layout" and warnings is not None:
        warnings.append(f"第{number}页引文与物理页 {level} 存在断行或连字符差异，归一后连续命中，数值仍按原文核验")
    role = row["airframe"]
    require(role in ("cloudbase","isopleth","front_pair","front_triad","jet_stream","radar_echo","soundings","chart","add_chart"),
            "未知气象版式 "+role)
    cells = row.get("thermals",[])
    require(isinstance(cells,list) and all(isinstance(v,str) and v.strip() for v in cells),"thermals 须为非空字符串列表")
    if role in ("add_chart","chart"):
        spec = row.get("chart",row.get("add_chart"))
        labels,groups = chart_data(spec)
        require(not cells,"图表页请在 heading 和 wind_note 填写解读")
        for label in labels:
            require(normalize(label) in excerpt,"柱图分类缺少原文依据 "+label)
        numbers = [float(v.replace("−","-")) for v in re.findall(NUMBER,excerpt)]
        for group in groups:
            require(normalize(group["name"]) in excerpt,"柱图系列名缺少摘录依据")
            for label,value in zip(labels,group["values"]):
                require(value in numbers,"柱图数值缺少摘录依据")
                pair = re.search(re.escape(normalize(label))+r"\s*[:=：]?\s*("+NUMBER+")",excerpt)
                if pair and len(groups)==1:
                    require(float(pair[1].replace("−","-"))==value,"柱图分组与引文读数不符")
        if spec.get("unit"):
            require(spec["unit"] in excerpt,"柱图单位缺少原文依据")
    elif role=="soundings":
        lines = row["isobars"]
        require(len(lines)>=3 and len(lines[0])>=2 and all(len(line)==len(lines[0]) for line in lines),"三线表行列不齐")
        require(all(isinstance(v,str) and v.strip() for line in lines for v in line),"表格须保留原文字串和精度")
        require(0<row["sea_level"]<len(lines) and 0<row["ridge"]<len(lines) and row["ridge"]!=row["sea_level"],
                "基准与优选行需明确且不同")
        cells = [v for line in lines for v in line]
    elif role=="radar_echo":
        require(len(cells)==1 and len(row["beam_window"])==4,"图文页需裁剪框及一条解读")
    elif role in ("front_pair","front_triad"):
        require(len(cells)==(2 if role=="front_pair" else 3),"对比栏数不符")
    elif role=="jet_stream":
        require(2<=len(cells)<=5,"机制流程限二至五步")
    elif role=="isopleth":
        require(1<=len(cells)<=4,"指标卡限一至四项")
    elif role=="cloudbase":
        require(len(cells)<=1,"封面至多一条副标题")
    lines = [row["heading"],*cells]
    if row.get("wind_note"):
        lines.append(row["wind_note"])
    if role!="soundings":
        key = [re.sub(r"[\s。，,.!?！?]+","",s).casefold() for s in lines]
        require(len(set(key))==len(key),"标题、论点或备注重复")
    verify_tokens("\n".join(lines),excerpt)
    return lines


def boundary(cell,side,accent,visible):
    pr = cell._tc.get_or_add_tcPr()
    line = OxmlElement("a:ln"+side)
    line.set("w",str(Pt(1.35)))
    fill = OxmlElement("a:solidFill" if visible else "a:noFill")
    if visible:
        color = OxmlElement("a:srgbClr")
        color.set("val",accent)
        fill.append(color)
    line.append(fill)
    pr.insert_element_before(line,"a:solidFill","a:noFill","a:extLst")


def author(prs, source, schedule, warnings=None):
    """Create native objects in the target template. Fractions are local to its physical size."""
    require(Presentation,"需安装 python-pptx")
    texts = pages(source)
    order = prs.slides._sldIdLst
    for entry in list(order):
        prs.part.rels.pop(entry.rId)
        order.remove(entry)
    surface = min((l for master in prs.slide_masters for l in master.slide_layouts),
                  key=lambda l:len(l.placeholders))
    w,h = prs.slide_width,prs.slide_height
    require(schedule,"缺 radiosonde 逐页证据。按物理页及连续摘录编排")
    for n,row in enumerate(schedule,1):
        validate(row,texts,n,warnings)
        slide = prs.slides.add_slide(surface)
        bg,palette = gate.canvas(slide)
        accent = palette.get("accent1","175073")
        role = row["airframe"]
        cells = row.get("thermals",[])
        def box(x,y,a,b):
            return round(w*x),round(h*y),round(w*a),round(h*b)
        def card(text,x,y,a,b,size,paint=None,name="thermal"):
            area = box(x,y,a,b)
            if paint:
                obj = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,*area)
                obj.fill.solid()
                obj.fill.fore_color.rgb = RGBColor.from_string(paint)
                obj.line.fill.background()
            else:
                obj = slide.shapes.add_textbox(*area)
            obj.name = name
            tf = obj.text_frame
            tf.word_wrap = True
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf.text = text
            for p in tf.paragraphs:
                p.alignment = PP_ALIGN.CENTER if paint else PP_ALIGN.LEFT
                for r in p.runs:
                    r.font.size,r.font.bold = Pt(size),name=="tropopause"
            return obj
        cover = role=="cloudbase"
        card(row["heading"],.07,.28 if cover else .075,.84,.22 if cover else .15,
             32 if cover else 26,name="tropopause")
        if cover:
            if cells:
                card(cells[0],.075,.55,.82,.14,19)
        elif role=="radar_echo":
            image,ratio = crop(source,row["pressure_level"],row["beam_window"])
            if ratio>2.0:
                region,caption = (.075,.27,.85,.41),(.075,.72,.85,.15)
            else:
                region,caption = (.07,.29,.48,.52),(.59,.31,.34,.47)
            x,y,u,v = box(*region)
            if gate.luma(bg)<.24:
                card("",*region,14,"F6F8FA","ice_tray")
            ew,eh = int(.94*min(u,v*ratio)),int(.94*min(v,u/ratio))
            slide.shapes.add_picture(io.BytesIO(image),x+(u-ew)//2,y+(v-eh)//2,ew,eh)
            card(cells[0],*caption,17,accent)
        elif role in ("chart","add_chart"):
            add_chart(slide,row.get("chart",row.get("add_chart")),box(.085,.27,.83,.57))
        elif role=="soundings":
            rows = row["isobars"]
            table = slide.shapes.add_table(len(rows),len(rows[0]),*box(.085,.29,.83,.5)).table
            for i,line in enumerate(rows):
                for j,value in enumerate(line):
                    cell = table.cell(i,j)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor.from_string(
                        accent if i==row["ridge"] else "CFE5ED" if i==row["sea_level"] else "FFFFFF")
                    cell.text = value
                    for p in cell.text_frame.paragraphs:
                        p.alignment = PP_ALIGN.CENTER
                        for run in p.runs:
                            run.font.size,run.font.bold = Pt(15),i in (0,row["ridge"])
                    for side in ("L","R","T","B"):
                        boundary(cell,side,"173848",(side=="T" and i==0) or (side=="B" and i in (0,len(rows)-1)))
        else:
            gap = .046 if role=="jet_stream" else .025
            step = (.86+gap)/len(cells)
            for k,text in enumerate(cells):
                left = .07+k*step
                card(text,left,.34,step-gap,.37,22 if role=="isopleth" else 17,
                     palette.get(f"accent{1+k%4}",accent),f"thermal-{k+1}")
                if role=="jet_stream" and k:
                    arrow = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW,*box(left-gap*.9,.5,gap*.8,.05))
                    arrow.fill.solid()
                    arrow.fill.fore_color.rgb = RGBColor.from_string(accent)
        if row.get("wind_note"):
            slide.notes_slide.notes_text_frame.text = row["wind_note"]
    return w,h


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def trace(page, archive):
    text = [obj.text for obj in gate.leaves(page.shapes) if obj.has_text_frame and not gate.vacant(obj) and obj.text.strip()]
    text += [c.text for s in gate.leaves(page.shapes) if s.has_table for c in s.table.iter_cells() if c.text.strip()]
    note = page.notes_slide.notes_text_frame.text if page.has_notes_slide and page.notes_slide.notes_text_frame else ""
    media,chart,workbooks = [],[],[]
    for obj in gate.leaves(page.shapes):
        if obj._element.tag==qn("p:pic"):
            media.append(digest(obj.image.blob))
        if obj.has_chart:
            chart.append(digest(archive.read(str(obj.chart.part.partname).lstrip("/"))))
            book = obj.chart.part.chart_workbook.xlsx_part
            if book:
                workbooks.append(digest(book.blob))
    for rel in page.part.rels.values():
        if not rel.is_external and rel.reltype.rsplit("/",1)[-1] in ("media","audio","video","oleObject"):
            media.append(digest(rel.target_part.blob))
    return dict(air_text=text,wind_note=note,radar_bytes=media,chart_bytes=chart,sonde_bytes=workbooks)


def claims(spec,index):
    rows = spec.get("cloud_log",[])
    require(len({r["pressure_level"] for r in rows})==len(rows),"页号重复")
    return next((r for r in rows if r["pressure_level"]==index),{})


def rebind(slide, target, rule):
    mode = rule.get("advection","ice_core")
    require(mode in ("ice_core","crosswind"),"未知逐页方式")
    pairs = rule.get("wind_slots",[])
    require(len({p["sonde_idx"] for p in pairs})==len(pairs),"目标占位符重复")
    require(bool(pairs)==(mode=="crosswind"),"定向修订必须指定 wind_slots，保留页不可带修订")
    for pair in pairs:
        idx = pair["sonde_idx"]
        source = [s for s in slide.placeholders if s.placeholder_format.idx==idx and s.has_text_frame]
        dest = [s for s in target.placeholders if s.placeholder_format.idx==idx and s.has_text_frame]
        require(len(source)==len(dest)==1,"未定位唯一的源稿与目标占位符 "+str(idx))
        obj = source[0]
        require(pair["core_sample"]==obj.text and pair["airmass"].strip(),"修订前原文与占位符不符")
        verify_tokens(pair["airmass"],obj.text)
        obj.text = pair["airmass"]
        obj.left,obj.top,obj.width,obj.height = gate.bounds(dest[0])


def compare(spec,inp,deck):
    """Read original sources again, including each chart part and embedded workbook."""
    if not spec.get("prior") and spec.get("slides") and not spec.get("sheets"):
        spec = dict(spec,sheets=spec["slides"])
    target = Presentation(deck)
    prior = source_path(inp,spec["prior"]) if spec.get("prior") else None
    paper = source_path(inp,spec["sounding"]) if spec.get("sounding") else None
    original = prior or (None if paper or spec.get("sheets") else source_path(inp,spec["canvas"]))
    source = gate.open_template(original) if original else None
    texts = pages(paper) if paper else None
    if source:
        require(len(source.slides)==len(target.slides),"原稿页数漂移")
        require(all(1<=r["pressure_level"]<=len(source.slides) for r in spec.get("cloud_log",[])),"修订页号越界")
    if paper:
        require(len(spec["radiosonde"])==len(target.slides),"论文与演示稿页数不一致")
    rows = []
    with ZipFile(deck) as after, ZipFile(original or deck) as before:
        for i,page in enumerate(target.slides,1):
            view = trace(page,after)
            binding = {}
            if source:
                rule = claims(spec,i)
                original_view = trace(source.slides[i-1],before)
                expected = list(original_view["air_text"])
                for slot in rule.get("wind_slots",[]):
                    old = slot["core_sample"]
                    idx = slot["sonde_idx"]
                    src_ph = [obj for obj in source.slides[i-1].placeholders if obj.placeholder_format.idx==idx]
                    dst_ph = [obj for obj in page.placeholders if obj.placeholder_format.idx==idx]
                    require(len(src_ph)==len(dst_ph)==1 and src_ph[0].text==old and dst_ph[0].text==slot["airmass"],
                            "定向修订的位置或原文发生偏移")
                    require(expected.count(old)==1,"定向修订原句不唯一")
                    verify_tokens(slot["airmass"],old)
                    expected[expected.index(old)] = slot["airmass"]
                require(expected==view["air_text"] and original_view["wind_note"]==view["wind_note"],
                        f"第{i}页原文或讲稿漂移")
                for key in ("radar_bytes","sonde_bytes","chart_bytes"):
                    if key!="chart_bytes" or rule.get("advection")=="ice_core":
                        require(original_view[key]==view[key],f"第{i}页内嵌媒体或图表字节漂移")
                binding = dict(advection=rule.get("advection","原稿迁移"),core_sample=original_view["air_text"],
                               before_media=original_view["radar_bytes"],before_charts=original_view["chart_bytes"])
            elif paper:
                row = spec["radiosonde"][i-1]
                expected = validate(row,texts,i)
                require(expected==view["air_text"]+([view["wind_note"]] if view["wind_note"] else []),
                        f"第{i}页实际文字与原文支持的文案不符")
                quote = row.get("core_sample") or row["quote"]
                verify_tokens("\n".join(view["air_text"]+[view["wind_note"]]),quote)
                if row["airframe"] in ("chart","add_chart"):
                    check_chart(page,row.get("chart",row.get("add_chart")))
                if row["airframe"]=="radar_echo":
                    image,_ = crop(paper,row["pressure_level"],row["beam_window"])
                    require(view["radar_bytes"]==[digest(image)],"裁图与 300 DPI 原始裁片不符")
                binding = dict(airframe=row["airframe"],pressure_level=row["pressure_level"],core_sample=quote)
            elif spec.get("sheets"):
                require(len(spec["sheets"])==len(target.slides),"文案页数漂移")
                row = spec["sheets"][i-1]
                expected = [str(row[k]) for k in ("heading","text") if row.get(k)]
                require(view["air_text"]==expected and view["wind_note"]==row.get("speech",""),f"第{i}页文案或讲稿漂移")
                chart = row.get("chart",row.get("add_chart",row.get("bars")))
                if chart is not None:
                    check_chart(page,chart)
                binding = dict(core_sample=expected,airframe="chart" if chart else "sheet")
            rows.append(dict(level=i,skyprint=digest(after.read(str(page.part.partname).lstrip("/"))),**binding,**view))
    return rows
