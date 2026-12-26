import sys; sys.dont_write_bytecode = True
import base64, csv, hashlib, json, math, re, shutil
from xml.etree import ElementTree as X
from types import SimpleNamespace
if __package__:
    from .motif_guard import LOCK, cli, demand, kind, drawing, apply_style, tint_markers, resolve, review, settings
    from .motif_guard import infer_plan, normalize_palette, collision_issues, canvas_layer, icon_plan, inline_weather
    from .motif_guard import viewport, number, background_rect, beacon_totals, barometer_files, term_pattern
    from .flight_io import auto_requested, auto_run, load_json, read_text, publish_guard, run_cli, contract, workdir, write_reproduction
    from .pigment_math import preview
else:
    from motif_guard import LOCK, cli, demand, kind, drawing, apply_style, tint_markers, resolve, review, settings
    from motif_guard import infer_plan, normalize_palette, collision_issues, canvas_layer, icon_plan, inline_weather
    from motif_guard import viewport, number, background_rect, beacon_totals, barometer_files, term_pattern
    from flight_io import auto_requested, auto_run, load_json, read_text, publish_guard, run_cli, contract, workdir, write_reproduction
    from pigment_math import preview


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


def resource_symbol(root,inbox,locator):
    if ".svg" not in locator.lower():
        return locator.removeprefix("#")
    path,_,fragment = locator.partition("#")
    resource = resolve(inbox,path)
    name = "beacon-"+hashlib.sha256(locator.encode()).hexdigest()[:12]
    if any(n.get("id")==name for n in root.iter()):
        return name
    asset = inline_weather(X.fromstring(read_text(resource)))
    if fragment:
        asset = next((n for n in asset.iter() if n.get("id")==fragment and kind(n)=="symbol"),None)
        demand(asset is not None,"素材库缺符号 "+fragment)
    demand(all(kind(n) not in ("script","foreignObject") for n in asset.iter()),"外部素材不可含活动内容")
    defs = next((n for n in root if kind(n)=="defs"),None)
    if defs is None:
        defs = X.Element(SVG+"defs")
        root.insert(0,defs)
    refs = {n.get("id"):name+"-"+n.get("id") for n in asset.iter() if n.get("id")}
    for node in asset.iter():
        if node.get("id"):
            node.set("id",refs[node.get("id")])
        for key,val in list(node.attrib.items()):
            if key in ("href",XLINK):
                demand(val.startswith("#") and val[1:] in refs,"素材含外部引用")
                node.set(key,"#"+refs[val[1:]])
            elif "url(" in val:
                node.set(key,re.sub(r"url\(#([^)]+)\)",lambda m:"url(#"+refs[m[1]]+")",val))
    box = asset.get("viewBox") or "0 0 "+str(number(asset,"width"))+" "+str(number(asset,"height"))
    demand(min(float(v) for v in re.split(r"[,\s]+",box)[-2:])>0,"素材首选提供 viewBox")
    asset.tag = SVG+"symbol"
    asset.attrib.update(id=name,viewBox=box)
    defs.append(asset)
    return name


def attach_assets(root,inbox,cfg,item):
    parents = {child:n for n in root.iter() for child in n}
    def card(node):
        while node is not None:
            if kind(node)=="rect":
                return node
            if kind(node) in ("g","svg"):
                candidates = [v for v in node if kind(v)=="rect" and v is not background_rect(root)]
                if len(candidates)==1:
                    return candidates[0]
                if len(candidates)>1:
                    break
            node = parents.get(node)
        return None
    visible = []
    def walk(n):
        if kind(n) not in LOCK:
            visible.append(n)
            for c in n:
                walk(c)
    walk(root)
    bindings = []
    for i,row in enumerate(cfg["beacons"]):
        if row["plate"] and row["plate"] not in (item,cfg["targets"][item]):
            continue
        key,loc = row["station"],row["locator"]
        matched = [n for n in visible if key and kind(n)!="use" and (n.get("id")==key or key in n.get("class","").split())]
        if not matched:
            matched = [n for n in visible if kind(n)=="text" and "".join(n.itertext()).strip()==key]
        existing = [n for n in visible if kind(n)=="use" and n.get("href",n.get(XLINK)) in (loc,"#"+loc.lstrip("#"))]
        if not matched and not existing:
            continue
        sym = resource_symbol(root,inbox,loc)
        for use in existing:
            use.set("href" if use.get("href") else XLINK,"#"+sym)
        stations = []
        for j,node in enumerate(matched):
            host = card(node)
            demand(host is not None,"分组无法唯一定位卡片 "+str(key))
            host_id = host.get("id") or f"post-{i+1}-{j+1}"
            if host_id in stations:
                continue
            demand(host.get("data-icon",sym).lstrip("#")==sym,"一张卡片收到冲突素材 "+str(key))
            host.attrib.update({"id":host_id,"data-icon":sym,"data-beacon-span":str(row["span"])})
            stations.append(host_id)
            local = [n for n in existing if parents[n] is parents[host] and not n.get("data-card")]
            if len(local)==1:
                local[0].set("data-card",host_id)
        bindings.append(dict(index=i,symbol=sym,stations=stations))
    return bindings


def count_beacons(dst,bindings):
    found = []
    def walk(n):
        if kind(n) in LOCK:
            return
        if kind(n)=="use":
            found.append((n.get("href",n.get(XLINK)),n.get("data-card")))
        for c in n:
            walk(c)
    walk(X.parse(dst).getroot())
    grouped = {}
    for b in bindings:
        grouped.setdefault(b["symbol"],set()).update(b["stations"])
    for sym,stations in grouped.items():
        hits = [card for link,card in found if link=="#"+sym]
        if stations:
            demand(len(hits)==len(stations) and set(hits)==stations,"素材实例数或归属错误 "+sym)
    return [dict(b,observed=sum(link=="#"+b["symbol"] and (not b["stations"] or card in b["stations"])
                               for link,card in found)) for b in bindings]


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
        profile = {k:cfg[k] for k in ("palette","face","sizes","stroke")}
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
            write(p.out/"assets_map.json",load_json(p.inbox/"assets_map.json"))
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
             f"标签字号 {cfg['sizes']['label']}，线宽 {cfg['stroke']}，卡片圆角上限 {cfg['corner_radius']:g}，底色 {cfg['background']}。","",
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
            safe = name.replace("|",r"\|").replace("\n"," ")
            lines.append(f"|{safe}|{count}|{inserted}|{len(icons)}|{engine}|{state}|")
            for field,value in (("engine",engine),("background_inserted",inserted),("sha256",row.get("sha256","")),("status",state)):
                writer.writerow([item,name,"",field,value])
            for field in ("terms","markers","effective_opacity"):
                for key,value in row.get(field,{}).items():
                    writer.writerow([item,name,key,field,value])
            for icon in icons:
                writer.writerow([item,name,icon["card"],"symbol",icon["symbol"]])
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
                     background=cfg["background"],corner_radius=cfg["corner_radius"],**cfg["aux"])
        issues,needs,counts,warnings = [],[],[],[]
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
            frozen.write_bytes((json.dumps(dict(load_json(job),radar_archive=cfg["radar_archive"]),ensure_ascii=False)+"\n").encode())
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
