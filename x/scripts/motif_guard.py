import sys; sys.dont_write_bytecode = True
import argparse, copy, csv, hashlib, io, json, math, re, unicodedata
from decimal import Decimal
if __package__:
    from .flight_io import read_text, load_json, check_receipt, contract, run_cli, workdir
    from .flight_io import auto_options, auto_requested, resolve_output_targets, review_root, verify_delivery
    from .pigment_math import color, alpha, preview, pixel_record
else:
    from flight_io import read_text, load_json, check_receipt, contract, run_cli, workdir
    from flight_io import auto_options, auto_requested, resolve_output_targets, review_root, verify_delivery
    from pigment_math import color, alpha, preview, pixel_record
from pathlib import Path
from xml.etree import ElementTree as X

X.register_namespace("", "http://www.w3.org/2000/svg")
X.register_namespace("xlink", "http://www.w3.org/1999/xlink")
PALETTE = {"title":"#173858", "label":"#24384A", "node":"#C6E2F2", "edge":"#24668A", "accent":"#D55E00"}
LOCK = {"defs","symbol","marker","linearGradient","radialGradient","pattern","clipPath","mask","metadata","style"}
GEO = {"path","line","circle","ellipse","rect","polyline","polygon"}
IDENTITY = (1,0,0,1,0,0)


def demand(ok, why):
    if not ok:
        raise ValueError(why)


def kind(node):
    return node.tag.rsplit("}",1)[-1]


def resolve(folder, name):
    path = (folder/name).resolve()
    demand(folder.resolve() in path.parents, "越界路径")
    return path


def cli(build=False):
    parser = argparse.ArgumentParser(description="系列 SVG 的样式、术语、符号和位置核验")
    for flag in ("job","inbox","out"):
        parser.add_argument(flag,type=Path,nargs="?")
    parser.add_argument("--spec","--plan",type=Path)
    parser.add_argument("--auto",action="store_true")
    for field in ("input","work","output"):
        parser.add_argument("--"+field,type=Path)
    opt = parser.parse_args()
    if opt.spec and opt.job:
        parser.error("请只指定一份方案")
    job = opt.spec or opt.job
    if job is None and build and auto_requested():
        return None
    args = argparse.Namespace(job=job or (opt.work or Path("/app/work"))/"isobars.json",
                              inbox=opt.input or opt.inbox or Path("/input"),
                              out=opt.output or opt.out or Path("/app/output"))
    demand(args.inbox.resolve() not in [args.out.resolve(), *args.out.resolve().parents], "原件只读")
    return args


def normalize_palette(palette):
    """Return canonical (RGB, alpha) pairs without mutating the supplied roles."""
    merged = {**PALETTE,**palette}
    demand(merged.keys()==PALETTE.keys(),"仅支持五个角色")
    return {k:color(v) for k,v in merged.items()}


def collision_issues(boxes):
    """Check (tag, (left, top, right, bottom), id) entries in drawing order."""
    issues = []
    for i,(tag,(l,u,r,d),name) in enumerate(boxes):
        for other,(c,g,e,f),label in boxes[:i]:
            if min(r,e) <= max(l,c) or min(d,f) <= max(u,g):
                continue
            # Only a containing card may be behind its own caption or symbol.
            if (other in ("rect","circle","ellipse") and tag in ("text","use","image")
                    and l>=c and u>=g and r<=e and d<=f):
                continue
            issues.append("重叠 "+label+" / "+name)
    return issues


def beacon_rows(raw):
    """Accept label → resource, keyed station records, and row arrays from assets_map.json."""
    if isinstance(raw,dict):
        raw = next((raw[k] for k in ("assets","stations","bindings","beacons","mapping") if k in raw),raw)
    if isinstance(raw,dict):
        if any(k in raw for k in ("path","file","symbol","asset","href")):
            raw = [raw]
        else:
            raw = [dict(v,station=k) if isinstance(v,dict) else {"station":k,"asset":v} for k,v in raw.items()]
    demand(isinstance(raw,list),"assets_map.json 应为映射或逐项数组")
    rows = []
    for row in raw:
        demand(isinstance(row,dict),"素材记录缺字段")
        def get(*keys):
            return next((row[k] for k in keys if k in row),None)
        locator = get("path","file","asset","asset_path","symbol","href","icon","src")
        demand(isinstance(locator,str) and locator.strip(),"素材记录缺文件或符号")
        station = get("station","label","text","node","target","id","name","key","node_id")
        count = get("count","expected_count","instances")
        if count is not None:
            demand(type(count) is int and count>=0,"素材数量须为非负整数")
        rows.append(dict(station=station,locator=locator,plate=get("panel","figure","plate"),
                         tally=count,span=get("size","span") or 18))
    return rows


def station_rows(inbox):
    file = inbox/"assets_map.json"
    return beacon_rows(load_json(file)) if file.is_file() else []


