import sys; sys.dont_write_bytecode = True
import argparse, io, json, re
from pathlib import Path
from types import SimpleNamespace
from decimal import Decimal
from xml.etree import ElementTree as X
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
if __package__:
    from .part_witness import (NS, RID, address, digest, follow, get_inputs, ghost, insist, locate,
                               old_positions, packets, preview, proof, relfile, relocation, reopen,
                               save_json, sequence, under, verify_untouched_slides_sha256, xml_integrity)
    from .flight_io import auto_requested, auto_run, contract, load_json, publish_guard, resolve_output_targets, run_cli
else:
    from part_witness import (NS, RID, address, digest, follow, get_inputs, ghost, insist, locate,
                              old_positions, packets, preview, proof, relfile, relocation, reopen,
                              save_json, sequence, under, verify_untouched_slides_sha256, xml_integrity)
    from flight_io import auto_requested, auto_run, contract, load_json, publish_guard, resolve_output_targets, run_cli


def encode_tree(tree, old=b""):
    # Preserve declarations used only in compatibility attributes.
    mappings = dict(pair for _, pair in X.iterparse(io.BytesIO(old), events=("start-ns",))) if old else {}
    for pre, uri in mappings.items():
        if pre and pre not in NS and uri not in NS.values() and not re.fullmatch("ns[0-9]+", pre):
            X.register_namespace(pre, uri)
    blob = X.tostring(tree, encoding="utf-8", xml_declaration=True)
    for pre, uri in mappings.items():
        if pre and (f"xmlns:{pre}=").encode() not in blob:
            tree.set("xmlns:" + pre, uri)
    return X.tostring(tree, encoding="utf-8", xml_declaration=True)


def zip_bytes(parts):
    buf = io.BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as out:
        for name, blob in parts.items():
            out.writestr(ZipInfo(name), blob, compress_type=ZIP_DEFLATED)
    return buf.getvalue()


def east(run, font):
    if not re.search(r"[\u3400-\u9fff]", run.findtext("a:t", "", NS)):
        return
    props = run.find("a:rPr", NS)
    if props is None:
        props = X.Element("{%s}rPr" % NS["a"])
        run.insert(0, props)
    if props.find("a:ea", NS) is None:
        ea = X.Element("{%s}ea" % NS["a"], typeface=font)
        at = next((i for i, x in enumerate(props) if x.tag.split("}")[-1] in
                   ("cs", "sym", "hlinkClick", "hlinkMouseOver", "rtl", "extLst")), len(props))
        props.insert(at, ea)


def splice(obj, op, font):
    needle, put = op["seek"], op["put"]
    insist(needle and "\n" not in put, "只接受段内替换")
    found = []
    for para in obj.findall(".//a:p", NS):
        runs = []
        for r in [*para, None]:
            if r is not None and r.tag == "{%s}r" % NS["a"]:
                runs.append(r)
                continue
            phrase = "".join(t.findtext("a:t", "", NS) for t in runs)
            if needle in phrase:
                insist(phrase.count(needle) == 1, "片段有歧义")
                found.append((runs, phrase.index(needle)))
            runs = []
    insist(len(found) == 1, "未唯一命中静态文字，禁止跨域或跨段")
    group, left = found[0]
    right, off = left + len(needle), 0
    for run in group:
        node = run.find("a:t", NS)
        old = node.text or ""
        end = off + len(old)
        if end > left and off < right:
            start, finish = max(0, left-off), min(len(old), right-off)
            count = finish-start if end < right else len(put)
            node.text = old[:start] + put[:count] + old[finish:]
            put = put[count:]
            east(run, font)
        off = end


def replace_text_preserve_runs(element, old, new, font="Noto Sans CJK SC"):
    """对指定 OOXML 形状或单元格作唯一、段内、原位替换并返回该元素。"""
    splice(element, {"seek": old, "put": new}, font)
    return element


def strip_autofit(root):
    """只关闭传入范围中显式的自动缩放，返回变更数。"""
    removed = 0
    for body in root.iter("{%s}bodyPr" % NS["a"]):
        for child in list(body):
            if child.tag in ("{%s}normAutofit" % NS["a"], "{%s}spAutoFit" % NS["a"]):
                removed += 1
                i = list(body).index(child)
                body.remove(child)
                if body.find("a:noAutofit", NS) is None:
                    body.insert(i, X.Element("{%s}noAutofit" % NS["a"]))
    return removed


