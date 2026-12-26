import sys; sys.dont_write_bytecode = True
import argparse, json, re, shutil, struct, subprocess, zlib
from pathlib import Path
try:
    from PIL import ImageChops
except ImportError:
    ImageChops = None
if __package__:
    from .label_budget import Image, ImageFilter, draft, equivalence, intake, need, read_image, signature, write
    from .label_budget import prepare, degraded, request_body, receipt_path
    from .label_routes import edit_svg, export_svg, pillow_edit
    from .flight_io import stash_artwork_drafts, load_json, close_case, run_cli, allowed_files, permitted, resolve_output_targets, artifact_path, path_fields, receipt_cli
else:
    from label_budget import Image, ImageFilter, draft, equivalence, intake, need, read_image, signature, write
    from label_budget import prepare, degraded, request_body, receipt_path
    from label_routes import edit_svg, export_svg, pillow_edit
    from flight_io import stash_artwork_drafts, load_json, close_case, run_cli, allowed_files, permitted, resolve_output_targets, artifact_path, path_fields, receipt_cli


def enlarge(samples, channels, region, scale=3):
    def block(kind, payload):
        return struct.pack(">I",len(payload))+kind+payload+struct.pack(">I",zlib.crc32(kind+payload))
    x,y,r,b = region
    header = struct.pack(">IIBBBBB", (r-x)*scale,(b-y)*scale,8,{1:0,2:4,3:2,4:6}[channels],0,0,0)
    compressor = zlib.compressobj()
    data = bytearray()
    from itertools import islice
    for row in islice(samples,y,b):
        stripe = bytearray((r-x)*channels*scale)
        for channel in range(channels):
            values = row[x*channels+channel:r*channels:channels]
            for offset in range(scale):
                stripe[offset*channels+channel::channels*scale] = values
        data.extend(compressor.compress((b"\0"+stripe)*scale))
    data.extend(compressor.flush())
    return b"\x89PNG\r\n\x1a\n"+block(b"IHDR",header)+block(b"IDAT",data)+block(b"IEND",b"")



def thresholds(scenario):
    name = scenario.lower().replace("-","_")
    if name == "glossary_translate":
        return .78,.85
    if "long_title" in name or "长标题" in name or name.startswith("title_"):
        return .84,.90
    return .88,.92


def difference_mask(old,new):
    """各通道最大绝对差严格超过 12 才纳入变化面积。"""
    if Image is not None:
        r,g,b = ImageChops.difference(old,new).split()
        return ImageChops.lighter(ImageChops.lighter(r,g),b).point([0]*13+[255]*243).tobytes()
    pixels = iter(map(lambda a,b:abs(a-b),old.tobytes(),new.tobytes()))
    return bytes(255 if max(rgb)>12 else 0 for rgb in zip(pixels,pixels,pixels))


