import sys; sys.dont_write_bytecode = True
import argparse, io, json, posixpath, re, subprocess
from pathlib import Path
from types import SimpleNamespace
from decimal import Decimal
from xml.etree import ElementTree as X
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
if __package__:
    from .part_witness import (NS, RID, EMBED, address, digest, follow, get_inputs, ghost, insist, locate,
                               inspect_saved, match_text, reachable, related_part, run_groups,
                               old_positions, packets, preview, proof, relfile, relocation, reopen,
                               save_json, sequence, under, verify_untouched_slides_sha256, xml_integrity)
    from .flight_io import air_space, workdir, auto_requested, auto_run, contract, load_json, publish_guard, resolve_output_targets, run_cli
else:
    from part_witness import (NS, RID, EMBED, address, digest, follow, get_inputs, ghost, insist, locate,
                               inspect_saved, match_text, reachable, related_part, run_groups,
                              old_positions, packets, preview, proof, relfile, relocation, reopen,
                              save_json, sequence, under, verify_untouched_slides_sha256, xml_integrity)
    from flight_io import air_space, workdir, auto_requested, auto_run, contract, load_json, publish_guard, resolve_output_targets, run_cli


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
    blob = X.tostring(tree, encoding="utf-8", xml_declaration=True)
    # Impress expects the package content-type manifest in its default namespace.
    if tree.tag == "{%s}Types" % NS["ct"]:
        blob = blob.replace(b'xmlns:ct=', b'xmlns=', 1)
        blob = re.sub(rb'(</?)ct:', rb'\1', blob)
    return blob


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
    put = op.get("put", op.get("new"))
    insist(put is not None and "\n" not in str(put) and "\r" not in str(put), "只接受段内替换")
    put = str(put)
    groups = run_groups(obj)
    which, left, needle = match_text(groups, op)
    if needle == put:
        return False
    group = groups[which][1]
    right, off = left + len(needle), 0
    for run in group:
        node = run.find("a:t", NS)
        old = node.text or ""
        end = off + len(old)
        if end > left and off < right:
            start, finish = max(0, left-off), min(len(old), right-off)
            # Reserve text for later styled runs even when a phrase shrinks.
            available = len(put)
            count = available if end >= right else round(available * (finish-start) / (right-max(left, off)))
            node.text = old[:start] + put[:count] + old[finish:]
            put = put[count:]
            east(run, font)
        off = end
    return True


def replace_text_preserve_runs(element, old=None, new=None, font="Noto Sans CJK SC", paragraph=None):
    """对指定 OOXML 形状或单元格作唯一、段内、原位替换并返回该元素。"""
    splice(element, {"seek": old, "put": new, "paragraph": paragraph}, font)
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