def beacon_totals(cfg,actual):
    totals = []
    for i,row in enumerate(cfg["beacons"]):
        hits = sum(v["observed"] for v in actual if v["index"]==i)
        target = row["tally"]
        if cfg.get("front_lock") and row["plate"] and row["plate"] not in cfg["panels"] and row["plate"] not in cfg["targets"].values():
            continue
        demand(hits==target if target is not None else hits>0,"素材实例数不符 "+str(row["station"])+" 实际 "+str(hits))
        totals.append(dict(station=row["station"],locator=row["locator"],observed=hits))
    return totals


def barometer_files(cfg):
    return set(cfg["aux"].values())|{"style.json","assets_map.json","front_lexicon.csv",
                                      "isobar_index.json","rewind_isobars.py"}


def infer_plan(case,task,inbox):
    cfg = {}
    for layer in (case,case.get("style"),case.get("rules"),case.get("isobars")):
        if isinstance(layer,dict):
            cfg.update({k:layer[k] for k in ("panels","wanted","palette","face","sizes","stroke","terms","bind","targets","radius","corner_radius",
                    "card_radius","background","background_color","icons","icon_bindings","pressure_tracks","front_lock",
                    "air_returns","weather_symbols","surface_albedo","cloud_radius") if k in layer})
    def relative(path):
        return path.relative_to(inbox).as_posix()
    def visible(node):
        return kind(node) not in LOCK and (kind(node) in GEO|{"text","use","image"} or any(map(visible,node)))
    assets = {resolve(inbox,r["locator"].split("#")[0]) for r in station_rows(inbox) if ".svg" in r["locator"].lower()}
    if "panels" not in cfg:
        def is_panel(f):
            if f.is_symlink() or not f.is_file() or f.suffix.lower()!=".svg" or f.resolve() in assets:
                return False
            if {"assets","icons","radar_returns","symbols"} & set(f.relative_to(inbox).parts):
                return False
            root = X.fromstring(read_text(f))
            if not visible(root):
                return False
            return any(kind(n)=="text" for n in root.iter()) or (not re.search(r"(icon|logo|asset|symbol|glyph|图标)",f.stem,re.I)
                and not (min(viewport(root)[2:])<=64 and max(viewport(root)[2:])<=96))
        cfg["panels"] = [relative(f) for f in sorted(inbox.rglob("*")) if is_panel(f)]
    demand(cfg["panels"] or cfg.get("pressure_tracks") or cfg.get("air_returns") or
           any(n.lower().endswith(".svg") for n in contract(case)[1]),"未找到有可见图元的 SVG 图稿")
    for key,name in (("terms","terms.csv"),("style","style.json")):
        hits = [relative(f) for f in inbox.rglob(name) if f.is_file() and not f.is_symlink()]
        if key not in cfg and hits:
            demand(len(hits)==1,"存在多个 "+name+"，请指定 "+key)
            cfg[key] = hits[0]
    for key in PALETTE:
        match = re.search(r"\b"+key+r"\s*[:=：]\s*(#[\da-f]{6,8}\b)",task,re.I)
        if match:
            cfg.setdefault("palette",{}).setdefault(key,match[1])
    for k in contract(case)[0] & {"set","figures","outputs"}:
        cfg.setdefault("bind",{}).setdefault(k,"panels")
    return cfg


