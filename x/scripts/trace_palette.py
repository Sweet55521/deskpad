import sys; sys.dont_write_bytecode = True
import argparse
import contextlib
import fnmatch
import json
import xml.etree.ElementTree as ET
import csv
import io
import math
import re
import sqlite3
import statistics
import warnings
from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from pathlib import Path
if __package__:
    from .flight_io import contract, load_json as read_json, publish_guard, read_text, run_cli, sha as digest, stamp as persist
    from .flight_io import allowed_files, auto_requested, auto_run, resolve_output_targets
else:
    from flight_io import contract, load_json as read_json, publish_guard, read_text, run_cli, sha as digest, stamp as persist
    from flight_io import allowed_files, auto_requested, auto_run, resolve_output_targets

INK = ("#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#000000")
PATTERN = ("/", "\\", "x", ".", "-", "+", "o")
FORM = {"compare": "bar", "spread": "box", "trend": "line", "relation": "scatter"}


def arguments():
    ap = argparse.ArgumentParser(description="依据数据角色绘制或验收出版图")
    for key, default in (("recipe", "/app/work/ink.json"), ("source", "/input"), ("dest", "/app/output")):
        ap.add_argument(key, type=Path, nargs="?", default=Path(default))
    return ap.parse_args()


def checklist(case):
    keys, files = contract(case)
    return keys, [p.removeprefix("/app/output/") for p in files]


def figure_names(case, cfg, dest):
    defaults = {k:cfg.get(k, name) for k,name in zip(("svg","png","caption","pdf"),
                ("profile.svg","profile.png","legend.txt","profile.pdf"))}
    names = set(checklist(case)[1]) | set(allowed_files(case) or [])
    captions = [n for n in names if Path(n).suffix.lower() in (".txt",".md")]
    if len(captions) == 1:
        defaults["caption"] = captions[0]
    selected = resolve_output_targets(case,dest,defaults)
    names = [selected[k] for k in defaults]
    if len(set(names)) != 4 or any(dest.resolve() not in (dest/n).resolve().parents or Path(n).suffix.lower() not in ext
            for n,ext in zip(names,((".svg",),(".png",),(".txt",".md"),(".pdf",)))):
        raise ValueError("输出图名重复、越界或格式无效")
    return names


