import sys; sys.dont_write_bytecode = True
import argparse, copy, csv, hashlib, io, json, math, re, unicodedata
from decimal import Decimal
if __package__:
    from .flight_io import read_text, load_json, check_receipt, contract, run_cli, workdir
    from .flight_io import auto_options, auto_requested, resolve_output_targets, review_root
    from .pigment_math import color, alpha, preview, pixel_record
else:
    from flight_io import read_text, load_json, check_receipt, contract, run_cli, workdir
    from flight_io import auto_options, auto_requested, resolve_output_targets, review_root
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


def cli():
    if auto_requested():
        inbox,work,out = auto_options()
        return argparse.Namespace(job=work/"isobars.json",inbox=inbox,out=out)
    parser = argparse.ArgumentParser(description="系列 SVG 的样式、术语、符号和位置核验")
    for flag, default in (("job","/app/work/isobars.json"),("inbox","/input"),("out","/app/output")):
        parser.add_argument(flag, type=Path, nargs="?", default=Path(default))
    args = parser.parse_args()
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
            if (tag=="text") != (other=="text") and (
                    (l>=c and u>=g and r<=e and d<=f) or (l<=c and u<=g and r>=e and d>=f)):
                continue
            issues.append("重叠 "+label+" / "+name)
    return issues


def infer_plan(case,task,inbox):
    cfg = {}
    for layer in (case,case.get("style"),case.get("rules"),case.get("isobars")):
        if isinstance(layer,dict):
            cfg.update({k:layer[k] for k in ("panels","wanted","palette","face","sizes","stroke","terms","bind","targets") if k in layer})
    def relative(path):
        return path.relative_to(inbox).as_posix()
    def visible(node):
        return kind(node) not in LOCK and (kind(node) in GEO|{"text","use","image"} or any(map(visible,node)))
    if "panels" not in cfg:
        cfg["panels"] = [relative(f) for f in sorted(inbox.rglob("*")) if f.is_file() and f.suffix.lower()==".svg"
                         and not f.is_symlink() and visible(X.fromstring(read_text(f)))]
    demand(cfg["panels"],"未找到有可见图元的 SVG 图稿")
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
    cfg.update(job)
    inks = normalize_palette(cfg.get("palette",{}))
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
                if n == 0 and pair in (["from","to"],["old","new"],["原词","新词"]):
                    continue
                a, b = pair
                demand(a.strip() and b.strip() and a not in terms, "空词条或重复原词")
                terms[a] = b
    demand(cfg["panels"] and len(set(cfg["panels"])) == len(cfg["panels"]), "图稿缺失或重复")
    case = load_json(p.inbox/"case.json")
    names = {s:cfg.get("targets",{}).get(s,s) for s in cfg["panels"]}
    cfg["targets"] = resolve_output_targets(case,p.out,names)
    demand(len(set(cfg["targets"].values()))==len(names),"多个图稿使用同一输出名")
    return cfg, terms


def css(n):
    return {key.strip():value.strip() for item in n.get("style","").split(";") if ":" in item
            for key, value in [item.split(":",1)]}


def prop(n, key, default=""):
    return css(n).get(key, n.get(key, default)).replace("!important","").strip()


def cascade(root):
    """Resolve inline, presentation and embedded SVG rules with simple selectors."""
    keys = ("fill","stroke","fill-opacity","stroke-opacity","opacity","marker-start","marker-mid","marker-end")
    rules = []
    for node in root.iter():
        if kind(node) != "style":
            continue
        sheet = re.sub(r"/\*.*?\*/", "", "".join(node.itertext()), flags=re.S)
        for names, block in re.findall(r"([^{}]+)\{([^{}]*)\}", sheet):
            fields = css(X.Element("rule",style=block))
            if not fields.keys() & set(keys):
                continue
            for name in names.split(","):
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
            for key in fields.keys() & set(keys):
                clean, important = re.subn(r"\s*!\s*important\s*$", "", fields[key],flags=re.I)
                priority = (important,*weight)
                if key not in winner or priority >= winner[key][0]:
                    winner[key] = (priority,clean.strip())
        add(node.attrib,(0,0,0,0))
        for parts,weight,fields in rules:
            if branch(stack,parts):
                add(fields,weight)
        add(css(node),(1,0,0,0))
        attrs = {k:v for k,v in inherited.items() if k!="opacity"}
        for key, (_, val) in winner.items():
            if val == "inherit":
                val = inherited.get(key,"1" if key.endswith("opacity") else "none")
            attrs[key] = val
        computed[node] = attrs
        for child in node:
            walk(child,stack,attrs)
    walk(root,[],{})
    return computed


def opacity_of(attrs, channel, cfg, role):
    old = attrs.get(channel,"black").lower()
    opacity = alpha(attrs.get(channel+"-opacity","1"))*alpha(cfg["alpha"][role])
    if old.startswith(("rgb","#")) or old=="transparent":
        opacity *= color(old)[1]
    return format(opacity,"f")