def settings(p):
    job = load_json(p.job)
    style = resolve(p.inbox, job.get("style", "style.json"))
    cfg = load_json(style) if style.exists() else {}
    if job.get("front_lock"):
        demand(style==resolve(p.inbox,"style.json"),"锁定模式要求输入根目录中的 style.json")
        demand(style.is_file() and (p.inbox/"assets_map.json").is_file(),"增补任务缺已确认的样式或素材表")
        for k in ("palette","face","sizes","stroke","background","radius","corner_radius","surface_albedo","cloud_radius","weather_symbols","icon_bindings","icons","card_radius","background_color"):
            demand(k not in job or job[k]==cfg.get(k),"锁定样式或素材不允许覆盖 "+k)
        if isinstance(job["front_lock"],dict):
            for name,digest in job["front_lock"].items():
                demand(name in ("style.json","assets_map.json") and
                       hashlib.sha256(resolve(p.inbox,name).read_bytes()).hexdigest()==digest,"锁定输入指纹不符 "+name)
    cfg.update(job)
    cfg["beacons"] = station_rows(p.inbox)
    cfg["panels"] = list(cfg.get("panels",[]))
    for filename in cfg.get("pressure_tracks",{}):
        demand(filename.lower().endswith(".svg") and filename not in cfg["panels"],"新建图须使用独立的 SVG 名称")
        cfg["panels"].append(filename)
    palette = cfg.get("palette",{}).copy()
    background = cfg.get("surface_albedo",cfg.get("background",cfg.get("background_color",palette.pop("background",None))))
    inks = normalize_palette(palette)
    radius = float(cfg.get("cloud_radius",cfg.get("corner_radius",cfg.get("card_radius",cfg.get("radius",8)))))
    demand(math.isfinite(radius) and radius>=0,"卡片圆角必须非负")
    cfg["corner_radius"] = radius
    if not background and not cfg.get("front_lock"):
        for name in cfg["panels"]:
            src = resolve(p.inbox,name)
            if not src.is_file():
                continue
            root = X.fromstring(read_text(src))
            base = background_rect(root)
            if base is not None:
                fill = cascade(root)[base].get("fill","")
                if fill and fill not in ("none","transparent"):
                    background = fill
                    break
    cfg["background"] = color(background or "white")[0]
    cfg["palette"] = {k:v[0] for k,v in inks.items()}
    cfg["alpha"] = {k:str(v[1]) for k,v in inks.items()}
    cfg["stroke"] = str(cfg.get("stroke",2))
    demand(0<float(cfg["stroke"])<float("inf"),"线宽非法")
    cfg["sizes"] = dict({"title":22, "label":14}, **cfg.get("sizes", {}))
    demand(all(float(v)>0 and math.isfinite(float(v)) for v in cfg["sizes"].values()), "字号不可用")
    cfg.setdefault("face", "Noto Sans CJK SC")
    demand(re.fullmatch(r"[\w ,.-]+", cfg["face"]), "字体名无效")
    terms, table = {}, resolve(p.inbox, cfg.get("terms", "terms.csv"))
    if table.is_file():
        with io.StringIO(read_text(table), newline="") as f:
            rows = csv.reader(f,strict=True)
            for n, pair in enumerate(rows):
                if n == 0 and pair in (["from","to"],["old","new"],["原词","新词"],["source","target"],["原文","译文"]):
                    continue
                a, b = pair
                demand(a.strip() and b.strip() and a not in terms, "空词条或重复原词")
                terms[a] = b
    demand(len(set(cfg["panels"])) == len(cfg["panels"]), "图稿重复")
    case = load_json(p.inbox/"case.json")
    names = {s:cfg.get("targets",{}).get(s,s) for s in cfg["panels"]}
    reserved = set(cfg.get("air_returns",{}))|set(cfg.get("wanted",[]))
    cfg["targets"] = resolve_output_targets(case,p.out,names)
    for src,dst in cfg["targets"].items():
        if dst in reserved and src!=dst and src not in job.get("targets",{}):
            cfg["targets"][src] = src
    required = [*contract(case)[1],*cfg.get("wanted",[]),*cfg.get("air_returns",{})]
    for item in required:
        if item.lower().endswith(".svg") and item not in cfg["targets"].values():
            demand(item not in cfg["targets"],"图件命名冲突 "+item)
            cfg["panels"].append(item)
            cfg["targets"][item] = item
    demand(cfg["panels"] and len(set(cfg["targets"].values()))==len(cfg["panels"]),"缺图或多个图稿使用同一输出名")
    cfg["aux"] = resolve_output_targets(case,p.out,{"report":"synoptic_brief.md","audit":"isobar_watch.csv"})
    if cfg["aux"]["audit"]=="front_lexicon.csv":
        cfg["aux"]["audit"] = "isobar_watch.csv"
    cfg["previews"] = {}
    images = [n for n in contract(case)[1] if n.lower().endswith(".png")]
    for filename in images:
        hits = [s for s,output in cfg["targets"].items() if s not in cfg["previews"] and
                Path(filename).stem in (Path(s).stem,Path(output).stem,Path(s).name,Path(output).name)]
        if not hits:
            hits = [s for s in cfg["panels"] if s not in cfg["previews"]]
        if hits:
            cfg["previews"][hits[0]] = filename
    return cfg, terms


def css(n):
    return {key.strip():value.strip() for item in n.get("style","").split(";") if ":" in item
            for key, value in [item.split(":",1)]}


def prop(n, key, default=""):
    return css(n).get(key, n.get(key, default)).replace("!important","").strip()