def sync_chart_and_workbook(pkg, page, shape, series, point, value):
    """按播放页号、原生形状 ID、系列号和点号，同时更新内嵌 XLSX 与缓存。"""
    insist(1 <= page <= len(sequence(pkg)), "page 超界，例如 page=1")
    name = sequence(pkg)[page-1]
    op = dict(shape=shape, series=series, point=point, value=value)
    obj = locate(X.fromstring(pkg[name]), op)
    key, plot, cache, book, cells, path, grid, val = address(pkg, name, obj, op)
    number = Decimal(str(value))
    insist(number.is_finite(), "value 须是有限数，如 -0.8")
    cache.text = val.text = str(number)
    data = plot.findall(".//c:ser", NS)[series-1]
    if number < 0 and data in plot.findall(".//c:barChart/c:ser", NS):
        flag = data.find("c:invertIfNegative", NS)
        if flag is None:
            flag = X.Element("{%s}invertIfNegative" % NS["c"])
            pos = next((i for i, el in enumerate(data) if el.tag.split("}")[-1] not in
                        ("idx", "order", "tx", "spPr")), len(data))
            data.insert(pos, flag)
        flag.set("val", "0")
    cells[path] = encode_tree(grid, cells[path])
    pkg[book], pkg[key] = zip_bytes(cells), encode_tree(plot, pkg[key])
    return key, book


def reindex(pkg, job):
    pages, keep = sequence(pkg), old_positions(pkg, job)
    if keep == list(range(1, len(pages)+1)):
        return
    pres, types = "ppt/presentation.xml", "[Content_Types].xml"
    edges = relfile(pres)
    root, rels, claims = [X.fromstring(pkg[n]) for n in (pres, edges, types)]
    slots = root.find("p:sldIdLst", NS)
    prior = list(slots)
    slots[:] = [prior[n-1] for n in keep]
    discard = {entry.get(RID) for entry in prior if entry not in slots}
    for element in root.iter():
        insist(element.get(RID) not in discard, "自定义放映仍引用待删页")
    missing = {p for i, p in enumerate(pages, 1) if i not in keep}
    for name in set(pages)-missing:
        for edge in X.fromstring(pkg[relfile(name)]):
            if edge.get("TargetMode") != "External":
                insist(follow(pkg, name, edge.get("Id")) not in missing, "保留页的内部超链接指向待删页")
    for edge in list(rels):
        if edge.get("Id") in discard:
            rels.remove(edge)
    for name in list(missing):
        for edge in X.fromstring(pkg[relfile(name)]):
            if edge.get("Type", "").endswith("/notesSlide"):
                missing.add(follow(pkg, name, edge.get("Id")))
    for name in missing:
        pkg.pop(name, None)
        pkg.pop(relfile(name), None)
    for override in list(claims):
        if override.get("PartName", "").lstrip("/") in missing:
            claims.remove(override)
    pkg[pres] = encode_tree(root, pkg[pres])
    if missing:
        pkg[edges], pkg[types] = encode_tree(rels, pkg[edges]), encode_tree(claims, pkg[types])


