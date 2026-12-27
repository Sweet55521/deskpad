import sys; sys.dont_write_bytecode = True
import base64, csv, hashlib, json, math, re, shutil
from xml.etree import ElementTree as X
from types import SimpleNamespace
if __package__:
    from .motif_guard import LOCK, cli, demand, kind, drawing, apply_style, tint_markers, resolve, review, settings
    from .motif_guard import infer_plan, normalize_palette, collision_issues, canvas_layer, icon_plan, inline_weather
    from .motif_guard import viewport, number, background_rect, beacon_totals, barometer_files, term_pattern
    from .flight_io import auto_requested, auto_run, load_json, read_text, publish_guard, run_cli, contract, workdir, write_reproduction
    from .motif_guard import IDENTITY, bounds, transform, product, cascade, hierarchy, panel_matches, asset_records, icon_requests
    from .pigment_math import preview, contact_sheet
else:
    from motif_guard import LOCK, cli, demand, kind, drawing, apply_style, tint_markers, resolve, review, settings
    from motif_guard import infer_plan, normalize_palette, collision_issues, canvas_layer, icon_plan, inline_weather
    from motif_guard import viewport, number, background_rect, beacon_totals, barometer_files, term_pattern
    from flight_io import auto_requested, auto_run, load_json, read_text, publish_guard, run_cli, contract, workdir, write_reproduction
    from motif_guard import IDENTITY, bounds, transform, product, cascade, hierarchy, panel_matches, asset_records, icon_requests
    from pigment_math import preview, contact_sheet


SVG = "{http://www.w3.org/2000/svg}"
XLINK = "{http://www.w3.org/1999/xlink}href"


