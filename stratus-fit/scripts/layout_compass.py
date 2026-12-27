import sys; sys.dont_write_bytecode = True
import math
import argparse, csv, hashlib, io, json, re, shutil, subprocess, unicodedata
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo
from time import monotonic
from xml.etree import ElementTree as ET
if __package__:
    from . import frame_bailiff as gate, sounding_atlas as atlas
    from .flight_io import air_space, input_context, read_text, load_json, contract, publish_guard, run_cli, auto_requested, auto_run, resolve_output_targets, write_reproduction, publish_previews
else:
    import frame_bailiff as gate, sounding_atlas as atlas
    from flight_io import air_space, input_context, read_text, load_json, contract, publish_guard, run_cli, auto_requested, auto_run, resolve_output_targets, write_reproduction, publish_previews

try:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx.opc.packuri import PackURI
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Pt
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
except ImportError:
    Presentation = None


def _clear_box(box, zones, margin):
    """在指定区域内按两个方向裁去相交的装饰，优先保留面积最大的候选框。"""
    free = [box]
    for z in zones:
        choices = []
        for r in free:
            x, y, w, h = r
            if not gate.crosses(r, z):
                choices.append(r)
                continue
            a, b, u, v = z
            choices.extend([(x, y, a-x, h), (a+u, y, x+w-a-u, h),
                            (x, y, w, b-y), (x, b+v, w, y+h-b-v)])
        free = sorted({c for c in choices if min(c[2:]) > 2*margin},
                      key=lambda c: (-c[2]*c[3], c))[:48]
        if not free:
            return None
    x, y, w, h = free[0]
    return x+margin, y+margin, w-2*margin, h-2*margin


def field(layout, width, height):
    area = _clear_box((0,0,width,height), gate.ornaments(layout,width,height), int(min(width,height)*.012))
    if area is None:
        raise ValueError("禁区外无可用矩形")
    return area


_TITLES = {"title", "ctrTitle"}
_FOOTERS = {"sldNum", "dt", "ftr", "hdr"}
_COLUMNS = {"twoObj", "twoTxTwoObj"}


def _role(shape):
    if shape.is_placeholder:
        return shape._element.xpath(".//p:ph")[0].get("type", "obj")
    return ""


def select_surface(prs, kind):
    """正文页不借用分节版式。自定义模板同时按占位符类型匹配。"""
    layouts = [l for master in prs.slide_masters for l in master.slide_layouts
               if kind=="secHead" or l._element.get("type")!="secHead"]
    if not layouts:
        raise ValueError("目标模板没有适合正文的非分节版式")
    def score(l):
        roles = [_role(s) for s in l.placeholders if _role(s) not in _FOOTERS]
        title = any(r in _TITLES for r in roles)
        bodies = sum(r not in _TITLES | {"subTitle"} for r in roles)
        surface = l._element.get("type","cust")
        if kind=="title":
            match = "subTitle" in roles or "ctrTitle" in roles
        elif kind in _COLUMNS:
            match = bodies>=2
        elif kind=="obj":
            match = bodies==1
        else:
            match = title
        alternate = ((kind in _COLUMNS and surface in _COLUMNS) or
                     (kind in ("obj","titleOnly") and surface in ("obj","titleOnly")))
        return (surface==kind, alternate, match and title, title, match, surface=="cust")
    return max(layouts, key=score)


def _route(slide, index):
    """先在原稿中识别角色，避免换版后原占位符继承了别页的语义。"""
    source = slide.slide_layout._element.get("type","cust")
    shapes = [s for s in slide.shapes if not gate.vacant(s) and _role(s) not in _FOOTERS
              and not s._element.xpath(".//a:fld[@type='slidenum']")]
    title = next((s for s in shapes if _role(s) in _TITLES),None)
    sub = next((s for s in shapes if _role(s)=="subTitle"),None)
    if title is None and sub is None and len(shapes)==2:
        # 有些旧稿在空白版式上只放了一个上方标题框和一个下方主体。
        upper,lower = sorted(shapes,key=lambda s:gate.bounds(s)[1])
        if (not upper.is_placeholder and upper.has_text_frame and upper.text.strip()
                and upper.top+upper.height<=gate.bounds(lower)[1]):
            title = upper
    rest = [s for s in shapes if s not in (title,sub)]
    # 无占位符的旧封面可由一到两个独立短文本框构成。
    if index==0 and source in ("title","blank","titleOnly","cust") and 1<=len(shapes)<=2 and all(
            s.has_text_frame and s.text.strip() and (not _role(s) or _role(s) in _TITLES | {"subTitle"})
            for s in shapes):
        title = title or min(shapes,key=lambda s:gate.bounds(s)[1])
        sub = next((s for s in shapes if s!=title),None)
        rest = []
    if source in _COLUMNS and len(rest)>=2:
        kind = source
    elif rest:
        kind = "obj"
    elif source=="secHead":
        kind = "secHead"
    elif source=="title" or sub is not None or (index==0 and source in ("blank","titleOnly","cust")):
        kind = "title"
    else:
        kind = "titleOnly"
    # 仅普通页和有原生栏位的对比页独立定位。组合图形沿用整页变换。
    simple = len(rest)<=({"twoObj":2,"twoTxTwoObj":4}.get(kind,1)) and all(
        s.has_table or s.has_chart or s._element.tag==qn("p:pic") or
        (s.has_text_frame and s.text.strip()) for s in rest)
    if sub is not None and rest:
        simple = False
    return kind, {s.shape_id: "title" if s==title else "subTitle" if s==sub else "body"
                  for s in shapes} if simple else {}


add_chart = atlas.add_chart


