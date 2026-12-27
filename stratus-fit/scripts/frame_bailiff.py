import sys; sys.dont_write_bytecode = True
import argparse, collections, colorsys, contextlib, hashlib, io, json, os, re, shutil, subprocess
from pathlib import Path
from contextvars import ContextVar
from xml.etree import ElementTree as ET
from zipfile import ZipFile
if __package__:
    from .flight_io import air_space, input_context, load_json, run_cli, resolve_output_targets
else:
    from flight_io import air_space, input_context, load_json, run_cli, resolve_output_targets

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


class SkyColor(str):
    """兼容原有十六进制底色接口，同时保留底图的亮度包络。"""
    def __new__(cls, color, limits=None):
        obj = super().__new__(cls,color)
        obj.luma_range = list(limits) if limits is not None else [luma(color)]*2
        return obj


def _rgb(color):
    return tuple(int(color[k:k+2],16) for k in (0,2,4))


def _hex(channels):
    return "".join(f"{max(0,min(255,round(v))):02X}" for v in channels)


def _mix(paints):
    return _hex(sum(w*c[k] for w,c in paints) for k in range(3))


def pigment(el, palette, default):
    if el is None:
        return default
    # 既接受填充容器，也接受独立色标。
    nodes = (el,) if el.tag in (qn("a:srgbClr"),qn("a:schemeClr"),qn("a:sysClr"),
                                qn("a:prstClr"),qn("a:phClr")) else el
    for c in nodes:
        if c.tag == qn("a:srgbClr"):
            color = c.get("val")
        elif c.tag in (qn("a:schemeClr"),qn("a:phClr")):
            color = palette.get(c.get("val","phClr"),default)
        elif c.tag == qn("a:sysClr"):
            color = c.get("lastClr",default)
        elif c.tag == qn("a:prstClr"):
            from PIL import ImageColor
            name = c.get("val","")
            for prefix,word in (("dk","dark"),("lt","light"),("med","medium")):
                if name.startswith(prefix) and not name.startswith(word):
                    name = word+name[len(prefix):]
            try:
                color = _hex(ImageColor.getrgb(name.lower())[:3])
            except ValueError:
                return default
        else:
            continue
        if not color or not re.fullmatch("[0-9a-fA-F]{6}",color):
            return default
        rgb = [v/255 for v in _rgb(color)]
        alpha = 1
        for effect in c:
            kind = effect.tag.split("}")[-1]
            if kind not in ("lumMod","lumOff","satMod","satOff","tint","shade","alpha","alphaMod","alphaOff"):
                continue
            factor = float(effect.get("val","0"))/1e5
            if kind.startswith("alpha"):
                alpha = factor if kind=="alpha" else alpha*factor if kind=="alphaMod" else alpha+factor
                alpha = max(0,min(1,alpha))
            elif kind.startswith(("lum","sat")):
                h,l,s = colorsys.rgb_to_hls(*rgb)
                component = l if kind.startswith("lum") else s
                value = max(0,min(1,component*factor if kind.endswith("Mod") else component+factor))
                rgb = colorsys.hls_to_rgb(h,value,s) if kind.startswith("lum") else colorsys.hls_to_rgb(h,l,value)
            else:
                rgb = [u*factor+(1-factor if kind=="tint" else 0) for u in rgb]
        if alpha<1 and default is None:
            return None
        paper = _rgb(default) if default else (0,0,0)
        return _hex(255*v*alpha+bg*(1-alpha) for v,bg in zip(rgb,paper))
    return default


