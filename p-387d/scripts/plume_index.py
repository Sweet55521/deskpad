import sys; sys.dont_write_bytecode = True
import argparse, ast, csv, difflib, hashlib, io, json, os, re, shutil, subprocess
from decimal import Decimal, localcontext
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED
if __package__:
    from .flight_io import load_json, read_text, sha
else:
    from flight_io import load_json, read_text, sha

MODULES = ("launch","signal","horizon","questions")
TITLES = ("开场衔接","核心解读","限定过渡","问答预案")


def packed(value):
    return (json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode()


def source_index(path,page_text):
    pages = page_text(path)
    if not any(s.strip() for s in pages):
        raise ValueError("原文无文本层，待 OCR，未推断页内证据")
    result = []
    for i,text in enumerate(pages,1):
        legends = [s.strip() for s in text.splitlines() if re.match(
            r"^\s*(?:Fig(?:ure)?\.?|Table|图|表)\s*[A-Z]?\d+",s,re.I)]
        result.append(dict(leaf=i,body=text,captions=legends))
    return dict(paper=path.name,sha256=sha(path),pages=result)


def read_skin(path,presentation):
    if not path:
        return presentation()
    if path.suffix.lower()!=".potx":
        return presentation(path)
    data = io.BytesIO()
    with ZipFile(path) as z, ZipFile(data,"w",ZIP_DEFLATED) as out:
        for name in z.namelist():
            body = z.read(name)
            if name=="[Content_Types].xml":
                body = body.replace(b"presentationml.template.main+xml",b"presentationml.presentation.main+xml")
            out.writestr(name,body)
    return presentation(io.BytesIO(data.getvalue()))


def font_names():
    names = set()
    if shutil.which("fc-list"):
        try:
            listing = subprocess.check_output(["fc-list",":","family"],timeout=12)
            names.update(v.strip().casefold() for line in listing.decode("utf-8","replace").splitlines() for v in line.split(","))
        except (OSError,subprocess.SubprocessError):
            pass
    return names


def portrait(path,face):
    found = font_names()
    used,decorations,backgrounds = {face},[],[]
    result = dict(source=path.name if path else None,sha256=sha(path) if path else None)
    if path:
        with ZipFile(path) as z:
            size = ET.fromstring(z.read("ppt/presentation.xml")).find("{*}sldSz")
            result["extent_emu"] = [int(size.get(k)) for k in ("cx","cy")]
            themes = sorted(p for p in z.namelist() if re.fullmatch(r"ppt/theme/theme\d+\.xml",p))
            scheme = {}
            if themes:
                theme = ET.fromstring(z.read(themes[0]))
                scheme = {n.tag.split("}")[-1]:n[0].get("lastClr",n[0].get("val")) for n in theme.find(".//{*}clrScheme") if len(n)}
                for latin in theme.iterfind(".//{*}latin"):
                    used.add(latin.get("typeface",""))
            for part in sorted(z.namelist()):
                if not part.startswith(("ppt/slideMasters/","ppt/slideLayouts/","ppt/slides/")) or not part.endswith(".xml"):
                    continue
                tree = ET.fromstring(z.read(part))
                mapping = tree.find("./{*}clrMap")
                if mapping is not None:
                    scheme.update({k:scheme.get(v,v) for k,v in mapping.items()})
                bg = tree.find("./{*}cSld/{*}bg")
                if bg is not None:
                    n = next((n for n in bg.iter() if n.tag.split("}")[-1] in ("srgbClr","schemeClr")),None)
                    if n is not None:
                        color = scheme.get(n.get("val"),n.get("val"))
                        if re.fullmatch("[0-9A-Fa-f]{6}",color or ""):
                            rgb = [int(color[j:j+2],16) for j in (0,2,4)]
                            backgrounds.append(dict(part=part,rgb=color,dark=sum(a*b for a,b in zip(rgb,(.299,.587,.114)))<128))
                for prop in tree.iter():
                    if prop.tag.split("}")[-1] in ("latin","ea"):
                        used.add(prop.get("typeface",""))
                if part.startswith("ppt/slides/"):
                    continue
                for obj in tree.findall("./{*}cSld/{*}spTree/*"):
                    if obj.find(".//{*}ph") is not None:
                        continue
                    tr = obj.find(".//{*}xfrm")
                    if tr is not None:
                        pos,size = tr.find("{*}off"),tr.find("{*}ext")
                        if pos is not None and size is not None:
                            box = [int(e.get(k)) for e,k in ((pos,"x"),(pos,"y"),(size,"cx"),(size,"cy"))]
                            if min(box[2:])>0:
                                decorations.append(dict(part=part,emu=box))
    fonts = sorted(n for n in used if n and not n.startswith("+"))
    return dict(result,protected=decorations,backgrounds=backgrounds,fonts=fonts,
                missing_fonts=[n for n in fonts if n.casefold() not in found] if found else None)


def station_scan(plan,inp,work,audit):
    work.mkdir(exist_ok=True,parents=True)
    index = source_index(audit.under(inp,plan["paper"]),audit.page_text)
    skin = plan.get("skin") or plan.get("seed_deck")
    profile = portrait(audit.under(inp,skin) if skin else None,plan.get("face","Noto Sans CJK SC"))
    if plan.get("seed_deck"):
        profile["seed_sha256"] = sha(audit.under(inp,plan["seed_deck"]))
    for name,obj in (("column_air.json",index),("sky_frame.json",profile)):
        (work/name).write_bytes(packed(obj))
    return index,profile


def transect(audit):
    ap = argparse.ArgumentParser(description="只提取物理页证据与模板画像")
    ap.add_argument("--input",type=Path,default=Path("/input"))
    ap.add_argument("--work",type=Path,default=Path("/app/work"))
    opt = ap.parse_args(sys.argv[2:])
    root,work = opt.input.resolve(),opt.work.resolve()
    if work.is_relative_to(root) or root.is_relative_to(work):
        raise ValueError("探测工作区须与原件分开")
    plan = load_json(root/"case.json")
    for key,exts in (("paper",(".pdf",".md",".txt",".tex")),("skin",(".pptx",".potx"))):
        if key=="skin" and plan.get("template"):
            plan["skin"] = plan["template"]
        if not plan.get(key):
            matches = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.suffix.lower() in exts and
                       p.name.lower() not in ("task.md","readme.md") and p.relative_to(root).as_posix()!=plan.get("seed_deck")]
            if len(matches)==1:
                plan[key] = matches[0]
            elif matches or key=="paper":
                raise ValueError("请明确指定 "+key)
    index,profile = station_scan(plan,root,work,audit)
    print(json.dumps(dict(pages=len(index["pages"]),template=profile["source"]),ensure_ascii=False))
    return 0


