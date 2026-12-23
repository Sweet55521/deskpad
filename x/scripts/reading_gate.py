import sys; sys.dont_write_bytecode = True
import argparse, json, re, shutil, struct, zlib
from pathlib import Path
if __package__:
    from .label_budget import Image, ImageFilter, draft, equivalence, intake, need, read_image, signature, write
    from .label_budget import prepare, degraded
    from .label_routes import edit_svg, export_svg, pillow_edit
    from .flight_io import load_json, close_case, run_cli, allowed_files, permitted, resolve_output_targets, artifact_path
else:
    from label_budget import Image, ImageFilter, draft, equivalence, intake, need, read_image, signature, write
    from label_budget import prepare, degraded
    from label_routes import edit_svg, export_svg, pillow_edit
    from flight_io import load_json, close_case, run_cli, allowed_files, permitted, resolve_output_targets, artifact_path


def enlarge(samples, channels, region):
    def block(kind, payload):
        return struct.pack(">I",len(payload))+kind+payload+struct.pack(">I",zlib.crc32(kind+payload))
    x,y,r,b = region
    header = struct.pack(">IIBBBBB", (r-x)*3,(b-y)*3,8,{1:0,2:4,3:2,4:6}[channels],0,0,0)
    compressor = zlib.compressobj()
    data = bytearray()
    for row in samples[y:b]:
        stripe = b"".join(row[i:i+channels]*3 for i in range(x*channels,r*channels,channels))
        data.extend(compressor.compress((b"\0"+stripe)*3))
    data.extend(compressor.flush())
    return b"\x89PNG\r\n\x1a\n"+block(b"IHDR",header)+block(b"IDAT",data)+block(b"IEND",b"")