def _gradient(fill, palette, base):
    stops = sorted(((min(1,max(0,int(gs.get("pos","0"))/100000)),pigment(gs,palette,base))
                    for gs in fill.iter(qn("a:gs"))),key=lambda stop:stop[0])
    if not stops:
        return SkyColor(base)
    # 两端延拓，按实际色标间距积分。重复位置保留硬色阶的两侧。
    stops = [(0,stops[0][1]),*stops,(1,stops[-1][1])]
    paints = []
    levels = [luma(color) for _,color in stops]
    for (left,a),(right,b) in zip(stops,stops[1:]):
        weight = (right-left)/2
        paints.extend(((weight,_rgb(a)),(weight,_rgb(b))))
        if right>left and a!=b:
            # 彩色过渡的最低亮度可能位于区间内部。
            levels.extend(luma(_mix(((k/16,_rgb(a)),(1-k/16,_rgb(b))))) for k in range(1,16))
    return SkyColor(_mix(paints),(min(levels),max(levels)))


def _image_paper(fill, part, base):
    from PIL import Image, ImageMath, ImageStat
    blip = fill.find(qn("a:blip"))
    rid = blip.get(qn("r:embed")) if blip is not None else None
    if not rid:
        raise ValueError("未嵌入底图")
    image_part = part.related_part(rid)
    source = fill.find(qn("a:srcRect"))
    crop = tuple(int(source.get(k,"0"))/100000 if source is not None else 0 for k in "ltrb")
    alpha = blip.find(qn("a:alphaModFix"))
    opacity = max(0,min(1,int(alpha.get("amt","100000"))/100000)) if alpha is not None else 1
    key = (base,crop,opacity)
    if getattr(image_part,"_sky_underlay",None)==key:
        return image_part._sky_color
    # 分条计算每个像素的线性亮度，避免缩略图漏掉极细的高亮带。
    linear = [p/12.92 if p<=.04045 else ((p+.055)/1.055)**2.4 for p in (v/255 for v in range(256))]
    tables = [[round(10**7*w*v) for v in linear] for w in (.2126,.7152,.0722)]
    low,high = 1,0
    totals = [0,0,0]
    with Image.open(io.BytesIO(image_part.blob)) as original:
        w,h = original.size
        left,top,right,bottom = (max(0,round(w*crop[0])),max(0,round(h*crop[1])),
                                 min(w,round(w*(1-crop[2]))),min(h,round(h*(1-crop[3]))))
        if right<=left or bottom<=top:
            raise ValueError("底图没有可见区域")
        for y in range(top,bottom,256):
            rgba = original.crop((left,y,right,min(y+256,bottom))).convert("RGBA")
            mask = rgba.getchannel("A")
            if opacity<1:
                mask = mask.point(lambda x:round(x*opacity))
            tile = Image.new("RGB",rgba.size,_rgb(base))
            tile.paste(rgba,mask=mask)
            totals = [s+v for s,v in zip(totals,ImageStat.Stat(tile).sum)]
            if hasattr(ImageMath,"lambda_eval"):
                channels = {k:band.point(lut,"I") for k,band,lut in zip("rgb",tile.split(),tables)}
                values = ImageMath.lambda_eval(lambda p:p["r"]+p["g"]+p["b"],**channels)
                a,b = values.getextrema()
                low,high = min(low,a/1e7),max(high,b/1e7)
            else:
                levels = [sum(lut[c] for lut,c in zip(tables,rgb))/1e7 for rgb in tile.getdata()]
                low,high = min(low,min(levels)),max(high,max(levels))
    count = (right-left)*(bottom-top)
    color = SkyColor(_hex(v/count for v in totals),(low,high))
    image_part._sky_underlay,image_part._sky_color = key,color
    return color