def clusters(mask,w,h,checks,min_pixels=6):
    # 在 8 px 邻域连通，保留各簇精确像素边界；不让远处孤立曲线随标签回贴。
    regions = [r["region"] for r in checks if "region" in r]
    if len(regions)!=len(checks):
        regions = []
    # 先限制取样范围，避免一条贯穿画布的抗锯齿边把远隔的标签连成全幅框。
    tiles = {}
    for l,t,u,v in regions or [(0,0,w,h)]:
        x0,x1 = l,u
        for y in range(t,v):
            for run in re.finditer(b"\xff+",mask[y*w+x0:y*w+x1]):
                x,r = x0+run.start(),x0+run.end()
                for i in range(x//8,(r-1)//8+1):
                    left,right = max(x,i*8),min(r,i*8+8)
                    box = tiles.setdefault((i,y//8),[left,y,right,y+1,0])
                    box[4] += right-left
                    box[:4] = min(left,box[0]),min(y,box[1]),max(right,box[2]),max(y+1,box[3])
    boxes = []
    while tiles:
        key,(x,y,r,b,count) = tiles.popitem()
        stack = [key]
        while stack:
            i,j = stack.pop()
            for a in range(i-1,i+2):
                for c in range(j-1,j+2):
                    box = tiles.pop((a,c),None)
                    if box:
                        stack.append((a,c))
                        count += box[4]
                        x,y,r,b = min(x,box[0]),min(y,box[1]),max(r,box[2]),max(b,box[3])
        if count>=min_pixels:
            boxes.append([max(0,x-10),max(0,y-10),min(w,r+10),min(h,b+10)])
    return sorted(boxes)


def feather(old,new,boxes):
    """三像素过渡全部在扩展框内，外侧权重恒为零。"""
    w,h = old.size
    if Image is not None:
        mask = Image.new("L",old.size)
        for depth,weight in enumerate((40,128,215,255)):
            for x,y,r,b in boxes:
                inner = (x+depth if x else 0,y+depth if y else 0,r-depth if r<w else w,b-depth if b<h else h)
                if inner[2]>inner[0] and inner[3]>inner[1]:
                    mask.paste(weight,inner)
        return Image.composite(new,old,mask)
    rows = []
    for j,(src,dst) in enumerate(zip(old.rows,new.rows)):
        row,weights = bytearray(src),bytearray(w)
        for x,y,r,b in boxes:
            if not y<=j<b:
                continue
            dy = min(j-y if y else 3,b-1-j if b<h else 3)
            for i in range(x,r):
                depth = min(3,dy,i-x if x else 3,r-1-i if r<w else 3)
                weights[i] = max(weights[i],(40,128,215,255)[depth])
        for i,alpha in enumerate(weights):
            if alpha:
                for k in range(3*i,3*i+3):
                    row[k] = (src[k]*(255-alpha)+dst[k]*alpha+127)//255
        rows.append(bytes(row))
    return type(old)(rows)


def smooth_delete(image,box):
    """用候选框边缘的中位色压掉浅色残影，保留穿过区域的强对比图元。"""
    import statistics
    x,y,r,b = box
    if min(r-x,b-y)<5:
        return
    w = r-x
    data = bytearray(image.crop(box).tobytes())
    border = [3*(j*w+i) for j in range(b-y) for i in range(w) if i in (0,w-1) or j in (0,b-y-1)]
    tone = bytes(round(statistics.median(data[k+c] for k in border)) for c in range(3))
    def delta(k):
        return max(abs(data[k+c]-tone[c]) for c in range(3))
    if sum(delta(k)<=12 for k in border)<.80*len(border):
        return
    for k in range(0,len(data),3):
        if delta(k)<=32:
            data[k:k+3] = tone
    if Image is not None:
        image.paste(Image.frombytes("RGB",(w,b-y),bytes(data)),box)
    else:
        for j in range(y,b):
            start = (j-y)*w*3
            row = image.rows[j]
            image.rows[j] = row[:x*3]+bytes(data[start:start+w*3])+row[r*3:]


def outside_pixels(old,new,regions):
    if Image is not None:
        r,g,b = ImageChops.difference(old,new).split()
        changed = ImageChops.lighter(ImageChops.lighter(r,g),b)
        for box in regions:
            changed.paste(0,box)
        return old.width*old.height-changed.histogram()[0]
    count = 0
    for y,(a,z) in enumerate(zip(old.rows,new.rows)):
        line = bytearray(z)
        for l,t,r,b in regions:
            if t<=y<b:
                line[l*3:r*3] = a[l*3:r*3]
        count += sum(a[k:k+3]!=line[k:k+3] for k in range(0,len(a),3)) if a!=line else 0
    return count


def compose(old,new,budget,audit,warnings):
    w,h = old.size
    mask = difference_mask(old,new)
    count = mask.count(255)
    checks = budget["checks"]
    regions = [r["region"] for r in checks if "region" in r]
    bounded = bool(regions) and len(regions)==len(checks)
    audit.update(changed_fraction=count/(w*h),patches=[],composited=False,seed_threshold=12,min_pixels=6)
    if budget.get("channel")!="G" or audit["scenario"]=="glossary_translate" or count*100>45*w*h:
        audit["outside_changed_pixels"] = outside_pixels(old,new,regions) if bounded else None
        return None
    boxes = clusters(mask,w,h,checks)
    if bounded:
        # 有逐字授权框时，低反差文字也可以只在该框内回贴。
        for x,y,r,b in regions:
            if not any(x<u and r>l and y<v and b>t for l,t,u,v in boxes):
                boxes.append([max(0,x-10),max(0,y-10),min(w,r+10),min(h,b+10)])
    if not boxes:
        warnings.append("未检出六像素连续改动，保留低反差候选供核字")
        audit["outside_changed_pixels"] = None
        return None
    result = feather(old,new,boxes)
    if bounded:
        if Image is not None:
            clipped = old.copy()
            for box in regions:
                clipped.paste(result.crop(box),box)
        else:
            clipped = type(old)(list(old.rows))
            for x,y,r,b in regions:
                for j in range(y,b):
                    row = clipped.rows[j]
                    clipped.rows[j] = row[:3*x]+result.rows[j][3*x:3*r]+row[3*r:]
        result = clipped
        for row in checks:
            if row.get("erase"):
                smooth_delete(result,row["region"])
    outside = outside_pixels(old,result,regions if bounded else boxes)
    need(outside==0,"局部回贴越出授权区")
    audit.update(patches=boxes,composited=True,feather_px=3,outside_changed_pixels=outside)
    return result


def background(old, new, checks, scenario="correction"):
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
    if not n:
        mask = bytearray(gw*gh)
        n = len(mask)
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
    corr_min,cos_min = thresholds(scenario)
    need(corr >= .65,
         f"非目标区域结构变化，grid_corr={corr:.4f}，color_cos={cosine:.4f}")
    return dict(grid=[gw,gh],samples=n,changed=changed,mae=error/(3*n),grid_corr=corr,color_cos=cosine,
                scenario=scenario,grid_corr_min=corr_min,color_cos_min=cos_min,
                within_target=corr>=corr_min and cosine>=cos_min)


def proof_strip(work,index,before,after):
    """三联图依次为原件、交付像素和绝对差；候选坐标统一到同一尺度。"""
    directory = work/"crops"
    directory.mkdir(exist_ok=True)
    need(not directory.is_symlink(),"切片目录不可为链接")
    path = directory/f"{index:03d}-before-after-diff.png"
    w,h = after.size
    if before.size!=after.size:
        before = before.resize(after.size,2)
    if Image is not None and w*h>1_000_000:
        # 宽幅图逐行放大压缩，避免一次分配 27 倍画布。
        def scanlines():
            for y in range(h):
                a,b = (img.crop((0,y,w,y+1)) for img in (before,after))
                yield a.tobytes()+b.tobytes()+ImageChops.difference(a,b).tobytes()
        path.write_bytes(enlarge(scanlines(),3,[0,0,w*3,h]))
    elif Image is not None:
        strip = Image.new("RGB",(w*3,h))
        for i,tile in enumerate((before,after,ImageChops.difference(before,after))):
            strip.paste(tile,(w*i,0))
        strip.resize((w*9,h*3),0).save(path)
    else:
        merged = [a+b+bytes(abs(v-u) for v,u in zip(a,b)) for a,b in zip(before.rows,after.rows)]
        path.write_bytes(enlarge(merged,3,[0,0,w*3,h]))
    return path.relative_to(work).as_posix()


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
        warnings.append(f"尺寸从 {w}×{h} 变为 {nw}×{nh}，已按原图双线性对齐")
    if mode != new_mode:
        warnings.append(f"通道从 {mode} 变为 {new_mode}，按白底 RGB 比对")
    sampling = audit
    scenario = budget.get("scenario","correction")
    audit = background(old,new,[] if sampling else [r for r in budget["checks"] if "region" in r],scenario)
    if not audit["within_target"]:
        warnings.append(f"{scenario} 低于建议值，grid_corr={audit['grid_corr']:.4f}，color_cos={audit['color_cos']:.4f}")
    if audit["changed"] or audit["grid_corr"] < .99999 or audit["color_cos"] < .99999:
        warnings.append(f"框外网格有波动，可能来自重编码，平均绝对色差 {audit['mae']:.2f}")
    strips = ((0,0,w,min(h,2)),(0,max(0,h-2),w,h),(0,0,min(w,2),h),(max(0,w-2),0,w,h))
    if any(255 in difference_mask(old.crop(rect),new.crop(rect)) for rect in strips):
        warnings.append("画布边缘 2 px 内墨迹变化，请复核裁边")
    deliverable = marked
    # 先核验未经回贴的整张候选，再从实际交付像素制作实读切片。
    patched = None if sampling else compose(old,new,budget,audit,warnings)
    if patched is not None:
        new = raw = patched
        nw,nh = w,h
    if not sampling and (patched is not None or fmt=="JPEG"):
        deliverable = work/"delivery.png"
        need(deliverable.resolve()!=marked.resolve() and not deliverable.is_symlink(),"不能覆盖候选图")
        if Image is not None:
            raw.save(deliverable)
        else:
            deliverable.write_bytes(enlarge(raw.rows,3,[0,0,nw,nh],1))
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
        # 用交付分辨率取样，独立审计则保持候选原生像素。
        rect = [x*nw//w,y*nh//h,(r*nw+w-1)//w,(b*nh+h-1)//h]
        crop = raw.crop(rect)
        strip = proof_strip(work,i,old.crop(box),crop)
        cw,ch = crop.size
        if Image is not None:
            if new_mode == "L":
                crop = crop.convert("L")
            crop.resize((3*cw,3*ch),0).save(file)
        else:
            gray = new_mode == "L"
            rows = [row[::3] for row in crop.rows] if gray else crop.rows
            file.write_bytes(enlarge(rows,1 if gray else 3,[0,0,cw,ch]))
        links[entry["key"]] = dict(file=file.name,strip=strip,region=rect,zoom_sha256=signature(file))
        if entry.get("global_only"):
            global_link = links[entry["key"]]
    need(sampling or edited, "未实际修图")
    write(work/"zoom.json",dict(digest=signature(marked),delivery_sha256=signature(deliverable),windows=links))
    return links,warnings,audit,deliverable


def audit_only(orig, candidate, work_dir, regions=(), scenario="correction"):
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
    links,warnings,audit,_ = microscope(source,marked,dict(checks=checks,scenario=scenario),work,True)
    result = dict(audit,warnings=warnings,windows=links,digest=signature(marked))
    write(work/"audit.json",result)
    return result


def audit_cli():
    parser = argparse.ArgumentParser(description="仅审计结构及 3× 切片，不签收文字")
    parser.add_argument("--audit-only",nargs=2,metavar=("ORIGINAL","CANDIDATE"),type=Path,required=True)
    parser.add_argument("--work",type=Path,default=Path("/app/work"))
    parser.add_argument("--region",nargs=4,type=int,action="append")
    parser.add_argument("--scenario",default="correction")
    args = parser.parse_args()
    print(json.dumps(audit_only(*args.audit_only,args.work,args.region,args.scenario),ensure_ascii=False))
    return 0


def evidence_payload(case, name, language, rows, summary=None):
    """Respect per-file schemas, including arrays and named object fields."""
    spec = case.get("output_contract",{})
    spec = spec if isinstance(spec,dict) else {}
    schema = spec.get("evidence_schema",spec.get("evidence_format",spec.get("label_checks_schema",{})))
    for key in ("files","required_files","allowed_files","schemas","file_schemas"):
        entries = spec.get(key) or {}
        if isinstance(entries,dict):
            entry = entries.get(name,entries.get("/app/output/"+name))
        else:
            entry = next((e for e in entries if isinstance(e,dict) and
                          (e.get("path") or e.get("filename") or e.get("name")) in (name,"/app/output/"+name)),None)
        if isinstance(entry,dict) and any(k in entry for k in ("schema","fields","properties","required","type","format")):
            schema = entry.get("schema",entry)
    if isinstance(spec.get(name),dict):
        schema = spec[name].get("schema",spec[name])
    for key,relative in path_fields(case).items():
        if name==relative:
            schema = spec.get(key,{}).get("schema",schema)
    if isinstance(schema,str):
        schema = {"type":schema}
    if not isinstance(schema,dict) or schema.get("type",schema.get("format"))=="array":
        return rows
    keys = schema.get("required") or schema.get("fields") or schema.get("properties")
    if not isinstance(keys,(dict,list)):
        keys = [k for k in schema if k in ("language","regions","reads","readings","labels","label_checks","items")]
    if not keys and summary is not None and name in ("labels_check.json",path_fields(case).get("labels_check")):
        return summary
    if not keys and schema.get("type",schema.get("format")) not in ("object","json_object"):
        return summary if summary is not None else rows
    obj = {}
    for k in (keys or ["language","regions"]):
        if isinstance(k,dict):
            k = k["name"]
        if summary and k in summary:
            obj[k] = summary[k]
        elif k in ("language","lang","target_language"):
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
    need(witness.get("digest",witness.get("candidate_sha256")) == signature(marked), "实读针对的并非当前图")
    rows = next((witness[k] for k in ("reads","regions","readings","label_checks","labels") if k in witness),None)
    need(isinstance(rows,list),"核字记录须为逐标签数组")
    rows = [dict(r,key=str(r.get("key",r.get("label_id",r.get("id",""))))) for r in rows]
    by_key = {x["key"]:x for x in rows}
    need(len(by_key) == len(rows) and set(by_key) == {v["key"] for v in budget["checks"]}, "漏读、重复或额外条目")
    for v in budget["checks"]:
        item = by_key[v["key"]]
        if "actual_text" in item and not item.get("erased"):
            item.setdefault("observed_text",item["actual_text"])
        if links is not None:
            need(item.get("zoom_sha256")==links[v["key"]]["zoom_sha256"],"缺本版 3× 实读依据 "+v["key"])
        need(re.fullmatch(r"(?:VLM|OCR|人工):\s*\S.*", item.get("source", "")), "缺核验来源 " + v["key"])
        if v.get("erase"):
            need(item.get("erased") is True and not item.get("observed_text"), "未确认擦净 " + v["key"])
        else:
            observed = item.get("observed_text")
            need(isinstance(observed, str) and observed and not item.get("erased"), "必须实读 " + v["key"])
            need(equivalence(observed)==equivalence(v["wanted"]), "读数或符号码位不符 " + v["key"])
    return rows


def readback(p):
    if getattr(p,"readback",None):
        return p.readback
    return next((root/name for root in (p.work,p.inbox) for name in ("readings.json","readback.json","vision_readback.json")
                 if (root/name).is_file()),None)


def ocr_rows(budget,links,work):
    """只有定位框内全部读数相符时升级证据。空识别不能证明字已擦净。"""
    tool = shutil.which("tesseract")
    if not tool or any(c.get("erase") for c in budget["checks"]):
        return []
    rows,cache = [],{}
    for item in budget["checks"]:
        link = links[item["key"]]
        lang = "chi_sim+eng" if budget["language"] in ("zh","both") or re.search(r"[\u3400-\u9fff]",item["wanted"]) else "eng"
        try:
            key = (link["file"],lang)
            if key not in cache:
                proc = subprocess.run([tool,str(work/link["file"]),"stdout","-l",lang,"--psm","6"],
                                      capture_output=True,timeout=8,check=True)
                cache[key] = proc.stdout.decode("utf8").strip(" \t\r\n")
            actual = cache[key]
            if not item.get("region"):
                matched = [line for line in actual.splitlines() if equivalence(line)==equivalence(item["wanted"])]
                if len(matched)!=1 or item.get("keep_others"):
                    return []
                actual = matched[0]
        except (OSError,subprocess.SubprocessError,UnicodeError):
            return []
        if not actual or equivalence(actual)!=equivalence(item["wanted"]):
            return []
        rows.append(dict(key=item["key"],observed_text=actual,source="OCR:tesseract",
                         zoom_sha256=link["zoom_sha256"],visual_verified=True))
    return rows


def bitmap(p,budget,source):
    marked = p.work/"fallback.png"
    fallback = budget["channel"] in ("P","G+P")
    typeset = None
    if not budget["checks"] and budget["absent"]:
        src = p.inbox/p.normalized["image"]
        if src.suffix.lower()==".png":
            marked = src
        else:
            source[0].save(marked,format="PNG")
        proof_strip(p.work,1,source[0],source[0])
        return marked,[],dict(candidate_sha256=signature(marked),warnings=[],outside_changed=0,
                              outside_changed_pixels=0,outside_audit={"outside_changed_pixels":0},
                              visual_verified=False,renderer="no_visible_targets")
    if fallback:
        need(not p.clean or p.clean.resolve()!=marked.resolve(),"清底板与工作成图不可同名")
        typeset = pillow_edit(source[0],budget,marked,getattr(p,"clean",None))
    elif getattr(p,"candidate",None):
        marked = p.candidate
        need(marked.is_file(),"找不到指定候选图")
    else:
        for root in (p.work,p.inbox) if getattr(p,"auto",False) else (p.work,):
            candidates = [root/n for n in ("candidate.png","candidate.jpg","candidate.jpeg") if (root/n).is_file()]
            if candidates:
                break
        if not candidates and getattr(p,"direct",None):
            saved = p.work/"native_candidate.png"
            if p.direct!=saved:
                shutil.copyfile(p.direct,saved)
            candidates = [saved]
        need(len(candidates)==1,"请按 edit_request.txt 使用原生编辑并在工作区保留一张候选图")
        marked = candidates[0]
    links,warnings,audit,deliverable = microscope(source,marked,budget,p.work)
    if getattr(p,"preview_only",False):
        return deliverable,[],{}
    witness = readback(p)
    if witness:
        rows = match_rows(budget,load_json(witness),marked,links)
    else:
        rows = ocr_rows(budget,links,p.work)
    verified = bool(rows)
    if not verified:
        printed = {x["label_id"]:x["actual_text"] for x in typeset["labels"]} if typeset else {}
        rows = [dict(key=c["key"],original=c["prior"],expected=c.get("wanted",""),
                     source="pillow_typeset" if fallback else "edit_request",
                     region=c.get("region"),zoom_sha256=links[c["key"]]["zoom_sha256"],
                     visual_verified=False,**({"rendered_text":printed[c["key"]]} if fallback else {}))
                for c in budget["checks"]]
    facts = dict(candidate_sha256=signature(marked),warnings=warnings,outside_changed=audit["changed"],
                 outside_changed_pixels=audit.get("outside_changed_pixels"),outside_audit=audit,visual_verified=verified,
                 renderer={"P":"Pillow_fallback","G+P":"Pillow_clean_plate"}.get(budget["channel"],"native_edit"))
    if typeset:
        need(audit["outside_changed_pixels"]==0,"局部排字越出授权区")
        facts["typeset_audit"] = typeset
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
    preview = getattr(p,"preview_only",False)
    witness = None if preview else readback(p)
    try:
        png = files.get(".png") or p.work/"proof.png"
        if ".png" not in files:
            export_svg(svg,png)
        before = p.work/"before.png"
        export_svg(p.inbox/job["image"],before)
        old = read_image(before)[0]
        image = read_image(png)
        if witness or preview:
            checks = [dict(r,global_only=True) for r in budget["checks"]]
            links,_,_,_ = microscope(image,png,dict(checks=checks),p.work,True)
        proof_strip(p.work,1,old,image[0])
    except (OSError,ValueError) as exc:
        if witness or preview:
            raise
        if str(exc) not in warnings:
            warnings.append(str(exc))
    if witness:
        rows = match_rows(budget,load_json(witness),png,links)
    return files,rows,dict(svg_audit=audit,renderer="SVG_XML",exports=engines,warnings=warnings,
                           visual_verified=bool(witness))


def declared_texts(p,trail,case,budget):
    """调用方已按合同写出自核清单时，先比对实际下发记录，绝不静默覆盖错字。"""
    if not permitted(case,trail):
        return {}
    path = artifact_path(case,p.out,p.work,trail)
    if not path.is_file():
        return {}
    prior = receipt_path(case,p.out,p.work)
    last = load_json(prior) if prior.is_file() else {}
    if last.get("channel") in ("G","V","P","G+P") and last.get("artifacts",{}).get(trail)==signature(path):
        return {}
    data = load_json(path)
    summary = isinstance(data,dict) and "labels" in data
    if isinstance(data,dict):
        need(data.get("case_id",case["case_id"])==case["case_id"],"核对文件的 case_id 不符")
        need(data.get("target_language",budget["language"])==budget["language"],"核对文件目标语种不符")
        data = next((data[k] for k in ("labels","label_checks","regions","items","checks") if k in data),None)
    if summary:
        need(isinstance(data,list) and data,"自核清单缺少标签")
    elif not isinstance(data,list) or not any(isinstance(r,dict) and "actual_text" in r for r in data):
        return {}
    need(all(isinstance(r,dict) and "label_id" in r for r in data),"自核清单缺少 label_id")
    by_id = {str(row["label_id"]):row for row in data}
    need(len(by_id)==len(data) and set(by_id)==set(budget["label_order"]),"自核清单漏项、重复或多项")
    for task in budget["checks"]:
        key = task["key"]
        row = by_id[key]
        for field,expected in (("source_text",task["prior"]),("expected_text",task.get("wanted","")),
                               ("actual_text",task.get("wanted",""))):
            need(isinstance(row.get(field),str) and equivalence(row[field])==equivalence(expected),
                 f"核对文件 {key} 的 {field} 与核定文本不符")
    return by_id


def semantic_rows(budget,rows,work,declared):
    """按下发清单、XML 回读或绑定本图的实读比对。语义通过不代表像素实读。"""
    checks = budget["checks"]
    indexed = {r["key"]:r for r in rows}
    need(len(indexed)==len(rows)==len(checks),"核对条目数不符")
    channel = budget["channel"]
    if channel=="V":
        sent = {}
    else:
        batch = load_json(work/"edit_request.txt")
        need(batch==request_body(budget),"编辑清单与核定的原图、语言或目标词不符")
        sent = {r["label_id"]:r for r in batch["labels"]}
    results = []
    for item in checks:
        key = item["key"]
        row = indexed[key]
        expected = item.get("wanted","")
        if "observed_text" in row or row.get("erased"):
            actual = row.get("observed_text") or ""
            basis = "svg_xml" if row["source"]=="SVG:XML" else "pixel_reading"
        else:
            actual = row.get("rendered_text",declared.get(key,{}).get("actual_text",sent[key]["target_text"]))
            basis = row["source"]
        need(equivalence(actual)==equivalence(expected)==equivalence(item["atomic_wrapped_text"]),
             "语言、限定语、数值或单位不符 "+key)
        need((actual=="")==bool(item.get("erase")),"删除项不符 "+key)
        results.append(dict(row,label_id=key,source_text=item["prior"],expected_text=expected,
                            actual_text=actual,verification_basis=basis,
                            status="passed",panel_anchor=item.get("panel_anchor",""),keep_others=item.get("keep_others",False)))
    for item in budget.get("absent",[]):
        results.append(dict(key=item["key"],label_id=item["key"],not_in_figure=True,source_text=item["prior"],
                            expected_text="",actual_text="",glossary_target=item["glossary_target"],
                            status="passed",verification_basis="declared_absent",visual_verified=False))
    return sorted(results,key=lambda row:budget["label_order"].index(row["key"]))


def publish(p,case,receipt,required):
    job = p.normalized if hasattr(p,"normalized") else load_json(p.job)
    budget = load_json(p.work/"budget.json")
    current,source = draft(job,p,case,with_image=True)
    need(budget==current,"方案或原图变化，请重新排版")
    declared = list(dict.fromkeys(required+(allowed_files(case) or [])))
    channel = budget["channel"]
    preview = getattr(p,"preview_only",False)
    if preview:
        need(budget["checks"],"方案没有需实读的可见标签")
    if channel=="V":
        built,rows,facts = vector(p,job,budget,declared)
    else:
        deliverable,rows,facts = bitmap(p,budget,source)
        built = {".png":deliverable}
    if preview:
        return
    spec = case.get("output_contract",{})
    if isinstance(spec,dict) and spec.get("require_visual_verification") is True:
        need(facts["visual_verified"],"合同明确要求视觉实读证明，当前无法提供")
    defaults = {ext[1:]:job.get("file","") if str(job.get("file","")).lower().endswith(ext)
                else "figure"+ext for ext in built}
    defaults["evidence"] = job.get("evidence","labels_check.json")
    names = resolve_output_targets(case,p.out,defaults)
    trail = names.pop("evidence")
    images = {names[ext[1:]]:path for ext,path in built.items()}
    name = next((n for n in declared if n in images and permitted(case,n)),next(iter(images)))
    preferred = path_fields(case).get("figure")
    if preferred in images:
        name = preferred
    supplied = declared_texts(p,trail,case,budget)
    checked = semantic_rows(budget,rows,p.work,supplied)
    facts.update(figure=name,readings=rows,label_checks=checked,language=budget["language"],
                 target_language=budget["language"],channel=channel,digest=signature(images[name]),
                 source_sha256=budget["original_hash"])
    verified = sum(row["status"]=="passed" for row in checked)
    facts.update(scenario=budget["scenario"],all_verified=bool(checked) and verified==len(checked),
                 total_labels=len(checked),verified_count=verified,pixel_audit=facts.get("outside_audit",{}))
    files = {"result.json"}
    if permitted(case,trail):
        need(trail.lower().endswith(".json") and trail!="result.json","附件不可覆盖回执")
        facts["evidence"] = facts["labels_check"] = trail
        summary = dict(case_id=case["case_id"],labels=checked)
        for key in ("scenario","target_language","all_verified","visual_verified","total_labels","verified_count","pixel_audit"):
            summary[key] = facts[key]
        data = evidence_payload(case,trail,budget["language"],rows if facts["visual_verified"] else checked,summary)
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
    for other in required:
        if other in files or not other.lower().endswith(".png") or not permitted(case,other):
            continue
        other_path = artifact_path(case,p.out,p.work,other)
        if other_path.is_file():
            read_image(other_path)
            need(signature(other_path)!=facts["digest"],"双图合同不可复用同一图件")
            files.add(other)
    for key,path in path_fields(case).items():
        if path in files:
            need(key not in ("case_id","status","uncertainty","visual_verified","digest","change_record","artifacts","sources"),"路径字段与回执冲突 "+key)
            receipt[key] = path
    stash_artwork_drafts(case,p.out,p.work,files)
    extra = {x.relative_to(p.out).as_posix() for x in p.out.rglob("*") if x.is_file()}-files
    gaps = sorted(set(required)-files)
    if name not in files:
        gaps.append("无合同允许的图件格式，工作区保留可用产物")
    gaps += ["清理非本次交付项 "+x for x in sorted(extra)]
    receipt.update(status="partial" if gaps else "completed",uncertainty=gaps)


def audit_report(work,record):
    warnings = ["[WARN] "+w for w in record.get("warnings") or []]
    if record.get("channel") in ("G","P","G+P") and not record.get("visual_verified") and record.get("readings"):
        warnings.append("[WARN] UNVERIFIABLE_BITMAP_OCR 无像素实读，核对范围限于编辑清单和图像结构")
    issues = record["uncertainty"]
    errors = ["[ERROR] "+s for s in issues]
    write(work/"audit_report.json",dict(case_id=record["case_id"],status=record["status"],
          visual_verified=bool(record.get("visual_verified")),warnings=warnings,errors=errors))
    for msg in errors:
        print(msg,file=sys.stderr)
    return 2 if errors else 0


if __name__ == "__main__":
    try:
        if any(arg.split("=",1)[0]=="--finalize-values" for arg in sys.argv[1:]):
            sys.exit(run_cli(receipt_cli))
        if "--audit-only" in sys.argv:
            sys.exit(run_cli(audit_cli))
        args, meta, record, files = intake(gate=True)
        if getattr(args,"auto",False):
            prepare(args,meta)
        publish(args,meta,record,files)
        if args.preview_only:
            print(args.work/"zoom.json")
            sys.exit(0)
    except Exception as exc:
        if "record" not in globals() or args.preview_only:
            print("[ERROR]",str(exc),file=sys.stderr)
            sys.exit(2)
        degraded(args,record,exc)
    close_case(meta,args.out,record,args.job,args.inbox,work=args.work)
    sys.exit(audit_report(args.work,record))