def formula(item,excerpt,quantities):
    source = [(Decimal(n),u) for n,u in quantities]
    values = {key:Decimal(str(v)) for key,v in item["readings"].items()}
    if not values or len(values)>12 or len(item["rule"])>140:
        raise ValueError("推导需少量具名原始读数")
    for key,value in values.items():
        if not value.is_finite() or not any(value==num for num,u in source):
            raise ValueError("推导操作数缺少引文依据 "+key)
    units = {u for n,u in source if u and n in values.values()}
    if len(units)>1 or (units and item.get("unit") not in (None,"","1",*units)):
        raise ValueError("推导操作数单位不一致")
    root = ast.parse(item["rule"],mode="eval")
    seen = set()
    def evaluate(node):
        if isinstance(node,ast.Name) and node.id in values:
            seen.add(node.id)
            return values[node.id]
        if isinstance(node,ast.BinOp) and isinstance(node.op,(ast.Add,ast.Sub,ast.Mult,ast.Div)):
            a,b = evaluate(node.left),evaluate(node.right)
            if isinstance(node.op,ast.Add):
                return a+b
            if isinstance(node.op,ast.Sub):
                return a-b
            if isinstance(node.op,ast.Mult):
                return a*b
            if not b:
                raise ValueError("推导分母为零")
            return a/b
        raise ValueError("推导仅接受已绑定名称与四则运算")
    with localcontext() as ctx:
        ctx.prec = 36
        outcome = evaluate(root.body)
    unit = item.get("unit","")
    if seen!=set(values) or not outcome.is_finite() or outcome!=Decimal(str(item["answer"])):
        raise ValueError("推导公式与声明结果不符")
    if isinstance(root.body.op if isinstance(root.body,ast.BinOp) else None,ast.Div):
        if unit not in ("","1"):
            raise ValueError("比率须以同量纲读数相除并声明为无量纲")
    elif not unit or unit not in excerpt:
        raise ValueError("推导单位未溯源")
    return str(item["answer"]),unit


def notes(row):
    speech = row["speech"]
    if isinstance(speech,str):
        # 旧单段讲稿作核心解读，补充定位与讨论线索，不添加科学断言。
        speech = dict(launch="先用页脚的出处定位原始材料。",
                      signal=speech,horizon=row.get("air_limit") or "把解读限定在引文所述范围内。",
                      questions="若问能否推广，请说明还需核对哪些观测条件。")
    if (not isinstance(speech,dict) or set(speech)!=set(MODULES)
            or any(not isinstance(speech[k],str) or not speech[k].strip() for k in MODULES)):
        raise ValueError("讲稿须有 launch、signal、horizon、questions 四段")
    return "\n".join(title+"　"+" ".join(speech[k].strip().splitlines()) for title,k in zip(TITLES,MODULES))