def canvas(slide, warnings=None):
    """依次查页面、版式与母版，复用主题样式时在样式所属部件解析图片关系。"""
    layout = slide.slide_layout
    master = layout.slide_master
    theme = master.part.part_related_by(RT.THEME)
    root = ET.fromstring(theme.blob)
    scheme = {p.tag.split("}")[-1]: pigment(p, {}, "FFFFFF")
              for p in root.find(".//"+qn("a:clrScheme"))}
    colors = dict(scheme)
    colors.update(bg1=scheme.get("lt1","FFFFFF"),tx1=scheme.get("dk1","000000"))
    for mapping in (master._element.find(qn("p:clrMap")),
                    layout._element.find("./"+qn("p:clrMapOvr")+"/"+qn("a:overrideClrMapping")),
                    slide._element.find("./"+qn("p:clrMapOvr")+"/"+qn("a:overrideClrMapping"))):
        if mapping is not None:
            colors.update({k:scheme[v] for k,v in mapping.items() if v in scheme})
    base = SkyColor(colors["bg1"])
    for owner in (slide,layout,master):
        bg = owner._element.find("./"+qn("p:cSld")+"/"+qn("p:bg"))
        if bg is not None:
            break
    else:
        return base,colors
    def warn(reason):
        message = f"{owner.part.partname} {reason}，请人工复核局部对比度"
        if warnings is not None and message not in warnings:
            warnings.append(message)
    ref = bg.find(qn("p:bgRef"))
    part = owner.part
    if ref is not None:
        idx = int(ref.get("idx","0"))
        label,offset = ("bgFillStyleLst",1001) if idx>=1001 else ("fillStyleLst",1)
        styles = root.find(".//"+qn("a:"+label))
        placeholder = pigment(ref,colors,base)
        if styles is None or not 0<=idx-offset<len(styles):
            if idx not in (0,1000):
                warn(f"主题填充索引 {idx} 不可用，按引用色估计")
            return SkyColor(placeholder),colors
        fill,part = styles[idx-offset],theme
        palette = dict(colors,phClr=placeholder)
    else:
        pr = bg.find(qn("p:bgPr"))
        fill = next(iter(pr),None) if pr is not None else None
        palette = colors
    if fill is None:
        return base,colors
    if fill.tag==qn("a:solidFill"):
        base = SkyColor(pigment(fill,palette,base))
    elif fill.tag==qn("a:gradFill"):
        base = _gradient(fill,palette,base)
        warn("渐变背景按色标间距估计底色")
    elif fill.tag==qn("a:blipFill"):
        try:
            base = _image_paper(fill,part,base)
            warn("图片背景按嵌入像素估计底色")
        except (KeyError,OSError,ValueError) as exc:
            warn(f"图片背景无法读取（{exc}），采用主题底色")
    elif fill.tag==qn("a:pattFill"):
        front = pigment(fill.find(qn("a:fgClr")),palette,colors["tx1"])
        back = pigment(fill.find(qn("a:bgClr")),palette,base)
        pct = re.fullmatch(r"pct(\d+)",fill.get("prst",""))
        weight = int(pct[1])/100 if pct else .5
        base = SkyColor(_mix(((weight,_rgb(front)),(1-weight,_rgb(back)))),sorted((luma(front),luma(back))))
        warn("图案背景按前景与背景混色估计底色")
    return base,colors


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
    # 动态页码随播放顺序改变，既不属于案例号，也不是科学观测数字。
    return "\n".join("".join(t.text or "" for t in p.xpath(".//a:t[not(ancestor::a:fld[@type='slidenum'])]"))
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
        base, palette = canvas(slide,warnings)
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
                root = s.chart._element
                chart_bg = pigment(root.find("./"+qn("c:spPr")+"/"+qn("a:solidFill")),palette,substrate)
                plot_bg = pigment(root.find(".//"+qn("c:plotArea")+"/"+qn("c:spPr")+"/"+qn("a:solidFill")),
                                  palette,chart_bg)
                for grid in root.xpath(".//c:majorGridlines | .//c:minorGridlines"):
                    fill = grid.find("./"+qn("c:spPr")+"/"+qn("a:ln")+"/"+qn("a:solidFill"))
                    if fill is not None and ratio(pigment(fill,palette,plot_bg),plot_bg)<4.5:
                        faults.append(label+s.name+" 图表网格线对比不足")
    return faults


class Projection(list):
    """保留原有问题列表接口，同时携带该次投影的逐页 RGB 证据。"""
    def __init__(self, problems=(), pages=()):
        super().__init__(problems)
        self.pages = list(pages)

    @property
    def inherited(self):
        return [s for row in self.pages for s in row["inherited_render_warnings"]]


@contextlib.contextmanager
def export_lock(root):
    """同一主机的导出串行执行。进程退出时由内核释放锁，不留下锁文件。"""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        api = ctypes.WinDLL("kernel32",use_last_error=True)
        api.CreateMutexW.argtypes = [wintypes.LPVOID,wintypes.BOOL,wintypes.LPCWSTR]
        api.CreateMutexW.restype = wintypes.HANDLE
        api.WaitForSingleObject.argtypes = [wintypes.HANDLE,wintypes.DWORD]
        api.WaitForSingleObject.restype = wintypes.DWORD
        for fn in (api.ReleaseMutex,api.CloseHandle):
            fn.argtypes = [wintypes.HANDLE]
        handle = api.CreateMutexW(None,False,r"Local\stratus-fit-soffice")
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if api.WaitForSingleObject(handle,0xffffffff) not in (0,0x80):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                yield
            finally:
                api.ReleaseMutex(handle)
        finally:
            api.CloseHandle(handle)
    else:
        import fcntl
        fd = os.open(root,os.O_RDONLY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def _rgb_layers(page, dpi):
    """在内存副本中仅删除文字，保留渐变、图像、表元及线条，定位实际字芯。"""
    import pymupdf
    from PIL import Image
    def render(p):
        pix = p.get_pixmap(dpi=dpi,colorspace=pymupdf.csRGB,alpha=False)
        return Image.frombytes("RGB",(pix.width,pix.height),pix.samples)
    screen = render(page)
    with pymupdf.open() as blank:
        blank.insert_pdf(page.parent,from_page=page.number,to_page=page.number,annots=False)
        ref = blank[0]
        ref.add_redact_annot(ref.rect,fill=False)
        ref.apply_redactions(images=0,graphics=0,text=0)
        paper = render(ref)
    return screen,paper


def _sample_span(span, screen, paper, scale):
    """逐字取最接近实心笔画的 RGB 和该点底色，排除抗锯齿边缘。"""
    from PIL import ImageChops
    samples = []
    for char in span["chars"]:
        if not char["c"].strip():
            continue
        x,y,r,b = char["bbox"]
        # LibreOffice 会把连字（如 ti）拆为一个可见字形和零宽字符。
        if r<=x or b<=y:
            continue
        rect = (max(0,int(x*scale)),max(0,int(y*scale)),
                min(screen.width,int(r*scale+.999)),min(screen.height,int(b*scale+.999)))
        if rect[2]<=rect[0] or rect[3]<=rect[1]:
            continue
        face,back = screen.crop(rect),paper.crop(rect)
        # 差分只用于选取字芯，明度计算始终使用实际渲染的两组 sRGB 像素。
        delta = ImageChops.difference(face,back)
        channels = delta.split()
        diff = ImageChops.lighter(ImageChops.lighter(*channels[:2]),channels[2]).tobytes()
        peak = max(diff)
        index = diff.find(bytes([peak])) if peak else (face.height//2)*face.width+face.width//2
        point = index%face.width,index//face.width
        fg,bg = (bytes(im.getpixel(point)).hex().upper() for im in (face,back))
        samples.append((ratio(fg,bg),fg,bg))
    if samples:
        return min(samples)


def _compact(text):
    return re.sub(r"\s+","",text).replace("−","-").replace("\u00ad","")


def _table_cells(table,box):
    x,y,w,h = box
    cols,rows = [c.width for c in table.columns],[r.height for r in table.rows]
    sx,sy = w/sum(cols),h/sum(rows)
    for i,row in enumerate(table.rows):
        for j,cell in enumerate(row.cells):
            if not cell.is_spanned:
                yield (i,j),(x+sx*sum(cols[:j]),y+sy*sum(rows[:i]),
                             sx*sum(cols[j:j+cell.span_width]),sy*sum(rows[i:i+cell.span_height]))


def _targets(slide,sx,sy):
    def scaled(b):
        return (b[0]*sx,b[1]*sy,b[2]*sx,b[3]*sy)
    objects,static = [],[]
    editable = [scaled(bounds(obj)) for obj in slide.shapes]
    for obj,box in positioned(slide.shapes):
        box = scaled(box)
        if obj.has_table:
            for cell,area in _table_cells(obj.table,box):
                objects.append((obj,cell,area,_compact(obj.table.cell(*cell).text)))
        elif obj.has_chart or obj.has_text_frame:
            objects.append((obj,None,box,_compact(obj.text) if obj.has_text_frame else ""))
    layout = slide.slide_layout
    owners = [layout]
    if all(item._element.get("showMasterSp") not in ("0","false") for item in (slide,layout)):
        owners.append(layout.slide_master)
    for owner in owners:
        for top in owner.shapes:
            if top.is_placeholder or top._element.xpath(".//p:cNvPr[@hidden='1']"):
                continue
            for obj,box in positioned([top]):
                if obj.has_text_frame and obj.text.strip():
                    area = scaled(box)
                    static.append((_compact(obj.text),area,[i for i,b in enumerate(editable) if crosses(b,area)]))
    return objects,static,editable


def _locate(objects,box,text):
    # 表元、图表和正文均按真实几何定位。相同文字出现在两处时优先中心落点。
    x,y,w,h = box
    matches = []
    for obj,cell,area,value in objects:
        a,b,u,v = area
        if not crosses(area,box):
            continue
        center = a<=x+w/2<=a+u and b<=y+h/2<=b+v
        score = (bool(text and text in value),center,obj.has_table or obj.has_chart,-u*v)
        matches.append((score,obj,cell))
    return max(matches,key=lambda m:m[0])[1:] if matches else (None,None)


def _audit_page(page,slide,sw,sh,work,dpi):
    import pymupdf
    n = page.number+1
    sx,sy = page.rect.width/sw,page.rect.height/sh
    objects,static,editable = _targets(slide,sx,sy)
    screen,paper = _rgb_layers(page,dpi)
    if work is not None:
        screen.save(work/f"screen-{n}.png",compress_level=2,dpi=(dpi,dpi))
    row = dict(page=n,pixels_sha256=hashlib.sha256(screen.tobytes()).hexdigest(),
               render_min_contrast=None,low_contrast_spans=0,low_contrast_cells=0,
               overlapping_lines=0,edge_overflow=0,inherited_render_warnings=[],defects=[])
    seen,ratios,bad_cells = [],[],set()
    def fault(kind,reason,obj=None,cell=None,**details):
        label = f"第{n}页 "+(obj.name+" " if obj is not None else "")+reason
        row["defects"].append(dict(kind=kind,message=label,shape_id=obj.shape_id if obj is not None else None,
                                   cell=list(cell) if cell is not None else None,**details))
    if all(lo==hi for lo,hi in screen.getextrema()):
        fault("blank","PDF 空白")
    text_page = page.get_textpage(flags=0,clip=pymupdf.INFINITE_RECT())
    blocks = text_page.extractRAWDICT()["blocks"]
    for line in (ln for b in blocks for ln in b.get("lines",[])):
        spans = line["spans"]
        value = _compact("".join(ch["c"] for s in spans for ch in s["chars"]))
        if not value:
            continue
        x,y,r,b = line["bbox"]
        box = (x,y,r-x,b-y)
        owner,cell = _locate(objects,box,value)
        # 仅与模板静态文字、几何同时吻合而且整个装饰框完全独立时给予豁免。
        matched = [(area,hits or [i for i,bounds in enumerate(editable) if crosses(bounds,box)])
                   for text,area,hits in static if value in text and crosses(area,box)]
        inherited = bool(matched) and not any(hits for _,hits in matched)
        if matched and not inherited:
            hit = next(i for _,hits in matched for i in hits)
            owner = slide.shapes[hit]
            cell = None
            row["overlapping_lines"] += 1
            fault("decoration","PDF 静态装饰与可编辑框相交",owner)
        edge = x < -1 or y < -1 or r > page.rect.width+1 or b > page.rect.height+1
        if edge:
            if inherited:
                row["inherited_render_warnings"].append(f"第{n}页 模板装饰越界 {value[:48]}")
            else:
                row["edge_overflow"] += 1
                fault("edge","PDF 文本越界",owner,cell)
        if not inherited:
            conflict = next((item for item in seen if crosses(box,item[0],min(box[3],item[0][3])*.35)),None)
            if conflict:
                row["overlapping_lines"] += 1
                fault("overlap","PDF 可编辑文字行交叠",owner,cell,other_id=conflict[1])
            seen.append((box,owner.shape_id if owner is not None else None))
        for span in spans:
            sample = _sample_span(span,screen,paper,dpi/72)
            if sample is None:
                continue
            score,fg,bg = sample
            if inherited:
                if score<4.5:
                    row["inherited_render_warnings"].append(f"第{n}页 模板装饰对比度 {score:.2f}∶1 {value[:48]}")
                continue
            ratios.append(score)
            if score>=4.5:
                continue
            a,t,right,bottom = span["bbox"]
            text = _compact("".join(c["c"] for c in span["chars"]))
            obj,index = _locate(objects,(a,t,right-a,bottom-t),text) if not matched else (owner,None)
            row["low_contrast_spans"] += 1
            if index is not None:
                bad_cells.add((obj.shape_id,index))
            fault("contrast",f"PDF 局部对比度不足 {score:.2f}∶1",obj,index,
                  foreground=fg,background=bg,contrast=score,text=text[:80])
    row.update(render_min_contrast=min(ratios,default=None),low_contrast_cells=len(bad_cells))
    if words(slide).strip() and not seen:
        fault("missing","PDF 无可读文字")
    for obj,cell,(x,y,w,h),value in objects:
        if not value or obj.rotation:
            continue
        rect = pymupdf.Rect(x-4,y-4,x+w+4,y+h+4)
        if not cell and obj._element.xpath(".//a:fld[@type='slidenum']"):
            continue
        if value not in _compact(page.get_textbox(rect,textpage=text_page)):
            fault("overflow","溢框或文字未渲染",obj,cell)
    title = slide.shapes.title
    if title is None:
        title = next((o for o in slide.shapes if o.name=="tropopause"),None)
    def point_size(obj):
        return max(((r.font.size or p.font.size).pt for p in obj.text_frame.paragraphs for r in p.runs
                    if r.text.strip() and (r.font.size or p.font.size)),default=0)
    if title is not None and title.has_text_frame and title.text.strip():
        size = point_size(title)
        body = max((point_size(obj) for obj in slide.shapes if obj.has_text_frame and
                    obj!=title and not obj._element.xpath(".//a:fld")),default=0)
        if size and body and size<=body:
            fault("hierarchy","PDF 标题层级不足",title,body_size=body)
    row["inherited_warning_count"] = len(row["inherited_render_warnings"])
    return row


def audit_pdf(doc,prs,work=None,*,dpi=180):
    """接收已打开的 PyMuPDF 文档，可离线复核，不依赖 Office 进程。"""
    if len(doc)!=len(prs.slides):
        return Projection(["渲染页数不符"])
    result = Projection()
    for page,slide in zip(doc,prs.slides):
        row = _audit_page(page,slide,prs.slide_width,prs.slide_height,work,dpi)
        result.pages.append(row)
        result.extend(issue["message"] for issue in row["defects"])
    return result


_office_profile = ContextVar("stratus_office_profile",default=None)


@contextlib.contextmanager
def office_session(staging):
    """一轮建稿和试调复用隔离的字体与配置缓存，导出目录仍逐次分开。"""
    token = _office_profile.set(staging/"office")
    try:
        yield
    finally:
        _office_profile.reset(token)


def physical(deck, work):
    app = shutil.which("soffice") or shutil.which("libreoffice")
    if not app:
        return Projection(["无 soffice，未检查渲染"])
    work.mkdir(parents=True,exist_ok=True)
    with air_space() as job:
        try:
            profile = _office_profile.get() or job/"office"
            with export_lock(job.parent):
                subprocess.run([app,"-env:UserInstallation="+profile.as_uri(),"--headless","--norestore",
                                "--nodefault","--nologo","--nofirststartwizard",
                                "--nolockcheck","--convert-to","pdf","--outdir",str(job),str(deck.resolve())],
                               check=True,capture_output=True,timeout=int(os.environ.get("SOFFICE_TIMEOUT","90")))
        except (OSError,subprocess.SubprocessError) as exc:
            return Projection(["LibreOffice 导出未完成（"+type(exc).__name__+"），未检查渲染"])
        pdf = job/(deck.stem+".pdf")
        if not pdf.is_file() or not pdf.read_bytes().startswith(b"%PDF-"):
            return Projection(["LibreOffice 未生成有效 PDF，未检查渲染"])
        try:
            with contextlib.redirect_stdout(sys.stderr):
                import pymupdf
        except ImportError:
            shutil.copyfile(pdf,work/"projection.pdf")
            return Projection(["无 PyMuPDF，未检查渲染"])
        with pymupdf.open(pdf) as doc:
            result = audit_pdf(doc,Presentation(deck),work)
        shutil.copyfile(pdf,work/"projection.pdf")
        return result


def projection_faults(problems,pdf,profile,warnings):
    """独立的静态装饰记提醒。带几何归属的实测缺陷保留为签收阻断项。"""
    warnings.extend(getattr(problems,"inherited",[]))
    readable = pdf.is_file() and not any(s.endswith("未检查渲染") for s in problems)
    faults = []
    for message in problems:
        legacy_hint = not isinstance(problems,Projection) and (
            message.endswith("PDF 字块交叠或压到装饰") or
            (readable and message.endswith(("溢框或文字未渲染","仍有溢框，请精简对应文字"))))
        if message.endswith("未检查渲染") or legacy_hint:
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
    case,_,warnings = input_context(p.input)
    packet = verify_delivery(case,p.input,p.output,p.work)
    plan = p.drift_plan or p.work/"fit.json"
    if atlas.digest(plan.read_bytes())!=packet["delivery_audit"].get("plan_sha256"):
        raise ValueError("换版方案与签收时不符")
    design = load_json(plan)
    deck = atlas.source_path(p.output,packet["product"])
    template = atlas.source_path(p.input,design["canvas"])
    prior = atlas.source_path(p.input,design["prior"]) if design.get("prior") else None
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
    case,_,warnings = input_context(cmd.case.parent,case_path=cmd.case)
    if cmd.deck.is_dir():
        name = resolve_output_targets(case,cmd.deck,{"product":"fitted.pptx"})["product"]
        resolved = (cmd.deck/name).resolve()
        if cmd.deck.resolve() not in resolved.parents:
            raise ValueError("成稿不能越出交付目录")
        cmd.deck = resolved
    failures = inspect_file(cmd.skin,cmd.deck,case["case_id"],cmd.old,warnings,case.get("strict_autofit",False))
    if cmd.project and Presentation:
        projected = physical(cmd.deck,cmd.project)
        warnings.extend(getattr(projected,"inherited",[]))
        for issue in projected:
            (warnings if issue.endswith("未检查渲染") else failures).append(issue)
    print(json.dumps({"uncertainty":failures,"warnings":warnings},ensure_ascii=False))
    return 2 if failures else 0


if __name__ == "__main__":
    sys.exit(run_cli(second_pass if "--sonde-return" in sys.argv else review_cli))