def paint(n, cfg, parent=None, inherited=None):
    tag = kind(n)
    role = n.get("data-role")
    attrs = inherited or {}
    target = {}
    if tag in ("text","tspan"):
        role = role or parent or ("title" if "title" in n.get("class","").split() else "label")
        demand(role in ("title","label"), "文字仅用 title 或 label 角色")
        attr = "fill"
        target.update({"font-family":cfg["face"],"font-size":str(cfg["sizes"][role])})
    elif tag in GEO:
        stroke = tag in ("line","polyline") or any(attrs.get("marker-"+s,"none")!="none" for s in ("start","mid","end"))
        role = role or ("edge" if stroke else "node")
        demand(role in ("node","edge","accent"), "图元角色无效")
        attr = "stroke" if role == "edge" or stroke or attrs.get("fill") == "none" else "fill"
        if attr=="stroke" or attrs.get("stroke","none")!="none":
            target["stroke-width"] = cfg["stroke"]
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
    def scan(node, group, parent):
        if kind(node) in LOCK:
            return
        attrs = computed[node]
        opacity = group*alpha(attrs.get("opacity","1"))
        role, target = paint(node,cfg,parent,attrs)
        if target:
            changes[node] = target
            key = "stroke" if "stroke" in target else "fill"
            visible[node.get("id") or f"@{len(changes)}"] = format(opacity*alpha(target[key+"-opacity"]),"f")
        for end in ("start","mid","end"):
            marker = re.fullmatch(r"""url\(\s*['"]?#([^'")\s]+)['"]?\s*\)""",attrs.get("marker-"+end,""))
            if marker and role:
                old = markers.setdefault(marker[1],role)
                demand(old==role,"一个箭头定义被不同色的连线共用")
        for child in node:
            scan(child,opacity,role)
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


def review(src, dst, cfg, terms, receipt=None):
    raw, final = X.fromstring(read_text(src)), X.parse(dst).getroot()
    expected, marks, opacity = drawing(raw,cfg)
    original = copy.deepcopy(raw)
    tint_markers(original,cfg,marks)
    model = dict(zip(raw.iter(),original.iter()))
    tally = {}
    demand(kind(raw) == "svg", "需要 SVG")
    x,y,w,h = (map(float, re.split(r"[\s,]+",raw.get("viewBox").strip())) if raw.get("viewBox")
               else (0,0,number(raw,"width"),number(raw,"height")))
    demand(w>0 and h>0, "画布无效")
    problems, boxes = [], []
    ids = [n.get("id") for n in final.iter() if n.get("id")]
    demand(len(ids) == len(set(ids)), "重复对象标识")
    demand(marks.keys() <= {n.get("id") for n in final.iter() if kind(n)=="marker"}, "箭头缺定义")
    lexicon = sorted(terms, key=len, reverse=True)
    def predict(text):
        pieces, i = [], 0
        while i < len(text):
            word = next((s for s in lexicon if text.startswith(s,i)), None)
            if word:
                tally[word] = tally.get(word,0)+1
            pieces.append(terms[word] if word else text[i])
            i += len(word) if word else 1
        return "".join(pieces)
    def visit(a,b,m,role=None):
        t, name = kind(a), a.get("id",kind(a))
        demand(a.tag == b.tag and len(a) == len(b), "节点增减或换序 " + name)
        if t in LOCK:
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
            demand(predict("".join(a.itertext())) == "".join(b.itertext()), "词条不符 " + name)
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
            if t == "use" and (r <= l or d <= u):
                problems.append("素材缺尺寸 " + name)
            if current != "edge" and r>l and d>u:
                boxes.append((t,box,name))
        for a1,b1 in zip(a,b):
            visit(a1,b1,matrix,current)
    visit(raw,final,IDENTITY)
    problems.extend(collision_issues(boxes))
    if receipt is not None:
        demand(receipt["terms"] == tally and receipt["effective_opacity"] == opacity
               and receipt["markers"] == marks, "词频、透明度或箭头台账漂移")
    return problems


def verify():
    args = cli()
    args.out = review_root(args.job,args.inbox,args.out)
    spec, vocabulary = settings(args)
    log = []
    case = load_json(args.inbox/"case.json")
    record = load_json(args.out/"result.json")
    check_receipt(case,args.out,record)
    demand(record["case_id"] == case["case_id"], "案例不符")
    demand(all(record[k] == spec[k] for k in ("face","sizes","palette","stroke")), "样式台账漂移")
    demand(all(record[k] == record[v] for k,v in spec.get("bind",{}).items()), "契约映射漂移")
    temp = workdir(args.job,args.inbox,args.out)/"vector-review"
    for item in spec["panels"]:
        name = spec["targets"][item]
        src, dst = resolve(args.inbox,item), resolve(args.out,name)
        if not src.is_file() or not dst.is_file():
            log.append("缺图 " + item)
            continue
        report = record["panels"][name]
        demand(report["sha256"] == hashlib.sha256(dst.read_bytes()).hexdigest(), "成稿哈希漂移")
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
    log.extend(sorted((set(required)|set(spec.get("wanted",[])))-{"result.json"}-set(spec["targets"].values())))
    print(json.dumps(log+record["uncertainty"], ensure_ascii=False))
    return 2 if log or record["status"] != "completed" else 0


if __name__ == "__main__":
    sys.exit(run_cli(verify))