def indicators(row):
    """单条或一至三格指标，兼容旧方案中的单张数值卡。"""
    if "kpi" not in row and "peak_text" not in row:
        return []
    if "kpi" in row and "peak_text" in row:
        raise ValueError("同一指标请只用 kpi 或 peak_text 声明一次")
    data = row.get("kpi",row.get("peak_text"))
    items = [data] if isinstance(data,str) else data
    if (not isinstance(items,list) or not 1<=len(items)<=3 or
            any(not isinstance(v,str) or not v.strip() or len(v.splitlines())!=1 for v in items)):
        raise ValueError("kpi 需要一条短指标或含一至三条指标的列表")
    return items


def complementary(row):
    def fold(s):
        return re.sub(r"[\W_]+","",s.casefold())
    body = [row["point"],*row.get("facts",[]),*indicators(row)]
    speech = row["speech"]
    parts = list(speech.values()) if isinstance(speech,dict) else [speech]
    for part in [*parts," ".join(parts)]:
        for line in [*body," ".join(body)]:
            a,b = fold(part),fold(line)
            if min(len(a),len(b))>=9 and (difflib.SequenceMatcher(None,a,b).ratio()>.84 or
                    (b in a and len(b)>.7*len(a))):
                raise ValueError("讲稿照抄页内要点，请补机制、边界或问答")
    if row["role"]=="result" and re.fullmatch(r"(?:结果|研究结果|结论|讨论|方法|Result[s]?|Discussion|Methods?|Conclusion[s]?)[:：]?",
                                              row["point"].strip(),re.I):
        raise ValueError("结论标题须说明发现")
    if sum(len(s) for s in row.get("facts",[]))>(185 if any(k in row for k in ("crop","bars","grid","peak_text","kpi")) else 300):
        raise ValueError("单页要点过密，请拆页")


def links(plan,index):
    records = []
    for num,r in enumerate(plan["slides"],1):
        clip = r["quote"]
        limitation = r.get("air_limit") or next((s.strip() for s in re.split(r"[,，;；]",clip)
            if re.search(r"\b(?:under|during|only|at|within)\b|仅|范围|条件|期间",s,re.I)),"原摘录未另列限定条件")
        records.append(dict(slide=num,source=plan["paper"],sha256=index["sha256"],leaf=r["leaf"],cite=r["cite"],
                            quote=clip,role=r["role"],confidence_band=r.get("confidence_band","derived" if r.get("drift_math") else "direct"),
                            point=r["point"],air_limit=limitation,drift_math=r.get("drift_math",[]),credit=r.get("credit"),
                            flow_shape=r.get("flow_shape","crosswind"),clock=r["clock"]))
        if indicators(r):
            records[-1]["kpi"] = indicators(r)
    return records


def itinerary(plan,index,profile,changes):
    evidence = links(plan,index)
    buf = io.StringIO(newline="")
    writer = csv.writer(buf,lineterminator="\n")
    writer.writerow(["slide","starting_page","old_title","new_title","layout","operation"])
    writer.writerows(changes)
    report = ["# 论文汇报证据核查","",f"原文 {plan['paper']} 共 {len(index['pages'])} 个物理页，汇报 {len(evidence)} 页，共 {plan['seconds']} 秒。",
              "","|页|主张|原文物理页|定位|类别|证据性质|条件|","|---:|---|---:|---|---|---|---|"]
    for r in evidence:
        row = [r[k] for k in ("slide","point","leaf","cite","role","confidence_band","air_limit")]
        report.append("|"+"|".join(str(x).replace("|","/").replace("\n"," ") for x in row)+"|")
    report += ["","## 投影与来源","",f"模板画像记录 {len(profile['protected'])} 处装饰区域。"]
    missing = profile["missing_fonts"]
    report.append("无法枚举系统字体，请在投影端核对。" if missing is None else
                  "需复核的字体为 "+("、".join(missing) or "无")+"。")
    for r in evidence:
        for item in r["drift_math"]:
            report.append(f"- 第 {r['slide']} 页按 {item['rule']} 推导，结果为 {item['answer']} {item.get('unit','')}。")
    report += ["","示意页只解释结构和连接。原文数值、推导量和前人基线须分别解读。逐页问答及限制见独立讲稿。"]
    return {"column_air.json":packed(index),"sky_frame.json":packed(profile),"plume_links.json":packed(evidence),
            "flight_changes.csv":buf.getvalue().encode(),"plume_brief.md":("\n".join(report)+"\n").encode()}