def install(prs, old, pages, spec=None, inp=None, warnings=None):
    if old and pages:
        raise ValueError("不可用新页清单覆盖旧稿")
    if not old and not pages:
        return prs.slide_width, prs.slide_height
    order = prs.slides._sldIdLst
    for entry in list(order):
        prs.part.rels.pop(entry.rId)
        order.remove(entry)
    if old:
        source = Presentation(old)
        used = {str(p.partname):p for p in prs.part.package.iter_parts()}
        for i, slide in enumerate(source.slides):
            kind, roles = _route(slide,i)
            target = select_surface(prs,kind)
            for s in slide.shapes:
                if s.is_placeholder and not gate.vacant(s):
                    s.left, s.top, s.width, s.height = gate.bounds(s)
            instructions = atlas.claims(spec or {},i+1)
            atlas.rebind(slide,target,instructions)
            # 仅在内存保留原稿角色，避免将工作标记写入受保护的 OOXML 部件。
            slide._stratus_route = kind,roles,{p["sonde_idx"] for p in instructions.get("wind_slots",[])}
            if not roles and instructions.get("wind_slots"):
                scale = min(prs.slide_width/source.slide_width,prs.slide_height/source.slide_height)
                dx = (prs.slide_width-source.slide_width*scale)/2
                dy = (prs.slide_height-source.slide_height*scale)/2
                for slot in instructions["wind_slots"]:
                    obj = slide.placeholders[slot["sonde_idx"]]
                    x,y,a,b = gate.bounds(obj)
                    obj.left,obj.top = round((x-dx)/scale),round((y-dy)/scale)
                    obj.width,obj.height = round(a/scale),round(b/scale)
            link = next(r for r in slide.part.rels.values() if r.reltype == RT.SLIDE_LAYOUT)
            slide.part.rels.pop(link.rId)
            slide.part.relate_to(target.part, RT.SLIDE_LAYOUT)
            for bg in slide._element.xpath("./p:cSld/p:bg"):
                bg.getparent().remove(bg)
            order.add_sldId(prs.part.relate_to(slide.part, RT.SLIDE))
        # Preserve native charts and notes without overwriting the target's resources.
        for j, p in enumerate(list(prs.part.package.iter_parts())):
            name = str(p.partname)
            if name in used and used[name] is not p:
                if name.startswith("/ppt/theme/"):
                    for rel in list(prs.part.package.iter_rels()):
                        if not rel.is_external and rel.target_part is p:
                            rel._target = used[name]
                            rel.__dict__.pop("target_part", None)
                else:
                    prefix, leaf = name.rsplit("/", 1)
                    p.partname = PackURI(f"{prefix}/carry{j}_{leaf}")
        return source.slide_width, source.slide_height
    for i, row in enumerate(pages):
        chart = row.get("chart",row.get("add_chart",row.get("bars")))
        if chart is not None and row.get("image"):
            raise ValueError("逐页文案的图表与图片不能共用同一内容框")
        media = chart is not None or bool(row.get("image"))
        slide = prs.slides.add_slide(select_surface(prs, "obj" if i or media else "title"))
        w,h = prs.slide_width,prs.slide_height
        for title, value in [(True, row["heading"]), (False, row.get("text"))]:
            if not value:
                continue
            ph = slide.shapes.title if title else next((x for x in slide.placeholders
                  if x.has_text_frame and x != slide.shapes.title), None)
            if ph is None:
                w, h = prs.slide_width, prs.slide_height
                ph = slide.shapes.add_textbox(w//14, h//12 if title else h//3, 6*w//7, h//6 if title else h//2)
            ph.left,ph.top,ph.width,ph.height = gate.bounds(ph)
            if media:
                x,y,u,v = (.07,.08,.86,.14) if title else (.07,.29,.28,.5)
                ph.left,ph.top,ph.width,ph.height = round(w*x),round(h*y),round(w*u),round(h*v)
            ph.text = str(value)
            for paragraph in ph.text_frame.paragraphs:
                for run in paragraph.runs:
                    run.font.size = Pt(28 if title else 19)
            if title:
                fit_title(ph)
        if media:
            left = .39 if row.get("text") else .07
            rect = (round(w*left),round(.27*h),round(w*(.93-left)),round(.57*h))
            if chart is not None:
                add_chart(slide,chart,rect)
            else:
                atlas.add_image(slide,row,inp,rect,warnings)
        if row.get("speech"):
            slide.notes_slide.notes_text_frame.text = row["speech"]
    return prs.slide_width, prs.slide_height


def _advance(text):
    return sum(1 if unicodedata.east_asian_width(c) in ("F","W") else .3 if c.isspace() else .56
               for c in text)


def fit_title(shape):
    """按可用框宽估算折行。能容纳原字号时保持各 Run 的字号和强调。"""
    frame = shape.text_frame
    frame.word_wrap, frame.vertical_anchor = True, MSO_ANCHOR.MIDDLE
    width = (shape.width-frame.margin_left-frame.margin_right)/12700
    height = (shape.height-frame.margin_top-frame.margin_bottom)/12700
    if min(width,height)<=0:
        raise ValueError("标题框扣除内边距后无可用空间")
    def fits(limit):
        total = 0
        for para in frame.paragraphs:
            line, high = 0,0
            for run in para.runs:
                size = min((run.font.size or para.font.size or Pt(28)).pt,limit)
                for char in run.text:
                    advance = size*_advance(char)
                    if line and line+advance>width:
                        total += high*1.16
                        line,high = 0,0
                    line += advance
                    high = max(high,size)
            total += high*1.16
        return total<=height
    if not fits(float("inf")):
        initial = max(((r.font.size or p.font.size or Pt(28)).pt for p in frame.paragraphs for r in p.runs),
                      default=28)
        limit = next((n for n in range(int(initial),14,-1) if fits(n)),14)
        for para in frame.paragraphs:
            for run in para.runs:
                run.font.size = min(run.font.size or para.font.size or Pt(28),Pt(limit))


def _hierarchy(shape, role, cover):
    frame = shape.text_frame
    frame.word_wrap = True
    if role=="title":
        low,normal,high = (36,44,54) if cover else (28,32,36)
    elif role=="subTitle":
        low,normal,high = 18,22,24
    else:
        low,normal,high = 18,20,24
    for paragraph in frame.paragraphs:
        if cover and not shape.is_placeholder:
            paragraph.alignment = PP_ALIGN.CENTER
        for run in paragraph.runs:
            size = (run.font.size or paragraph.font.size or Pt(normal)).pt
            run.font.size = Pt(max(low,min(high,size)))
    if role in ("title","subTitle"):
        fit_title(shape)


def _avoid_slot(rect, zones, width, height, safe, keep_height):
    """小角标只影响所占列。横幅挡住标题时优先平移整框，给正文留出间隔。"""
    x,y,w,h = rect
    pad = round(min(width,height)*.012)
    def fits(b):
        a,c,u,v = b
        return (a>=0 and c>=0 and u>0 and v>0 and a+u<=width and c+v<=height
                and not any(gate.crosses(b,z) for z in zones))
    if fits(rect):
        return rect
    if keep_height:
        xs,ys = {x,0,width-w},{y,0,height-h}
        for l,t,u,v in zones:
            xs.update((l-w-pad,l+u+pad))
            ys.update((t-h-pad,t+v+pad))
        moves = [(a,c,w,h) for a in xs for c in ys if fits((a,c,w,h))]
        if moves:
            return min(moves,key=lambda b:((b[0]-x)**2+(b[1]-y)**2,b))
    clip = (max(x,0),max(y,0),min(width,x+w)-max(x,0),min(height,y+h)-max(y,0))
    slot = _clear_box(clip,zones,pad) if min(clip[2:])>2*pad else None
    if slot and (not keep_height or slot[3]>=min(h,Pt(48))):
        return slot
    area = _clear_box(safe,zones,pad)
    if not area:
        raise ValueError("装饰禁区外没有可供内容落位的空间")
    x,y,w,v = area
    return x,y,w,min(h,v) if keep_height else v


def _page_number(slide, number, paper):
    """继承目标版式的页码域。域标识由页序与版式名决定，回放时保持不变。"""
    slot = next((p for p in slide.slide_layout.placeholders if _role(p)=="sldNum"
                 and p._element.xpath(".//a:fld[@type='slidenum']")),None)
    if slot is None:
        return
    shape = next((s for s in slide.shapes if s._element.xpath(".//a:fld[@type='slidenum']")),None)
    if shape is None:
        slide.shapes.clone_placeholder(slot)
        shape = slide.shapes[-1]
        fld = OxmlElement("a:fld")
        fld.set("type","slidenum")
        fld.set("id","{"+str(uuid5(NAMESPACE_URL,f"stratus-fit/{slide.slide_layout.name}/{number}")).upper()+"}")
        fld.append(OxmlElement("a:rPr"))
        fld.append(OxmlElement("a:t"))
        shape.text_frame.paragraphs[0]._p.insert_element_before(fld,"a:endParaRPr")
        shape.text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT
    else:
        fld = shape._element.xpath(".//a:fld[@type='slidenum']")[0]
    shape.left,shape.top,shape.width,shape.height = gate.bounds(slot)
    cached = fld.find(qn("a:t"))
    if cached is None:
        cached = OxmlElement("a:t")
        fld.append(cached)
    cached.text = str(number)
    props = fld.find(qn("a:rPr"))
    if props is None:
        props = OxmlElement("a:rPr")
        fld.insert(0,props)
    props.set("sz","1400")
    for old in list(props):
        if old.tag.endswith("Fill"):
            props.remove(old)
    fill = OxmlElement("a:solidFill")
    ink = OxmlElement("a:srgbClr")
    ink.set("val",max(("FFFFFF","000000"),key=lambda c:gate.ratio(c,paper)))
    fill.append(ink)
    props.insert_element_before(fill,"a:latin","a:ea","a:cs","a:sym","a:extLst")


def _bind_slots(slide, route, safe, zones, width, height):
    kind,roles,explicit = route
    slots = [s for s in slide.slide_layout.placeholders if _role(s) not in _FOOTERS]
    used = set()
    occupied = list(zones)
    cover = kind=="title"
    # 定位顺序与绘制顺序分开，保留原文、图表以及备注的证据序列。
    objects = sorted((s for s in slide.shapes if s.shape_id in roles),
                     key=lambda s:roles[s.shape_id]!="title")
    bodies = [s for s in objects if roles[s.shape_id]=="body"]
    # 没有原生双栏时按同一安全区域分栏，避免第一栏耗尽全部正文空间。
    split = kind in _COLUMNS and sum(_role(p) not in _TITLES | {"subTitle"} for p in slots)<len(bodies)
    for obj in objects:
        role = roles[obj.shape_id]
        idx = obj.placeholder_format.idx if obj.is_placeholder else None
        def compatible(s):
            ph = _role(s)
            if idx in explicit:
                return s.placeholder_format.idx==idx
            if role=="title":
                return ph in _TITLES
            if role=="subTitle":
                return ph in ("subTitle","body")
            return not split and ph not in _TITLES | {"subTitle"}
        candidates = [p for p in slots if p.placeholder_format.idx not in used and compatible(p)]
        dest = max(candidates,key=lambda p:(p.placeholder_format.idx==idx,_role(p)==_role(obj)),default=None)
        if dest is not None:
            used.add(dest.placeholder_format.idx)
            rect = gate.bounds(dest)
            if obj.is_placeholder:
                ph = obj._element.xpath(".//p:ph")[0]
                ph.set("idx",str(dest.placeholder_format.idx))
                if obj.has_text_frame:
                    ph.set("type",_role(dest))
        else:
            x,y,w,h = safe
            if role=="title":
                top,tall = (.25,.23) if cover else (.045,.16)
            elif role=="subTitle":
                top,tall = .53,.16
            else:
                top,tall = .245,.64
            left,wide = .055,.89
            if split and role=="body":
                pos = bodies.index(obj)
                if kind=="twoTxTwoObj" and len(bodies)>2:
                    pos,caption = divmod(pos,2)
                    top,tall = (.245,.10) if caption==0 else (.36,.525)
                left,wide = .055+pos*.46,.43
            rect = (x+round(w*left),y+round(h*top),round(w*wide),round(h*tall))
        rect = _avoid_slot(rect,occupied,width,height,safe,role!="body")
        obj.left,obj.top,obj.width,obj.height = rect
        occupied.append(rect)
        if obj.has_text_frame:
            _hierarchy(obj,role,cover)


def _table_size(obj, compact):
    """按列宽、字体和实际折行估算行高。合并格的文字由所跨各行分摊。"""
    table = obj.table
    width,height = obj.width,obj.height
    old = [c.width for c in table.columns]
    for col,value in zip(table.columns,old):
        col.width = round(width*value/sum(old))
    table.columns[len(old)-1].width += width-obj.width
    rows = list(table.rows)
    if not compact:
        total = sum(r.height for r in rows)
        for row in rows:
            row.height = round(height*row.height/total)
        return
    heights = [Pt(25)]*len(rows)
    for i,row in enumerate(rows):
        for j,cell in enumerate(row.cells):
            if cell.is_spanned:
                continue
            span = range(j,j+cell.span_width)
            space = sum(table.columns[k].width for k in span)-cell.margin_left-cell.margin_right
            available = max(space/12700,1)
            required = 0
            for p in cell.text_frame.paragraphs:
                for r in p.runs:
                    size = (r.font.size or p.font.size or Pt(16)).pt
                    r.font.size = Pt(min(20,max(14,size)))
                size = max((r.font.size.pt for r in p.runs),default=16)
                for line in p.text.split("\v"):
                    lines = max(1,math.ceil(_advance(line)*size/available))
                    required += lines*size*1.25
            extent = (Pt(required+2)+cell.margin_top+cell.margin_bottom)//cell.span_height
            for k in range(i,i+cell.span_height):
                heights[k] = max(heights[k],extent)
    factor = min(1,height/sum(heights))
    for row,extent in zip(rows,heights):
        row.height = round(extent*factor)


def placement(sw,sh,w,h,boxes,zones,safe):
    # Keep one scale and one offset for all native objects so connected shapes stay together.
    x,y,u,v = safe
    fallback = min(u/sw,v/sh)
    scale = min(w/sw,h/sh)
    pads = min(w,h)*.012
    for trial in (scale,scale*.98,scale*.94,scale*.90):
        if trial <= fallback:
            break
        drawn = [tuple(v*trial for v in b) for b in boxes]
        cx,cy = (w-sw*trial)/2,(h-sh*trial)/2
        xs,ys = {cx},{cy}
        for a,b,c,d in drawn:
            for i,j,k,l in zones:
                if gate.crosses((a+cx,b+cy,c,d),(i,j,k,l)):
                    xs.update((i-a-c-pads,i+k-a+pads))
                    ys.update((j-b-d-pads,j+l-b+pads))
        candidates = [(i,j) for i in sorted(xs,key=lambda z:abs(z-cx))[:16]
                      for j in sorted(ys,key=lambda z:abs(z-cy))[:16]]
        for dx,dy in sorted(candidates,key=lambda p:(p[0]-cx)**2+(p[1]-cy)**2):
            if all(a+dx>=0 and b+dy>=0 and a+c+dx<=w+1 and b+d+dy<=h+1 and
                   not any(gate.crosses((a+dx,b+dy,c,d),z,-1) for z in zones) for a,b,c,d in drawn):
                return trial,dx,dy
    return fallback,x+(u-sw*fallback)/2,y+(v-sh*fallback)/2


def distribute(boxes,zones,sw,sh,w,h,safe):
    """Move only intersecting clusters. Never break the alignment of a connected card."""
    scale = min(w/sw,h/sh)
    dx,dy = (w-sw*scale)/2,(h-sh*scale)/2
    drawn = [[(x*scale+dx,y*scale+dy,u*scale,v*scale) for x,y,u,v in group] for group in boxes]
    def overlaps(a,b):
        return any(gate.crosses(i,j) for i in a for j in b)
    clusters = []
    for i,group in enumerate(drawn):
        bound = [old for old in clusters if any(overlaps(group,drawn[j]) for j in old)]
        clusters = [old for old in clusters if old not in bound]+[[i]+[j for old in bound for j in old]]
    moves = [(0,0)]*len(boxes)
    pad = min(w,h)*.012
    for ids in clusters:
        linked = [b for i in ids for b in drawn[i]]
        if not linked:
            continue
        obstacles = zones+[b for i,group in enumerate(drawn) if i not in ids for b in group]
        if not overlaps(linked,zones) and all(x>=0 and y>=0 and x+a<=w and y+b<=h for x,y,a,b in linked):
            continue
        xs,ys = {0},{0}
        for x,y,a,b in linked:
            xs.update((-x,w-x-a))
            ys.update((-y,h-y-b))
            for l,t,u,v in obstacles:
                xs.update((l-x-a-pad,l+u-x+pad))
                ys.update((t-y-b-pad,t+v-y+pad))
        candidates = [(x,y) for x in sorted(xs,key=abs)[:32] for y in sorted(ys,key=abs)[:32]]
        for mx,my in sorted(candidates,key=lambda p:p[0]**2+p[1]**2):
            candidate = [(x+mx,y+my,a,b) for x,y,a,b in linked]
            if all(x>=0 and y>=0 and x+a<=w+1 and y+b<=h+1 for x,y,a,b in candidate) and not overlaps(candidate,obstacles):
                for i in ids:
                    moves[i] = (mx,my)
                    drawn[i] = [(x+mx,y+my,a,b) for x,y,a,b in drawn[i]]
                break
        else:
            scale,dx,dy = placement(sw,sh,w,h,[b for group in boxes for b in group],zones,safe)
            return scale,dx,dy,[(0,0)]*len(boxes)
    return scale,dx,dy,moves


def layout(prs, size, face, tag, locks=(), warnings=None):
    w, h = prs.slide_width, prs.slide_height
    sw, sh = size
    record = []
    for i, slide in enumerate(prs.slides):
        if not i and (str(tag) in gate.words(slide) or "case_id" in gate.words(slide).lower()):
            raise ValueError("封面含案例号，先核实并移除该字段")
        x, y, u, v = field(slide.slide_layout, w, h)
        zones = gate.ornaments(slide.slide_layout,w,h)
        ghosts = [s for s in slide.shapes if gate.vacant(s)]
        for shape in ghosts:
            shape._element.getparent().remove(shape._element)
        base, colors = gate.canvas(slide,warnings)
        route = getattr(slide,"_stratus_route",None)
        bound = bool(route and route[1])
        surface = slide.slide_layout._element.get("type","cust")
        if surface=="cust" and not len(slide.slide_layout.placeholders) and warnings is not None:
            warnings.append(f"第{i+1}页 自定义版式无占位符，按避开装饰的安全画布区排版")
        if bound:
            _bind_slots(slide,route,(x,y,u,v),zones,w,h)
            _page_number(slide,i+1,base)
        boxes = [[b for _,b in gate.positioned([s])] for s in slide.shapes]
        ow,oh = (w,h) if bound else (sw,sh)
        scale,dx,dy,moves = distribute(boxes,zones,ow,oh,w,h,(x,y,u,v))
        record.append({"paper":base,"layout":slide.slide_layout.name,"layout_type":surface, "area":[x,y,u,v], "avoid":zones,"transform":[scale,dx,dy],
                       "luma_range":base.luma_range,"binding":"原生占位符或安全画布" if bound else "等比局部避让",
                       "from":[sw,sh],"to":[w,h],"page":i+1,"removed_empty":len(ghosts),
                       "offsets":[{"shape":s.shape_id,"dx":round(mx),"dy":round(my)}
                                  for s,(mx,my) in zip(slide.shapes,moves) if mx or my]})
        for obj,(mx,my) in zip(slide.shapes,moves):
            a, b, cw, ch = gate.bounds(obj)
            obj.left, obj.top = round(dx+mx+a*scale), round(dy+my+b*scale)
            obj.width, obj.height = round(cw*scale), round(ch*scale)
            if not bound and obj.has_text_frame and obj.text.strip() and (obj==slide.shapes.title or obj.name=="tropopause"):
                fit_title(obj)
            if obj.has_table:
                _table_size(obj,bound or len(obj.table.rows)>1)
        for s,substrate in gate.layers(slide.shapes,base,colors):
            if s.has_chart and i+1 not in locks:
                atlas.style_chart(s,substrate,colors)
            if s.has_table:
                atlas.style_table(s.table,substrate,colors)
            if s._element.tag == qn("p:pic"):
                natural = gate.aspect(s)
                width, height = s.width, s.height
                if min(width, height, natural) <= 0:
                    raise ValueError("图片裁切后面积无效")
                s.width, s.height = round(min(width, height*natural)), round(min(height, width/natural))
                s.left += (width-s.width)//2
                s.top += (height-s.height)//2
            for run, bg in gate.strokes(s, substrate, colors):
                ink = max(("FFFFFF", "000000"), key=lambda c:gate.ratio(c,bg))
                run.font.fill.background()
                run.font.color.rgb = RGBColor.from_string(ink)
                if re.search("[\u3400-\u9fff]", run.text):
                    run.font.name = face
                    props = run._r.get_or_add_rPr()
                    node = props.find(qn("a:ea"))
                    if node is None:
                        node = OxmlElement("a:ea")
                        props.insert_element_before(node, "a:cs", "a:sym", "a:hlinkClick", "a:hlinkMouseOver")
                    node.set("typeface", face)
    return record


def _pack(archive, name, blob):
    # 固定 ZIP 头的 DOS 日期。内容摘要和页序不受打包时钟影响。
    archive.writestr(ZipInfo(name), blob, compress_type=ZIP_DEFLATED)


def _new_workbook(blob):
    """仅处理本次按文案生成的 XLSX。原稿和模板携带的工作簿始终直接复制。"""
    buffer = io.BytesIO()
    with ZipFile(io.BytesIO(blob)) as source, ZipFile(buffer,"w") as target:
        for name in sorted(source.namelist()):
            part = source.read(name)
            if name == "docProps/core.xml":
                part = re.sub(rb"(<dcterms:(?:created|modified)\b[^>]*>)[^<]*", rb"\g<1>2000-01-01T00:00:00Z", part)
            _pack(target,name,part)
    return buffer.getvalue()


def freeze(prs, skin, deck, prior=None, locks=(), *, authored=False):
    charts = {}
    if prior and locks:
        src = Presentation(prior)
        with ZipFile(prior) as original:
            for n in locks:
                before,after = ([s for s in gate.leaves(doc.slides[n-1].shapes) if s.has_chart] for doc in (src,prs))
                for a,b in zip(before,after):
                    charts[str(b.chart.part.partname).lstrip("/")] = original.read(str(a.chart.part.partname).lstrip("/"))

    known = gate.sealed(skin)
    for rel in list(prs.part.package.iter_rels()):
        if rel.reltype == RT.THEME and str(rel.target_part.partname).lstrip("/") not in known:
            rel._target = prs.slide_master.part.part_related_by(RT.THEME)
            for k in ("target_part", "target_partname", "target_ref"):
                rel.__dict__.pop(k, None)
    buffer = io.BytesIO()
    prs.save(buffer)
    with ZipFile(skin) as tpl, ZipFile(buffer) as raw, ZipFile(deck, "w", ZIP_DEFLATED) as out:
        for n in sorted(raw.namelist()):
            data = charts.get(n,raw.read(n))
            if n.startswith(gate.LOCK) and n.endswith((".xml", ".rels")):
                if n in tpl.namelist():
                    data = tpl.read(n)
            elif n not in charts and n.endswith(".xml") and (b"normAutofit" in data or b"spAutoFit" in data):
                data = re.sub(rb'<([\w.-]+:)?(normAutofit|spAutoFit)\b[^>]*(?:/>|>\s*</(?:[\w.-]+:)?\2>)',
                              rb'<\1noAutofit/>', data)
                ET.fromstring(data)
            if authored and not prior and n.startswith("ppt/embeddings/") and n.endswith(".xlsx"):
                data = _new_workbook(data)
            _pack(out,n,data)
        for n in sorted(known.keys() - set(raw.namelist())):
            _pack(out,n,tpl.read(n))


def resolve_in(folder, name):
    p = (folder/name).resolve()
    if folder.resolve() not in p.parents:
        raise ValueError("路径越界")
    return p


def infer_plan(case,task,inbox):
    """Select roles only when the work order, original filenames or single-source edit are unambiguous."""
    inbox = Path(inbox)
    decks = [p.relative_to(inbox).as_posix() for p in sorted(inbox.rglob("*"))
             if p.is_file() and not p.is_symlink() and p.suffix.casefold() in (".pptx",".potx") and not p.name.startswith("~$")]
    if not decks:
        raise ValueError("缺少用于换版或整理的 PPTX 原稿和模板")
    meta = dict(case)
    for name in ("materials","presentation","requirements","inputs"):
        if isinstance(case.get(name),dict):
            meta.update(case[name])
    def pick(keys,pattern,exclude=None):
        requested = next((m[k].removeprefix("/input/") for m in (case,meta) for k in keys if isinstance(m.get(k),str)),None)
        if requested is not None:
            if requested not in decks:
                raise ValueError("指定的 PPTX 不存在 "+requested)
            return requested
        mentioned = [s for s in decks if re.search(r"(?:"+pattern+r")[\s:：为是=「“'\"《]*"+
                     re.escape(Path(s).name),task,re.I) or re.search(re.escape(Path(s).name)+
                     r"[\s」”'\"》]*(?:作为|为|作|is the )(?:"+pattern+r")",task,re.I)]
        named = [s for s in decks if s!=exclude and re.search(pattern,Path(s).stem,re.I)]
        templates = [s for s in decks if s.lower().endswith(".potx")] if keys[0]=="canvas" else []
        options = mentioned or templates or named
        if len(options)>1:
            raise ValueError("多个候选，请在 case 中指定 "+keys[0])
        return options[0] if options else None
    target = pick(("canvas","template","template_path","template_file","target_template","target_template_path"),
                  r"template|target|master|theme|模板|母版|目标稿|版式|主题")
    prior = pick(("prior","source","source_path","starting_deck","starting_pptx","source_pptx","source_deck","original"),
                 r"source|starting|draft|old|original|原稿|旧稿|起始稿|待改稿",target)
    if not prior and not meta.get("sheets") and isinstance(meta.get("slides"),list) and meta["slides"]:
        meta["sheets"] = meta["slides"]
    sounding = meta.get("sounding") or meta.get("paper")
    articles = [p.relative_to(inbox).as_posix() for p in sorted(inbox.rglob("*")) if p.suffix.lower()==".pdf"]
    if len(decks)==1 and (sounding or (articles and not meta.get("sheets"))):
        if not sounding:
            if len(articles)!=1:
                raise ValueError("请在 sounding 中指定论文")
            sounding = articles[0]
        sounding = sounding.removeprefix("/input/")
        atlas.source_path(inbox,sounding)
        meta["sounding"] = sounding
    if len(decks)==1 and not meta.get("sounding"):
        if not target and re.search(r"更换模板|迁移到|套用模板|迁移至|换版到|migrate to|use the supplied template",task,re.I):
            raise ValueError("仅有起始稿，缺少目标模板 PPTX")
        if target and not prior and not meta.get("sheets") and re.search(r"旧稿|原稿|起始稿|starting deck|source deck",task,re.I):
            raise ValueError("有目标模板但缺少指定旧稿 PPTX")
        target,prior = decks[0],None
    elif len(decks)==1:
        target,prior = decks[0],None
    elif len(decks)==2 and bool(target)!=bool(prior):
        other = next(k for k in decks if k!=(target or prior))
        if not target and re.search(r"source|draft|原稿|旧稿",Path(other).stem,re.I):
            raise ValueError("缺少明确的目标模板，请指定 canvas")
        target,prior = (target,other) if target else (other,prior)
    if not target or (not prior and len(decks)>1) or target==prior:
        raise ValueError("无法区分目标模板与旧稿，请在 case 中分别指明 canvas 和 prior")
    spec = {"canvas":target}
    if prior:
        spec.update(prior=prior,migration="all_pages")
    elif isinstance(meta.get("sheets"),list) and meta["sheets"]:
        spec["sheets"] = meta["sheets"]
    if prior:
        if meta.get("cloud_log"):
            spec["cloud_log"] = meta["cloud_log"]
    elif meta.get("sounding"):
        spec["sounding"] = meta["sounding"].removeprefix("/input/")
        spec["radiosonde"] = meta.get("radiosonde") or atlas.infer_schedule(inbox/spec["sounding"],case)
    elif not spec.get("sheets"):
        spec["migration"] = "all_pages"
    original = gate.archive_review(inbox/(prior or target))
    if prior:
        spec["slide_count"] = len(original["pages"])
        spec["retain"] = ["text","notes","tables","charts","workbooks","media"]
    if not spec.get("sheets") and not spec.get("sounding") and not original["pages"]:
        raise ValueError("空模板没有可迁移页面，请提供含内容的旧稿或明确 sheets")
    spec["face"] = meta.get("face") or "Noto Sans CJK SC"
    if meta.get("strict_autofit"):
        spec["strict_autofit"] = True
    spec["bind"] = {k:"product" for k in contract(case)[0]
                    if k in {"deck_path","pptx","pptx_path","presentation","presentation_path","deck"}}
    spec["bind"].update(meta.get("bind") or {})
    spec.update(resolve_output_targets(case,inbox.parent/"output",{"product":meta.get("product") or "fitted.pptx"}))
    return spec


def _adjust_object(prs, slide, obj, cell, issues):
    """只修改实测命中的对象或单元格。返回人可读的调节项目。"""
    kinds = {d["kind"] for d in issues}
    actions = []
    target = obj.table.cell(*cell) if cell is not None else obj
    frame = target.text_frame if cell is not None or obj.has_text_frame else None
    if "contrast" in kinds:
        sample = min((d for d in issues if d["kind"]=="contrast"),key=lambda d:d["contrast"])
        bg = sample["background"]
        ink = max(("FFFFFF","000000"),key=lambda c:gate.ratio(c,bg))
        if obj.has_chart:
            atlas.style_chart(obj,"FFFFFF",gate.canvas(slide)[1])
            actions.append("图表底衬与轴标")
        elif frame is not None:
            # 固化实测下垫色，避免同一行的不同字再次跨过亮带。
            target.fill.background()
            target.fill.solid()
            target.fill.fore_color.rgb = RGBColor.from_string(bg)
            for p in frame.paragraphs:
                for r in p.runs:
                    r.font.fill.background()
                    r.font.color.rgb = RGBColor.from_string(ink)
            for fill in obj._element.xpath(".//a:fld[@type='slidenum']/a:rPr/a:solidFill/a:srgbClr"):
                fill.set("val",ink)
            actions.append("局部底衬与字色")
    if "hierarchy" in kinds and frame is not None:
        body = max(d.get("body_size",0) for d in issues)
        cover = slide.slide_layout._element.get("type")=="title"
        size = min(54 if cover else 36,max(36 if cover else 28,body+4))
        for p in frame.paragraphs:
            for r in p.runs:
                r.font.size = Pt(size)
        fit_title(obj)
        actions.append("标题层级")
    if kinds & {"overlap","edge","decoration"} and obj in slide.shapes:
        # 不平移邻居。只在页面内试放缺陷框，遇到阻挡时由字号收敛兜底。
        width,height = prs.slide_width,prs.slide_height
        x,y,w,h = gate.bounds(obj)
        obstacles = gate.ornaments(slide.slide_layout,width,height)
        obstacles += [gate.bounds(s) for s in slide.shapes if s!=obj and
                      (s.has_chart or s.has_table or (s.has_text_frame and s.text.strip()))]
        pad = Pt(4)
        xs = {max(pad,min(x,width-w-pad))}
        ys = {max(pad,min(y,height-h-pad))}
        for a,b,u,v in obstacles:
            xs.update((a-w-pad,a+u+pad))
            ys.update((b-h-pad,b+v+pad))
        choices = [(i,j) for i in xs for j in ys if i>=0 and j>=0 and i+w<=width and j+h<=height
                   and not any(gate.crosses((i,j,w,h),area) for area in obstacles)]
        if choices:
            i,j = min(choices,key=lambda v:((v[0]-x)**2+(v[1]-y)**2,v))
            if (i,j)!=(x,y):
                obj.left,obj.top = round(i),round(j)
                actions.append("平移避让")
    if frame is not None and ("overflow" in kinds or (kinds & {"overlap","edge"} and "平移避让" not in actions)):
        for p in frame.paragraphs:
            for r in p.runs:
                size = r.font.size or p.font.size
                if size and size>Pt(14):
                    r.font.size = max(Pt(14),size-Pt(1))
                    if "字号收敛" not in actions:
                        actions.append("字号收敛")
    return actions


def _trial_parts(prs, pages, locks):
    parts,changes = {},{}
    for row in pages:
        n = row["page"]
        if not row["defects"] or n in locks:
            continue
        slide = prs.slides[n-1]
        objects = {s.shape_id:s for s in gate.leaves(slide.shapes)}
        grouped = {}
        for d in row["defects"]:
            if d["shape_id"] in objects:
                grouped.setdefault((d["shape_id"],tuple(d["cell"] or ())),[]).append(d)
        for (idx,cell),issues in grouped.items():
            obj = objects[idx]
            actions = _adjust_object(prs,slide,obj,cell or None,issues)
            if actions:
                changes.setdefault(n,[]).append(dict(shape_id=idx,cell=list(cell) or None,actions=actions))
                if obj.has_chart and "图表底衬与轴标" in actions:
                    part = obj.chart.part
                    parts[str(part.partname).lstrip("/")] = part.blob
        if n in changes:
            parts[str(slide.part.partname).lstrip("/")] = slide.part.blob
    return parts,changes


def _check_trial(before, after, entry):
    """对每个目标页和每个旁页分别判定，不能用整册净改进掩盖局部退化。"""
    rows = getattr(after,"pages",[])
    if len(rows)!=len(before.pages) or any(a["page"]!=b["page"] for a,b in zip(before.pages,rows)):
        raise ValueError("试渲染缺失逐页证据或页序不符")
    if len(after)!=sum(len(p["defects"]) for p in rows):
        raise ValueError("试渲染存在未归属的异常")
    entry["after"] = {p["page"]:len(p["defects"]) for p in rows}
    entry["after_min_contrast"] = _minimum(rows)
    for a,b in zip(before.pages,rows):
        n = a["page"]
        if not a.get("pixels_sha256") or not b.get("pixels_sha256"):
            raise ValueError(f"第{n}页缺少像素摘要")
        if n not in entry["changes"]:
            if a["pixels_sha256"]!=b["pixels_sha256"]:
                entry["pixel_drift"].append(n)
    if entry["pixel_drift"]:
        raise ValueError("未动页像素变化 " + "、".join(map(str,entry["pixel_drift"])))
    for a,b in zip(before.pages,rows):
        n = a["page"]
        if n in entry["changes"] and len(b["defects"])>=len(a["defects"]):
            raise ValueError(f"第{n}页缺陷未严格减少")
        def signatures(row):
            return {(d["kind"],d["shape_id"],tuple(d["cell"] or ())) for d in row["defects"]}
        if signatures(b)-signatures(a) or len(b["defects"])>len(a["defects"]):
            raise ValueError(f"第{n}页出现新缺陷")


def _minimum(rows):
    return min((r["render_min_contrast"] for r in rows if r.get("render_min_contrast") is not None),default=None)


def refine(deck, work, skin, prior, tag, problems, *, locks=(), ledger=None):
    """每轮从最后通过的版本出发。候选通过逐页门槛前不接触成稿、PDF 和预览。"""
    if not isinstance(problems,gate.Projection):
        return _legacy_overflow(deck,work,skin,prior,tag,problems)
    if not problems.pages:
        return problems,"无逐页实投数据，未试调"
    if not problems:
        return problems,"实投通过，未试调"
    if ledger is None:
        ledger = []
    stable = problems
    for step in (1,2):
        if not stable:
            break
        entry = dict(round=step,before={r["page"]:len(r["defects"]) for r in stable.pages},
                     before_min_contrast=_minimum(stable.pages),after=None,after_min_contrast=None,
                     changes={},pixel_drift=[],accepted=False,zero_regression=False)
        with air_space() as scratch:
            candidate = scratch/"trial.pptx"
            try:
                parts,changes = _trial_parts(Presentation(deck),stable.pages,locks)
                if not changes:
                    return stable,"剩余缺陷位于冻结页或无法安全定位，保留原字节"
                entry["changes"] = changes
                with ZipFile(deck) as base, ZipFile(candidate,"w",ZIP_DEFLATED) as dest:
                    for item in base.infolist():
                        dest.writestr(item,parts.get(item.filename,base.read(item)))
                errors = gate.inspect_file(skin,candidate,tag,prior)
                if errors:
                    raise ValueError("、".join(errors))
                trial = gate.physical(candidate,scratch)
                _check_trial(stable,trial,entry)
                # 先完整验证可见文本，缺页、缺字或无实投文件的候选一律不安装。
                pdf = scratch/"projection.pdf"
                if not pdf.is_file():
                    raise ValueError("试渲染缺少 PDF")
                with ZipFile(deck) as z:
                    trace = [atlas.trace(s,z) for s in Presentation(deck).slides]
                errors = gate.visible_text(pdf,trace)
                if errors:
                    raise ValueError("、".join(errors))
                _accept_trial(candidate,deck,scratch,work)
                entry.update(accepted=True,zero_regression=True,reason="逐页复核通过")
                ledger.append(entry)
                stable = trial
            except Exception as exc:
                entry["reason"] = str(exc) or type(exc).__name__
                ledger.append(entry)
                return stable,f"第 {step} 轮回滚，保留上一版原字节。"+entry["reason"]
    return stable,f"已通过 {len(ledger)} 轮实投修复，剩余 {len(stable)} 项"


def _accept_trial(candidate,deck,scratch,work):
    # 文件系统可能跨卷。先备份投影，最后才提交成稿，异常时逐件复原。
    with air_space() as backup:
        written = []
        try:
            for src in [scratch/"projection.pdf",*scratch.glob("screen-*.png"),candidate]:
                dest = deck if src==candidate else work/src.name
                old = backup/src.name
                if dest.is_file():
                    shutil.copyfile(dest,old)
                written.append((dest,old))
                shutil.copyfile(src,dest)
        except OSError:
            for dest,old in reversed(written):
                if old.exists():
                    shutil.copyfile(old,dest)
                else:
                    dest.unlink(missing_ok=True)
            raise


def _legacy_overflow(deck, work, skin, prior, tag, problems):
    """兼容仅提供旧式纯文本缺陷清单的调用方。实投必须走逐页证据分支。"""
    selected = {}
    for issue in problems:
        found = re.fullmatch(r"第(\d+)页 (.+) 溢框或文字未渲染",issue)
        if found:
            selected.setdefault(int(found[1]),set()).add(found[2])
    if not selected:
        return problems,"未试调"
    with air_space() as tmp:
        scratch = Path(tmp)
        candidate = scratch/"trial.pptx"
        previous = None
        for step in range(1,5):
            proposal = Presentation(deck)
            changes = []
            for i,names in selected.items():
                for obj in proposal.slides[i-1].shapes:
                    if obj.name not in names or not obj.has_text_frame:
                        continue
                    floor = Pt(14)
                    for paragraph in obj.text_frame.paragraphs:
                        for run in paragraph.runs:
                            size = run.font.size or paragraph.font.size
                            if size and size>floor:
                                run.font.size = max(floor,size-Pt(step))
                                changes.append(run.font.size)
            if not changes or changes==previous:
                break
            previous = changes
            try:
                parts = {str(proposal.slides[i-1].part.partname).lstrip("/"):proposal.slides[i-1].part.blob
                         for i in selected}
                with ZipFile(deck) as base, ZipFile(candidate,"w",ZIP_DEFLATED) as target:
                    for part in base.infolist():
                        target.writestr(part,parts.get(part.filename,base.read(part)))
                if gate.inspect_file(skin,candidate,tag,prior):
                    break
                faults = gate.physical(candidate,scratch)
                if isinstance(faults,gate.Projection):
                    return problems,"缺少初始逐页像素证据，保留原字节"
                if any(f not in problems for f in faults) or len(faults)>len(problems):
                    break
                if len(faults)<len(problems) and not any("溢框" in f for f in faults):
                    for file in [scratch/"projection.pdf",*scratch.glob("screen-*.png")]:
                        if file.is_file():
                            shutil.copyfile(file,work/file.name)
                    deck.write_bytes(candidate.read_bytes())
                    return faults,f"第 {step} 步消除溢框"
            except (RuntimeError,ValueError,OSError,subprocess.SubprocessError) as exc:
                return problems,"试渲染失败，保留原字节 "+str(exc)
    return problems+["仍有溢框，请精简对应文字"],"保留原字节，请精简文字"


def evidence(out,case,data,skin,deck,started):
    names = resolve_output_targets(case,out,{"evidence":"stratus_profile.json","report":"windward_review.md",
                                             "audit":"cloud_layers.csv","evidence_map":"evidence_map.json",
                                             "speaker_notes":"speaker_notes.md"})
    for key,content in (("speaker_notes",atlas.speaker_book(data["sounding_trace"])),
                        ("evidence_map",json.dumps(data["sounding_trace"],ensure_ascii=False,indent=2)+"\n")):
        target = resolve_in(out,names[key])
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(content.encode())
        data[key] = names[key]
    audit,report,table = (resolve_in(out,names[k]) for k in ("evidence","report","audit"))
    for name in (audit,report,table):
        name.parent.mkdir(parents=True,exist_ok=True)
    prs = Presentation(deck)
    for rec,slide,binding in zip(data["surfaces"],prs.slides,data["sounding_trace"]):
        ratios,errors = [],[]
        base,colors = gate.canvas(slide)
        for s,bg in gate.layers(slide.shapes,base,colors):
            if s._element.tag==qn("p:pic"):
                errors.append(abs(s.width/s.height/gate.aspect(s)-1))
            for run,paper in gate.strokes(s,bg,colors):
                ink = gate.pigment(run._r.find(".//"+qn("a:solidFill")),colors,None)
                if ink:
                    ratios.append(gate.ratio(ink,paper))
        rec.update(min_contrast=min(ratios,default=None),max_image_error=max(errors,default=None),
                   slide_sha256=binding["skyprint"])
    data.update(stratus_profile=names["evidence"],windward_review=names["report"],cloud_layers=names["audit"])
    sealed = gate.sealed(skin)
    snapshot = dict(template_parts=sealed,template_match=sealed==gate.sealed(deck),
                    deck_sha256=hashlib.sha256(deck.read_bytes()).hexdigest(),autofit=gate.forbidden(deck),
                    pages=data["surfaces"],sounding_trace=data["sounding_trace"],trial=data["trial"],uncertainty=data["uncertainty"])
    pages = data["surfaces"]
    counts = ("low_contrast_spans","low_contrast_cells","overlapping_lines","edge_overflow","inherited_warning_count")
    rendered = all(r.get("pixels_sha256") for r in pages) and bool(pages)
    for rec in pages:
        for key in (*counts,"render_min_contrast","pixels_sha256"):
            rec.setdefault(key,None)
        rec.setdefault("inherited_render_warnings",[])
    data.update({key:sum(r[key] for r in pages) if rendered else None for key in counts})
    data.update(render_min_contrast=_minimum(pages),elapsed_seconds=round(monotonic()-started,3))
    summary = {key:data[key] for key in (*counts,"render_min_contrast","zero_regression","elapsed_seconds","repair_rounds")}
    snapshot.update(summary,warnings=data["warnings"],
                    inherited_render_warnings=[s for r in pages for s in r["inherited_render_warnings"]])
    audit.write_bytes((json.dumps(snapshot,ensure_ascii=False,indent=2)+"\n").encode())
    buf = io.StringIO()
    csv_out = csv.writer(buf,lineterminator="\n")
    csv_out.writerow(["page","canvas_scale","moved_objects","removed_empty","minimum_wcag_ratio","image_ratio_error","xml_sha256","pixels_sha256","render_min_contrast",*counts])
    lines = ["# 模板迁移核验","",f"成稿共 {len(prs.slides)} 页。复查了 {len(sealed)} 个受保护的模板部件，"
             +("字节一致。" if snapshot["template_match"] else "存在字节漂移。"),"",
             "|页码|几何比例|局部避让对象|清理空框|最低正文对比度|最大图片比例误差|","|---:|---:|---:|---:|---:|---:|"]
    for rec in data["surfaces"]:
        n,scale,moved,count = rec["page"],rec["transform"][0],len(rec["offsets"]),rec["removed_empty"]
        contrast,error = rec["min_contrast"],rec["max_image_error"]
        csv_out.writerow([n,scale,moved,count,contrast,error,rec["slide_sha256"],rec["pixels_sha256"],rec["render_min_contrast"],*(rec[k] for k in counts)])
        value = "无正文" if contrast is None else f"{contrast:.2f}"
        img = "无图片" if error is None else f"{error:.3%}"
        lines.append(f"|{n}|{scale:.3f}|{moved}|{count}|{value}|{img}|")
    lines.extend(["","## 来源与改动","","|页码|来源|改动|","|---:|---|---|"])
    for row in data["sounding_trace"]:
        old,new = row.get("core_sample",[]),row["air_text"]
        source = "论文物理页 "+str(row["pressure_level"]) if "pressure_level" in row else "原稿同页" if "advection" in row else "逐页文案"
        change = row.get("airframe","")
        if isinstance(old,list):
            def inline(text):
                return text.replace("|","\\|").replace("\n"," ")
            change = "、".join(inline(a)+" → "+inline(b) for a,b in zip(old,new) if a!=b)
            change = change or ("文字保留" if old else "按文案填入")
        lines.append(f"|{row['level']}|{source}|{change}|")
    def measured(value):
        if value is None:
            return "未测"
        if isinstance(value,bool):
            return "通过" if value else "未通过，已回滚"
        return f"{value:.3f}" if isinstance(value,float) else str(value)
    lines.extend(["","## 实投复核","",data["trial"]+"。",
                  "实投按 180 DPI 读取 RGB 字芯与同位置底色，WCAG 门槛为 4.5∶1。独立的母版与版式装饰另列提醒。",
                  "耗时从读取任务至生成复核记录，未计最终文件发布。","",
                  "|指标|实测值|","|---|---:|"])
    for key,caption in (("render_min_contrast","最低实投对比度"),("low_contrast_spans","低对比文字片段"),
                        ("low_contrast_cells","低对比表元"),("overlapping_lines","交叠行"),
                        ("edge_overflow","越界行"),("inherited_warning_count","模板装饰提醒"),
                        ("zero_regression","未动页像素与修复验收"),("elapsed_seconds","耗时（秒）")):
        lines.append(f"|{caption} {key}|{measured(summary[key])}|")
    lines.extend(["","### 逐轮修复记录","","|轮次|目标页|缺陷数（整册）|最低对比度|未动页像素变化|结论|",
                  "|---:|---|---:|---:|---|---|"])
    for entry in summary["repair_rounds"]:
        before = sum(entry["before"].values())
        after = sum(entry["after"].values()) if entry["after"] is not None else None
        pages_changed = "、".join(map(str,entry["changes"]))
        drift = "、".join(map(str,entry["pixel_drift"])) or ("无" if entry["after"] else "未测")
        action = "采纳" if entry["accepted"] else "回滚"
        reason = entry["reason"].replace("|","\\|").replace("\n"," ")
        lines.append(f"|{entry['round']}|{pages_changed}|{before} → {measured(after)}|"
                     f"{measured(entry['before_min_contrast'])} → {measured(entry['after_min_contrast'])}|"
                     f"{drift}|{action}，{reason}|")
    if not summary["repair_rounds"]:
        lines.append("|—|—|—|—|—|未试调|")
    lines.extend(["","### 未决项与提醒",""])
    lines.extend(["- "+s for s in data["uncertainty"]+data.get("warnings",[])] or ["未发现未决的模板、几何或投影问题。"])
    table.write_bytes(buf.getvalue().encode())
    report.write_bytes(("\n".join(lines)+"\n").encode())


@publish_guard
def execute(job, inp, work, out):
    if any(inp.resolve() in (d.resolve(), *d.resolve().parents) for d in (out, work)):
        raise ValueError("输入目录只读")
    started = monotonic()
    case,_,warnings = input_context(inp)
    keys,files = contract(case)
    keys -= {"all_present","delivery_audit"}
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    data = dict.fromkeys(keys)
    data.update(case_id=case["case_id"], status="partial", warnings=warnings, uncertainty=["尚未完成版式核验"])
    def publish():
        (out/"result.json").write_bytes((json.dumps(data, ensure_ascii=False, indent=2)+"\n").encode())
    publish()
    try:
        resources = inp/"environment/resources.yaml"
        if resources.is_file():
            read_text(resources)
        spec = load_json(job)
        if not spec.get("prior") and spec.get("slides") and not spec.get("sheets"):
            spec["sheets"] = spec["slides"]
        skin = resolve_in(inp, spec["canvas"])
        prior = resolve_in(inp, spec["prior"]) if spec.get("prior") else None
        data["source_files"] = [p.relative_to(inp.resolve()).as_posix() for p in (skin,prior) if p]
        for row in spec.get("sheets") or spec.get("radiosonde") or []:
            if row.get("image") and row["image"] not in data["source_files"]:
                data["source_files"].append(row["image"])
        if prior:
            (work/"original.pptx").write_bytes(prior.read_bytes())
        if Presentation is None:
            data["surfaces"] = gate.archive_review(prior or skin)["pages"]
            data["template_xml"] = gate.sealed(skin)
            data["uncertainty"] = ["缺少 python-pptx，已回读原页、数值与模板指纹，尚未换版"]
            publish()
            return 2
        name = resolve_output_targets(case,out,{"product":spec.get("product","fitted.pptx")})["product"]
        deck = resolve_in(out, name)
        if deck.suffix.lower() != ".pptx":
            raise ValueError("成稿需为 pptx")
        deck.parent.mkdir(parents=True, exist_ok=True)
        prs = gate.open_template(skin)
        paper = resolve_in(inp,spec["sounding"]) if spec.get("sounding") else None
        if spec.get("cloud_log") and not prior:
            raise ValueError("逐页修订需指定 prior 原稿")
        if paper and (prior or spec.get("sheets")):
            raise ValueError("论文与旧稿模式不能混用")
        locks = [r["pressure_level"] for r in spec.get("cloud_log",[]) if r.get("advection")=="ice_core"]
        if paper:
            data["source_files"].append(spec["sounding"])
            texts = atlas.pages(paper)
            (work/"pressure_levels.json").write_bytes((json.dumps(texts,ensure_ascii=False,indent=2)+"\n").encode())
            size = atlas.author(prs,paper,spec.get("radiosonde"),warnings,inp)
        else:
            size = install(prs,prior,spec.get("sheets"),spec,inp=inp,warnings=warnings)
        data["surfaces"] = layout(prs,size,spec.get("face","Noto Sans CJK SC"),data["case_id"],locks,warnings=warnings)
        freeze(prs,skin,deck,prior,locks,authored=bool(paper or spec.get("sheets")))
        data.update(product=name, uncertainty=gate.inspect_file(skin,deck,data["case_id"],prior,data["warnings"],spec.get("strict_autofit",False)))
        publish()
        data["sounding_trace"] = atlas.compare(spec,inp,deck)
        data.update(trial="结构检查未通过，未试调",repair_rounds=[],zero_regression=None)
        if not data["uncertainty"]:
            with air_space() as staging,gate.office_session(staging):
                problems = gate.physical(deck,staging)
                remaining,data["trial"] = refine(deck,staging,skin,prior,data["case_id"],problems,
                                                  locks=locks,ledger=data["repair_rounds"])
                rows = getattr(remaining,"pages",[])
                if rows:
                    data["zero_regression"] = all(r["zero_regression"] for r in data["repair_rounds"])
                    for record,measurements in zip(data["surfaces"],rows):
                        record.update(measurements)
                if any(entry["accepted"] for entry in data["repair_rounds"]):
                    data["sounding_trace"] = atlas.compare(spec,inp,deck)
                projection = staging/"projection.pdf"
                data["uncertainty"] = gate.projection_faults(remaining,projection,data["sounding_trace"],warnings)
                if projection.is_file():
                    for item in [projection,*staging.glob("screen-*.png")]:
                        shutil.copyfile(item,work/item.name)
                    data["warnings"].extend(publish_previews(projection,out,case))
                elif any(f.lower().endswith(".pdf") for f in files):
                    data["uncertainty"].append("合同必交 PDF 本轮未生成")
        data["reproduce"] = write_reproduction(out,"layout_compass.py",job,inp,work_arg=True,filename="reproduce.py")
        data["drift_reflight"] = data["reproduce"]
        if "drift_reflight.py" in files:
            data["drift_reflight"] = write_reproduction(out,"layout_compass.py",job,inp,work_arg=True,filename="drift_reflight.py")
        evidence(out,case,data,skin,deck,started)
        for alias,key in spec.get("bind",{}).items():
            if alias in ("case_id","status","uncertainty") or key not in ("product","surfaces","evidence_map","speaker_notes","reproduce"):
                raise ValueError("合同映射无效 "+alias)
            data[alias] = data[key]
        if "adapt_report" in keys:
            data["adapt_report"] = data["stratus_profile"]
        for n in files:
            if not resolve_in(out,n.removeprefix("/app/output/")).is_file():
                data["uncertainty"].append("缺件 "+n)
        if not data["uncertainty"]:
            data["status"] = "completed"
    except Exception as exc:
        data["uncertainty"] = [str(exc)]
    publish()
    return 0 if data["status"] == "completed" else 2


if __name__ == "__main__":
    if __package__:
        from .flight_io import entry_tools
    else:
        from flight_io import entry_tools
    entry_tools(infer_plan)
    if auto_requested():
        sys.exit(auto_run(execute,"fit.json",infer_plan))
    parser = argparse.ArgumentParser(description="模板继承、旧稿迁移与版面复核，自动模式 --auto --input 目录 --work 目录 --output 目录")
    for key, default in (("job","/app/work/fit.json"), ("inp","/input"), ("work","/app/work"), ("out","/app/output")):
        parser.add_argument(key, nargs="?", type=Path, default=Path(default))
    sys.exit(run_cli(execute,**vars(parser.parse_args())))