def cascade(root):
    """Resolve inline, presentation and embedded SVG rules with simple selectors."""
    keys = {"fill","stroke","fill-opacity","stroke-opacity","opacity","font-size","font-family","stroke-width","marker-start","marker-mid","marker-end","font-weight","font-style","text-anchor","stroke-dasharray","stroke-linecap","stroke-linejoin","letter-spacing","visibility","color","stop-color","stop-opacity","display","transform","clip-path","mask","filter","dx","dy","rx","ry","x","y","width","height"}
    rules = []
    for node in root.iter():
        if kind(node) != "style":
            continue
        sheet = re.sub(r"/\*.*?\*/", "", "".join(node.itertext()), flags=re.S)
        for names, block in re.findall(r"([^{}]+)\{([^{}]*)\}", sheet):
            fields = css(X.Element("rule",style=block))
            keys.update(fields)
            for name in names.split(","):
                name = name.strip().replace(":root","svg")
                parts = re.sub(r"\s*>\s*", " > ", name.strip()).split()
                demand(parts and all(t == ">" or re.fullmatch(r"(?:[\w-]+|\*)?(?:[.#][\w-]+)*",t)
                                     for t in parts), "需人工核对 CSS 选择器 "+name)
                rank = (0, name.count("#"), name.count("."), sum(t[0] not in "*>#." for t in parts))
                rules.append((parts, rank, fields))
    def matches(node, token):
        tag = re.match(r"^[\w-]+",token)
        return ((not tag or tag[0] == kind(node)) and all(
            node.get("id") == name if typ == "#" else name in node.get("class","").split()
            for typ,name in re.findall(r"([.#])([\w-]+)",token)))
    def branch(stack, parts):
        if not stack or not parts or not matches(stack[-1],parts[-1]):
            return False
        if len(parts) == 1:
            return True
        if parts[-2] == ">":
            return branch(stack[:-1],parts[:-2])
        return any(branch(stack[:i],parts[:-1]) for i in range(1,len(stack)))
    computed = {}
    def walk(node, ancestors, inherited):
        stack = [*ancestors,node]
        winner = {}
        def add(fields, weight):
            for key in fields:
                if key not in keys and not key.startswith("--"):
                    continue
                clean, important = re.subn(r"\s*!\s*important\s*$", "", fields[key],flags=re.I)
                priority = (important,*weight)
                if key not in winner or priority >= winner[key][0]:
                    winner[key] = (priority,clean.strip())
        add(node.attrib,(0,0,0,0))
        for parts,weight,fields in rules:
            if branch(stack,parts):
                add(fields,weight)
        add(css(node),(1,0,0,0))
        attrs = {k:v for k,v in inherited.items() if k not in {"opacity","display","transform","clip-path","mask","filter","dx","dy","rx","ry","x","y","width","height"}}
        for key, (_, val) in winner.items():
            if val == "inherit":
                val = inherited.get(key,"1" if key.endswith("opacity") else "none")
            attrs[key] = val
        def expand(value,seen=()):
            def subst(match):
                key,fallback = match.groups()
                demand(key not in seen,"CSS 变量循环 "+key)
                raw = attrs.get(key,fallback)
                demand(raw is not None,"CSS 变量未定义 "+key)
                return expand(raw.strip(),(*seen,key))
            for _ in range(20):
                if "var(" not in value:
                    return value
                value = re.sub(r"var\(\s*(--[\w-]+)\s*(?:,\s*((?:[^()]|(?:hsla?|rgba?)\([^()]*\))+))?\)",subst,value)
            raise ValueError("无法解析 CSS 变量")
        for key,value in list(attrs.items()):
            if not key.startswith("--"):
                attrs[key] = expand(value)
        computed[node] = attrs
        for child in node:
            walk(child,stack,attrs)
    walk(root,[],{})
    return computed


def inline_weather(root):
    """Freeze the supported cascade before deleting obsolete stylesheets."""
    for n in root.iter():
        demand(kind(n) not in ("script","foreignObject") and not any(
            k.rsplit("}",1)[-1].lower().startswith("on") for k in n.attrib),"图中含活动内容")
    computed = cascade(root)
    sheets = any(kind(n)=="style" for n in root.iter())
    for node in root.iter():
        for child in list(node):
            if kind(child)=="style":
                node.remove(child)
        fields = css(node)
        for k,v in computed[node].items():
            if k.startswith("--"):
                continue
            if not sheets and k not in fields and k not in node.attrib:
                continue
            if v.lower().startswith("hsl"):
                rgb,a = color(v)
                v = rgb if a==1 else "rgba("+",".join(str(int(rgb[i:i+2],16)) for i in (1,3,5))+","+str(a)+")"
            if sheets or k in fields or prop(node,k)!=v:
                node.set(k,v)
            if k in fields:
                fields[k] = v
        if fields:
            node.set("style",";".join(k+":"+v for k,v in fields.items() if not k.startswith("--")))
    return root


def opacity_of(attrs, channel, cfg, role):
    old = attrs.get(channel,"black").lower()
    opacity = alpha(attrs.get(channel+"-opacity","1"))*alpha(cfg["alpha"][role])
    if old.startswith(("rgb","hsl","#")) or old=="transparent":
        opacity *= color(old)[1]
    return format(opacity,"f")


def paint(n, cfg, parent=None, inherited=None):
    tag = kind(n)
    role = n.get("data-role")
    attrs = inherited or {}
    target = {}
    if tag in ("text","tspan"):
        role = parent if tag=="tspan" and parent else role or parent or "label"
        demand(role in ("title","label"), "文字仅用 title 或 label 角色")
        attr = "fill"
        target.update({"font-family":cfg["face"],"font-size":str(cfg["sizes"][role])})
    elif tag in GEO:
        stroke = tag in ("line","polyline") or (tag=="path" and attrs.get("fill")=="none") or any(attrs.get("marker-"+s,"none")!="none" for s in ("start","mid","end"))
        if role=="card" and tag=="rect":
            role = "node"
        role = role or ("edge" if stroke else "node")
        if tag=="rect":
            radius = min(cfg.get("corner_radius",8),number(n,"width")/2,number(n,"height")/2)
            target.update(rx=format(radius,"g"),ry=format(radius,"g"))
        demand(role in ("node","edge","accent"), "图元角色无效")
        attr = "stroke" if role == "edge" or stroke or attrs.get("fill") == "none" else "fill"
        if attr=="stroke" or attrs.get("stroke","none")!="none":
            target["stroke-width"] = cfg["stroke"]
        if attr=="fill" and attrs.get("stroke","none").lower()!="none":
            edge = next((k for k in ("edge","label","title") if cfg["palette"][k]!=cfg["palette"][role]),None)
            demand(edge is not None,"描边与填色不可相同，请调整角色色板")
            target["stroke"] = cfg["palette"][edge]
            target["stroke-opacity"] = opacity_of(attrs,"stroke",cfg,edge)
    else:
        return None, {}
    target[attr] = cfg["palette"][role]
    target[attr+"-opacity"] = opacity_of(attrs,attr,cfg,role)
    return role, target