def background(old, new, checks):
    w,h = old.size
    gw,gh = min(64,w),min(64,h)
    def grid(image):
        if Image is None:
            return image.resize((gw,gh)).tobytes()
        small = image.resize((gw,gh),2,reducing_gap=2.0)
        if min(gw,gh) >= 32:
            small = small.filter(ImageFilter.GaussianBlur(min(1.75,208/min(w,h))))
        return small.tobytes()

    # 估框留 15 像素，另留 5 像素避免平滑时编辑墨迹渗入邻格。
    a,b = grid(old),grid(new)
    # 提示用最近邻样点，避免正负交替噪声在平滑时相互抵消。
    p,q = (im.resize((gw,gh),0).tobytes() for im in (old,new))
    for pad in (min(20,min(w,h)//6),0):
        mask = bytearray(gw*gh)
        for entry in checks:
            x,y,r,t = entry["region"]
            l = max(0,(x-pad)*gw//w)
            end = min(gw,((r+pad)*gw+w-1)//w)
            for j in range(max(0,(y-pad)*gh//h),min(gh,((t+pad)*gh+h-1)//h)):
                mask[j*gw+l:j*gw+end] = b"\1"*(end-l)
        if mask.count(0) >= len(mask)//8:
            break
    n = mask.count(0)
    need(n, "没有可核验的非目标区域")
    sx = sy = xx = yy = xy = aa = bb = ab = error = changed = 0
    for i,skip in enumerate(mask):
        if skip:
            continue
        k = 3*i
        r,g,t = a[k:k+3]
        u,v,z = b[k:k+3]
        x,y = 77*r+150*g+29*t, 77*u+150*v+29*z
        sx += x
        sy += y
        xx += x*x
        yy += y*y
        xy += x*y
        aa += r*r+g*g+t*t
        bb += u*u+v*v+z*z
        ab += r*u+g*v+t*z
        delta = abs(p[k]-q[k])+abs(p[k+1]-q[k+1])+abs(p[k+2]-q[k+2])
        error += delta
        changed += delta > 0
    vx,vy = n*xx-sx*sx,n*yy-sy*sy
    # 两侧均近乎纯色时，微弱量化噪声没有可比较的结构。
    corr = 1.0 if max(vx,vy) <= (3*256*n)**2 else (n*xy-sx*sy)/max(1,(vx*vy)**.5)
    cosine = 1.0 if max(aa,bb) <= 27*n else ab/max(1,(aa*bb)**.5)
    need(corr >= .88 and cosine >= .95,
         f"非目标区域结构变化，grid_corr={corr:.4f}，color_cos={cosine:.4f}")
    return dict(grid=[gw,gh],samples=n,changed=changed,mae=error/(3*n),grid_corr=corr,color_cos=cosine)


def microscope(source, marked, budget, work, audit=False):
    old,mode,_ = source
    raw,new_mode,fmt = read_image(marked)
    w,h = old.size
    nw,nh = raw.size
    links,warnings = {},[]
    need(abs(nw*h-w*nh)*20 <= w*nh, "候选图宽高比偏差超过 5%")
    new = raw
    if old.size != raw.size:
        new = raw.resize(old.size,2)
        warnings.append(f"尺寸从 {w}×{h} 变为 {nw}×{nh}，仅比对时双线性缩放")
    if mode != new_mode:
        warnings.append(f"通道从 {mode} 变为 {new_mode}，按白底 RGB 比对")
    sampling = audit
    audit = background(old,new,[] if sampling else [r for r in budget["checks"] if "region" in r])
    if audit["changed"] or audit["grid_corr"] < .99999 or audit["color_cos"] < .99999:
        warnings.append(f"框外网格有波动，可能来自重编码，平均绝对色差 {audit['mae']:.2f}")
    edited = False
    global_link = None
    for i,entry in enumerate(budget["checks"],1):
        if entry.get("global_only") and global_link:
            links[entry["key"]] = global_link
            continue
        box = entry.get("region",[0,0,w,h])
        if entry.get("global_only"):
            warnings.append("未给像素框，使用全图审计与 3× 全图核验 "+entry["key"])
        x,y,r,b = box
        if not sampling:
            changed = old.crop(box).tobytes() != new.crop(box).tobytes()
            edited |= changed
            if entry.get("erase") or entry.get("wanted") != entry["prior"]:
                need(changed, "目标区域未修改 "+entry["key"])
        if min(x,y,w-r,h-b)<2:
            warnings.append("靠近画布边缘，复核裁边 "+entry["key"])
        file = work/f"read-{i}-3x.png"
        # 放大候选图原生像素，避免把比对时的插值当成实读依据。
        rect = [x*nw//w,y*nh//h,(r*nw+w-1)//w,(b*nh+h-1)//h]
        crop = raw.crop(rect)
        cw,ch = crop.size
        if Image is not None:
            if new_mode == "L":
                crop = crop.convert("L")
            crop.resize((3*cw,3*ch),0).save(file)
        else:
            gray = new_mode == "L"
            rows = [row[::3] for row in crop.rows] if gray else crop.rows
            file.write_bytes(enlarge(rows,1 if gray else 3,[0,0,cw,ch]))
        links[entry["key"]] = dict(file=file.name,region=rect,zoom_sha256=signature(file))
        if entry.get("global_only"):
            global_link = links[entry["key"]]
    need(sampling or edited, "未实际修图")
    write(work/"zoom.json",dict(digest=signature(marked),windows=links))
    deliverable = marked
    if fmt == "JPEG" and not sampling:
        deliverable = work/"delivery.png"
        raw.save(deliverable)
    return links,warnings,audit,deliverable


def audit_only(orig, candidate, work_dir, regions=()):
    """Check global fidelity and save native-pixel 3x samples. Never sign off text."""
    work,marked = Path(work_dir),Path(candidate)
    source = read_image(Path(orig))
    w,h = source[0].size
    work.mkdir(parents=True,exist_ok=True)
    if not regions:
        dx,dy = min(256,(w+1)//2),min(256,(h+1)//2)
        regions = [[x,y,x+dx,y+dy] for y in sorted({0,h-dy}) for x in sorted({0,w-dx})]
    checks = []
    for i,(x,y,r,b) in enumerate(regions,1):
        need(0<=x<r<=w and 0<=y<b<=h,"切片超出原图")
        checks.append(dict(key=str(i),region=[x,y,r,b]))
    links,warnings,audit,_ = microscope(source,marked,dict(checks=checks),work,True)
    result = dict(audit,warnings=warnings,windows=links,digest=signature(marked))
    write(work/"audit.json",result)
    return result


def audit_cli():
    parser = argparse.ArgumentParser(description="仅审计结构及 3× 切片，不签收文字")
    parser.add_argument("--audit-only",nargs=2,metavar=("ORIGINAL","CANDIDATE"),type=Path,required=True)
    parser.add_argument("--work",type=Path,default=Path("/app/work"))
    parser.add_argument("--region",nargs=4,type=int,action="append")
    args = parser.parse_args()
    print(json.dumps(audit_only(*args.audit_only,args.work,args.region),ensure_ascii=False))
    return 0


def evidence_payload(case, name, language, rows):
    """Respect per-file schemas, including arrays and named object fields."""
    spec = case.get("output_contract",{})
    spec = spec if isinstance(spec,dict) else {}
    schema = spec.get("evidence_schema",spec.get("evidence_format",spec.get("label_checks_schema",{})))
    for key in ("files","required_files","allowed_files","schemas","file_schemas"):
        entries = spec.get(key,{})
        if isinstance(entries,dict):
            entry = entries.get(name,entries.get("/app/output/"+name))
        else:
            entry = next((e for e in entries if isinstance(e,dict) and
                          (e.get("path") or e.get("filename") or e.get("name")) in (name,"/app/output/"+name)),None)
        if isinstance(entry,dict) and any(k in entry for k in ("schema","fields","properties","required","type","format")):
            schema = entry.get("schema",entry)
    if isinstance(spec.get(name),dict):
        schema = spec[name].get("schema",spec[name])
    if isinstance(schema,str):
        schema = {"type":schema}
    if not isinstance(schema,dict) or schema.get("type",schema.get("format"))=="array":
        return rows
    keys = schema.get("required") or schema.get("fields") or schema.get("properties")
    if not isinstance(keys,(dict,list)):
        keys = [k for k in schema if k in ("language","regions","reads","readings","labels","label_checks","items")]
    if not keys and schema.get("type",schema.get("format")) not in ("object","json_object"):
        return rows
    obj = {}
    for k in (keys or ["language","regions"]):
        if isinstance(k,dict):
            k = k["name"]
        if k in ("language","lang","target_language"):
            obj[k] = language
        elif k == "case_id":
            obj[k] = case["case_id"]
        elif k in ("regions","labels","reads","readings","items","annotations","checks","label_checks") or (
                schema.get("properties",{}).get(k,{}).get("type")=="array"):
            obj[k] = rows
        else:
            raise ValueError("核验附件缺少来源字段 "+k)
    return obj


def match_rows(budget, witness, marked, links=None):
    need(witness["digest"] == signature(marked), "实读针对的并非当前图")
    rows = witness.get("reads",witness.get("regions",witness.get("readings",witness.get("label_checks"))))
    need(isinstance(rows,list),"核字记录须为逐标签数组")
    by_key = {x["key"]:x for x in rows}
    need(len(by_key) == len(rows) and set(by_key) == {v["key"] for v in budget["checks"]}, "漏读、重复或额外条目")
    for v in budget["checks"]:
        item = by_key[v["key"]]
        if links is not None:
            need(item.get("zoom_sha256")==links[v["key"]]["zoom_sha256"],"缺本版 3× 实读依据 "+v["key"])
        need(re.fullmatch(r"(?:VLM|OCR|人工):\s*\S.*", item.get("source", "")), "缺核验来源 " + v["key"])
        if v.get("erase"):
            need(item.get("erased") is True and not item.get("observed_text"), "未确认擦净 " + v["key"])
        else:
            observed = item.get("observed_text")
            need(isinstance(observed, str) and observed and not item.get("erased"), "必须实读 " + v["key"])
            allowed = {equivalence(v["wanted"]), equivalence("\n".join(v["lines"]))}
            need(equivalence(observed) in allowed, "读数或符号不符 " + v["key"])
            lines = [equivalence(s) for s in observed.splitlines()]
            need(len(lines) == 1 or lines == [equivalence(s) for s in v["lines"]], "断行与核定位置不一致 "+v["key"])
    return rows


def bitmap(p,budget,source,strict):
    marked = p.work/"fallback.png"
    fallback = budget["channel"]=="P"
    if fallback:
        pillow_edit(source[0],budget,marked)
    else:
        for root in (p.work,p.inbox) if getattr(p,"auto",False) else (p.work,):
            candidates = [root/n for n in ("candidate.png","candidate.jpg","candidate.jpeg") if (root/n).is_file()]
            if candidates:
                break
        need(len(candidates)==1,"请按 edit_request.txt 使用原生编辑并在工作区保留一张候选图")
        marked = candidates[0]
    links,warnings,audit,deliverable = microscope(source,marked,budget,p.work)
    witness = p.work/"readings.json"
    if not witness.is_file() and (p.inbox/"readings.json").is_file():
        witness = p.inbox/"readings.json"
    verified = witness.is_file()
    if verified:
        rows = match_rows(budget,load_json(witness),marked,links)
    else:
        need(not strict or budget["text_only"] or p.text_only or fallback,
             "已生成 3× 核验图，请按实际像素逐项实读；无视觉环境可声明 --text-only")
        warnings.append("UNVERIFIABLE_BITMAP_OCR 缺少 3× 逐字实读，仅通过结构、语言方案与文件检查")
        rows = [dict(key=c["key"],original=c["prior"],expected=c.get("wanted",""),source="structural_only",
                     region=c.get("region"),zoom_sha256=links[c["key"]]["zoom_sha256"],
                     status="unverified",visual_verified=False) for c in budget["checks"]]
    facts = dict(candidate_sha256=signature(marked),warnings=warnings,outside_changed=audit["changed"],
                 outside_audit=audit,visual_verified=verified,renderer="Pillow_fallback" if fallback else "native_edit")
    return deliverable,rows,facts


def vector(p,job,budget,declared):
    svg = p.work/"edited.svg"
    rows,audit = edit_svg(p.inbox/job["image"],budget["checks"],svg)
    formats = {Path(f).suffix.lower() for f in declared}
    if not formats.intersection({".svg",".png",".pdf"}):
        formats.add(Path(job.get("file","figure.svg")).suffix.lower())
    files,engines,warnings = {},{},[]
    for ext in (".svg",".png",".pdf"):
        if ext not in formats:
            continue
        if ext==".svg":
            files[ext] = svg
        else:
            dest = svg.with_suffix(ext)
            try:
                engines[ext[1:]] = export_svg(svg,dest)
                files[ext] = dest
            except ValueError as exc:
                warnings.append(str(exc))
    if not files:
        files[".svg"] = svg
    witness = next((root/"readings.json" for root in (p.work,p.inbox) if (root/"readings.json").is_file()),None)
    if witness:
        png = files.get(".png") or p.work/"proof.png"
        if ".png" not in files:
            export_svg(svg,png)
        image = read_image(png)
        checks = [dict(r,global_only=True) for r in budget["checks"]]
        links,_,_,_ = microscope(image,png,dict(checks=checks),p.work,True)
        rows = match_rows(budget,load_json(witness),png,links)
    return files,rows,dict(svg_audit=audit,renderer="SVG_XML",exports=engines,warnings=warnings,
                           visual_verified=bool(witness))


def publish(p,case,receipt,required):
    job = load_json(p.job)
    budget = load_json(p.work/"budget.json")
    current,source = draft(job,p,case,with_image=True)
    need(budget==current,"方案或原图变化，请重新排版")
    declared = list(dict.fromkeys(required+(allowed_files(case) or [])))
    channel = budget["channel"]
    if channel=="V":
        built,rows,facts = vector(p,job,budget,declared)
    else:
        # Legacy proof workflows expect a pause for manual verification of erasures.
        strict = not getattr(p,"auto",False) or ("evidence" in receipt and any(c.get("erase") for c in budget["checks"]))
        deliverable,rows,facts = bitmap(p,budget,source,strict)
        built = {".png":deliverable}
    spec = case.get("output_contract",{})
    if isinstance(spec,dict) and spec.get("require_visual_verification") is True:
        need(facts["visual_verified"],"合同明确要求视觉实读证明，当前无法提供")
    defaults = {ext[1:]:job.get("file","") if str(job.get("file","")).lower().endswith(ext)
                else "figure"+ext for ext in built}
    defaults["evidence"] = job.get("evidence","evidence.json")
    names = resolve_output_targets(case,p.out,defaults)
    trail = names.pop("evidence")
    images = {names[ext[1:]]:path for ext,path in built.items()}
    name = next((n for n in declared if n in images and permitted(case,n)),next(iter(images)))
    facts.update(figure=name,readings=rows,label_checks=rows,language=budget["language"],
                 target_language=budget["language"],channel=channel,digest=signature(images[name]),
                 source_sha256=budget["original_hash"])
    files = {"result.json"}
    if trail in declared and permitted(case,trail):
        need(trail.lower().endswith(".json") and trail!="result.json","附件不可覆盖回执")
        facts["evidence"] = trail
        data = evidence_payload(case,trail,budget["language"],rows)
        dst = artifact_path(case,p.out,p.work,trail)
        dst.parent.mkdir(parents=True,exist_ok=True)
        write(dst,data)
        files.add(trail)
    receipt.update(facts)
    for k, link in job.get("bind",{}).items():
        need(k not in ("status","case_id","uncertainty"),"保护固定字段")
        receipt[k] = facts[link]
    for relative,path in images.items():
        if not permitted(case,relative):
            continue
        need(Path(relative).suffix.lower()==path.suffix.lower(),"合同图件与实际格式冲突")
        dst = artifact_path(case,p.out,p.work,relative)
        dst.parent.mkdir(parents=True,exist_ok=True)
        if path.resolve()!=dst.resolve():
            shutil.copyfile(path,dst)
        need(signature(dst)==signature(path),"交付图读回不符")
        files.add(relative)
    extra = {x.relative_to(p.out).as_posix() for x in p.out.rglob("*") if x.is_file()}-files
    gaps = [k for k,v in receipt.items() if v is None]+sorted(set(required)-files)
    if name not in files:
        gaps.append("无合同允许的图件格式，工作区保留可用产物")
    gaps += ["清理非本次交付项 "+x for x in sorted(extra)]
    receipt.update(status="partial" if gaps else "completed",uncertainty=gaps)


if __name__ == "__main__":
    try:
        if "--audit-only" in sys.argv:
            sys.exit(run_cli(audit_cli))
        args, meta, record, files = intake()
        if getattr(args,"auto",False):
            prepare(args,meta)
        publish(args,meta,record,files)
    except Exception as exc:
        if "record" not in globals():
            print(str(exc),file=sys.stderr)
            sys.exit(2)
        degraded(args,record,exc)
    close_case(meta,args.out,record,args.job,args.inbox)
    sys.exit(0 if record["status"]=="completed" else 2)
