import sys; sys.dont_write_bytecode = True
import argparse, csv, hashlib, io, json, re, shutil, subprocess, unicodedata
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from xml.etree import ElementTree as ET
if __package__:
    from . import frame_bailiff as gate, sounding_atlas as atlas
    from .flight_io import air_space, read_text, load_json, contract, publish_guard, run_cli, auto_requested, auto_run, resolve_output_targets, write_reproduction, publish_previews
else:
    import frame_bailiff as gate, sounding_atlas as atlas
    from flight_io import air_space, read_text, load_json, contract, publish_guard, run_cli, auto_requested, auto_run, resolve_output_targets, write_reproduction, publish_previews

try:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx.opc.packuri import PackURI
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Pt
    from pptx.enum.text import MSO_ANCHOR
except ImportError:
    Presentation = None


def field(layout, width, height):
    free = [(0, 0, width, height)]
    margin = int(min(width, height)*.012)
    for z in gate.ornaments(layout, width, height):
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
            raise ValueError("禁区外无可用矩形")
    x, y, w, h = free[0]
    return x+margin, y+margin, w-2*margin, h-2*margin


def select_surface(prs, kind):
    layouts = [l for master in prs.slide_masters for l in master.slide_layouts]
    def score(l):
        roles = {s.get("type", "obj") for s in l._element.xpath(".//p:ph")}
        return (l._element.get("type") == kind, bool(roles & {"title", "ctrTitle"}), "obj" in roles)
    return max(layouts, key=score)


add_chart = atlas.add_chart


def install(prs, old, pages, spec=None):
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
            previous = slide.slide_layout
            kind = previous._element.get("type","obj")
            body = any(s.has_table or s.has_chart for s in gate.leaves(slide.shapes))
            cover = i==0 and not body and (kind in ("title","blank","titleOnly") or
                      len([s for s in slide.shapes if s.has_text_frame and s.text.strip()])<=1)
            target = select_surface(prs,"title" if cover else kind if kind in ("twoObj","twoTxTwoObj") else "obj")
            for s in slide.shapes:
                if s.is_placeholder and not gate.vacant(s):
                    s.left, s.top, s.width, s.height = gate.bounds(s)
            instructions = atlas.claims(spec or {},i+1)
            atlas.rebind(slide,target,instructions)
            if instructions.get("wind_slots"):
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
        slide = prs.slides.add_slide(select_surface(prs, "obj" if i or chart is not None else "title"))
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
            if chart is not None:
                x,y,u,v = (.07,.08,.86,.14) if title else (.07,.29,.28,.5)
                ph.left,ph.top,ph.width,ph.height = round(w*x),round(h*y),round(w*u),round(h*v)
            ph.text = str(value)
            for paragraph in ph.text_frame.paragraphs:
                for run in paragraph.runs:
                    run.font.size = Pt(28 if title else 19)
            if title:
                fit_title(ph)
        if chart is not None:
            left = .39 if row.get("text") else .07
            add_chart(slide,chart,(round(w*left),round(.27*h),round(w*(.93-left)),round(.57*h)))
        if row.get("speech"):
            slide.notes_slide.notes_text_frame.text = row["speech"]
    return prs.slide_width, prs.slide_height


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
                    advance = size*(1 if unicodedata.east_asian_width(char) in ("F","W") else .3 if char.isspace() else .56)
                    if line and line+advance>width:
                        total += high*1.16
                        line,high = 0,0
                    line += advance
                    high = max(high,size)
            total += high*1.16
        return total<=height
    if not fits(float("inf")):
        limit = next((n for n in range(28,14,-1) if fits(n)),14)
        for para in frame.paragraphs:
            for run in para.runs:
                run.font.size = min(run.font.size or para.font.size or Pt(28),Pt(limit))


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


def layout(prs, size, face, tag, locks=()):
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
        boxes = [[b for _,b in gate.positioned([s])] for s in slide.shapes]
        scale,dx,dy,moves = distribute(boxes,zones,sw,sh,w,h,(x,y,u,v))
        base, colors = gate.canvas(slide)
        record.append({"paper":base,"layout":slide.slide_layout.name,"layout_type":slide.slide_layout._element.get("type","obj"), "area":[x,y,u,v], "avoid":zones,"transform":[scale,dx,dy],
                       "from":[sw,sh],"to":[w,h],"page":i+1,"removed_empty":len(ghosts),
                       "offsets":[{"shape":s.shape_id,"dx":round(mx),"dy":round(my)}
                                  for s,(mx,my) in zip(slide.shapes,moves) if mx or my]})
        for obj,(mx,my) in zip(slide.shapes,moves):
            a, b, cw, ch = gate.bounds(obj)
            obj.left, obj.top = round(dx+mx+a*scale), round(dy+my+b*scale)
            obj.width, obj.height = round(cw*scale), round(ch*scale)
            if obj.has_text_frame and obj.text.strip() and (obj==slide.shapes.title or obj.name=="tropopause"):
                fit_title(obj)
            if obj.has_table:
                for row in obj.table.rows:
                    row.height = round(row.height*scale)
                for col in obj.table.columns:
                    col.width = round(col.width*scale)
        for s,substrate in gate.layers(slide.shapes,base,colors):
            if s.has_chart and i+1 not in locks:
                atlas.low_axis(s.chart)
                for font, bg in gate.chart_fonts(s, substrate, colors):
                    ink = max(("FFFFFF","000000"), key=lambda c:gate.ratio(c,bg))
                    font.color.rgb = RGBColor.from_string(ink)
            if s.has_table:
                for cell in s.table.iter_cells():
                    if cell.fill.type is None:
                        cell.fill.background()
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