def apply_style(node, target):
    style = css(node)
    for key,value in target.items():
        node.set(key,value)
        style[key] = value+" !important"
    node.set("style",";".join(k+":"+v for k,v in style.items()))


def drawing(root, cfg):
    changes, markers, visible = {}, {}, {}
    computed = cascade(root)
    font_roles = hierarchy(root,computed)
    base = background_rect(root)
    def scan(node, group, parent):
        if kind(node) in LOCK or node is base:
            return
        attrs = computed[node]
        opacity = group*alpha(attrs.get("opacity","1"))
        role, target = paint(node,cfg,font_roles.get(node,parent),attrs)
        if target:
            changes[node] = target
            key = "fill" if "fill" in target else "stroke"
            visible[node.get("id") or f"@{len(changes)}"] = format(opacity*alpha(target[key+"-opacity"]),"f")
        for end in ("start","mid","end"):
            marker = re.fullmatch(r"""url\(\s*['"]?#([^'")\s]+)['"]?\s*\)""",attrs.get("marker-"+end,""))
            if marker and role:
                old = markers.setdefault(marker[1],role)
                demand(old==role,"一个箭头定义被不同色的连线共用")
        for child in node:
            scan(child,opacity,role or parent)
    scan(root,Decimal(1),None)
    return changes,markers,visible


def tint_markers(node, cfg, markers, role=None, computed=None):
    if not markers:
        return
    if computed is None:
        computed = cascade(node)
    tag = kind(node)
    if tag in {"symbol","pattern","clipPath","mask"}:
        return
    if tag=="marker":
        role = markers.get(node.get("id"))
    if role and tag in GEO:
        target = {}
        for key in ("fill","stroke"):
            old = computed[node].get(key,"black" if key=="fill" else "none")
            if old == "none":
                continue
            target[key] = cfg["palette"][role]
            target[key+"-opacity"] = opacity_of(computed[node],key,cfg,role)
        if target:
            apply_style(node,target)
    for child in node:
        tint_markers(child,cfg,markers,role,computed)


def product(m, n):
    a,b,c,d,e,f = m
    g,h,i,j,k,l = n
    return (a*g+c*h,b*g+d*h,a*i+c*j,b*i+d*j,a*k+c*l+e,b*k+d*l+f)


def transform(expr):
    mat = IDENTITY
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)",expr):
        v = [float(x) for x in re.split(r"[\s,]+",args.strip())]
        if name == "translate":
            part = (1,0,0,1,v[0],v[1] if len(v)>1 else 0)
        elif name == "scale":
            part = (v[0],0,0,v[-1],0,0)
        elif name == "matrix":
            part = tuple(v)
        elif name == "rotate":
            x,y = v[1:] if len(v) == 3 else (0,0)
            a,b = math.cos(math.radians(v[0])), math.sin(math.radians(v[0]))
            part = (a,b,-b,a,x-x*a+y*b,y-x*b-y*a)
        else:
            raise ValueError("需人工判定变换 " + name)
        mat = product(mat, part)
    return mat


def number(node, key):
    x = prop(node, key, "0")
    value = float(x.removesuffix("px"))
    demand(math.isfinite(value), "坐标无效")
    return value


def path_points(data):
    tokens = re.findall(r"[A-Za-z]|[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?",data)
    i, cmd, x, y, points = 0, "", 0, 0, []
    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
        letter = cmd.upper()
        if letter == "Z":
            x,y = start
            cmd = ""
            continue
        demand(letter in ("M","L","H","V","C","Q"), "弧线或平滑路径需人工复核")
        count = {"H":1,"V":1,"C":6,"Q":4}.get(letter,2)
        v = list(map(float,tokens[i:i+count]))
        demand(len(v) == count, "路径坐标不全")
        i += count
        a,b = (x,y) if cmd.islower() else (0,0)
        if letter == "H":
            points.append((a+v[0],y))
        elif letter == "V":
            points.append((x,b+v[0]))
        else:
            points.extend((a+u,b+w) for u,w in zip(v[::2],v[1::2]))
        x,y = points[-1]
        if letter == "M":
            start = (x,y)
            cmd = "l" if cmd == "m" else "L"
    return points


