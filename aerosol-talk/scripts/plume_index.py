import sys; sys.dont_write_bytecode = True
import argparse, csv, difflib, io, json, re, shutil, subprocess
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED
if __package__:
    from .flight_io import atomic_write, load_json, read_text, sha
    from .figure_sources import (PAPER_EXTS, IMAGE_EXTS, figure_box, figure_candidates,
                                 image_png, page_text, source_index)
    from .science_guard import formula
else:
    from flight_io import atomic_write, load_json, read_text, sha
    from figure_sources import (PAPER_EXTS, IMAGE_EXTS, figure_box, figure_candidates,
                                image_png, page_text, source_index)
    from science_guard import formula

MODULES = ("launch","signal","horizon","questions")
TITLES = ("开场衔接","核心解读","限定过渡","问答预案")
EN_TITLES = ("Opening", "Key finding", "Scope", "Q&A")


def packed(value):
    return (json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode()


def brief_constraints(task):
    """Free-text hints never become delivery requirements or template bindings."""
    text = str(task or "")
    hints = {}
    def pick(key, pattern):
        match = re.search(pattern, text, re.I)
        if match:
            hints[key] = match[1].strip()
    pick("audience", r"(?:audience|听众|受众|面向)\s*(?:is\b|为)?\s*[:：]?\s*([^，,。.;；\n]{2,80})")
    if "audience" not in hints:
        pick("audience", r"\bfor\s+((?:[\w-]+\s+){0,4}(?:students|researchers|scientists|experts|faculty|audience))\b")
    pick("output_name", r"(?:output(?:\s+(?:file(?:name)?|name))?|save\s+as|deliver\s+as|named|输出(?:文件)?名?|命名|另存)\s*(?:为|as\b)?\s*[:：=]?\s*[\"'‘“`]?([\w./-]+\.pptx)\b")
    lang = re.search(r"(?:language|语言|\bin\b|使用|采用|用|译为|翻译成|into)\s*[:：=]?\s*(中文|汉语|英文|英语|Chinese\b|English\b|zh\b|en\b)", text, re.I)
    if not lang:
        lang = re.search(r"(中文|汉语|英文|英语|\bChinese\b|\bEnglish\b)\s*(?:版|演讲|汇报|幻灯片|演示|讲稿|PPT|slides?\b|presentation\b|talk\b)", text, re.I)
    if lang:
        hints["language"] = "zh" if lang[1].lower() in ("中文","汉语","chinese","zh") else "en"
    count = re.search(r"(?<![\d.])(\d+)\s*[-–]?\s*(?:页(?:幻灯片)?|slides?\b)", text, re.I)
    if count and int(count[1]) > 0:
        hints["slide_count"] = int(count[1])
    for duration in re.finditer(r"(\d+(?:\.\d+)?)\s*[-–]?\s*(分钟|分(?:钟)?汇报|秒钟?|minutes?\b|mins?\b|seconds?\b|secs?\b|s\b)", text, re.I):
        before = text[max(0,duration.start()-32):duration.start()]
        after = text[duration.end():duration.end()+24]
        per = (re.search(r"(?:每(?:一)?页|(?:each|per) slide)\s*(?:约|~|≈|需|用|takes?|about|around|[:：])*\s*$", before, re.I)
               or re.match(r"\s*(?:(?:per|each|a)\s+slide\b|/\s*(?:slide\b|页)|每页)", after, re.I))
        seconds = round(float(duration[1]) * (1 if re.match("秒|s", duration[2], re.I) else 60))
        if seconds > 0:
            hints.setdefault("seconds_per_slide" if per else "seconds", seconds)
    return hints


def detect_language(task, pages):
    explicit = brief_constraints(task).get("language")
    if explicit:
        return explicit
    text = re.sub(r"(?i)(?:[\w./\\-]+)\.(?:pptx?|potx|pdf|md|json|csv|tsv|txt|png|jpe?g)\b", " ", str(task or ""))
    for source in (text, "\n".join(pages)[:50000]):
        zh = len(re.findall("[一-龥]", source))
        en = len(re.findall(r"[A-Za-z]+", source))
        if zh or en:
            return "zh" if zh >= en else "en"
    return "zh"


def case_language(case):
    for section in (case, *(case.get(k) for k in ("output_contract", "constraints", "presentation", "requirements"))):
        if isinstance(section, dict) and section.get("language") in ("zh", "en"):
            return section["language"]
    return None


def prepare_case(plan, pages, case, task=""):
    language = case_language(case)
    if language:
        plan.setdefault("language", language)
    prepare_plan(plan, pages, task or case.get("task", ""))


def prepare_plan(plan, pages, task=""):
    rows = plan.get("slides")
    total = plan.get("seconds")
    if not isinstance(rows, list) or not rows or type(total) is not int or total < len(rows):
        raise ValueError("逐页配速与目标总时长不符")
    if not all(isinstance(r,dict) for r in rows):
        raise ValueError("slides 每页应为对象")
    missing = [r for r in rows if "clock" not in r]
    fixed = [r["clock"] for r in rows if "clock" in r]
    if any(type(t) is not int or t < 1 for t in fixed):
        raise ValueError("每页应补充可讲述的解读与正整数秒数")
    left = total - sum(fixed)
    if left < len(missing) or (not missing and left):
        raise ValueError("逐页配速与目标总时长不符")
    for i, row in enumerate(missing):
        row["clock"] = left // len(missing) + int(i < left % len(missing))
    language = plan.get("language") or detect_language(task, pages)
    if language not in ("zh", "en"):
        raise ValueError("language 仅支持 zh 或 en")
    plan["language"] = language
    for row in rows:
        row["language"] = language


def _materials(inp):
    root = inp.resolve()
    return [p for p in sorted(inp.rglob("*")) if not p.is_symlink() and p.is_file()
            and p.suffix.lower() in PAPER_EXTS + IMAGE_EXTS
            and p.name.lower() not in ("task.md", "readme.md", "case.json")
            and root in p.resolve().parents]


def _task(inp):
    path = inp/"task.md"
    if path.is_file() and not path.is_symlink():
        return read_text(path)
    case = inp/"case.json"
    if case.is_file() and not case.is_symlink():
        return load_json(case).get("task", "")
    return ""


def _attachment_warning(path, exc):
    # Third-party decoder messages may contain local absolute paths or object addresses.
    # Keep the exported index portable and reproducible on an independent read-back.
    if isinstance(exc, json.JSONDecodeError):
        return f"无法解析附件：JSON 第 {exc.lineno} 行第 {exc.colno} 列格式有误"
    if isinstance(exc, ValueError) and str(exc).startswith(("加密 PDF", "缺少 PyMuPDF")):
        return str(exc)
    if isinstance(exc, UnicodeError):
        return "无法解析附件：文本编码有误"
    kind = path.suffix.lstrip(".").upper()
    return f"无法解析附件：{kind} 数据损坏或无法读取（{type(exc).__name__}）"


def inventory(inp, plan, task=None):
    """Index each material independently, preserving page positions even for scans."""
    task = _task(inp) if task is None else task
    files = _materials(inp)
    wanted = plan.get("paper")
    if wanted:
        target = (inp/wanted).resolve()
        if inp.resolve() not in target.parents:
            raise ValueError("文件超出指定目录")
    else:
        target = None
    result = dict(paper=wanted, sha256=None, pages=[], attachments=[],
                  warnings=[], brief_constraints=brief_constraints(task))
    for path in sorted(inp.rglob("*")):
        if (path.suffix.lower() in (".pptx",".potx") and not path.is_symlink()
                and path.is_file() and inp.resolve() in path.resolve().parents and not valid_skin(path)):
            result["warnings"].append(path.relative_to(inp).as_posix()+" · 模板或起始稿损坏，无法识别演示文稿部件")
    for path in files:
        name = path.relative_to(inp).as_posix()
        try:
            entry = source_index(path)
            entry["paper"] = name
            if "image" in entry:
                entry["pages"][0]["figure_candidates"][0]["crop"] = name
        except Exception as exc:
            entry = dict(paper=name, pages=[], warnings=[_attachment_warning(path, exc)])
            try:
                entry["sha256"] = sha(path)
            except OSError:
                pass
        result["warnings"].extend(f"{name} · {w}" for w in entry["warnings"])
        if path.resolve() == target:
            result.update(paper=name, sha256=entry.get("sha256"), pages=entry["pages"])
        else:
            result["attachments"].append(entry)
    if target is None:
        readable = [entry for entry in result["attachments"] if any(p["body"].strip() for p in entry["pages"])]
        documents = readable or [entry for entry in result["attachments"] if Path(entry["paper"]).suffix.lower() in PAPER_EXTS]
        papers = [entry for entry in documents if Path(entry["paper"]).suffix.lower() in (".pdf", ".txt", ".md", ".tex")]
        if len(papers or documents) == 1:
            chosen = (papers or documents)[0]
            result["attachments"].remove(chosen)
            result.update({k: chosen.get(k) for k in ("paper", "sha256", "pages")})
    if target is not None and not result["sha256"] and not any(w.startswith(str(wanted) + " · ") for w in result["warnings"]):
        result["warnings"].append("缺少或无法读取指定原件 " + str(wanted))
    return result


def _write_index(work, name, obj):
    path = work/name
    if path.is_symlink() or (path.exists() and path.stat().st_nlink > 1):
        raise ValueError("工作区存在链接，拒绝覆盖 " + name)
    atomic_write(path, packed(obj))


def digest_index(inbox, work, case, task, plan):
    source = dict(case) if isinstance(case, dict) else {}
    if isinstance(plan, dict) and plan.get("paper"):
        source["paper"] = plan["paper"]
    if isinstance(source.get("paper"), str):
        source["paper"] = source["paper"].removeprefix("/input/")
    else:
        source.pop("paper", None)
    warnings = []
    if not task and (inbox/"task.md").is_file():
        try:
            task = _task(inbox)
        except (OSError, ValueError) as exc:
            warnings.append("task.md 提示读取失败：" + str(exc))
    try:
        index = inventory(inbox, source, task)
    except ValueError as exc:
        # A bad declared source must not hide local materials during discovery.
        warnings.append("原件路径无法采用：" + str(exc))
        index = inventory(inbox, {}, task)
    index["warnings"].extend(warnings)
    _write_index(work, "column_air.json", index)
    lines = ["", "## brief_constraints（task.md 仅作提示，硬约束见 case.json、constraints 与 output_contract）",
             json.dumps(index["brief_constraints"], ensure_ascii=False),
             "", "## 物理页与 figure_candidates", "crop 为显示页归一化坐标或独立图片相对路径。"]
    for doc in [index, *index["attachments"]]:
        if not doc.get("paper"):
            continue
        lines.append(f"### {doc['paper']}")
        for p in doc["pages"]:
            prefix = f"- p. {p['leaf']}"
            if "columns" in p:
                prefix += f" · {p['data_rows']} 行 · " + " / ".join(p["columns"])
            if "image" in doc:
                prefix += f" · {doc['image']['width']} × {doc['image']['height']} px"
            lines.append(prefix + " · figure_candidates " + json.dumps(p["figure_candidates"], ensure_ascii=False))
    if index["warnings"]:
        lines.extend(["", "## warnings", *["- " + w for w in index["warnings"]]])
    return index, lines


def valid_skin(path):
    try:
        with ZipFile(path) as parts:
            for name in ("[Content_Types].xml","ppt/presentation.xml","ppt/_rels/presentation.xml.rels"):
                ET.fromstring(parts.read(name))
            return any(name.startswith("ppt/slideMasters/slideMaster") for name in parts.namelist())
    except (OSError,KeyError,ValueError,RuntimeError,ET.ParseError,BadZipFile):
        return False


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
                            if min(box[2:]) >= 0 and max(box[2:]) > 0:
                                decorations.append(dict(part=part,emu=box))
    fonts = sorted(n for n in used if n and not n.startswith("+"))
    return dict(result,protected=decorations,backgrounds=backgrounds,fonts=fonts,
                missing_fonts=[n for n in fonts if n.casefold() not in found] if found else None)


def station_scan(plan,inp,work,audit):
    work.mkdir(exist_ok=True,parents=True)
    task = _task(inp)
    index = inventory(inp,plan,task)
    if not index["paper"]:
        raise ValueError("请明确指定 paper")
    if not any(p["body"].strip() for p in index["pages"]):
        raise ValueError("原文无可读文本，待核实或 OCR：" + "；".join(index["warnings"]))
    if isinstance(plan.get("slides"),list) and plan["slides"] and plan.get("seconds") is not None:
        case = load_json(inp/"case.json") if (inp/"case.json").is_file() else {}
        prepare_case(plan,[p["body"] for p in index["pages"]],case,task)
    skin = plan.get("skin") or plan.get("seed_deck")
    profile = portrait(audit.under(inp,skin) if skin else None,plan.get("face","Noto Sans CJK SC"))
    if plan.get("seed_deck"):
        profile["seed_sha256"] = sha(audit.under(inp,plan["seed_deck"]))
    for name,obj in (("column_air.json",index),("sky_frame.json",profile)):
        _write_index(work,name,obj)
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
    if plan.get("template"):
        plan["skin"] = plan["template"]
    if not plan.get("skin"):
        matches = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.suffix.lower() in (".pptx",".potx")
                   and not p.is_symlink() and p.is_file() and root in p.resolve().parents
                   and p.relative_to(root).as_posix()!=plan.get("seed_deck") and valid_skin(p)]
        if len(matches)==1:
            plan["skin"] = matches[0]
        elif matches:
            raise ValueError("请明确指定 skin")
    index,profile = station_scan(plan,root,work,audit)
    print(json.dumps(dict(pages=len(index["pages"]),template=profile["source"]),ensure_ascii=False))
    return 0