def freeze(prs, skin, deck, prior=None, locks=()):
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
        for n in raw.namelist():
            data = charts.get(n,raw.read(n))
            if n.startswith(gate.LOCK) and n.endswith((".xml", ".rels")):
                if n in tpl.namelist():
                    data = tpl.read(n)
            elif n.endswith(".xml") and (b"normAutofit" in data or b"spAutoFit" in data):
                data = re.sub(rb'<([\w.-]+:)?(normAutofit|spAutoFit)\b[^>]*(?:/>|>\s*</(?:[\w.-]+:)?\2>)',
                              rb'<\1noAutofit/>', data)
                ET.fromstring(data)
            out.writestr(n, data)
        for n in sorted(known.keys() - set(raw.namelist())):
            out.writestr(n, tpl.read(n))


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


def refine(deck, work, skin, prior, tag, problems):
    """Start each trial from the frozen original. Retain pristine bytes unless all overflow clears."""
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


def evidence(out,case,data,skin,deck):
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
    audit.write_bytes((json.dumps(snapshot,ensure_ascii=False,indent=2)+"\n").encode())
    buf = io.StringIO()
    csv_out = csv.writer(buf,lineterminator="\n")
    csv_out.writerow(["page","canvas_scale","moved_objects","removed_empty","minimum_wcag_ratio","image_ratio_error","xml_sha256"])
    lines = ["# 模板迁移核验","",f"成稿共 {len(prs.slides)} 页。复查了 {len(sealed)} 个受保护的模板部件，"
             +("字节一致。" if snapshot["template_match"] else "存在字节漂移。"),"",
             "|页码|几何比例|局部避让对象|清理空框|最低正文对比度|最大图片比例误差|","|---:|---:|---:|---:|---:|---:|"]
    for rec in data["surfaces"]:
        n,scale,moved,count = rec["page"],rec["transform"][0],len(rec["offsets"]),rec["removed_empty"]
        contrast,error = rec["min_contrast"],rec["max_image_error"]
        csv_out.writerow([n,scale,moved,count,contrast,error,rec["slide_sha256"]])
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
    lines.extend(["","## 实投复核","",data["trial"]+"。",
                  "对比度按文字下方的实色或透明合成背景计算。图表轴标单独检查。图片比例以裁切后的可见区域为准。",""])
    lines.extend(["- "+s for s in data["uncertainty"]+data.get("warnings",[])] or ["未发现未决的模板、几何或投影问题。"])
    table.write_bytes(buf.getvalue().encode())
    report.write_bytes(("\n".join(lines)+"\n").encode())


@publish_guard
def execute(job, inp, work, out):
    if any(inp.resolve() in (d.resolve(), *d.resolve().parents) for d in (out, work)):
        raise ValueError("输入目录只读")
    case = load_json(inp/"case.json")
    keys,files = contract(case)
    keys -= {"all_present","delivery_audit"}
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    data = dict.fromkeys(keys)
    data.update(case_id=case["case_id"], status="partial", uncertainty=["尚未完成版式核验"])
    def publish():
        (out/"result.json").write_bytes((json.dumps(data, ensure_ascii=False, indent=2)+"\n").encode())
    publish()
    try:
        for n in ("task.md", "environment/resources.yaml"):
            if (inp/n).is_file():
                read_text(inp/n)
        spec = load_json(job)
        if not spec.get("prior") and spec.get("slides") and not spec.get("sheets"):
            spec["sheets"] = spec["slides"]
        data["warnings"] = []
        skin = resolve_in(inp, spec["canvas"])
        prior = resolve_in(inp, spec["prior"]) if spec.get("prior") else None
        data["source_files"] = [p.relative_to(inp.resolve()).as_posix() for p in (skin,prior) if p]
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
            size = atlas.author(prs,paper,spec.get("radiosonde"),data["warnings"])
        else:
            size = install(prs,prior,spec.get("sheets"),spec)
        data["surfaces"] = layout(prs,size,spec.get("face","Noto Sans CJK SC"),data["case_id"],locks)
        freeze(prs,skin,deck,prior,locks)
        data.update(product=name, uncertainty=gate.inspect_file(skin,deck,data["case_id"],prior,data["warnings"],spec.get("strict_autofit",False)))
        publish()
        data["sounding_trace"] = atlas.compare(spec,inp,deck)
        data.update(trial="结构检查未通过，未试调")
        if not data["uncertainty"]:
            with air_space() as staging:
                problems = gate.physical(deck,staging)
                unavailable = [s for s in problems if s.endswith("未检查渲染")]
                problems = [s for s in problems if s not in unavailable]
                remaining,data["trial"] = refine(deck,staging,skin,prior,data["case_id"],problems)
                data["sounding_trace"] = atlas.compare(spec,inp,deck)
                projection = staging/"projection.pdf"
                data["uncertainty"] = gate.projection_faults(remaining+unavailable,projection,data["sounding_trace"],data["warnings"])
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
        evidence(out,case,data,skin,deck)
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