def bounds(n, mat):
    t = kind(n)
    def v(k):
        return number(n,k)
    if t in ("rect","image","use","text"):
        x,y = v("x"),v("y")
        if t == "text":
            h = v("font-size")
            w = sum(1 if unicodedata.east_asian_width(ch) in "WF" else .58 for ch in "".join(n.itertext()))*h
            x -= w*{"middle":.5,"end":1}.get(prop(n,"text-anchor"),0)
            y -= h*.82
        else:
            w,h = v("width"),v("height")
        corners = [(x,y),(x+w,y+h)]
    elif t in ("circle","ellipse"):
        x,y = v("cx"),v("cy")
        a,b = (v("r"),v("r")) if t == "circle" else (v("rx"),v("ry"))
        corners = [(x-a,y-b),(x+a,y+b)]
    elif t == "line":
        corners = [(v("x1"),v("y1")),(v("x2"),v("y2"))]
    elif t == "path":
        corners = path_points(n.get("d",""))
    elif t in ("polygon","polyline"):
        coords = [float(s) for s in re.split(r"[\s,]+",n.get("points","").strip())]
        demand(len(coords)%2 == 0, "点坐标不成对")
        corners = list(zip(coords[::2],coords[1::2]))
    else:
        return None
    a,b,c,d,e,f = mat
    xs, ys = zip(*corners)
    pts = [(a*x+c*y+e,b*x+d*y+f) for x in (min(xs),max(xs)) for y in (min(ys),max(ys))]
    xs,ys = zip(*pts)
    return min(xs),min(ys),max(xs),max(ys)


def viewport(root):
    demand(kind(root)=="svg","需要 SVG")
    rect = (tuple(map(float,re.split(r"[\s,]+",root.get("viewBox").strip()))) if root.get("viewBox")
            else (0,0,number(root,"width"),number(root,"height")))
    demand(len(rect)==4 and all(map(math.isfinite,rect)) and min(rect[2:])>0,"画布无效")
    return rect


def background_rect(root):
    x,y,w,h = viewport(root)
    for item in root:
        if kind(item) in LOCK | {"title","desc"}:
            continue
        if kind(item)=="rect" and not item.get("transform"):
            actual = tuple(float(ref) if prop(item,k)=="100%" and k in ("width","height") else number(item,k)
                           for k,ref in zip(("x","y","width","height"),(x,y,w,h)))
            if all(math.isclose(a,b,abs_tol=1e-7) for a,b in zip(actual,(x,y,w,h))):
                return item
        break


def canvas_layer(root,cfg):
    """Unify only the bottom canvas plane. Never move or cover original foreground."""
    base = background_rect(root)
    inserted = base is None
    if inserted:
        tag = root.tag[:-3]+"rect"
        base = X.Element(tag,{"data-role":"background"})
        z = next((i for i,n in enumerate(root) if kind(n) not in LOCK|{"title","desc"}),len(root))
        root.insert(z,base)
    for k,v in zip(("x","y","width","height"),viewport(root)):
        base.set(k,format(v,".15g"))
    apply_style(base,{"fill":cfg.get("background","#FFFFFF"),"fill-opacity":"1","opacity":"1",
                      "stroke":"none","rx":"0","ry":"0"})
    return inserted


def hierarchy(root, computed):
    """Promote the visually dominant level, never an explicitly named label."""
    levels = {}
    def walk(node):
        if kind(node) in LOCK:
            return
        if kind(node)=="text":
            sizes = [computed[node].get("font-size","16")]
            if not (node.text or "").strip():
                sizes = [computed[c].get("font-size",sizes[0]) for c in node.iter()
                         if kind(c)=="tspan" and (c.text or "").strip()] or sizes
            def height(value):
                m = re.fullmatch(r"([\d.]+)(px|pt|em|%)?",value)
                return float(m[1])*{"pt":4/3,"em":16,"%":.16}.get(m[2],1) if m else 16
            levels[node] = max(map(height,sizes))
        for child in node:
            walk(child)
    walk(root)
    candidates = [h for n,h in levels.items() if not n.get("data-role") and "title" not in n.get("class","").split()]
    tallest = max(candidates,default=0)
    floor = min(candidates,default=0)
    return {node:node.get("data-role") or ("title" if "title" in node.get("class","").split()
            or ("label" not in node.get("class","").split() and h==tallest and
                (h>=1.2*floor or (h>=20 and floor==h))) else "label") for node,h in levels.items()}