def notes(row):
    speech = row.get("speech")
    en = row.get("language") == "en"
    if isinstance(speech, str):
        # Keep the original four-part notes for single-string legacy plans.
        if en:
            speech = dict(launch="Locate the source in the footer.", signal=speech,
                          horizon=row.get("air_limit") or "Keep the interpretation within the cited evidence.",
                          questions="Which conditions would need checking before generalizing?")
        else:
            speech = dict(launch="先用页脚的出处定位原始材料。", signal=speech,
                          horizon=row.get("air_limit") or "把解读限定在引文所述范围内。",
                          questions="若问能否推广，请说明还需核对哪些观测条件。")
    if (not isinstance(speech,dict) or not any(k in speech for k in MODULES)
            or any(not isinstance(speech[k],str) or not speech[k].strip() for k in MODULES if k in speech)):
        raise ValueError("讲稿须为非空字符串，或至少含一段 launch、signal、horizon、questions")
    return "\n".join(title+(" · " if en else "　")+" ".join(speech[k].strip().splitlines())
                     for title,k in zip(EN_TITLES if en else TITLES,MODULES) if k in speech)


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


def complementary(row, warnings=None, page=None):
    def fold(s):
        return re.sub(r"[\W_]+","",s.casefold())
    body = [row["point"],*row.get("facts",[]),*indicators(row)]
    speech = row["speech"]
    parts = [speech[k] for k in MODULES if k in speech] if isinstance(speech,dict) else [speech]
    for part in [*parts," ".join(parts)]:
        for line in [*body," ".join(body)]:
            a,b = fold(part),fold(line)
            if min(len(a),len(b))>=9 and (difflib.SequenceMatcher(None,a,b).ratio()>.84 or
                    (b in a and len(b)>.7*len(a))):
                raise ValueError("讲稿照抄页内要点，请补机制、边界或问答")
    if row["role"]=="result" and re.fullmatch(r"(?:结果|研究结果|结论|讨论|方法|Result[s]?|Discussion|Methods?|Conclusion[s]?)[:：]?",
                                              row["point"].strip(),re.I):
        raise ValueError("结论标题须说明发现")
    limit = 260 if any(k in row for k in ("crop","bars","grid","peak_text","kpi")) else 380
    if sum(len(s) for s in row.get("facts",[])) > limit and warnings is not None:
        warnings.append((f"第{page}页" if page else "本页") + f"要点超过 {limit} 字符，建议精简或拆页")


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
        if r.get("recalculation"):
            records[-1]["recalculation"] = r["recalculation"]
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