def replace_picture(pkg, part, tree, picture, source):
    """给一张嵌入图独立媒体和关系，按原框内接等比居中。"""
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("换图需要 Pillow，请运行 python3 -B -m pip install Pillow") from exc
    data = source.read_bytes()
    with Image.open(io.BytesIO(data)) as image:
        insist(image.format in ("PNG", "JPEG"), "替换图须为 PNG 或 JPEG")
        width, height = image.size
        extension = image.format.lower()
        image.verify()
    fill = picture.find("p:blipFill", NS)
    blip = picture.find("p:blipFill/a:blip", NS)
    insist(blip is not None and EMBED in blip.attrib and "{%s}link" % NS["r"] not in blip.attrib,
           "仅支持具有独立框的内嵌 p:pic")
    old = blip.get(EMBED)
    follow(pkg, part, old)
    xfrm = picture.find("p:spPr/a:xfrm", NS)
    insist(xfrm is not None, "图片缺少显式边界")
    off, ext = xfrm.find("a:off", NS), xfrm.find("a:ext", NS)
    cx, cy = int(ext.get("cx")), int(ext.get("cy"))
    insist(min(cx, cy) > 0, "原图片框尺寸无效")
    scale = min(cx/width, cy/height)
    w, h = max(1, round(width*scale)), max(1, round(height*scale))
    off.set("x", str(int(off.get("x")) + (cx-w)//2))
    off.set("y", str(int(off.get("y")) + (cy-h)//2))
    ext.attrib.update(cx=str(w), cy=str(h))
    for child in list(fill):
        if child.tag.split("}")[-1] in ("srcRect", "tile", "stretch"):
            fill.remove(child)
    X.SubElement(X.SubElement(fill, "{%s}stretch" % NS["a"]), "{%s}fillRect" % NS["a"])
    media = "ppt/media/cirrus-" + digest(data) + "." + extension
    insist(media not in pkg or pkg[media] == data, "目标媒体路径冲突")
    pkg[media] = data
    edges = relfile(part)
    rels = X.fromstring(pkg[edges])
    ids = {edge.get("Id") for edge in rels}
    rid = next(f"rPic{i}" for i in range(1, len(ids)+2) if f"rPic{i}" not in ids)
    blip.set(EMBED, rid)
    if not any(e.get(EMBED) == old for e in tree.iter()):
        rels.remove(next(e for e in rels if e.get("Id") == old))
    X.SubElement(rels, "{%s}Relationship" % NS["pr"], Id=rid, Type=NS["r"]+"/image", Target="../"+media[4:])
    pkg[edges] = encode_tree(rels, pkg[edges])
    header = "[Content_Types].xml"
    types = X.fromstring(pkg[header])
    if not any(t.get("Extension", "").lower() == extension for t in types):
        types.insert(0, X.Element("{%s}Default" % NS["ct"], Extension=extension, ContentType="image/"+extension))
        pkg[header] = encode_tree(types, pkg[header])


def prune(pkg, original):
    """仅清除本轮失去全部入边的部件及其专属类型，保留共享资源。"""
    stale = (original - reachable(pkg)) & pkg.keys()
    if not stale:
        return
    header = "[Content_Types].xml"
    types = X.fromstring(pkg[header])
    for name in stale:
        pkg.pop(name)
    for entry in list(types):
        if entry.get("PartName", "").lstrip("/") in stale:
            types.remove(entry)
    pkg[header] = encode_tree(types, pkg[header])


def reindex(pkg, job):
    pages, keep = sequence(pkg), old_positions(pkg, job)
    if keep == list(range(1, len(pages)+1)):
        return
    pres = "ppt/presentation.xml"
    edges = relfile(pres)
    root, rels = [X.fromstring(pkg[n]) for n in (pres, edges)]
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
    pkg[pres] = encode_tree(root, pkg[pres])
    if missing:
        pkg[edges] = encode_tree(rels, pkg[edges])
        insist(not missing.intersection(reachable(pkg)), "待删除页仍有内部引用")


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


def set_notes(pkg, slide, text, font):
    """在包内补齐备注关系。只编辑指定页的正文槽，保留已有日期、页码与图像。"""
    pres = "ppt/presentation.xml"
    types = X.fromstring(pkg["[Content_Types].xml"])
    def add(parent, tag, **attrs):
        ns, local = tag.split(":")
        return X.SubElement(parent, "{%s}%s"%(NS[ns],local), attrs)
    def connect(part, target, kind):
        name = relfile(part)
        edges = X.fromstring(pkg[name]) if name in pkg else X.Element("{%s}Relationships"%NS["pr"])
        used = {e.get("Id") for e in edges}
        rid = next(f"rId{i}" for i in range(1,len(used)+2) if f"rId{i}" not in used)
        add(edges,"pr:Relationship",Id=rid,Type=NS["r"]+"/"+kind,Target=posixpath.relpath(target,posixpath.dirname(part)))
        pkg[name] = encode_tree(edges,pkg.get(name,b""))
        return rid
    def create(kind, root_tag):
        prefix = f"ppt/{kind}s/{kind}"
        name = next(f"{prefix}{i}.xml" for i in range(1,len(pkg)+2) if f"{prefix}{i}.xml" not in pkg)
        add(types,"ct:Override",PartName="/"+name,ContentType="application/vnd.openxmlformats-officedocument.presentationml."+kind+"+xml")
        root = X.Element("{%s}%s"%(NS["p"],root_tag))
        tree = add(add(root,"p:cSld"),"p:spTree")
        header = add(tree,"p:nvGrpSpPr")
        add(header,"p:cNvPr",id="1",name="")
        add(header,"p:cNvGrpSpPr")
        add(header,"p:nvPr")
        add(tree,"p:grpSpPr")
        return name,root
    def body(root):
        tree = root.find("p:cSld/p:spTree",NS)
        found = [s for s in tree.findall("p:sp",NS) if s.find("p:nvSpPr/p:nvPr/p:ph[@type='body']",NS) is not None]
        insist(len(found)<=1,"备注页正文槽不唯一")
        if found:
            shape = found[0]
        else:
            ident = max(int(n.get("id")) for n in tree.findall(".//p:cNvPr",NS))+1
            shape = add(tree,"p:sp")
            nv = add(shape,"p:nvSpPr")
            add(nv,"p:cNvPr",id=str(ident),name="演讲备注")
            add(nv,"p:cNvSpPr")
            add(add(nv,"p:nvPr"),"p:ph",type="body",idx="1")
            add(shape,"p:spPr")
        tx = shape.find("p:txBody",NS)
        if tx is None:
            tx = add(shape,"p:txBody")
            add(tx,"a:bodyPr")
            add(tx,"a:lstStyle")
        for par in tx.findall("a:p",NS):
            tx.remove(par)
        return tx
    master = related_part(pkg,pres,"notesMaster")
    if not master:
        master, model = create("notesMaster","notesMaster")
        add(body(model),"a:p")
        add(model,"p:clrMap",bg1="lt1",tx1="dk1",bg2="lt2",tx2="dk2",hlink="hlink",folHlink="folHlink",
            **{f"accent{i}":f"accent{i}" for i in range(1,7)})
        pkg[master] = encode_tree(model)
        theme = next((k for k in sorted(pkg) if k.startswith("ppt/theme/theme") and k.endswith(".xml")),None)
        insist(theme,"没有可复用的备注主题")
        connect(master,theme,"theme")
        rid = connect(pres,master,"notesMaster")
        doc = X.fromstring(pkg[pres])
        block = doc.find("p:notesMasterIdLst",NS)
        if block is None:
            block = X.Element("{%s}notesMasterIdLst"%NS["p"])
            doc.insert(int(doc.find("p:sldMasterIdLst",NS) is not None),block)
        insist(not len(block),"已有失效备注母版引用")
        add(block,"p:notesMasterId",**{RID:rid})
        pkg[pres] = encode_tree(doc,pkg[pres])
    part = related_part(pkg,slide,"notesSlide")
    if part:
        insist(related_part(pkg,part,"slide")==slide,"不修改关联到其他页面的备注")
        note = X.fromstring(pkg[part])
    else:
        part,note = create("notesSlide","notes")
        connect(slide,part,"notesSlide")
        connect(part,slide,"slide")
        connect(part,master,"notesMaster")
        pkg["[Content_Types].xml"] = encode_tree(types,pkg["[Content_Types].xml"])
    tx = body(note)
    for line in str(text).split("\n"):
        run = add(add(tx,"a:p"),"a:r")
        add(run,"a:t").text = line
        east(run,font)
    strip_autofit(note)
    pkg[part] = encode_tree(note,pkg.get(part,b""))


def operate(pkg, job, inbox=None):
    font, entries = job.get("east", "Noto Sans CJK SC"), job.get("leaves", [])
    insist(len({r["at"] for r in entries}) == len(entries), "页号重复")
    if job["route"] == "compose":
        insist(entries and not {"order", "delete", "reorder"}.intersection(job), "新稿须有槽位且不接受旧页序")
        new_pages(pkg, entries, font)
        for slide,row in zip(sequence(pkg),entries):
            if "notes" in row:
                set_notes(pkg,slide,row["notes"],font)
        return
    insist(job["route"] == "revise", "需明确 compose 或 revise")
    pages = sequence(pkg)
    positions = old_positions(pkg, job)
    graph = reachable(pkg) if len(positions) < len(pages) or any(
        "image" in op for row in entries for op in row["patches"]) else None
    for row in entries:
        insist(row["at"] in positions and not row.get("slots"), "精修须指定保留的原页")
        name = pages[row["at"]-1]
        tree = X.fromstring(pkg[name])
        changed = False
        for op in row["patches"]:
            obj = locate(tree, op)
            if "image" in op:
                insist(inbox is not None, "换图需要输入目录")
                replace_picture(pkg, name, tree, obj, under(inbox, op["image"]))
                changed = True
            elif "series" in op:
                sync_chart_and_workbook(pkg, row["at"], op["shape"], op["series"], op["point"], op["value"])
                changed = True
            else:
                changed |= splice(obj, op, font)
        if "notes" in row:
            set_notes(pkg,name,row["notes"],font)
            changed = True
        if not changed and row["patches"]:
            continue
        changed |= bool(strip_autofit(tree))
        for parent in tree.iter():
            for child in list(parent):
                if child.tag == "{%s}sp" % NS["p"] and ghost(child):
                    parent.remove(child)
                    changed = True
        if changed:
            pkg[name] = encode_tree(tree, pkg[name])
    reindex(pkg, job)
    if graph is not None:
        prune(pkg, graph)


def normalize(job):
    """压平并校验清单；页、形状和序号按用户实际看到的编号解释。"""
    job = dict(job)
    def expect(row, names, hint):
        absent = [k for k in names if k not in row or row[k] is None]
        insist(not absent, f"缺字段 {', '.join(absent)}；例如 {hint}")
    expect(job, ["basis"], '{"basis":"air.pptx","page":1,"shape":2,"seek":"8 K","put":"9 K"}')
    job.setdefault("route", "revise")
    insist({"leaves", "edits", "order", "delete", "reorder", "at", "page"} & job.keys(),
           '缺字段 edits，例如 "edits":[] 可显式请求只验不改')
    if "leaves" not in job:
        edits = job.pop("edits", [])
        if "page" in job or "at" in job:
            edits = [{k: job.pop(k) for k in ("page","at","shape","seek","put","series","point","value","cell","paragraph","image","old","new","notes","speech")
                      if k in job}]
        grouped,notes = {},{}
        for action in edits:
            edit = dict(action)
            action = edit.pop("op", edit.pop("action", None))
            if action in ("delete", "reorder"):
                if action == "delete":
                    pages = edit.get("pages", [edit.get("page")])
                    job.setdefault("delete", []).extend(pages)
                else:
                    insist("reorder" not in job, "请只指定一次 reorder")
                    job["reorder"] = edit.get("order", edit.get("pages"))
                continue
            insist(action in (None, "replace", "replace_text", "paragraph", "image", "replace_image", "chart","notes","set_notes"),
                   f"未知操作 {action}")
            page = edit.pop("page", edit.pop("at", None))
            insist(type(page) is int and page > 0, "缺字段 page 或页号无效，例如 page=1")
            ops = grouped.setdefault(page, [])
            if action in ("notes","set_notes") or "notes" in edit or "speech" in edit:
                value = edit.pop("notes",edit.pop("speech",edit.get("text",edit.get("new"))))
                insist(value is not None and page not in notes,"备注缺失或重复指定")
                notes[page] = str(value)
                if action in ("notes","set_notes") or not edit:
                    continue
            ops.append(edit)
        job["leaves"] = [dict(at=k,patches=v,**({"notes":notes[k]} if k in notes else {})) for k,v in grouped.items()]
    insist(isinstance(job["leaves"], list), "leaves 应为数组")
    for row in job["leaves"]:
        expect(row, ["at"], '{"at":1,"patches":[]}')
        if "speech" in row and "notes" not in row:
            row["notes"] = row.pop("speech")
        if "notes" in row:
            insist(row["notes"] is not None,"备注须提供文本")
            row["notes"] = str(row["notes"]).replace("\r\n","\n").replace("\r","\n")
            row.setdefault("patches",[])
        if job["route"] == "compose":
            expect(row, ["layout", "slots"], '{"at":1,"layout":1,"slots":[{"idx":0,"words":"PM2.5"}]}')
            for slot in row["slots"]:
                expect(slot, ["idx","words"], '{"idx":0,"words":"PM2.5"}')
                slot["words"] = str(slot["words"])
        else:
            expect(row, ["patches"], '{"at":1,"patches":[{"shape":2,"seek":"8","put":"7"}]}')
            for op in row["patches"]:
                if "image" in op:
                    expect(op, ["shape","image"], '{"shape":7,"image":"station.png"}')
                elif set(op) & {"series", "point", "value"}:
                    expect(op, ["shape","series","point","value"], '{"shape":4,"series":1,"point":2,"value":-7}')
                else:
                    if "old" in op:
                        op["seek"] = op.pop("old")
                    if "new" in op:
                        op["put"] = op.pop("new")
                    expect(op, ["shape","put"], '{"shape":2,"seek":"8 K","put":"9 K"}')
                    op["put"] = str(op["put"])
    return job


def infer_plan(case, task, inbox):
    """从附件和明确的替换指令推导清单；无唯一证据时保留待核。"""
    decks = [p.relative_to(inbox).as_posix() for p in sorted(inbox.rglob("*"))
             if p.suffix.lower() in (".pptx",".potx") and p.is_file() and not p.is_symlink() and not p.name.startswith("~$")]
    for file in sorted(inbox.rglob("*.json")):
        if file.name in ("case.json","environment.json") or file.is_symlink():
            continue
        detail = load_json(file)
        if isinstance(detail, dict) and any(k in detail for k in ("edits", "leaves", "patches", "order", "delete", "reorder")):
            case = {**detail, **case}
            break
    specified = [name for name in decks if Path(name).name in task]
    preferred = [name for name in decks if re.search(r"start|original|初稿|原稿", name, re.I)]
    choices = specified if len(specified) == 1 else preferred if len(preferred) == 1 else decks
    base = case.get("basis") or case.get("starting_deck") or (choices[0] if len(choices) == 1 else None)
    insist(base in decks, "需明确一个演示稿，例如在 task.md 中写 air.pptx")
    job = {k:case[k] for k in ("route","order","delete","reorder","old","new","paragraph","image","east","file","bind","leaves","edits","page","shape",
                                "series","point","value","seek","put","cell","pdf","notes","speech") if k in case}
    job["basis"] = base
    if "edits" not in job and isinstance(case.get("patches"), list):
        job["edits"] = case["patches"]
    if not any(k in job for k in ("leaves","edits","page","order","delete","reorder")):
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
            insist(edits or "order" in job, "未定位明确改动，只验不改请显式写 edits=[]")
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
    if command in ("delete", "reorder"):
        parser.add_argument("pages", type=int, nargs="+", help="原始播放页号，空格分隔")
    else:
        parser.add_argument("page", type=int, help="原稿第几页，从 1 起")
    if command not in ("strip-autofit", "delete", "reorder"):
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
    source, target, page = args.pop("source"), args.pop("target"), args.pop("page", None)
    insist(source.resolve() != target.resolve() and target.suffix.lower() == ".pptx" and
           not target.resolve().is_relative_to(Path("/input").resolve()), "目标须为输入目录以外的新 PPTX")
    if target.exists():
        raise ValueError("目标已存在，换一个新文件名以保留原件")
    pkg = packets(source)
    xml_integrity(pkg)
    patches = [{k: v for k, v in args.items() if v is not None}] if args else []
    job = dict(route="revise", leaves=[dict(at=page, patches=patches)]) if page is not None else {
        "route":"revise", "leaves":[], command:args["pages"]}
    order = old_positions(pkg, job)
    operate(pkg, job)
    xml_integrity(pkg)
    buf = zip_bytes(pkg)
    verify_untouched_slides_sha256(source, io.BytesIO(buf), [page] if page else [], order)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as f:
        f.write(buf)
    print(target.name)
    return 0


def nudge_textboxes(blob, size, overlap):
    """只试一次小位移，避开组合、旋转对象和继承位置。"""
    if size is None:
        return blob
    page = X.fromstring(blob)
    width, height = (int(size.get(k)) for k in ("cx", "cy"))
    changed = False
    for shape in page.findall("p:cSld/p:spTree/p:sp", NS):
        xfrm = shape.find("p:spPr/a:xfrm", NS)
        if xfrm is None or xfrm.get("rot") or shape.find("p:txBody", NS) is None:
            continue
        off, ext = xfrm.find("a:off", NS), xfrm.find("a:ext", NS)
        if off is None or ext is None:
            continue
        x, y = (int(off.get(k)) for k in ("x", "y"))
        w, h = (int(ext.get(k)) for k in ("cx", "cy"))
        dx, dy = max(0, min(x, width-w))-x, max(0, min(y, height-h))-y
        if dx == dy == 0 and overlap:
            dy = min(height//100, height-y-h)
        if 0 < max(abs(dx), abs(dy)) <= min(width, height)//50:
            off.attrib.update(x=str(x+dx), y=str(y+dy))
            changed = True
            if overlap:
                break
    return encode_tree(page, blob) if changed else blob


def refine_pages(pkg, targets, measure):
    """只接纳逐页实测缺陷严格减少且可读字符未损失的候选。"""
    result = {}
    if not targets:
        return result
    def checks(data):
        view = measure(data)
        return {row["slide"]:row for row in view.get("checks", [])} if view["mode"] == "PDF+pixels" else {}
    original = {name:pkg[name] for name in targets}
    try:
        first = checks(pkg)
        size = X.fromstring(pkg["ppt/presentation.xml"]).find("p:sldSz", NS)
        for name in targets:
            base = first.get(name)
            if base and base["clipped"] + base["overlap_candidates"]:
                pkg[name] = nudge_textboxes(pkg[name], size, base["overlap_candidates"])
                if pkg[name] != original[name]:
                    result[name] = "reverted"
        if result:
            last = checks(pkg)
            for name in result:
                a, b = first[name], last.get(name)
                if (b and b["text_chars"] >= a["text_chars"] and b["clipped"] <= a["clipped"]
                        and b["clipped"] + b["overlap_candidates"] < a["clipped"] + a["overlap_candidates"]):
                    result[name] = "improved"
    except (ValueError, OSError, RuntimeError, KeyError, subprocess.TimeoutExpired) as exc:
        result = {name:"reverted" for name in targets}
        result["reason"] = str(exc)
    finally:
        for name in targets:
            if result.get(name) != "improved":
                pkg[name] = original[name]
    return result


def bundle(job, p, case):
    base = under(p.inbox, job["basis"])
    name = job.get("file", "talk.pptx")
    path = under(p.out, name)
    insist(path.suffix.lower() == ".pptx", "成稿须为 pptx")
    path.parent.mkdir(parents=True,exist_ok=True)
    pkg = packets(base)
    xml_integrity(pkg)
    mapping = relocation(pkg, job)
    original = pkg.copy()
    operate(pkg, job, p.inbox)
    xml_integrity(pkg)
    targets = [name for name in sequence(pkg) if original.get(name) != pkg[name]]
    def measure(data):
        with air_space() as tmp:
            probe = Path(tmp) / "probe.pptx"
            probe.write_bytes(zip_bytes(data))
            return preview(probe, p, {}, probe=True)
    adjustments = refine_pages(pkg, targets, measure) if job["route"] == "revise" else {}
    unchanged = pkg == original
    outcome = "unchanged_verified" if unchanged else "revised" if job["route"] == "revise" else "composed"
    path.write_bytes(base.read_bytes() if unchanged else zip_bytes(pkg))
    versions = p.out / "versions"
    versions.mkdir(exist_ok=True)
    for source in (base, path):
        buf = source.read_bytes()
        (versions / (digest(buf)+".pptx")).write_bytes(buf)
    index = dict(base_sha=digest(base.read_bytes()), deck_sha=digest(path.read_bytes()), job=job,
                 pages=[digest(pkg[k]) for k in sequence(pkg)], old_to_new=mapping,
                 outcome=outcome, adjustments=adjustments)
    save_json(p.out / "content_map.json", index)
    changes = ["# " + job["route"], "", outcome, json.dumps(adjustments, ensure_ascii=False), "", *[f"- 原第{old}页 → " + (f"第{new}页" if new else "删除")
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
python3 -B "$S/slide_suture.py" "$W/suture.json" "$I" "$O"
python3 -B "$S/part_witness.py" "$W/suture.json" "$I" "$O"
""" % json.dumps(job, ensure_ascii=False)
    (p.out / "reproduce.sh").write_bytes(replay.encode())
    proof(job, p, case)
    opened = reopen(path, len(index["pages"]))
    rendering = preview(path, p, job)
    return dict(presentation=name, revision=index["deck_sha"], page_total=len(index["pages"]),
                changes=job["leaves"], history="versions/", ledger="content_map.json", page_map=mapping,
                preview=rendering, opened=opened, outcome=outcome, adjustments=adjustments,
                warnings=([rendering["reason"]] if rendering.get("reason") else [])+rendering.get("warnings",[]))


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
    if sys.argv[1:2] == ["inspect"]:
        return inspect_saved()
    if sys.argv[1:2] == ["verify"]:
        if len(sys.argv) > 2 and Path(sys.argv[2]).suffix.lower() in (".pptx", ".potx"):
            return inspect_saved()
        sys.argv.pop(1)
        return inspect_saved()
    if sys.argv[1:2] in (["edit"], ["build"]):
        sys.argv.pop(1)
        if len(sys.argv) == 1:
            sys.argv.append("--auto")
    if sys.argv[1:2] and sys.argv[1] in ("replace", "replace-text", "chart", "sync-chart", "strip-autofit", "delete", "reorder"):
        return one_step(sys.argv[1])
    if auto_requested():
        return auto_run(launch, "suture.json", infer_plan)
    args, _ = get_inputs()
    return launch(**vars(args))


if __name__ == "__main__":
    if __package__:
        from .flight_io import entry_tools
    else:
        from flight_io import entry_tools
    entry_tools(infer_plan)
    sys.exit(run_cli(dispatch))