def icon_plan(root,cfg,layout=None):
    """Only bind requested card IDs. Coordinates and obstacles are compared in root space."""
    spec = cfg.get("weather_symbols",cfg.get("icon_bindings",cfg.get("icons",{})))
    if isinstance(spec,list):
        spec = {e["card"]:e for e in spec}
    demand(isinstance(spec,dict),"icon_bindings 须按卡片 id 绑定")
    refs = {n.get("id"):n for n in root.iter() if n.get("id")}
    symbols = {k for k,n in refs.items() if kind(n)=="symbol"}
    cards, obstacles = [],[]
    def collect(parent,matrix):
        for n in parent:
            tag = kind(n)
            if tag in LOCK:
                continue
            transform_here = product(matrix,transform(n.get("transform","")))
            if tag in ("text","use","image"):
                node = n
                if layout and tag=="text":
                    text,style = layout[n]
                    node = X.Element(n.tag,n.attrib)
                    node.text = text
                    apply_style(node,style)
                obstacles.append(bounds(node,transform_here))
            if tag=="rect" and (n.get("data-icon") or n.get("id") in spec):
                cards.append((parent,n,transform_here))
            collect(n,transform_here)
    collect(root,IDENTITY)
    bindings = []
    for parent,card,m in cards:
        key = card.get("id")
        demand(key,"图标所在卡片缺 id")
        request = spec.get(key,card.get("data-icon"))
        if isinstance(request,str):
            request = {"symbol":request}
        symbol = request.get("symbol",request.get("href","")).lstrip("#")
        demand(symbol in symbols,"未找到图标定义 "+symbol)
        if any(kind(n)=="use" and n.get("data-card")==key for n in root.iter()):
            demand(any(kind(n)=="use" and n.get("data-card")==key and
                       n.get("href",n.get("{http://www.w3.org/1999/xlink}href"))=="#"+symbol for n in root.iter()),
                   "已有图标与绑定冲突 "+key)
            continue
        x,y,w,h = [number(card,k) for k in ("x","y","width","height")]
        gap = float(request.get("padding",4))
        side = float(request.get("size",card.get("data-beacon-span",min(20,h-2*gap,w-2*gap))))
        demand(gap>=0 and 0<side<=min(w,h)-2*gap,"卡片容不下图标 "+key)
        use = X.Element(root.tag[:-3]+"use",{"href":"#"+symbol,"data-card":key,
                        "width":str(side),"height":str(side)})
        if card.get("transform"):
            use.set("transform",card.get("transform"))
        for cy in (y+(h-side)/2,y+gap,y+h-side-gap):
            for cx in (x+gap,x+w-side-gap):
                use.set("x",str(cx))
                use.set("y",str(cy))
                l,u,r,d = bounds(use,m)
                if all(min(r+2,e)<=max(l-2,a) or min(d+2,f)<=max(u-2,b) for a,b,e,f in obstacles):
                    break
            else:
                continue
            break
        else:
            raise ValueError("图标无安全留白，可能遮字 "+key)
        parent.insert(list(parent).index(card)+1,use)
        obstacles.append((l,u,r,d))
        bindings.append(dict(card=key,symbol=symbol,x=cx,y=cy,size=side))
    return bindings


def term_pattern(terms):
    def token(word):
        left = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]",word) else ""
        right = r"(?![A-Za-z0-9_]|\.\d)" if re.search(r"[A-Za-z0-9_]$",word) else ""
        return left+re.escape(word)+right
    return re.compile("|".join(token(s) for s in sorted(terms,key=len,reverse=True))) if terms else None


def review(src, dst, cfg, terms, receipt=None, warnings=None):
    raw, final = X.fromstring(read_text(src)), X.parse(dst).getroot()
    inline_weather(raw)
    inserted = canvas_layer(raw,cfg)
    expected, marks, opacity = drawing(raw,cfg)
    tally = {}
    x,y,w,h = viewport(raw)
    base = background_rect(raw)
    problems, boxes = [], []
    ids = [n.get("id") for n in final.iter() if n.get("id")]
    demand(len(ids) == len(set(ids)), "重复对象标识")
    demand(marks.keys() <= {n.get("id") for n in final.iter() if kind(n)=="marker"}, "箭头缺定义")
    lexicon = {s:term_pattern([s]) for s in sorted(terms,key=len,reverse=True)}
    def predict(text):
        pieces, i = [], 0
        while i < len(text):
            word = next((s for s,pattern in lexicon.items() if pattern.match(text,i)), None)
            if word:
                tally[word] = tally.get(word,0)+1
            pieces.append(terms[word] if word else text[i])
            i += len(word) if word else 1
        return "".join(pieces)
    layout = {a:(predict("".join(a.itertext())),attrs) for a,attrs in expected.items() if kind(a)=="text"}
    bindings = icon_plan(raw,cfg,layout)
    original = copy.deepcopy(raw)
    tint_markers(original,cfg,marks)
    model = dict(zip(raw.iter(),original.iter()))
    cards,icons = {},[]
    def visit(a,b,m,role=None):
        t, name = kind(a), a.get("id",kind(a))
        demand(a.tag == b.tag and len(a) == len(b), "节点增减或换序 " + name)
        if t in LOCK or a is base:
            demand(X.tostring(model[a]) == X.tostring(b), "定义、箭头或符号改变 " + name)
            return
        target = expected.get(a,{})
        current = "edge" if "stroke" in target and t in ("line","path","polyline") else None
        for key, value in target.items():
            demand(prop(b,key) == value, "色板或字号不符 " + name)
        for left,right in ((a.attrib,b.attrib), (css(a),css(b))):
            for key in (left.keys() | right.keys()) - target.keys() - {"style"}:
                demand(left.get(key) == right.get(key), "几何或箭头语义变化 " + key)
        if t == "text":
            demand(layout[a][0] == "".join(b.itertext()), "词条不符 " + name)
        if t == "use":
            link = b.get("href",b.get("{http://www.w3.org/1999/xlink}href",""))
            if not link.startswith("#") or link[1:] not in ids:
                problems.append("未核实的素材引用 " + name)
        for end in ("start","mid","end"):
            marker = prop(b,"marker-"+end)
            if marker and marker != "none" and marker.split("#")[-1].rstrip(")'\" ") not in ids:
                problems.append("箭头缺定义 " + name)
        matrix = product(m, transform(b.get("transform","")))
        try:
            box = bounds(b,matrix)
        except ValueError as exc:
            problems.append(name+" "+str(exc))
            box = None
        if box:
            l,u,r,d = box
            if l<x or u<y or r>x+w or d>y+h:
                problems.append("裁切 " + name)
            elif warnings is not None and min(l-x,u-y,x+w-r,y+h-d)<2:
                warnings.append("画布边距不足两个坐标单位 "+name)
            if t == "use" and (r <= l or d <= u):
                problems.append("素材缺尺寸 " + name)
            if t=="rect" and b.get("id"):
                cards[b.get("id")] = box
            if t=="use" and b.get("data-card"):
                icons.append((b.get("data-card"),box))
            if current != "edge" and r>l and d>u:
                boxes.append((t,box,name))
        for a1,b1 in zip(a,b):
            visit(a1,b1,matrix,current)
    visit(raw,final,IDENTITY)
    for key,(l,u,r,d) in icons:
        demand(key in cards,"图标绑定的卡片不存在 "+key)
        left,top,right,bottom = cards[key]
        demand(left<=l<r<=right and top<=u<d<=bottom,"图标越出绑定卡片 "+key)
    problems.extend(collision_issues(boxes))
    if receipt is not None:
        demand(receipt.get("background_inserted")==inserted and receipt.get("icon_bindings")==bindings,"背景或图标台账漂移")
        demand(receipt["terms"] == tally and receipt["effective_opacity"] == opacity
               and receipt["markers"] == marks, "词频、透明度或箭头台账漂移")
    return problems