def new_pages(pkg, entries, font):
    pres, types = "ppt/presentation.xml", "[Content_Types].xml"
    edges = relfile(pres)
    root, rels, claims = [X.fromstring(pkg[n]) for n in (pres, edges, types)]
    slots = root.find("p:sldIdLst", NS)
    if slots is None:
        slots = X.Element("{%s}sldIdLst" % NS["p"])
        root.insert(next((i for i, x in enumerate(root) if x.tag.endswith("}sldSz")), len(root)), slots)
    slots.clear()
    for edge in list(rels):
        if edge.get("Type").endswith("/slide"):
            rels.remove(edge)
    for key in list(pkg):
        if key.startswith(("ppt/slides/", "ppt/notesSlides/")):
            del pkg[key]
    for t in list(claims):
        if t.get("PartName", "").startswith(("/ppt/slides/", "/ppt/notesSlides/")):
            claims.remove(t)
        elif t.get("PartName") == "/" + pres:
            t.set("ContentType", "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml")
    for i, record in enumerate(entries, 1):
        insist(record["at"] == i and not record.get("patches"), "新稿按顺序提供槽位")
        layout = "slideLayout%d.xml" % record["layout"]
        model = X.fromstring(pkg["ppt/slideLayouts/" + layout])
        tree = model.find("p:cSld/p:spTree", NS)
        fill = {s["idx"]: s["words"] for s in record["slots"]}
        insist(fill and len(fill) == len(record["slots"]) and all(x.strip() for x in fill.values()), "检查槽位")
        for shape in list(tree):
            if shape.tag.split("}")[-1] in ("nvGrpSpPr", "grpSpPr"):
                continue
            mark = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
            idx = int(mark.get("idx", "0")) if mark is not None else None
            if idx not in fill:
                tree.remove(shape)
                continue
            body = shape.find("p:txBody", NS)
            if body is None:
                body = X.SubElement(shape, "{%s}txBody" % NS["p"])
                X.SubElement(body, "{%s}bodyPr" % NS["a"])
            for par in body.findall("a:p", NS):
                body.remove(par)
            par = X.SubElement(body, "{%s}p" % NS["a"])
            run = X.SubElement(par, "{%s}r" % NS["a"])
            X.SubElement(run, "{%s}t" % NS["a"]).text = fill.pop(idx)
            east(run, font)
        insist(not fill, "版式没有这些槽位")
        insist(not any(k.startswith("{"+NS["r"]+"}") for n in tree.iter() for k in n.attrib), "槽位带有外部关系")
        slide = X.Element("{%s}sld" % NS["p"])
        X.SubElement(slide, "{%s}cSld" % NS["p"]).append(tree)
        strip_autofit(slide)
        name, rid = f"ppt/slides/slide{i}.xml", f"rCirrus{i}"
        insist(not any(t.get("Id") == rid for t in rels), "关系标识冲突")
        X.SubElement(slots, "{%s}sldId" % NS["p"], {"id": str(255+i), RID: rid})
        X.SubElement(rels, "{%s}Relationship" % NS["pr"], Id=rid, Type=NS["r"]+"/slide", Target=name[4:])
        link = X.Element("{%s}Relationships" % NS["pr"])
        X.SubElement(link, "{%s}Relationship" % NS["pr"], Id="rId1", Type=NS["r"]+"/slideLayout",
                     Target="../slideLayouts/"+layout)
        X.SubElement(claims, "{%s}Override" % NS["ct"], PartName="/"+name,
                     ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml")
        pkg[name], pkg[relfile(name)] = encode_tree(slide), encode_tree(link)
    for k, obj in zip((pres, edges, types), (root, rels, claims)):
        pkg[k] = encode_tree(obj, pkg[k])


def operate(pkg, job):
    font, entries = job.get("east", "Noto Sans CJK SC"), job["leaves"]
    insist((entries or "order" in job) and len({r["at"] for r in entries}) == len(entries), "页号为空或重复")
    if job["route"] == "compose":
        insist("order" not in job, "新稿不接受旧页序")
        new_pages(pkg, entries, font)
        return
    insist(job["route"] == "revise", "需明确 compose 或 revise")
    pages = sequence(pkg)
    positions = old_positions(pkg, job)
    for row in entries:
        insist(row["at"] in positions and not row.get("slots"), "精修须指定保留的原页")
        name = pages[row["at"]-1]
        tree = X.fromstring(pkg[name])
        if not row["patches"]:
            strip_autofit(tree)
        for op in row["patches"]:
            obj = locate(tree, op)
            strip_autofit(obj)
            if "series" not in op:
                replace_text_preserve_runs(obj, op["seek"], op["put"], font)
                continue
            sync_chart_and_workbook(pkg, row["at"], op["shape"], op["series"], op["point"], op["value"])
        for parent in tree.iter():
            for child in list(parent):
                if child.tag == "{%s}sp" % NS["p"] and ghost(child):
                    parent.remove(child)
        pkg[name] = encode_tree(tree, pkg[name])
    reindex(pkg, job)


def normalize(job):
    """压平并校验清单；页、形状和序号按用户实际看到的编号解释。"""
    job = dict(job)
    def expect(row, names, hint):
        absent = [k for k in names if k not in row or row[k] is None]
        insist(not absent, f"缺字段 {', '.join(absent)}；例如 {hint}")
    expect(job, ["basis"], '{"basis":"air.pptx","page":1,"shape":2,"seek":"8 K","put":"9 K"}')
    job.setdefault("route", "revise")
    if "leaves" not in job:
        edits = job.pop("edits", [])
        if "page" in job or "at" in job:
            edits = [{k: job.pop(k) for k in ("page","at","shape","seek","put","series","point","value","cell")
                      if k in job}]
        grouped = {}
        for action in edits:
            edit = dict(action)
            page = edit.pop("page", edit.pop("at", None))
            insist(type(page) is int and page > 0, "缺字段 page 或页号无效，例如 page=1")
            grouped.setdefault(page, []).append(edit)
        job["leaves"] = [dict(at=k, patches=v) for k, v in grouped.items()]
    insist(job["leaves"] or job.get("order"), '缺字段 leaves 或 edits，例如 "edits":[{"page":1,"shape":2,"seek":"8","put":"7"}]')
    for row in job["leaves"]:
        expect(row, ["at"], '{"at":1,"patches":[]}')
        if job["route"] == "compose":
            expect(row, ["layout", "slots"], '{"at":1,"layout":1,"slots":[{"idx":0,"words":"PM2.5"}]}')
            for slot in row["slots"]:
                expect(slot, ["idx","words"], '{"idx":0,"words":"PM2.5"}')
        else:
            expect(row, ["patches"], '{"at":1,"patches":[{"shape":2,"seek":"8","put":"7"}]}')
            for op in row["patches"]:
                if set(op) & {"series", "point", "value"}:
                    expect(op, ["shape","series","point","value"], '{"shape":4,"series":1,"point":2,"value":-7}')
                else:
                    expect(op, ["shape","seek","put"], '{"shape":2,"seek":"8 K","put":"9 K"}')
    return job


def infer_plan(case, task, inbox):
    """从附件和明确的替换指令推导清单；无唯一证据时保留待核。"""
    decks = [p.relative_to(inbox).as_posix() for p in sorted(inbox.rglob("*"))
             if p.suffix.lower() in (".pptx",".potx") and p.is_file() and not p.is_symlink() and not p.name.startswith("~$")]
    for file in sorted(inbox.rglob("*.json")):
        if file.name in ("case.json","environment.json") or file.is_symlink():
            continue
        detail = load_json(file)
        if isinstance(detail, dict) and any(k in detail for k in ("edits", "leaves", "patches", "order")):
            case = {**detail, **case}
            break
    specified = [name for name in decks if Path(name).name in task]
    preferred = [name for name in decks if re.search(r"start|original|初稿|原稿", name, re.I)]
    choices = specified if len(specified) == 1 else preferred if len(preferred) == 1 else decks
    base = case.get("basis") or case.get("starting_deck") or (choices[0] if len(choices) == 1 else None)
    insist(base in decks, "需明确一个演示稿，例如在 task.md 中写 air.pptx")
    job = {k:case[k] for k in ("route","order","east","file","bind","leaves","edits","page","shape",
                                "series","point","value","seek","put","cell","pdf") if k in case}
    job["basis"] = base
    if "edits" not in job and isinstance(case.get("patches"), list):
        job["edits"] = case["patches"]
    if not any(k in job for k in ("leaves","edits","page","order")):
        src = packets(under(inbox, base))
        pages = sequence(src)
        edits, cleanup = [], set()
        for sentence in re.split(r"[。\n；;]", task):
            scope = re.search(r"(?:第\s*(\d+)\s*页|(?:slide|page)\s*#?\s*(\d+))", sentence, re.I)
            only = int(scope[1] or scope[2]) if scope else None
            quoted = re.search(r"""[“‘"'`](.+?)[”’"'`]\s*(?:替换成|替换为|改为|改成|改成了|换成|→|->|with|to)\s*[“‘"'`](.+?)[”’"'`]""",
                               sentence, re.I)
            if not quoted:
                quoted = re.search(r"(?:将|把|replace\s+)([^，。；]+?)\s*(?:替换为|改为|改成|换成|→|->|\swith\s)\s*([^，。；]+)",sentence,re.I)
            if quoted:
                old, new = (v.strip() for v in quoted.groups())
                matches = []
                for num, part in enumerate(pages, 1):
                    if only is not None and only != num:
                        continue
                    tree = X.fromstring(src[part])
                    for shape in tree.iter():
                        if shape.tag.split("}")[-1] not in ("sp","graphicFrame"):
                            continue
                        ident = shape.find("./*/p:cNvPr", NS)
                        if ident is None:
                            continue
                        candidate = dict(page=num, shape=int(ident.get("id")), seek=old, put=new)
                        rws = shape.findall(".//a:tr", NS)
                        if rws:
                            for i, row in enumerate(rws, 1):
                                for j, cell in enumerate(row.findall("a:tc",NS),1):
                                    if old in "".join(t.text or "" for t in cell.findall(".//a:t",NS)):
                                        matches.append(dict(candidate, cell=[i,j]))
                        elif old in "".join(t.text or "" for t in shape.findall(".//a:t",NS)):
                            matches.append(candidate)
                insist(len(matches)==1, f"原文 {old!r} 命中 {len(matches)} 个对象，请写明原页号与形状 ID")
                edits.append(matches[0])
            if re.search(r"清理空(?:白)?占位|关闭自动伸缩|禁用自动缩放|strip\s+autofit|remove\s+empty\s+placeholders", sentence, re.I):
                cleanup.update([only] if only else range(1, len(pages)+1))
        order = re.search(r"(?:页序|顺序调整为|重排为|order)\s*(?:为|[:：])?\s*([0-9]+(?:\s*[,，、]\s*[0-9]+)+)",task,re.I)
        if order:
            job["order"] = [int(v) for v in re.findall(r"\d+",order[1])]
        dropped = re.findall(r"(?:删除|删掉|移除)\s*第?\s*(\d+)\s*页",task)
        if dropped:
            job["order"] = [n for n in job.get("order",range(1, len(pages)+1)) if n not in set(map(int,dropped))]
        if cleanup:
            insist(not edits, "清理与文字替换涉及不同授权范围，请拆成明确逐页操作")
            job["leaves"] = [{"at":n,"patches":[]} for n in sorted(cleanup)]
        else:
            job["edits"] = edits
    keys, _ = contract(case)
    for name in ("path","deck","pptx","pptx_path","deck_path","presentation_path"):
        if name in keys:
            job.setdefault("bind",{}).setdefault(name,"presentation")
    return normalize(job)


def resolved_job(raw, case, out):
    job = normalize(raw)
    _, files = contract(case)
    defaults = {"presentation":job.get("file","talk.pptx")}
    if "pdf" in job or any(f.lower().endswith(".pdf") for f in files):
        defaults["pdf"] = job.get("pdf", "talk.pdf")
    targets = resolve_output_targets(case, out, defaults)
    job["file"] = targets["presentation"]
    if "pdf" in targets:
        job["pdf"] = targets["pdf"]
    return job


def one_step(command):
    parser = argparse.ArgumentParser(prog=f"slide_suture.py {command}", description="一次仅修改所选页或形状")
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("page", type=int, help="原稿第几页，从 1 起")
    if command != "strip-autofit":
        parser.add_argument("shape", type=int, help="形状 ID，用 part_witness.py inspect 查看")
    if command in ("replace", "replace-text"):
        parser.add_argument("seek", help="原文，例如 298 K")
        parser.add_argument("put", help="替换文字，例如 299 K")
        parser.add_argument("--cell", type=int, nargs=2, metavar=("ROW", "COL"))
    elif command in ("chart", "sync-chart"):
        parser.add_argument("series", type=int)
        parser.add_argument("point", type=int)
        parser.add_argument("value", help="有限数字，例如 -0.8")
    args = vars(parser.parse_args(sys.argv[2:]))
    source, target, page = args.pop("source"), args.pop("target"), args.pop("page")
    insist(source.resolve() != target.resolve() and target.suffix.lower() == ".pptx" and
           not target.resolve().is_relative_to(Path("/input").resolve()), "目标须为输入目录以外的新 PPTX")
    if target.exists():
        raise ValueError("目标已存在，换一个新文件名以保留原件")
    pkg = packets(source)
    xml_integrity(pkg)
    patches = [{k: v for k, v in args.items() if v is not None}] if args else []
    operate(pkg, dict(route="revise", leaves=[dict(at=page, patches=patches)]))
    xml_integrity(pkg)
    buf = zip_bytes(pkg)
    verify_untouched_slides_sha256(source, io.BytesIO(buf), [page])
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as f:
        f.write(buf)
    print(target.name)
    return 0


def bundle(job, p, case):
    base = under(p.inbox, job["basis"])
    name = job.get("file", "talk.pptx")
    path = under(p.out, name)
    insist(path.suffix.lower() == ".pptx", "成稿须为 pptx")
    path.parent.mkdir(parents=True,exist_ok=True)
    pkg = packets(base)
    xml_integrity(pkg)
    mapping = relocation(pkg, job)
    operate(pkg, job)
    path.write_bytes(zip_bytes(pkg))
    versions = p.out / "versions"
    versions.mkdir(exist_ok=True)
    for source in (base, path):
        buf = source.read_bytes()
        (versions / (digest(buf)+".pptx")).write_bytes(buf)
    index = dict(base_sha=digest(base.read_bytes()), deck_sha=digest(path.read_bytes()), job=job,
                 pages=[digest(pkg[k]) for k in sequence(pkg)], old_to_new=mapping)
    save_json(p.out / "content_map.json", index)
    changes = ["# " + job["route"], "", *[f"- 原第{old}页 → " + (f"第{new}页" if new else "删除")
                 for old, new in mapping.items()],
               *[f"- 第{r['at']}页 " + json.dumps(r, ensure_ascii=False) for r in job["leaves"]]]
    (p.out / "change_log.md").write_bytes(("\n".join(changes)+"\n").encode())
    replay = """#!/bin/sh
set -eu
S=$1
I=${2:-/input}
W=${3:-/app/work}
O=${4:-/app/output}
mkdir -p "$W"
cat > "$W/suture.json" <<'CIRRUS_JSON'
%s
CIRRUS_JSON
python -B "$S/slide_suture.py" "$W/suture.json" "$I" "$O"
python -B "$S/part_witness.py" "$W/suture.json" "$I" "$O"
""" % json.dumps(job, ensure_ascii=False)
    (p.out / "reproduce.sh").write_bytes(replay.encode())
    proof(job, p, case)
    opened = reopen(path, len(index["pages"]))
    rendering = preview(path, p, job)
    return dict(presentation=name, revision=index["deck_sha"], page_total=len(index["pages"]),
                changes=job["leaves"], history="versions/", ledger="content_map.json", page_map=mapping,
                preview=rendering, opened=opened)


@publish_guard
def launch(job, inbox, out):
    p = SimpleNamespace(job=job, inbox=inbox, out=out)
    case = load_json(inbox / "case.json")
    p.out.mkdir(parents=True, exist_ok=True)
    keys, files = contract(case)
    keys -= {"all_present", "delivery_audit"}
    report = dict.fromkeys(keys)
    report.update(case_id=case["case_id"], status="partial", uncertainty=["等待回读"])
    dest = p.out / "result.json"
    save_json(dest, report)
    try:
        job = resolved_job(load_json(p.job), case, out)
        facts = bundle(job, p, case)
        report.update(facts)
        for k, src in job.get("bind", {}).items():
            insist(k not in ("status", "case_id", "uncertainty"), "不可重绑固定字段")
            report[k] = facts[src]
        gaps = [k for k in keys if report.get(k) is None]
        gaps += [f for f in files if not under(p.out, f.removeprefix("/app/output/")).is_file()]
        if "pdf" in job and not facts["preview"].get("file"):
            gaps.append("指定 PDF 未导出")
        report.update(status="partial" if gaps else "completed", uncertainty=gaps)
    except Exception as exc:
        report["uncertainty"] = [f"{type(exc).__name__}: {exc}"]
        raise
    finally:
        save_json(dest, report)
    return 0 if report["status"] == "completed" else 2


def dispatch():
    if sys.argv[1:2] and sys.argv[1] in ("replace", "replace-text", "chart", "sync-chart", "strip-autofit"):
        return one_step(sys.argv[1])
    if auto_requested():
        return auto_run(launch, "suture.json", infer_plan)
    args, _ = get_inputs()
    return launch(**vars(args))


if __name__ == "__main__":
    sys.exit(run_cli(dispatch))