def infer_plan(case, task, inbox):
    cfg = dict(case.get("plot",{})) if isinstance(case.get("plot"),dict) else {}
    for key in ("dataset","db_table","abscissa","ordinate","xunit","yunit","view","whisker","layer","missing_codes","bind"):
        if key in case:
            cfg.setdefault(key,case[key])
    candidates = [p for p in inbox.rglob("*") if p.is_file() and p.suffix.lower() in (".csv",".tsv",".db",".sqlite",".sqlite3")]
    paths = [p for p in candidates if p.name in task] or [p for p in candidates if not re.search("dict|字典|meta|codebook",p.stem,re.I)]
    if "dataset" not in cfg:
        if len(paths)!=1:
            raise ValueError("候选源表不唯一，先按任务指定唯一数据集")
        cfg["dataset"]=paths[0].relative_to(inbox).as_posix()
    path = (inbox/cfg["dataset"]).resolve()
    if inbox.resolve() not in path.parents:
        raise ValueError("源表越界")
    if path.suffix.lower() in (".db",".sqlite",".sqlite3") and "db_table" not in cfg:
        if Path(str(path)+"-wal").exists():
            raise ValueError("请提供已合并 WAL 的数据库快照")
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        names = [k for k in names if k in task] or names
        if len(names)!=1:
            raise ValueError("需按任务指定库表")
        cfg["db_table"] = names[0]
    rows, _ = columns(inbox,cfg)
    if not rows:
        raise ValueError("没有待画观测")
    head = list(rows[0])
    def single(items):
        mention = [k for k in items if re.search(r"(?<![\w])"+re.escape(k)+r"(?![\w])",task,re.I)]
        chosen = mention or items
        return chosen[0] if len(chosen)==1 else None
    vals = {k:{r[k] for r in rows if r[k] is not None} for k in head}
    numeric = [k for k in head if vals[k] and all(isinstance(token(v),Decimal) for v in vals[k])]
    groups = [k for k in head if 1 <= len(vals[k]) <= min(7,max(1,len(rows)//2)) and
              (k not in numeric or all(token(v)%1==0 for v in vals[k]))]
    identified = [k for k in groups if re.search(r"group|zone|site|station|class|type|组|类别|站点|站型",k,re.I)]
    clocks = [k for k in numeric if re.search(r"time|hour|day|year|minute|时|年|日期",k,re.I)]
    key = single(identified) or single(groups)
    view = cfg.get("view") or ("spread" if re.search("箱线|boxplot|distribution|分布",task,re.I) else
           "relation" if re.search("散点|相关|scatter|correlation",task,re.I) else
           "trend" if re.search("折线|趋势|时序|trend|time series",task,re.I) else
           "compare" if key else "trend" if clocks else "relation")
    if re.search(r"(?:绘制|生成|用)\s*饼图|\b(?:make|draw) a pie chart",task,re.I):
        raise ValueError("无序类别不得绘制饼图，请依数据角色另定图型")
    def stated(axis):
        choices = [k for k in head if re.search(axis+r"\s*(?:为|是|[=:：])?\s*[\x60'\"]?"+re.escape(k)+r"(?![a-zA-Z0-9_])",task,re.I)]
        return single(choices)
    x = cfg.get("abscissa") or stated(r"(?:横轴|x轴|x[- ]axis|\bx\b)") or (
        key if view in ("compare","spread") else single(clocks) if view=="trend" else None)
    y = cfg.get("ordinate") or stated(r"(?:纵轴|y轴|y[- ]axis|\by\b)")
    if not x and view=="relation" and y:
        x = single([k for k in numeric if k!=y])
    if not x and view=="relation" and len(numeric)==2:
        x = numeric[0]
    if not y:
        eligible = [k for k in numeric if k!=x and k!=cfg.get("layer") and not re.fullmatch(r"(?:row|sample|station|site)?_?id|编号",k,re.I)]
        y = single(eligible) or single([k for k in eligible if k not in clocks and k not in identified])
    if not x or not y or x==y:
        raise ValueError("横纵轴不明确，请指定 abscissa 和 ordinate")
    if view=="trend" and key and key not in (x,y) and len(vals[x]) < len(rows):
        cfg.setdefault("layer",key)
    units = case.get("units",{})
    def unit(label, fallback):
        if isinstance(units,dict) and units.get(label):
            return units[label]
        found = re.search(r"[\[(（]([^\])）]+)[\])）]",label)
        if found:
            return found[1]
        found = re.search(re.escape(label)+r"\s*[\[(（]([^\])）]+)[\])）]",task,re.I)
        return found[1] if found else fallback
    yunit = re.search(r"(?:[µμunm]?g/m[3³]|pp[mb]|°C|℃|\bK\b|%|nmol/m2/s)",task)
    cfg.update(abscissa=x,ordinate=y,view=view)
    cfg.setdefault("xunit",unit(x,"category" if view in ("compare","spread") else "unit unspecified"))
    cfg.setdefault("yunit",unit(y,case.get("unit") or (yunit[0] if yunit else "unit unspecified")))
    if view=="compare":
        cfg.setdefault("whisker","SEM" if re.search(r"SEM|标准误",task,re.I) else "SD")
    cfg.update(svg="chart.svg",png="chart.png",pdf="chart.pdf",caption="caption.txt")
    aliases = {"figure_file":"svg","chart_path":"svg","svg_path":"svg","png_path":"png","pdf_path":"pdf",
               "caption_path":"caption","n":"N","sample_size":"N"}
    cfg.setdefault("bind",{}).update({k:aliases[k] for k in checklist(case)[0] & aliases.keys() if k not in cfg.get("bind",{})})
    return cfg


def binding(record, field):
    for part in field.split("."):
        record = record[int(part)] if isinstance(record, list) else record[part]
    return record


def token(raw):
    text = "" if raw is None else str(raw).strip()
    if re.fullmatch(r"[+-]?(?:0|[1-9]\d*)(?:\.\d*)?(?:[Ee][+-]?\d+)?", text):
        return Decimal(text)
    return text


def columns(root, plan):
    path = (root / plan["dataset"]).resolve()
    if root.resolve() not in path.parents:
        raise ValueError("数据文件越出输入目录")
    sha = digest(path)
    if path.suffix.lower() in {".sqlite", ".sqlite3", ".db"}:
        name = plan["db_table"].replace('"', '""')
        if path.with_name(path.name + "-wal").exists():
            raise ValueError("检测到 WAL，请使用已合并日志的一致性快照")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
            conn.execute("PRAGMA query_only=ON")
            cursor = conn.execute('SELECT * FROM "' + name + '"')
            head = [x[0] for x in cursor.description]
            body = list(cursor)
    else:
        with io.StringIO(read_text(path), newline="") as f:
            reader = csv.reader(f, delimiter="\t" if path.suffix.lower() == ".tsv" else ",", strict=True)
            head, body = next(reader), list(reader)
    if len(set(head)) != len(head) or any(len(r) != len(head) for r in body) or sha != digest(path):
        raise ValueError("源文件变化、列名重复或行宽错误")
    missing = {"", *(token(v) for v in plan.get("missing_codes", []))}
    return [{k: None if token(v) in missing else v for k, v in zip(head, r)} for r in body], sha


def coordinates(rows, spec):
    role = spec["view"]
    if not all(spec[key].strip() for key in ("xunit", "yunit", "abscissa", "ordinate")):
        raise ValueError("横纵轴均需变量名和单位")
    if spec.get("chart", FORM[role]) != FORM[role]:
        raise ValueError("图型与数据角色冲突")
    bars = role == "compare"
    error = spec.get("whisker", "SD" if bars else "none")
    if error not in ({"SD", "SEM"} if bars else {"none"}):
        raise ValueError("误差定义与图型不兼容")
    x, y = spec["abscissa"], spec["ordinate"]
    group = spec.get("layer")
    if role in ("compare", "spread") and group:
        raise ValueError("类别已用横轴编码，不再叠加分层")
    bands = defaultdict(list)
    absent = []
    for n, row in enumerate(rows, 1):
        tag = row[x] if role in ("compare", "spread") else (row[group] if group else y)
        if any(v is None or not str(v).strip() for v in (row[x], row[y], tag)):
            absent.append(n)
            continue
        a = 0 if role in ("compare", "spread") else float(row[x])
        b = float(row[y])
        if not all(map(math.isfinite, (a, b))):
            raise ValueError("非有限读数")
        bands[str(tag)].append((a, b))
    if not 1 <= len(bands) <= len(INK):
        raise ValueError("缺有效数据或超过七组，请分面")
    detail = {}
    for name, points in sorted(bands.items()):
        v = [p[1] for p in points]
        if role == "trend" and (len(v) < 2 or len(set(p[0] for p in points)) != len(v)):
            raise ValueError("趋势图每层至少两个互异时间点，重复点须先定义汇总口径")
        detail[name] = {"n": len(v), "mean": statistics.fmean(v)}
        if bars:
            detail[name]["radius"] = statistics.stdev(v) / (len(v) ** .5 if error == "SEM" else 1)
    return bands, detail, absent, error


def svg_layout(source, case):
    """Read only declared drawing constraints. A layout file always opts into root coordinates."""
    spec = case.get("output_contract", {})
    path = source/"layout.json"
    text = json.dumps(spec,ensure_ascii=False)
    if not path.is_file() and not re.search(
            r"view[_ -]?box|根坐标|root[_ -]?(?:coord|space|svg)|(?:required|node|element|svg|exact)[_ -]?ids?"
            r'|"ids?"|(?<!\w)(?:obs-|se-|legend-|baseline\b)|clip[_-]?path|transform\b|mask\b|url\s*\('
            r'|forbid[^"]*url|"(?:coordinate_system|coordinates)"\s*:\s*"root"',text,re.I):
        return None
    layout = {}
    def collect(obj):
        if isinstance(obj,list):
            for item in obj:
                collect(item)
        elif isinstance(obj,dict):
            for key,value in obj.items():
                name = key.lower().replace("-","_")
                if name in ("viewbox","view_box"):
                    layout["viewBox"] = value
                elif name in ("required_ids","node_ids","element_ids","exact_ids","svg_ids","ids","id_templates"):
                    if isinstance(value,dict):
                        layout.setdefault("ids",{}).update(value)
                    else:
                        layout.setdefault("required_ids",[]).extend(value if isinstance(value,list) else [value])
                elif name=="canvas" and isinstance(value,list) and len(value)==2:
                    layout["width"],layout["height"] = value
                elif name in ("plot_area","plot_box","plot_bounds","plot_rect","plotarea","plotbox"):
                    layout["plot"] = value
                elif name in ("width","height","plot","x_domain","y_domain","x_positions","id_column",
                              "baseline_y","x_range","y_range","canvas_width","canvas_height"):
                    layout[name] = value
                elif name=="id" and isinstance(value,str):
                    layout.setdefault("required_ids",[]).append(value)
                elif name in ("nodes","required_nodes","elements") and isinstance(value,list):
                    layout.setdefault("required_ids",[]).extend(v["id"] if isinstance(v,dict) else v for v in value)
                elif name not in ("properties","fields"):
                    collect(value)
    if path.is_file():
        config = read_json(path)
        if not isinstance(config,dict):
            raise ValueError("layout.json 需要几何配置对象")
        collect(config)
    collect(spec)
    if "viewBox" not in layout:
        m = re.search(r"viewBox[^\d+-]*([+-]?\d+(?:\.\d+)?(?:[,\s]+[+-]?\d+(?:\.\d+)?){3})",text,re.I)
        if m:
            layout["viewBox"] = m[1]
    return layout


def root_geometry(layout, bands, summary, role):
    view = layout.get("viewBox",[0,0,layout.get("canvas_width",layout.get("width",960)),
                                    layout.get("canvas_height",layout.get("height",600))])
    if isinstance(view,dict):
        view = [view.get("minX",view.get("x",0)),view.get("minY",view.get("y",0)),view["width"],view["height"]]
    x0,y0,w,h = map(float,re.split(r"[,\s]+",view.strip()) if isinstance(view,str) else view)
    if not all(map(math.isfinite,(x0,y0,w,h))) or min(w,h)<=0 or w*h>80_000_000:
        raise ValueError("viewBox 非法或画布过大")
    area = layout.get("plot",{})
    if isinstance(area,dict):
        l = float(area.get("left",area.get("x",area.get("x0",x0+.13*w))))
        t = float(area.get("top",area.get("y",area.get("y0",y0+.16*h))))
        r = float(area.get("right",area.get("x1",l+float(area["width"]) if "width" in area else x0+.94*w)))
        b = float(area.get("bottom",area.get("y1",t+float(area["height"]) if "height" in area else y0+.79*h)))
    else:
        l,t,r,b = map(float,area)
    if not (x0<=l<r<=x0+w and y0<=t<b<=y0+h):
        raise ValueError("绘图区越出 viewBox")
    def domain(axis, values):
        low,high = min(values),max(values)
        pad = (high-low or max(abs(high),1))*.10
        ends = layout.get(axis+"_domain",layout.get(axis+"_range"))
        if ends is None:
            if axis=="y" and role=="compare" and low<high and (low==0 or high==0):
                bound = max(abs(low),abs(high))
                unit = 10**math.floor(math.log10(bound/4))
                extent = 4*math.ceil(bound*1.05/(4*unit))*unit
                return (0,extent) if low==0 else (-extent,0)
            return low-pad, high+pad
        if isinstance(ends,dict):
            ends = (ends["min"],ends["max"])
        start,stop = map(float,ends)
        if not (math.isfinite(start) and math.isfinite(stop) and start<=low<=high<=stop and start<stop):
            raise ValueError(axis+" 轴范围无法完整容纳数据")
        return start,stop
    values = [y for points in bands.values() for _,y in points]
    if role=="compare":
        values = [0]+[d["mean"]+side*d["radius"] for d in summary.values() for side in (-1,1)]
    low,high = domain("y",values)
    if role=="compare" and "baseline_y" in layout:
        base = float(layout["baseline_y"])
        if not t<=base<=b:
            raise ValueError("零线越出绘图区")
        if "y_domain" not in layout and "y_range" not in layout:
            scales = [(base-t)/max(values)] if max(values)>0 else []
            if min(values)<0:
                scales.append((b-base)/-min(values))
            scale = .93*min(scales or [b-t])
            if scale<=0:
                raise ValueError("零线与正负数据范围冲突")
            low,high = (base-b)/scale,(base-t)/scale
        if not math.isclose(base,b+low*(b-t)/(high-low),abs_tol=1e-5):
            raise ValueError("零线与纵轴范围冲突")
    xlo,xhi = domain("x",[x for points in bands.values() for x,_ in points]) if role in ("trend","relation") else (0,1)
    return (x0,y0,w,h),(l,t,r,b),(xlo,xhi,low,high)


def root_svg(layout, rows, cfg, bands, summary):
    """Build native XML primitives. All positions are absolute in the root viewBox."""
    role = cfg["view"]
    view,area,limits = root_geometry(layout,bands,summary,role)
    ox,oy,w,h = view
    left,top,right,bottom = area
    xlo,xhi,lo,hi = limits
    def num(v):
        return format(v,".12g") if isinstance(v,(int,float)) else str(v)
    def sx(v):
        return left+(right-left)*(v-xlo)/(xhi-xlo)
    def sy(v):
        return bottom-(v-lo)*(bottom-top)/(hi-lo)
    used = set()
    ids,required = layout.get("ids",{}),layout.get("required_ids",[])
    def label_id(prefix,key,index,total):
        seq = [s for s in required if isinstance(s,str) and s.startswith(prefix+"-") and "*" not in s]
        rule = ids.get(prefix,ids.get(prefix+"s",seq if len(seq)==total else prefix+"-*"))
        if isinstance(rule,list):
            if len(rule)!=total:
                raise ValueError(prefix+" 节点数与数据不一致")
            return str(rule[index])
        if isinstance(rule,dict):
            return str(rule[str(key)])
        key = re.sub(r"[^\w.-]+","_",str(key))
        return str(rule).replace("*",key).format(id=key,group=key,key=key,i=index+1,index=index+1)
    root = ET.Element("svg",xmlns="http://www.w3.org/2000/svg",width=num(w),height=num(h),
                      viewBox=" ".join(map(num,view)))
    def node(tag,identifier=None,**attrs):
        if identifier is not None:
            if not identifier or identifier in used or re.search(r"\s",identifier):
                raise ValueError("SVG 标识为空、重复或含空格 "+str(identifier))
            used.add(identifier)
            attrs["id"] = identifier
        return ET.SubElement(root,tag,{k.replace("_","-"):num(v) for k,v in attrs.items()})
    font = min(w/53,h/31)
    def text(x,y,value,identifier=None,anchor="middle",size=1):
        node("text",identifier,x=x,y=y,fill="#202632",font_size=font*size,
             font_family="sans-serif",text_anchor=anchor).text = str(value)
    def line(x,y,u,v,identifier=None,stroke="#233445",width=1):
        node("line",identifier,x1=x,y1=y,x2=u,y2=v,stroke=stroke,stroke_width=font*width/12)
    def point(x,y,i,ident,rad):
        # Filled and hollow marks remain distinguishable in grayscale.
        node("circle",ident,cx=x,cy=y,r=rad,stroke=INK[i],stroke_width=font*.11,
             fill="white" if i%2 else INK[i])
        if i>=2:
            line(x-rad,y,x+rad,y,stroke="#242424")
        if i>=4:
            line(x,y-rad,x,y+rad,stroke="#242424")
    text(left,oy+.072*h,f"{cfg['ordinate']} ({cfg['yunit']})","y-label","start")
    text((left+right)/2,oy+.962*h,f"{cfg['abscissa']} ({cfg['xunit']})","x-label")
    for k in range(5):
        v = lo+(hi-lo)*k/4
        line(left,sy(v),right,sy(v),stroke="#D6DEE5",width=.65)
        text(left-.014*w,sy(v)+.28*font,f"{v:.5g}",anchor="end",size=.82)
    line(left,top,left,bottom)
    continuous = role in ("trend","relation")
    if continuous:
        for k in range(5):
            x = xlo+(xhi-xlo)*k/4
            text(sx(x),bottom+font*1.35,f"{x:.5g}",size=.8)
    mid = sy(0) if lo<=0<=hi else bottom
    if mid!=bottom:
        line(left,bottom,right,bottom)
    line(left,mid,right,mid,ids.get("baseline","baseline"),width=1.35)
    total = len(summary)
    step = (right-left)/total
    positions = layout.get("x_positions",{})
    for i,(tag,d) in enumerate(summary.items()):
        x = left+(i+.5)*step
        if not continuous and positions:
            x = float(positions[tag] if isinstance(positions,dict) else positions[i])
            if not left<=x<=right:
                raise ValueError("分组坐标越界 "+tag)
        label = f"{tag} (N={d['n']})"
        scale = min(.9,step/(font*(len(label)*.65+1.5)))
        text(x,oy+.896*h,label,label_id("legend",tag,i,total),size=scale)
        color = INK[i]
        half = .27*step
        if continuous:
            point(x-font*scale*(len(label)*.30+.7),oy+.896*h-font*.25*scale,i,None,font*scale*.22)
            if role=="trend":
                node("polyline",points=" ".join(f"{num(sx(a))},{num(sy(b))}" for a,b in sorted(bands[tag])),
                     stroke=color,stroke_width=font*.12,fill="none")
            continue
        ident = label_id("obs",tag,i,total)
        if role=="compare":
            y = sy(d["mean"])
            node("rect",ident,x=x-half,y=min(y,mid),width=2*half,height=abs(y-mid),fill=color,stroke="#223344")
            delta = d["radius"]
            y1,y2 = sy(d["mean"]-delta),sy(d["mean"]+delta)
            line(x,y1,x,y2,label_id("se",tag,i,total),width=1.5)
            for v in (y1,y2):
                line(x-.22*half,v,x+.22*half,v,width=1.5)
        else:
            vs = sorted(b for _,b in bands[tag])
            a,m,b = statistics.quantiles(vs,n=4,method="inclusive") if len(vs)>1 else vs*3
            inside = [v for v in vs if a-1.5*(b-a)<=v<=b+1.5*(b-a)]
            line(x,sy(min(inside)),x,sy(max(inside)))
            for v in (min(inside),max(inside)):
                line(x-.4*half,sy(v),x+.4*half,sy(v))
            node("rect",ident,x=x-half,y=sy(b),width=half*2,height=sy(a)-sy(b),fill=color,stroke="#223344")
            line(x-half,sy(m),x+half,sy(m),width=2)
            for v in vs:
                if v<min(inside) or v>max(inside):
                    point(x,sy(v),i,None,font*.17)
    if continuous:
        keys = list(summary)
        ix = layout.get("id_column") or cfg.get("id_column") or next((k for k in ("obs_id","id") if k in rows[0]),None)
        count = sum(d["n"] for d in summary.values())
        n = 0
        for j,row in enumerate(rows,1):
            a,b = row[cfg["abscissa"]],row[cfg["ordinate"]]
            tag = row[cfg["layer"]] if cfg.get("layer") else cfg["ordinate"]
            if any(v is None or not str(v).strip() for v in (a,b,tag)):
                continue
            point(sx(float(a)),sy(float(b)),keys.index(str(tag)),label_id("obs",row[ix] if ix else j,n,count),font*.25)
            n += 1
    for ident in required:
        if not any(fnmatch.fnmatchcase(s,ident) for s in used):
            raise ValueError("缺少合同节点 "+str(ident))
    return ET.tostring(root,encoding="utf-8",xml_declaration=True)


def render_root_svg(svg_bytes, png=None, pdf_path=None):
    """Render the SVG once to a single vector page and rasterize that exact page."""
    with contextlib.redirect_stdout(sys.stderr):
        try:
            import pymupdf as engine
        except ImportError:
            try:
                import fitz as engine
            except ImportError as exc:
                raise RuntimeError("根坐标 SVG 已生成，PNG 和 PDF 需 PyMuPDF") from exc
        with engine.open(stream=svg_bytes,filetype="svg") as source:
            pdf = source.convert_to_pdf()
        with engine.open(stream=pdf,filetype="pdf") as doc:
            page = doc[0]
            scale = 2080/page.rect.width
            if scale*page.rect.height>12000:
                raise ValueError("画幅过窄，无法在安全尺寸内渲染")
            pix = page.get_pixmap(matrix=engine.Matrix(scale,scale),alpha=False)
            pix.set_dpi(320,320)
            if png is not None:
                png.write_bytes(pix.tobytes("png"))
                pdf_path.write_bytes(pdf)
            return pix.width,pix.height,pix.samples


def paint(bands, summary, cfg, files):
    try:
        import matplotlib as mpl
        mpl.use("Agg")
        from matplotlib import pyplot as plt, font_manager
    except ImportError as exc:
        raise RuntimeError("出图需要 Matplotlib") from exc
    fonts = {f.name for f in font_manager.fontManager.ttflist}
    families = [f for f in ("Noto Sans CJK SC", "Microsoft YaHei", "SimHei", "DejaVu Sans") if f in fonts]
    style = {"svg.fonttype": "none", "pdf.fonttype": 42, "font.family": families, "axes.spines.top": False,
             "axes.spines.right": False, "axes.axisbelow": True, "font.size": 10}
    with mpl.rc_context(style), warnings.catch_warnings():
        warnings.filterwarnings("error", message="Glyph .* missing.*")
        fig, ax = plt.subplots(figsize=(6.5, 4.3))
        try:
            kind = cfg["view"]
            ax.set_xlabel(cfg["abscissa"] + " (" + cfg["xunit"] + ")")
            ax.set_ylabel(cfg["ordinate"] + " (" + cfg["yunit"] + ")")
            ax.grid(axis="y", color="#dddddd", lw=.6)
            labels = []
            for i, (tag, row) in enumerate(summary.items()):
                xs, ys = zip(*sorted(bands[tag]))
                color, label = INK[i], f"{tag} (N={row['n']})"
                labels.append(label)
                if kind == "compare":
                    ax.bar(i, row["mean"], width=.62, bottom=0, hatch=PATTERN[i], color=color,
                           edgecolor="#202020")[0].set_gid(f"mark{i}")
                    eb = ax.errorbar(i, row["mean"], yerr=row["radius"], capsize=4,
                                     color="#161616", fmt="none")
                    eb.lines[2][0].set_gid(f"range{i}")
                elif kind == "spread":
                    box = ax.boxplot(ys, positions=[i], widths=.55, patch_artist=True,
                                     boxprops={"facecolor": color, "hatch": PATTERN[i]},
                                     medianprops={"color": "#111111", "lw": 2})
                    box["boxes"][0].set_gid(f"mark{i}")
                    box["medians"][0].set_gid(f"mid{i}")
                else:
                    pen = "-" if kind == "trend" else "none"
                    ax.plot(xs, ys, linestyle=pen, color=color, marker="os^DvXP"[i],
                            label=label, gid=f"mark{i}", markersize=6)
            if kind in ("compare", "spread"):
                ax.set_xticks(range(len(labels)))
                ax.set_xticklabels(labels, rotation=25 if len(labels) > 3 else 0)
            else:
                ax.legend(frameon=False)
                ax.xaxis.set_major_formatter(mpl.ticker.StrMethodFormatter("{x:.12g}"))
            ax.yaxis.set_major_formatter(mpl.ticker.StrMethodFormatter("{x:.12g}"))
            if kind == "compare":
                low, high = ax.get_ylim()
                ax.set_ylim(min(low, 0), max(high, 0))
                ax.axhline(0, color="black", lw=.9, gid="origin")
            for turn in range(2):
                fig.tight_layout(pad=1.4)
                fig.canvas.draw()
                renderer = fig.canvas.get_renderer()
                marks = [ax.xaxis.label, ax.yaxis.label]
                for axis in (ax.xaxis, ax.yaxis):
                    low, high = sorted(axis.get_view_interval())
                    marks.extend(t.label1 for t in axis.get_major_ticks() if low <= t.get_loc() <= high)
                labels = [a.get_window_extent(renderer) for a in marks if a.get_text() and a.get_visible()]
                if all(fig.bbox.contains(b.x0, b.y0) and fig.bbox.contains(b.x1, b.y1) for b in labels) and not any(
                        a.overlaps(b) for i, a in enumerate(labels) for b in labels[:i]):
                    break
                if turn:
                    raise ValueError("轴标签重叠或溢出，请按字典缩短标签或分面")
                ax.tick_params(axis="x", labelrotation=45)
            fig.savefig(files[0], metadata={"Date": None})
            fig.savefig(files[1], dpi=320)
            fig.savefig(files[3], metadata={"CreationDate": None})
        finally:
            plt.close(fig)


def caption(cfg, summary, omitted, error):
    desc, zh = {"compare": ("mean", "组均值"), "spread": ("median, quartiles, whiskers to 1.5 IQR", "中位数和四分位数，须至 1.5 倍四分位距内的极值"),
                "relation": ("paired points", "成对观测"), "trend": ("ordered observations", "按横坐标排序的观测")}[cfg["view"]]
    en_error, cn_error = {"SD": ("sample standard deviation", "样本标准差"),
                          "SEM": ("standard error of the mean", "均值标准误"), "none": ("none", "无")}[error]
    x = f"{cfg['abscissa']} ({cfg['xunit']})"
    y = f"{cfg['ordinate']} ({cfg['yunit']})"
    counts = ", ".join(f"{tag} N={v['n']}" for tag, v in summary.items())
    n = sum(v["n"] for v in summary.values())
    return (f"{y} by {x}. {desc}. Error bars: {error}. Definition: {en_error}. {counts}. N={n} total. Missing: {len(omitted)}.\n"
            f"纵轴为 {y}，横轴为 {x}。展示{zh}。误差棒为{cn_error}。各组观测数为 {counts}。共 {n} 条，缺测 {len(omitted)} 条。\n")


@publish_guard
def publish(recipe, source, dest):
    if __package__:
        from .print_probe import scrutinize
    else:
        from print_probe import scrutinize
    case = read_json(source / "case.json")
    keys, needed = checklist(case)
    if source.resolve() in (dest.resolve(), *dest.resolve().parents):
        raise ValueError("输出不得位于原件目录")
    dest.mkdir(exist_ok=True, parents=True)
    info = dict.fromkeys(sorted(keys))
    info.update(case_id=case["case_id"], status="partial", uncertainty=["待核验图像"])
    persist(dest, info)
    try:
        cfg = read_json(recipe)
        rows, sha = columns(source, cfg)
        bands, summary, absent, error = coordinates(rows, cfg)
        names = figure_names(case,cfg,dest)
        files = [dest / n for n in names]
        for p in files:
            p.parent.mkdir(parents=True,exist_ok=True)
        files[2].write_bytes(caption(cfg, summary, absent, error).encode())
        info.update(caption=names[2], ink_sha=sha, recipe_sha=digest(recipe),
                    sample_bands=summary, omitted_rows=absent,
                    N=len(rows)-len(absent), chart=FORM[cfg["view"]], whisker=error)
        info["error_rule"] = {"SEM": "sample SD / sqrt(N)", "SD": "sample SD (ddof=1)", "none": "none"}[error]
        persist(dest, info)
        layout = svg_layout(source,case)
        if layout is None:
            paint(bands,summary,cfg,files)
            info["render_mode"] = "matplotlib"
        else:
            svg = root_svg(layout,rows,cfg,bands,summary)
            files[0].write_bytes(svg)
            info.update(render_mode="root_xml",svg=names[0])
            persist(dest,info)
            render_root_svg(svg,files[1],files[3])
        info.update(svg=names[0], png=names[1], pdf=names[3], print_sha={n: digest(dest / n) for n in names})
        for target, field in cfg.get("bind", {}).items():
            if target in keys and info[target] is None:
                info[target] = binding(info, field)
        persist(dest, info)
        scrutinize(recipe, source, dest)
        missing = [k for k in keys-{"all_present", "delivery_audit"} if info.get(k) is None]
        missing.extend(n for n in needed if isinstance(n, str) and n not in names + ["result.json"])
        info.update(status="partial" if missing else "completed", uncertainty=missing)
        persist(dest, info)
        return 2 if missing else 0
    except Exception as exc:
        info.update(status="partial", uncertainty=[str(exc)])
        persist(dest, info)
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    if auto_requested():
        sys.exit(auto_run(publish,"ink.json",infer_plan))
    sys.exit(run_cli(publish, **vars(arguments())))
