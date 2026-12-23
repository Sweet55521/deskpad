import sys; sys.dont_write_bytecode = True
import argparse, io, json, re
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from xml.etree import ElementTree as ET
if __package__:
    from . import frame_bailiff as gate
    from .flight_io import read_text, load_json, contract, publish_guard, run_cli, auto_requested, auto_run, resolve_output_targets
else:
    import frame_bailiff as gate
    from flight_io import read_text, load_json, contract, publish_guard, run_cli, auto_requested, auto_run, resolve_output_targets

try:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx.opc.packuri import PackURI
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Pt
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


def install(prs, old, pages):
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
            target = select_surface(prs, previous._element.get("type", "title" if not i else "obj"))
            for s in slide.shapes:
                if s.is_placeholder and not gate.vacant(s):
                    s.left, s.top, s.width, s.height = gate.bounds(s)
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
        slide = prs.slides.add_slide(select_surface(prs, "obj" if i else "title"))
        for title, value in [(True, row["heading"]), (False, row.get("text"))]:
            if not value:
                continue
            ph = slide.shapes.title if title else next((x for x in slide.placeholders
                  if x.has_text_frame and x != slide.shapes.title), None)
            if ph is None:
                w, h = prs.slide_width, prs.slide_height
                ph = slide.shapes.add_textbox(w//14, h//12 if title else h//3, 6*w//7, h//6 if title else h//2)
            ph.text = value
            for run in ph.text_frame.paragraphs[0].runs:
                run.font.size = Pt(28 if title else 19)
        if row.get("speech"):
            slide.notes_slide.notes_text_frame.text = row["speech"]
    return prs.slide_width, prs.slide_height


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


def layout(prs, size, face, tag):
    w, h = prs.slide_width, prs.slide_height
    sw, sh = size
    record = []
    for i, slide in enumerate(prs.slides):
        if not i and (str(tag) in gate.words(slide) or "case_id" in gate.words(slide).lower()):
            raise ValueError("封面含案例号，先核实并移除该字段")
        x, y, u, v = field(slide.slide_layout, w, h)
        zones = gate.ornaments(slide.slide_layout,w,h)
        boxes = [gate.bounds(s) for s in slide.shapes if not gate.vacant(s)]
        scale,dx,dy = placement(sw,sh,w,h,boxes,zones,(x,y,u,v))
        base, colors = gate.canvas(slide)
        record.append({"paper":base, "area":[x,y,u,v], "avoid":zones,"transform":[scale,dx,dy],
                       "from":[sw,sh],"to":[w,h],"page":i+1})
        for obj in list(slide.shapes):
            if gate.vacant(obj):
                obj._element.getparent().remove(obj._element)
                continue
            a, b, cw, ch = gate.bounds(obj)
            obj.left, obj.top = round(dx+a*scale), round(dy+b*scale)
            obj.width, obj.height = round(cw*scale), round(ch*scale)
            if obj.has_table:
                for row in obj.table.rows:
                    row.height = round(row.height*scale)
                for col in obj.table.columns:
                    col.width = round(col.width*scale)
        for s,substrate in gate.layers(slide.shapes,base,colors):
            if s.has_chart:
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
                if run.font.size:
                    run.font.size = round(run.font.size*scale)
                if re.search("[\u3400-\u9fff]", run.text):
                    run.font.name = face
                    props = run._r.get_or_add_rPr()
                    node = props.find(qn("a:ea"))
                    if node is None:
                        node = OxmlElement("a:ea")
                        props.insert_element_before(node, "a:cs", "a:sym", "a:hlinkClick", "a:hlinkMouseOver")
                    node.set("typeface", face)
    return record


def freeze(prs, skin, deck):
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
            data = raw.read(n)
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
             if p.is_file() and not p.is_symlink() and p.suffix.casefold()==".pptx" and not p.name.startswith("~$")]
    if not decks:
        raise ValueError("缺少用于换版或整理的 PPTX 原稿和模板")
    meta = dict(case)
    for name in ("materials","presentation","requirements","inputs"):
        if isinstance(case.get(name),dict):
            meta.update(case[name])
    def pick(keys,pattern):
        requested = next((meta[k].removeprefix("/input/") for k in keys if isinstance(meta.get(k),str)),None)
        if requested is not None:
            if requested not in decks:
                raise ValueError("指定的 PPTX 不存在 "+requested)
            return requested
        mentioned = [s for s in decks if re.search(r"(?:"+pattern+r")[\s:：为是=「“'\"《]*"+
                     re.escape(Path(s).name),task,re.I) or re.search(re.escape(Path(s).name)+
                     r"[\s」”'\"》]*(?:作为|为|作|is the )(?:"+pattern+r")",task,re.I)]
        options = mentioned or [s for s in decks if re.search(pattern,Path(s).stem,re.I)]
        if len(options)>1:
            raise ValueError("多个候选，请在 case 中指定 "+keys[0])
        return options[0] if options else None
    target = pick(("canvas","template","template_path","target_template","target_template_path"),
                  r"template|target|master|模板|母版|目标稿|版式")
    prior = pick(("prior","starting_deck","starting_pptx","source_pptx","source_deck","original"),
                 r"source|starting|draft|old|original|原稿|旧稿|起始稿|待改稿")
    if len(decks)==1:
        if not target and re.search(r"更换模板|迁移到|套用模板|迁移至|换版到|migrate to|use the supplied template",task,re.I):
            raise ValueError("仅有起始稿，缺少目标模板 PPTX")
        if target and not prior and not meta.get("sheets") and re.search(r"旧稿|原稿|起始稿|starting deck|source deck",task,re.I):
            raise ValueError("有目标模板但缺少指定旧稿 PPTX")
        target,prior = decks[0],None
    elif len(decks)==2 and bool(target)!=bool(prior):
        other = next(k for k in decks if k!=(target or prior))
        target,prior = (target,other) if target else (other,prior)
    if not target or (not prior and len(decks)>1) or target==prior:
        raise ValueError("无法区分目标模板与旧稿，请在 case 中分别指明 canvas 和 prior")
    spec = {"canvas":target}
    if prior:
        spec["prior"] = prior
    elif isinstance(meta.get("sheets"),list) and meta["sheets"]:
        spec["sheets"] = meta["sheets"]
    original = gate.archive_review(inbox/(prior or target))
    if not spec.get("sheets") and not original["pages"]:
        raise ValueError("空模板没有可迁移页面，请提供含内容的旧稿或明确 sheets")
    if meta.get("face"):
        spec["face"] = meta["face"]
    spec["bind"] = {k:"product" for k in contract(case)[0]
                    if k in {"deck_path","pptx","pptx_path","presentation","presentation_path","deck"}}
    spec.update(resolve_output_targets(case,inbox.parent/"output",{"product":"fitted.pptx"}))
    return spec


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
        prs = Presentation(skin)
        size = install(prs, prior, spec.get("sheets"))
        data["surfaces"] = layout(prs, size, spec.get("face","Noto Sans CJK SC"), data["case_id"])
        freeze(prs, skin, deck)
        data.update(product=name, uncertainty=gate.inspect_file(skin, deck, data["case_id"], prior))
        for alias, key in spec.get("bind", {}).items():
            if alias in ("case_id", "status", "uncertainty") or key not in ("product", "surfaces"):
                raise ValueError("合同映射无效 "+alias)
            data[alias] = data[key]
        publish()
        if not data["uncertainty"]:
            data["uncertainty"] = gate.physical(deck, work)
        for k in keys:
            if data.get(k) is None:
                data["uncertainty"].append("合同待填 "+k)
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
    if auto_requested():
        sys.exit(auto_run(execute,"fit.json",infer_plan))
    parser = argparse.ArgumentParser(description="模板继承、旧稿迁移与版面复核，自动模式 --auto --input 目录 --work 目录 --output 目录")
    for key, default in (("job","/app/work/fit.json"), ("inp","/input"), ("work","/app/work"), ("out","/app/output")):
        parser.add_argument(key, nargs="?", type=Path, default=Path(default))
    sys.exit(run_cli(execute,**vars(parser.parse_args())))