def wind_chart(route,cfg):
    """Place source-specified stations and draw directed links in the card gutters."""
    stations = route["stations"]
    if isinstance(stations,dict):
        stations = [{"station":k,"legend":v} for k,v in stations.items()]
    tags = {s["station"]:s["legend"] for s in stations}
    demand(tags and len(tags)==len(stations) and all(str(v).strip() for v in tags.values()),"站点缺字或重号")
    way = route.get("airway","zonal")
    demand(way in ("zonal","sounding","synoptic_grid"),"未知观测站排布 "+way)
    columns = len(tags) if way=="zonal" else 1 if way=="sounding" else int(route.get("meridians",math.ceil(math.sqrt(len(tags)))))
    demand(1<=columns<=len(tags),"经线列数超出站点数")
    fontsize = float(cfg["sizes"]["label"])
    w = math.ceil(max(180, max(len(t) for t in tags.values())*fontsize+72))
    h = math.ceil(max(74,fontsize+32))
    width,height = (w+64)*columns,(h+64)*math.ceil(len(tags)/columns)
    root = X.Element(SVG+"svg",viewBox=f"0 0 {width} {height}",width=str(width),height=str(height))
    defs = X.SubElement(root,SVG+"defs")
    arrow = X.SubElement(defs,SVG+"marker",id="wind-tip",refX="7",refY="4",orient="auto",markerWidth="8",markerHeight="8")
    X.SubElement(arrow,SVG+"path",d="M0 0 L7 4 L0 8 Z")
    xy = {key:(32+i%columns*(w+64),32+i//columns*(h+64)) for i,key in enumerate(tags)}
    for i,link in enumerate(route.get("wind_links",[]),1):
        a,b = link
        demand(a in xy and b in xy and a!=b,"风向端点缺失或自环")
        x,y = xy[a]
        u,v = xy[b]
        if y==v and abs(x-u)==w+64:
            path = f"M{x+(w if x<u else 0)} {y+h/2} H{u if x<u else u+w}"
        elif x==u and abs(y-v)==h+64:
            path = f"M{x+w/2} {y+(h if y<v else 0)} V{v if y<v else v+h}"
        else:
            path = f"M{x+w} {y+h/2} H{x+w+16} V{v-16} H{u+w/2} V{v}"
        X.SubElement(root,SVG+"path",{"id":f"wind-{i}","data-role":"edge","data-from":a,"data-to":b,
                                     "fill":"none","marker-end":"url(#wind-tip)","d":path})
    for key,label in tags.items():
        x,y = xy[key]
        group = X.SubElement(root,SVG+"g",id=key,transform=f"translate({x} {y})")
        X.SubElement(group,SVG+"rect",id=key+"-deck",width=str(w),height=str(h),stroke="navy")
        X.SubElement(group,SVG+"text",x="40",y=str((h+fontsize*.65)/2),attrib={"data-role":"label"}).text = label
    return root


def raster_echo(path):
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError("位图回填需要 Pillow，运行 python3 -B -m pip install Pillow") from exc
    with Image.open(path) as im:
        demand(im.format in ("PNG","JPEG") and 0<im.width*im.height<=40_000_000,"回填格式或画幅异常")
        mode,w,h = im.format.lower(),im.width,im.height
        pixels = im.convert("RGBA")
        demand(pixels.getchannel("A").getbbox() and any(a!=b for a,b in pixels.getextrema()),"拒绝空白回填图")
    root = X.Element(SVG+"svg",viewBox=f"0 0 {w} {h}",width=str(w),height=str(h))
    image = X.SubElement(root,SVG+"image",width=str(w),height=str(h))
    image.set(XLINK,"data:image/"+mode+";base64,"+base64.b64encode(path.read_bytes()).decode())
    return root


def resource_symbol(root,inbox,locator,row=None):
    """Prefer the local station vector. In a clean batch authenticate the embedded copy."""
    if ".svg" not in locator.lower():
        name = locator.removeprefix("#")
        demand(any(kind(n)=="symbol" and n.get("id")==name for n in root.iter()),"缺素材符号 "+name)
        return name
    path,_,fragment = locator.partition("#")
    resource = resolve(inbox,path)
    record = row["record"] if row else {}
    if resource.is_file():
        source = read_text(resource)
    else:
        source = record.get("inline_svg")
        demand(isinstance(source,str) and source.strip(),"素材缺源文件和有效矢量快照 "+locator)
        if "sha256" in record:
            demand(hashlib.sha256(source.encode()).hexdigest()==record["sha256"],"素材快照指纹不符 "+locator)
    asset = inline_weather(X.fromstring(source))
    demand(kind(asset) in ("svg","symbol"),"素材快照须为 SVG "+locator)
    if fragment:
        asset = next((n for n in asset.iter() if n.get("id")==fragment and kind(n)=="symbol"),None)
        demand(asset is not None,"素材库缺符号 "+fragment)
    demand(any(kind(n) in ("path","rect","circle","ellipse","line","polyline","polygon","use","text")
               for n in asset.iter()),"素材缺可用矢量图元 "+locator)
    box = asset.get("viewBox") or "0 0 "+str(number(asset,"width"))+" "+str(number(asset,"height"))
    viewport(X.Element(SVG+"svg",viewBox=box))
    ids = {n.get("id") for n in root.iter() if n.get("id")}
    local_ids = [n.get("id") for n in asset.iter() if n.get("id")]
    demand(len(set(local_ids))==len(local_ids),"素材含重复标识 "+locator)
    prefix = "beacon-"+hashlib.sha256(locator.encode()).hexdigest()[:12]
    name = prefix
    suffix = 1
    while name in ids or any(name+"-"+k in ids for k in local_ids):
        suffix += 1
        name = f"{prefix}-{suffix}"
    refs = {key:name+"-"+key for key in local_ids}
    if asset.get("id"):
        refs[asset.get("id")] = name
    def local_ref(key):
        demand(key in refs,"素材含未定义引用 "+key)
        return "#"+refs[key]
    def rewrite(match):
        ref = match[1].strip().strip("'\"")
        demand(ref.startswith("#"),"素材含外部引用")
        return "url("+local_ref(ref[1:])+")"
    for node in asset.iter():
        if node.get("id"):
            node.set("id",refs[node.get("id")])
        for key,val in list(node.attrib.items()):
            if key in ("href",XLINK):
                demand(val.startswith("#"),"素材含外部引用")
                node.set(key,local_ref(val[1:]))
            elif "url(" in val.lower():
                node.set(key,re.sub(r"url\(([^)]+)\)",rewrite,val,flags=re.I))
    defs = next((n for n in root if kind(n)=="defs"),None)
    if defs is None:
        defs = X.Element(SVG+"defs")
        root.insert(0,defs)
    asset.tag = SVG+"symbol"
    asset.attrib.update(id=name,viewBox=box)
    defs.append(asset)
    if row is not None:
        row["snapshot"] = dict(inline_svg=source,viewBox=box,sha256=hashlib.sha256(source.encode()).hexdigest(),
                               symbol_id=name)
    return name


PLACEHOLDERS = {"rect","circle","ellipse","path","polygon"}


def placeholder(n):
    """Keep observation links and their arrowheads outside the replacement region."""
    if kind(n) not in PLACEHOLDERS:
        return False
    if (n.get("data-role")=="edge" or any(k in n.attrib for k in ("data-from","data-to","data-effect"))
            or any(n.get("marker-"+end,"none")!="none" for end in ("start","mid","end"))):
        return False
    if kind(n)=="path" and not re.search(r"[zZ]\s*$",n.get("d","")):
        if (n.get("fill")=="none" or n.get("stroke-dasharray","none")!="none" or
                n.get("stroke","none")!="none" and not n.get("fill")):
            return False
    return True


def attach_assets(root,inbox,cfg,item):
    if not cfg["beacons"]:
        return []
    # Resolve the source CSS before adding definitions, so a chart's rules never repaint an instrument.
    inline_weather(root)
    parents = {child:n for n in root.iter() for child in n}
    base = background_rect(root)
    spec = icon_requests(cfg)
    attrs = cascade(root)
    roles = hierarchy(root,attrs)
    visible, text_boxes, frames = [],{},{}
    def walk(n,matrix):
        if kind(n) in LOCK:
            return
        matrix = product(matrix,transform(n.get("transform","")))
        visible.append(n)
        frames[n] = matrix
        if kind(n)=="text":
            text = X.Element(n.tag,{**n.attrib,**attrs[n]})
            text.text = "".join(n.itertext())
            apply_style(text,{"font-size":str(cfg["sizes"][roles[n]])})
            text_boxes[n] = bounds(text,matrix)
        for c in n:
            walk(c,matrix)
    walk(root,IDENTITY)
    def geometry(node):
        # Text may be nested below its station. Never climb above an explicitly matched group.
        stop = node if kind(node)=="g" else None
        if placeholder(node) and node is not base:
            return parents[node],[node]
        while node is not None:
            if kind(node) in ("g","svg"):
                candidates = [child for child in node if child is not base and placeholder(child)]
                if candidates:
                    return node,candidates
                groups = [g for g in node if kind(g)=="g" and any(placeholder(c) for c in g)
                          and not any(kind(v)=="text" for v in g.iter())]
                if len(groups)==1 and kind(node)=="g":
                    return groups[0],[child for child in groups[0] if placeholder(child)]
                if node is stop:
                    break
            node = parents.get(node)
        raise ValueError("分组无法定位卡片或占位几何体")
    def card(n):
        if kind(n)!="rect":
            return False
        if n.get("data-icon") or n.get("id") in spec or n.get("data-role")=="card":
            return True
        a,b,c,d = bounds(n,frames[n])
        return any(a<=l<r<=c and b<=u<v<=d for l,u,r,v in text_boxes.values())
    def request(n):
        ref = spec.get(n.get("id"),n.get("data-icon",""))
        return (ref if isinstance(ref,str) else ref.get("symbol",ref.get("href",""))).lstrip("#")
    def replace(group,shapes,sym,key):
        boxes = [bounds(n,transform(n.get("transform",""))) for n in shapes]
        left,top,right,bottom = zip(*boxes)
        x,y = min(left),min(top)
        w,h = max(right)-x,max(bottom)-y
        demand(w>0 and h>0,"占位几何体缺尺寸 "+key)
        use = X.Element(root.tag[:-3]+"use",{"href":"#"+sym,"data-asset":key})
        for name,value in zip(("x","y","width","height"),(x,y,w,h)):
            use.set(name,format(value,".15g"))
        l,u,r,d = bounds(use,frames[group])
        demand(all(min(r,c)<=max(l,a) or min(d,f)<=max(u,b) for a,b,c,f in text_boxes.values()),
               "替换图标可能遮字 "+key)
        group.insert(list(group).index(shapes[0]),use)
        for shape in shapes:
            group.remove(shape)
    bindings, symbols, assigned = [],{},{}
    for i,row in enumerate(cfg["beacons"]):
        if not panel_matches(cfg,item,row["plate"]):
            continue
        key,loc,asset = row["station"],row["locator"],row["asset_key"]
        names = {asset,key} - {None,""}
        aliases = names|{loc.lstrip("#")}
        matched = [n for n in visible if kind(n) in PLACEHOLDERS|{"g","text"} and
                   (n.get("data-asset") in aliases or n.get("id") in names or names.intersection(n.get("class","").split())
                    or kind(n)=="rect" and request(n) in aliases)]
        if not matched and names:
            matched = [n for n in visible if kind(n)=="text" and "".join(n.itertext()).strip() in names]
        existing = [n for n in visible if kind(n)=="use" and
                    (n.get("href",n.get(XLINK)) in (loc,"#"+loc.lstrip("#")) or n.get("data-asset") in aliases)]
        if not matched and not existing:
            if any(value and panel_matches(cfg,item,plate) for plate,value in row["required"].items()):
                if ".svg" in loc.lower() and not resolve(inbox,loc.partition("#")[0]).is_file():
                    demand(row["record"].get("inline_svg"),"必需素材缺源文件和矢量快照 "+loc)
            continue
        if loc not in symbols:
            symbols[loc] = resource_symbol(root,inbox,loc,row)
        sym = symbols[loc]
        for use in existing:
            use.set("href" if use.get("href") else XLINK,"#"+sym)
        stations, replaced = [],0
        for j,node in enumerate(matched):
            if node in assigned:
                demand(assigned[node]==i,"同一占位收到冲突素材 "+str(key))
                continue
            if any(parents[use] is node and use.get("data-asset")==asset for use in existing):
                continue
            group,shapes = geometry(node)
            hosts = [n for n in shapes if card(n)]
            if len(hosts)>1 and node in text_boxes:
                l,u,r,d = text_boxes[node]
                hosts = [n for n in hosts for a,b,c,f in [bounds(n,frames[n])] if a<=l<r<=c and b<=u<d<=f]
            demand(len(hosts)<=1,"分组无法唯一定位卡片 "+str(key))
            if not hosts and kind(group)=="g":
                demand(not any(n in assigned for n in shapes),"同一占位收到冲突素材 "+str(key))
                replace(group,shapes,sym,asset)
                assigned.update(dict.fromkeys(shapes,i))
                replaced += 1
                continue
            demand(hosts or len(shapes)==1 and kind(shapes[0])=="rect","分组无法唯一定位卡片 "+str(key))
            host = (hosts or shapes)[0]
            host_id = host.get("id") or f"post-{i+1}-{j+1}"
            if not host.get("id"):
                ids = {n.get("id") for n in root.iter()}
                while host_id in ids:
                    host_id += "-1"
            if host_id in stations:
                continue
            demand(request(host) in aliases|{"",sym},"一张卡片收到冲突素材 "+str(key))
            host.attrib.update({"id":host_id,"data-icon":sym,"data-beacon-span":str(row["span"]),
                                "data-beacon-key":asset,"data-beacon-source":loc.lstrip("#")})
            assigned[host] = i
            stations.append(host_id)
            local = [n for n in existing if parents[n] is parents[host] and not n.get("data-card")]
            if len(local)==1:
                local[0].set("data-card",host_id)
        bindings.append(dict(index=i,panel=item,symbol=sym,asset=asset,stations=stations,replaced=replaced))
    return bindings


def count_beacons(dst,bindings):
    found = []
    def walk(n):
        if kind(n) in LOCK:
            return
        if kind(n)=="use":
            found.append((n.get("href",n.get(XLINK)),n.get("data-card"),n.get("data-asset")))
        for c in n:
            walk(c)
    walk(X.parse(dst).getroot())
    results = []
    for binding in bindings:
        sym = binding["symbol"]
        hits = [(card,key) for link,card,key in found if link=="#"+sym]
        stations = binding["stations"]
        if stations or binding["replaced"]:
            cards = [card for card,_ in hits if card in stations]
            uses = sum(not card and key==binding["asset"] for card,key in hits)
            demand(sorted(cards)==sorted(stations) and uses==binding["replaced"],"素材实例数或归属错误 "+sym)
            count = len(cards)+uses
        else:
            count = len(hits)
        results.append(dict(binding,observed=count))
    for sym in {b["symbol"] for b in results}:
        demand(sum(b["observed"] for b in results if b["symbol"]==sym)==sum(link=="#"+sym for link,_,_ in found),
               "素材实例数或归属错误 "+sym)
    return results


def station_source(p,cfg,item):
    """Reconstruct the audited source from originals, never from a previous delivery."""
    src = resolve(p.inbox,item)
    work = workdir(p.job,p.inbox,p.out)
    if item in cfg.get("pressure_tracks",{}):
        root,route = wind_chart(cfg["pressure_tracks"][item],cfg),"pressure_transect"
    elif src.is_file():
        root,route = X.fromstring(read_text(src)),"front_lock" if cfg.get("front_lock") else "surface_chart"
    else:
        echo = next((resolve(folder/"radar_returns",item).with_suffix(ext) for ext in (".svg",".png",".jpg",".jpeg")
                     for folder in (work,p.inbox) if resolve(folder/"radar_returns",item).with_suffix(ext).is_file()),None)
        if echo is None and item in cfg.get("radar_archive",{}):
            payload = cfg["radar_archive"][item]
            demand(payload["suffix"] in (".svg",".png",".jpg",".jpeg"),"回填后缀异常")
            echo = resolve(work/"radar_returns",item).with_suffix(payload["suffix"])
            echo.parent.mkdir(parents=True,exist_ok=True)
            echo.write_bytes(base64.b64decode(payload["echo"],validate=True))
        if echo is None:
            return src,"radar_gap",[]
        if echo.is_relative_to(work):
            cfg.setdefault("radar_archive",{})[item] = dict(suffix=echo.suffix,echo=base64.b64encode(echo.read_bytes()).decode())
        if echo.suffix==".svg":
            root,route = X.fromstring(read_text(echo)),"vector_echo"
        else:
            root,route = raster_echo(echo),"raster_echo"
        request = cfg.get("air_returns",{}).get(item,{})
        x,y,w,h = viewport(root)
        if request.get("aspect"):
            a,b = request["aspect"]
            demand(abs(w*b/(h*a)-1)<=.02,"回填画幅比例偏差超过 2%")
        if route=="vector_echo":
            labels = ["".join(n.itertext()).strip() for n in root.iter() if kind(n)=="text"]
            demand(all(t in labels for t in request.get("legends",[])),"回填缺少必需标签")
            ids = {n.get("id") for n in root.iter()}
            demand(all(t in ids for t in request.get("objects",[])),"回填缺少必需对象")
    bindings = attach_assets(root,p.inbox,cfg,item) if route!="raster_echo" else []
    if route in ("surface_chart","front_lock") and not bindings:
        return src,route,bindings
    dest = resolve(work/"chart_staging",item)
    dest.parent.mkdir(parents=True,exist_ok=True)
    X.ElementTree(root).write(dest,encoding="utf-8",xml_declaration=True)
    return dest,route,bindings


def station_files(p,cfg,panels,needs):
    def write(path,payload):
        path.write_bytes((json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode())
    if cfg.get("front_lock"):
        for name in ("style.json","assets_map.json"):
            shutil.copyfile(p.inbox/name,p.out/name)
    else:
        profile = {k:cfg[k] for k in ("palette","face","sizes","stroke","connector_width")}
        for key in ("palette_list","extra_palette","identity_colors","class_colors","role_colors",
                    "effect_colors","color_remapping","icon_bindings","icons"):
            if cfg.get(key):
                profile[key] = cfg[key]
        profile.update(surface_albedo=cfg["background"],cloud_radius=cfg["corner_radius"])
        if cfg.get("weather_symbols"):
            profile["weather_symbols"] = cfg["weather_symbols"]
        profile["palette"] = dict(profile["palette"])
        for k,a in cfg["alpha"].items():
            if float(a)!=1:
                color = cfg["palette"][k]
                profile["palette"][k] = "rgba("+",".join(str(int(color[i:i+2],16)) for i in (1,3,5))+","+a+")"
        write(p.out/"style.json",profile)
        if (p.inbox/"assets_map.json").is_file():
            exported = load_json(p.inbox/"assets_map.json")
            for (_,record),row in zip(asset_records(exported),cfg["beacons"]):
                if ".svg" not in row["locator"].lower():
                    continue
                if "snapshot" not in row:
                    path = resolve(p.inbox,row["locator"].partition("#")[0])
                    if not path.is_file() and not row["record"].get("inline_svg"):
                        continue
                    resource_symbol(X.Element(SVG+"svg"),p.inbox,row["locator"],row)
                record.update(row["snapshot"])
            write(p.out/"assets_map.json",exported)
        else:
            mapped = []
            for name,panel in panels.items():
                if panel.get("restored_source"):
                    continue
                root = X.parse(resolve(p.out,name)).getroot()
                for n in root.iter():
                    if kind(n)=="use":
                        mapped.append(dict(plate=name,station=n.get("data-card") or n.get("id"),
                                           symbol=n.get("href",n.get(XLINK))))
            write(p.out/"assets_map.json",mapped)
    if cfg["export_terms"]:
        shutil.copyfile(resolve(p.inbox,cfg.get("terms","terms.csv")),p.out/"terms.csv")
    write(p.out/"isobar_index.json",panels)
    with (p.out/"front_lexicon.csv").open("w",encoding="utf-8",newline="") as f:
        table = csv.writer(f,lineterminator="\n")
        table.writerow(["plate","from","to","observations"])
        for name,row in panels.items():
            for word,count in row.get("terms",{}).items():
                table.writerow([name,word,cfg["glossary"][word],count])
    write(workdir(p.job,p.inbox,p.out)/"squall_call.json",needs)


def reword(text, pattern, glossary, tally):
    # Keep the tspan boundaries, including tails, even when a term crosses them.
    fields = []
    def scan(part):
        if part.text:
            fields.append((part,"text"))
        for child in part:
            scan(child)
            if child.tail:
                fields.append((child,"tail"))
    scan(text)
    line = "".join(getattr(node, attr) for node, attr in fields)
    spans = list(pattern.finditer(line))
    offset = 0
    for node, attr in fields:
        old = getattr(node,attr)
        end, pos, fragments = offset+len(old), offset, []
        for m in spans:
            if m.end() <= offset or m.start() >= end:
                continue
            if m.start() >= offset:
                fragments.extend((line[pos:m.start()], glossary[m[0]]))
                tally[m[0]] = tally.get(m[0],0)+1
            pos = max(pos,m.end())
        setattr(node, attr, "".join(fragments)+line[pos:end])
        offset = end


def recolor(src, dst, cfg, glossary):
    tree = X.ElementTree(inline_weather(X.fromstring(read_text(src))))
    background = canvas_layer(tree.getroot(),cfg)
    targets, markers, alpha = drawing(tree.getroot(),cfg)
    changes = {}
    expr = term_pattern(glossary)
    def walk(n):
        if kind(n) in LOCK:
            return
        target = targets.get(n)
        if kind(n) == "text" and expr:
            reword(n,expr,glossary,changes)
        if target:
            apply_style(n,target)
        for item in n:
            walk(item)
    walk(tree.getroot())
    tint_markers(tree.getroot(),cfg,markers)
    bindings = icon_plan(tree.getroot(),cfg)
    dst.parent.mkdir(parents=True,exist_ok=True)
    tree.write(dst, encoding="utf-8",xml_declaration=True)
    return dict(terms=changes, effective_opacity=alpha, markers=markers,
                background_inserted=background, icon_bindings=bindings,
                sha256=hashlib.sha256(dst.read_bytes()).hexdigest())


def write_audit(out,cfg,panels,issues):
    """Human report and machine-readable rows use the same per-panel evidence."""
    names = cfg["aux"]
    report,audit = (resolve(out,names[k]) for k in ("report","audit"))
    for path in (report,audit):
        path.parent.mkdir(parents=True,exist_ok=True)
    lines = ["# 系列图样式与术语核验","",
             f"本批有 {len(cfg['panels'])} 幅源图。统一使用 {cfg['face']}，标题字号 {cfg['sizes']['title']}，"
             f"标签字号 {cfg['sizes']['label']}，描边宽 {cfg['stroke']}，连线宽 {cfg['connector_width']}，卡片圆角上限 {cfg['corner_radius']:g}，底色 {cfg['background']}。","",
             "|图稿|替换次数|补底色|新增图标|渲染|状态|","|---|---:|---|---:|---|---|"]
    with audit.open("w",encoding="utf-8",newline="") as f:
        writer = csv.writer(f,lineterminator="\n")
        writer.writerow(["source","output","object","metric","value"])
        for item in cfg["panels"]:
            name = cfg["targets"][item]
            row = panels.get(name,{})
            engine = row.get("render",{}).get("engine","未渲染")
            state = ("缺图" if not row else "已回退" if row.get("restored_source") else
                     "位图不可拆字，待人工复读" if row["airway"]=="raster_echo" else "已核验")
            count = sum(row.get("terms",{}).values())
            inserted = "是" if row.get("background_inserted") else "否"
            icons = row.get("icon_bindings",[])
            replacements = [b for b in row.get("beacons",[]) if b["replaced"]]
            icon_count = len(icons)+sum(b["replaced"] for b in replacements)
            safe = name.replace("|",r"\|").replace("\n"," ")
            lines.append(f"|{safe}|{count}|{inserted}|{icon_count}|{engine}|{state}|")
            for field,value in (("engine",engine),("background_inserted",inserted),("sha256",row.get("sha256","")),("status",state)):
                writer.writerow([item,name,"",field,value])
            for field in ("terms","markers","effective_opacity"):
                for key,value in row.get(field,{}).items():
                    writer.writerow([item,name,key,field,value])
            for binding in replacements:
                writer.writerow([item,name,binding["asset"],"replaced",binding["replaced"]])
            for icon in icons:
                writer.writerow([item,name,icon["card"],"symbol",icon["symbol"]])
    if cfg.get("contact_sheet"):
        lines.extend(["","工作区并排复检图见 `vector-review/contact_sheet.png`。请核对遮挡、裁切、跨图同色、箭头可见性与文字归属。"])
    lines.extend(["","## 核验边界","",
                  "术语按原始文字最长匹配且只替换一次。核对箭头、符号、位置和透明度，保留不可交付项的原因。"
                  "几何框按字宽与路径控制点估计，须复看实际字体和曲线。geometry 表示未取得像素预览。"])
    lines.extend("- "+msg for msg in issues)
    report.write_bytes(("\n".join(lines)+"\n").encode())


@publish_guard
def deliver(job, inbox, out):
    p = SimpleNamespace(job=job,inbox=inbox,out=out)
    case = load_json(p.inbox/"case.json")
    keys, files = contract(case)
    keys -= {"all_present","delivery_audit"}
    files = [v.removeprefix("/app/output/") for v in files]
    temp = workdir(job,inbox,out)/"vector-review"
    record = dict.fromkeys(keys)
    record.update(case_id=case["case_id"],status="partial",uncertainty=["尚未完成系列核验"])
    p.out.mkdir(parents=True, exist_ok=True)
    def save():
        (p.out/"result.json").write_bytes((json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode())
    save()
    try:
        cfg, glossary = settings(p)
        facts = dict(panels={}, palette=cfg["palette"], face=cfg["face"], sizes=cfg["sizes"], stroke=cfg["stroke"],
                     connector_width=cfg["connector_width"],palette_list=cfg["palette_list"],extra_palette=cfg["extra_palette"],
                     background=cfg["background"],corner_radius=cfg["corner_radius"],**cfg["aux"])
        issues,needs,counts,warnings,sheets = [],[],[],[],[]
        cfg["glossary"] = glossary
        for item in cfg["panels"]:
            name = cfg["targets"][item]
            try:
                src,route,bindings = station_source(p,cfg,item)
            except Exception as exc:
                issues.append(item+" "+str(exc))
                continue
            dst = resolve(p.out,name)
            demand(src.suffix.lower()==".svg" and dst.suffix.lower()==".svg", "只接受 SVG 图稿")
            if not src.is_file():
                call = cfg.get("air_returns",{}).get(item,{})
                task = p.inbox/"task.md"
                needs.append(dict(plate=name,airway=route,return_path="radar_returns/"+item,face=cfg["face"],
                                  sizes=cfg["sizes"],palette=cfg["palette"],surface_albedo=cfg["background"],
                                  aspect=call.get("aspect",[16,9]),objects=call.get("objects",[]),
                                  legends=call.get("legends",[]),instruction=read_text(task) if task.is_file() else case.get("task",""),
                                  note="保留原始单位、上下标与箭头方向。矢量文字优先，位图需另核字。"))
                issues.append("缺图，已登记生图需求 " + item)
                continue
            try:
                details = recolor(src,dst,cfg,glossary)
                details.update(airway=route,beacons=count_beacons(dst,bindings),
                               source_pressure=hashlib.sha256(src.read_bytes()).hexdigest())
                counts.extend(details["beacons"])
                margins = []
                risks = review(src,dst,cfg,glossary,details,margins)
                rendered = preview(dst,resolve(temp,item+".png"))
                details["render"] = rendered
                if rendered["engine"]!="geometry":
                    sheets.append((name,resolve(temp,item+".png")))
                if rendered.get("caution"):
                    margins.append(rendered["caution"])
                if rendered.get("warning"):
                    margins.append(rendered["warning"])
                warnings.extend(name+" "+message for message in dict.fromkeys(margins))
                if rendered["engine"]=="geometry":
                    details["limitations"] = [rendered["warning"]]
                elif not risks and item in cfg["previews"]:
                    filename = cfg["previews"][item]
                    target = resolve(p.out,filename)
                    target.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(resolve(temp,item+".png"),target)
                    details["preview"] = filename
                if route=="raster_echo":
                    details.setdefault("limitations",[]).append("位图自包含回填，文字与对象不可单独编辑，内容须人工核验")
                if risks:
                    issues.extend(item+" "+risk for risk in risks)
                    dst.write_bytes(src.read_bytes())
                    details = dict(restored_source=True,sha256=hashlib.sha256(dst.read_bytes()).hexdigest(),
                                   rejected=risks)
                facts["panels"][name] = details
            except Exception as exc:
                issues.append(item+" "+str(exc))
                if dst.is_file():
                    dst.write_bytes(src.read_bytes())
                    facts["panels"][name] = dict(restored_source=True,sha256=hashlib.sha256(src.read_bytes()).hexdigest())
        try:
            cfg["contact_sheet"] = contact_sheet(sheets,resolve(temp,"contact_sheet.png"))
        except (ImportError,OSError,RuntimeError,ValueError) as exc:
            warnings.append("工作区并排复检图未生成 "+str(exc))
        station_files(p,cfg,facts["panels"],needs)
        facts["squall_calls"] = needs
        try:
            facts["beacon_totals"] = beacon_totals(cfg,counts)
        except ValueError as exc:
            facts["beacon_totals"] = []
            issues.append(str(exc))
        facts["source_files"] = {v:k for k,v in cfg["targets"].items()}
        frozen = job
        if cfg.get("radar_archive"):
            frozen = workdir(job,inbox,out)/"radar_rewind.json"
            frozen.write_bytes((json.dumps(dict(load_json(job),radar_archive=cfg["radar_archive"]),ensure_ascii=False, allow_nan=False)+"\n").encode())
        facts["rewind_isobars"] = write_reproduction(out,"vector_dye.py",frozen,inbox,verifier="motif_guard.py",filename="rewind_isobars.py")
        known = {"result.json",*barometer_files(cfg),*facts["panels"]}
        known.update(row["preview"] for row in facts["panels"].values() if "preview" in row)
        absent = (set(files) | set(cfg.get("wanted",[]))) - known
        facts["pending"] = sorted(absent)
        issues.extend("待补交 "+s for s in sorted(absent))
        record.update(facts)
        for k,v in cfg.get("bind",{}).items():
            demand(k not in ("case_id","status","uncertainty"), "固定键不可重绑")
            record[k] = facts[v]
        issues.extend("未填 "+k for k in keys if record[k] is None)
        write_audit(out,cfg,facts["panels"],issues)
        record.update(uncertainty=issues,warnings=warnings,status="partial" if issues else "completed")
    except Exception as exc:
        record["uncertainty"] = [f"{type(exc).__name__}: {exc}"]
    save()
    return 2 if record["status"] == "partial" else 0


if __name__ == "__main__":
    if __package__:
        from .flight_io import entry_tools
    else:
        from flight_io import entry_tools
    entry_tools(infer_plan)
    args = cli(build=True)
    if args is None:
        sys.exit(auto_run(deliver,"isobars.json",infer_plan))
    sys.exit(run_cli(deliver,**vars(args)))