def verify():
    args = cli()
    case = load_json(args.inbox/"case.json")
    verify_delivery(case,args.inbox,args.out,workdir(args.job,args.inbox,args.out))
    args.out = review_root(args.job,args.inbox,args.out)
    spec, vocabulary = settings(args)
    log = []
    record = load_json(args.out/"result.json")
    check_receipt(case,args.out,record)
    demand(record["case_id"] == case["case_id"], "案例不符")
    demand(all(record[k] == spec[k] for k in ("face","sizes","palette","stroke","corner_radius","background")), "样式台账漂移")
    demand(all(record[k] == record[v] for k,v in spec.get("bind",{}).items()), "契约映射漂移")
    temp = workdir(args.job,args.inbox,args.out)/"vector-review"
    if __package__:
        from .vector_dye import station_source, count_beacons
    else:
        from vector_dye import station_source, count_beacons
    actual = []
    demand(load_json(args.out/"isobar_index.json")==record["panels"],"图件清单与回执不符")
    if spec.get("front_lock"):
        for filename in ("style.json","assets_map.json"):
            demand((args.out/filename).read_bytes()==(args.inbox/filename).read_bytes(),"锁定文件发生漂移 "+filename)
    for item in spec["panels"]:
        name = spec["targets"][item]
        src,route,beacons = station_source(args,spec,item)
        dst = resolve(args.out,name)
        if not src.is_file() or not dst.is_file():
            log.append("缺图 " + item)
            continue
        report = record["panels"][name]
        demand(report["airway"]==route and report["beacons"]==count_beacons(dst,beacons),"图件来源或素材计数漂移")
        actual.extend(report["beacons"])
        demand(report["sha256"] == hashlib.sha256(dst.read_bytes()).hexdigest(), "成稿哈希漂移")
        demand(report["source_pressure"]==hashlib.sha256(src.read_bytes()).hexdigest(),"素材或回填原稿发生漂移")
        if report.get("restored_source"):
            log.append("回退原件 "+item)
            continue
        log.extend(review(src,dst,spec,vocabulary,report))
        fresh = preview(dst)
        demand(report["render"] == fresh, "成稿重渲染结果漂移")
        if fresh["engine"] != "geometry":
            saved = pixel_record(resolve(temp,item+".png").read_bytes())
            demand(dict(engine=fresh["engine"],**saved) == fresh, "预览像素与成稿不符")
    required = [v.removeprefix("/app/output/") for v in contract(case)[1]]
    demand(record["beacon_totals"]==beacon_totals(spec,actual),"素材累计不符")
    for name in set(required)|set(spec.get("wanted",[]))|barometer_files(spec):
        if not resolve(args.out,name).is_file():
            log.append("缺交 "+name)
    print(json.dumps(log+record["uncertainty"], ensure_ascii=False))
    return 2 if log or record["status"] != "completed" else 0


if __name__ == "__main__":
    sys.exit(run_cli(verify))
