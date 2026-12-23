import sys; sys.dont_write_bytecode = True
import csv, argparse, difflib, hashlib, json, re, struct, unicodedata, zlib
from collections import Counter
from pathlib import Path
if __package__:
    from .flight_io import auto_options, auto_requested, receipt_path
    from .flight_io import contract, load_json, read_text, close_case, check_output_tree
else:
    from flight_io import auto_options, auto_requested, receipt_path
    from flight_io import contract, load_json, read_text, close_case, check_output_tree
try:
    from PIL import Image, ImageOps, ImageFilter
except ImportError:
    Image = ImageFilter = None

HAN = r"[\u3400-\u9fff]"
NUMBER = r"[+−-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
UNIT = r"(?:[μµumn]?g(?:/m[³3]|\s+m⁻³)|[μµun]?mol(?:/m[²2]/s|\s+m⁻²\s+s⁻¹)|°C|℃|K(?![A-Za-z])|pp[mb]\b|hPa\b|m/s|%|nm\b)"
MEASURE = re.compile(r"(?:[nNpP]\s*[=<>≤≥]\s*|[<>≤≥]=?\s*)?"+NUMBER+
                     r"(?:\s*±\s*"+NUMBER+r")?(?:\s*"+UNIT+r")?"
                     r"|(?:[A-Za-z]+[-_]?)?[₀-₉⁰¹²³⁴-⁹⁺⁻]+|"+UNIT+r"|[α-ωΑ-Ω±≤≥<>]")
FOLD = str.maketrans({"µ":"μ", "℃":"°C", "−":"-"})


def need(condition, message):
    if not condition:
        raise ValueError(message)


def signature(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, data):
    path.write_bytes((json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode())


def equivalence(s):
    return " ".join(s.translate(FOLD).split())


def png_data(file, decoded=None):
    raw = file.read_bytes()
    need(raw.startswith(b"\x89PNG\r\n\x1a\n"), "缺 Pillow 时请使用 PNG，JPEG 需要 Pillow")
    pos, compressed, size = 8, bytearray(), None
    palette = alpha_table = b""
    while pos < len(raw):
        n, kind = struct.unpack_from(">I4s", raw, pos)
        body = raw[pos+8:pos+8+n]
        crc, = struct.unpack_from(">I", raw, pos+8+n)
        need(zlib.crc32(kind+body) == crc, "PNG 校验失败")
        if kind == b"IHDR":
            w, h, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", body)
            need(0 < w*h <= 40_000_000, "画布尺寸异常")
            need(not interlace and ((depth == 8 and color in (0,2,4,6)) or
                 (color == 3 and depth in (1,2,4,8))), "缺 Pillow，请提供非交错 8 位或索引色 PNG")
            size, channels = (w, h), {0:1,2:3,3:1,4:2,6:4}[color]
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            alpha_table = body
        elif kind == b"IDAT":
            compressed.extend(body)
        pos += n+12
        if kind == b"IEND":
            need(size and min(size) > 0, "空画布")
            step, ink = (w*channels*depth+7)//8+1, hashlib.sha256()
            if color == 3:
                need(palette and len(palette)%3 == 0, "索引色表不完整")
                lut = [palette[3*i:3*i+3]+(alpha_table[i:i+1] or b"\xff") for i in range(len(palette)//3)]
            stream = zlib.decompressobj()
            data = stream.decompress(compressed, h*step+1)
            need(stream.eof and not stream.unused_data, "压缩像素流异常")
            need(len(data) == h*step, "像素数据不全")
            prev, colors = bytearray(step-1), set()
            for offset in range(0, len(data), step):
                mode = data[offset]
                row = bytearray(data[offset+1:offset+step])
                need(mode <= 4, "PNG 行编码异常")
                if mode:
                    for j, v in enumerate(row):
                        a, b, c = (row[j-channels] if j >= channels else 0), prev[j], (prev[j-channels] if j >= channels else 0)
                        if mode == 4:
                            pa, pb, pc = abs(b-c), abs(a-c), abs(a+b-2*c)
                            delta = a if pa <= min(pb, pc) else b if pb <= pc else c
                        else:
                            delta = a if mode == 1 else b if mode == 2 else (a+b)//2
                        row[j] = (v+delta) & 255
                prev = row
                if color == 3:
                    row = bytearray().join(lut[(row[i*depth//8] >> (8-depth-i*depth%8)) & ((1<<depth)-1)]
                                           for i in range(w))
                stride = len(row)//w
                if len(colors) < 2:
                    for j in range(0, len(row), stride):
                        pixel = row[j:j+stride]
                        alpha = pixel.pop() if stride in (2,4) else 255
                        colors.add(tuple(255-(255-v)*alpha//255 for v in pixel))
                        if len(colors) > 1:
                            break
                ink.update(row)
                if decoded is not None:
                    decoded.append(bytes(row))
            need(len(colors) > 1, "拒绝单色或透明空图")
            return list(size), ink.hexdigest()
    raise ValueError("PNG 不完整")


class RGBRows:
    """无 Pillow 时只实现比对和取证所需的 RGB 操作。"""
    def __init__(self, rows):
        self.rows = rows
        self.size = len(rows[0])//3, len(rows)

    def crop(self, box):
        x,y,r,b = box
        return RGBRows([row[x*3:r*3] for row in self.rows[y:b]])

    def tobytes(self):
        return b"".join(self.rows)

    def resize(self, size, resample=2):
        if size == self.size:
            return self
        def axis(n, m):
            for i in range(m):
                p = min(n-1, max(0, (i+.5)*n/m-.5))
                if resample == 0:
                    p = int(p+.5)
                yield int(p), min(n-1,int(p)+1), p-int(p)
        xs = list(axis(self.size[0],size[0]))
        rows = []
        for top,bottom,v in axis(self.size[1],size[1]):
            a,b = self.rows[top],self.rows[bottom]
            rows.append(bytes(round((1-v)*((1-u)*a[3*x+k]+u*a[3*r+k])+
                                    v*((1-u)*b[3*x+k]+u*b[3*r+k])) for x,r,u in xs for k in range(3)))
        return RGBRows(rows)


def read_image(path):
    if Image is not None:
        with Image.open(path) as src:
            need(src.format in ("PNG","JPEG") and 0 < src.width*src.height <= 40_000_000, "图像格式或尺寸异常")
            view = ImageOps.exif_transpose(src) if src.getexif().get(274,1) != 1 else src
            if "A" in view.getbands() or "transparency" in view.info:
                rgba = view.convert("RGBA")
                rgb = Image.new("RGB",view.size,"white")
                rgb.paste(rgba,mask=rgba.getchannel("A"))
            else:
                rgb = view.convert("RGB")
            need(any(a != b for a,b in rgb.getextrema()), "拒绝单色或透明空图")
            return rgb,src.mode,src.format
    rows = []
    (w,h),_ = png_data(path,rows)
    c = len(rows[0])//w
    if c != 3:
        for j,row in enumerate(rows):
            if c in (2,4):
                row = bytes(255-((255-v)*row[i-i%c+c-1]+127)//255
                            for i,v in enumerate(row) if i%c != c-1)
            if c <= 2:
                triplets = bytearray(w*3)
                triplets[::3] = triplets[1::3] = triplets[2::3] = row
                row = bytes(triplets)
            rows[j] = row
    return RGBRows(rows),("L","LA","RGB","RGBA")[c-1],"PNG"


def tongue(task, cap, case):
    aliases = {"bilingual":"both","preserve_original":"keep"}
    spec = case.get("output_contract",{})
    rule = spec.get("target_language") if isinstance(spec,dict) else None
    explicit = {"target_language":rule} if isinstance(rule,str) and rule in ("both","zh","en","keep","bilingual","preserve_original") else {}
    forced = {aliases.get(d["target_language"],d["target_language"]) for d in (cap,case,explicit) if d.get("target_language")}
    if re.search(r"(?:保持|保留|仅用|只用)英文|keep (?:the )?(?:figure )?in english",task,re.I):
        need(not forced.intersection({"both","zh"}), "英文保留要求与翻译配置冲突")
        forced.add("keep" if "en" not in forced else "en")
    need(len(forced) <= 1, "语言要求冲突")
    if forced:
        lang = forced.pop()
    else:
        request = re.sub(r"(?:严禁|禁止|无需|不要|不必|勿|不得|不用|不允许|不翻|不译|不输出|不改|do not|don't|never|no translation)[^。，；\n,.]*", "", task, flags=re.I)
        lang = "keep"
        for code, pattern in (("both",r"中英双语|英中双语|(?<!no )\bbilingual\b"),
                              ("zh",r"(?:译成|改为|翻成|译为|输出|翻译为|翻译成)中文|translate (?:in)?to chinese"),
                              ("en",r"(?:译成|改为|翻成|译为|输出|翻译为|翻译成)英文|translate (?:in)?to english")):
            if re.search(pattern, request, re.I):
                lang = code
                break
    lang = {"bilingual":"both", "preserve_original":"keep"}.get(lang, lang)
    if lang == "keep":
        return "keep"
    need(lang in ("zh", "en", "both"), "未知目标语言")
    return lang


def wrap_line(line, budget):
    width = equivalents
    if width(line) <= budget:
        return [line]
    spans = [m.span() for m in MEASURE.finditer(line)]
    choices = []
    for i in range(1, len(line)):
        if not (line[i-1].isspace() or re.search(HAN, line[i-1:i+1])):
            continue
        if any(a < i < b for a, b in spans) or line[i] in "，。、：）)]":
            continue
        a, b = line[:i].strip(), line[i:].strip()
        if a and b and max(width(a), width(b)) <= budget:
            choices.append((abs(width(a)-width(b)), [a, b]))
    need(choices, "两行仍超宽，请增加版心或调小字体，保留全文")
    return min(choices)[1]


def locked(row, lang, terms, task):
    original = row["text"]
    need(original.strip() and row["key"].strip(), "空标签")
    if row.get("erase") is True:
        need(not row.get("swap"), "删除项不得兼作替换")
        clauses = re.split(r"[\n。；，,;]",task)
        need(any(original in s and re.search(r"删除|擦除|移除|去掉|\b(?:remove|erase|delete)\b",s,re.I)
                 and not re.search(r"严禁|禁止|不要|不得|不可|不删|勿|保留|do not|never|don't",s,re.I)
                 for s in clauses), "删除须有原任务逐项授权 "+original)
        return dict(key=row["key"], prior=original, erase=True)
    target = reference = original
    for old, new in row.get("swap", []):
        need(old and target.count(old) == 1 and new.strip(), "替换需唯一且非空")
        typo = (min(len(old),len(new)) >= 4 and re.fullmatch("[a-zA-Z]+",old) and re.fullmatch("[a-zA-Z]+",new)
                and abs(len(old)-len(new))<=1 and difflib.SequenceMatcher(None,old,new).ratio()>=.8
                and re.search(r"拼写|错字|typo|spelling",task,re.I))
        instruction = re.escape(old) + r"""[”'"]?\s*(?:修正为|改成|改为|更正为|替换为|→|->|to)\s*[“'"]?""" + re.escape(new)
        explicit = re.search(instruction, task) is not None
        need(typo or terms.get(old) == new or (lang == "both" and terms.get(old) == new.replace(old,"").strip())
             or explicit
             or equivalence(old) == equivalence(new), "需原任务或术语表明确支持替换")
        if (explicit or terms.get(old)==new) and unicodedata.normalize("NFKC",new)==old:
            reference = reference.replace(old, new, 1)
        target = target.replace(old, new, 1)
    secondary = None
    if lang=="both" and target!=original:
        secondary = target[len(original):].strip() if target.startswith(original) else target
        need(secondary,"双语副行缺失")
        target = original+" "+secondary
    def tokens(t):
        return Counter(re.sub(r"\s+", "", m[0]) for m in MEASURE.finditer(t.translate(FOLD)))
    need(not (tokens(reference) - tokens(target)), "条件、单位或上下标丢失")
    for station in re.findall(r"\b[A-Z]{1,6}[-_]\d+\b", original):
        need(station in target, "站号改变")
    for word in row.get("retain", []):
        need(equivalence(word) in equivalence(target), "限定语遗漏 " + word)
    src_zh, dst_zh = (bool(re.search(HAN, t)) for t in (original, target))
    if not row.get("swap") and not re.search(r"[a-zA-Z]{3,}|[\u3400-\u9fff]", original):
        pass
    elif lang == "keep":
        need(src_zh == dst_zh, "未经授权改变语言")
    elif lang == "en":
        need(not dst_zh, "英文图误入中文")
    elif lang == "both":
        need(dst_zh and re.search("[a-zA-Z]", target) and equivalence(original) in equivalence(target), "需保留两种语言")
    else:
        need(dst_zh, "未按要求翻译")
    if lang in ("zh", "both"):
        for term, translation in terms.items():
            if term in original:
                need(translation in target, "遗漏术语 " + term)
    lines = [original]+wrap_line(secondary,row["width"]) if secondary else wrap_line(target,row["width"])
    return dict(key=row["key"],prior=original,wanted=target,lines=lines,bilingual=bool(secondary))


def task_text(inbox,case):
    path = inbox/"task.md"
    return read_text(path) if path.is_file() else case.get("task","")


def context(inbox,case):
    cap = load_json(inbox/"capability_scope.json") if (inbox/"capability_scope.json").is_file() else {}
    path,flags = inbox/"environment/resources.yaml",{}
    if path.is_file():
        # Read capability scalars only. Never evaluate YAML tags or commands.
        for k,v in re.findall(r"(?m)^[ \t-]*([\w-]+)[ \t]*:[ \t]*([^#\n]*)",read_text(path)):
            flags[k.lower().replace("-","_")] = v.strip().strip("'\"").lower()
    for obj in (cap,case.get("environment"),case):
        if isinstance(obj,dict):
            flags.update({k:str(v).lower() for k,v in obj.items() if isinstance(v,(str,bool,int))})
    yes,no = {"true","yes","1","available","enabled"},{"false","no","0","none","unavailable","disabled","[]","null"}
    text = flags.get("text_only") in yes or flags.get("mode") in ("text_only","text-only") or any(
        flags.get(k) in no for k in ("vision","visual","vlm","vision_available","ocr","visual_reading","can_view_images"))
    model = [flags.get(k) for k in ("image_generation","image_edit","image_editing","image_gen","native_image_edit",
                                    "image_model","image_tools","image_editing_available","image_generation_tools","image_editing_tools","tools","imagegen","image_generation_available")]
    return cap,text,any(v in no for v in model) and not any(v in yes for v in model)


def term_pairs(inbox,case,ledger=None):
    pairs = {}
    left = ("source","source_text","original","original_text","from","before","old","text","en","english","原文","英文","源词","原标签","原词")
    right = ("target","target_text","translation","translated","replacement","after","to","new","zh","chinese","译文","中文","目标","目标文本","替换")
    def add(a,b):
        need(isinstance(a,str) and isinstance(b,str) and a.strip() and b.strip(),"术语需提供非空的原文、目标文本")
        a,b = a.strip(),b.strip()
        if ledger is not None:
            ledger.append(dict(text=a,target=b))
        need(pairs.setdefault(a,b)==b,"对照表硬冲突 "+a)
    def records(items):
        if isinstance(items,dict):
            if isinstance(items.get("terms"),(list,dict)):
                return records(items["terms"])
            for a,b in items.items():
                add(a,b)
        else:
            for row in items:
                if isinstance(row,dict):
                    add(next((row[k] for k in left if row.get(k)),None),next((row[k] for k in right if row.get(k)),None))
                else:
                    add(*row)
    records(case.get("terms",{}))
    for row in case.get("labels") or case.get("regions") or case.get("label_tasks") or case.get("edits") or []:
        if isinstance(row,dict):
            a,b = next((row[k] for k in left if row.get(k)),None),next((row[k] for k in right if row.get(k)),None)
            if a and b:
                add(a,b)
    for path in sorted(inbox.rglob("*")):
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(inbox.resolve()):
            continue
        ext = path.suffix.lower()
        if path.name=="terms.json":
            records(load_json(path))
        elif ext in (".csv",".md"):
            lines = read_text(path).splitlines()
            rows = csv.reader(lines) if ext==".csv" else (
                s.strip().strip("|").split("|") if "|" in s else [] for s in lines)
            columns = None
            for cells in rows:
                cells = [s.strip(" \t\x60*") for s in cells]
                low = [s.lower() for s in cells]
                if any(k in low for k in left) and any(k in low for k in right):
                    columns = [next(low.index(k) for k in keys if k in low) for keys in (left,right)]
                elif not cells:
                    columns = None
                elif columns and len(cells)>max(columns) and not all(re.fullmatch("[: -]*",v) for v in cells):
                    add(*(cells[i] for i in columns))
                elif not columns and ext==".csv" and path.stem=="terms" and len(cells)==2:
                    add(*cells)
    return pairs


def equivalents(s):
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def infer_plan(case,task,inbox,has_candidate=False,ledger=None):
    if __package__:
        from .label_routes import svg_labels
    else:
        from label_routes import svg_labels
    doc = case.get("ink",case)
    image = doc.get("image") or doc.get("source_image") or doc.get("original_image")
    if not image:
        images = [p.relative_to(inbox).as_posix() for p in sorted(inbox.rglob("*"))
                  if p.suffix.lower() in (".svg",".png",".jpg",".jpeg") and p.stem.lower()!="candidate" and not p.is_symlink()]
        images = [s for s in images if s in task] or images
        need(len(images)==1,"原图不唯一或缺失，请在 case.json 用 image 标明原图")
        image = images[0]
    path = (inbox/image).resolve()
    need(inbox.resolve() in path.parents and path.is_file(),"原图须在输入目录内")
    cap,text_only,no_model = context(inbox,case)
    lang = tongue(task,cap,case)
    pairs = term_pairs(inbox,case,ledger)
    items = doc.get("labels") or doc.get("regions") or doc.get("label_tasks") or doc.get("edits")
    for file in ("labels.json","regions.json"):
        if not items and (inbox/file).is_file():
            items = load_json(inbox/file)
            if isinstance(items,dict):
                items = items.get("labels") or items.get("regions")
    vector = path.suffix.lower()==".svg"
    forced = str(doc.get("channel","")).upper()
    request = re.sub(r"(?:禁止|不得|勿|不要|不可|do not|never)[^。；\n,.]*","",task,flags=re.I)
    if re.search(r"(?:必须|要求|请用|使用|采用)(?:平台)?(?:原生)?(?:生图|图像编辑模型)|must use (?:the )?(?:native )?image (?:editor|model)",request,re.I):
        forced = "G"
    nodes = svg_labels(path.read_bytes()) if vector else []
    channel = "V" if nodes and forced!="G" else "G"
    if channel=="G" and forced!="G" and (forced=="P" or (no_model and not has_candidate)):
        need(not vector,"无原生生图或可用的局部位图工具链")
        channel = "P"
    need(forced!="D" and not (channel=="G" and forced=="G" and no_model and not has_candidate),
         "任务所需的原生图像编辑不可用")
    need(channel!="V" or len({n["key"] for n in nodes})==len(nodes),"SVG 标签 id 重复")
    if not items:
        if channel=="V":
            items = [dict(key=n["key"],text=n["text"].strip()) for n in nodes if any(k in n["text"] for k in pairs)]
        else:
            items = [dict(text=k) for k in pairs]
    labels,seen = [],set()
    for i,item in enumerate(items,1):
        row = dict(item)
        key = row.get("key",row.get("id"))
        text = row.get("text") or row.get("original") or row.get("before") or row.get("source")
        if channel=="V":
            by_id = [(j,n) for j,n in enumerate(nodes) if key and (key==n["key"] or key in n["ids"])]
            matches = by_id or [(j,n) for j,n in enumerate(nodes) if text and text in n["text"]]
            need(len(matches)==1,"SVG 文字定位须唯一 "+str(key or text))
            idx,node = matches[0]
            need(idx not in seen,"同一标签请合并替换 "+node["key"])
            seen.add(idx)
            row["index"] = idx
            key = key or node["key"]
            original = node["text"].strip()
            need(not text or text in original,"标签与 SVG 原文不符 "+str(key))
            text = text or original
        else:
            original = text
            row["region"] = row.get("region") or row.get("bbox")
        need(original,"缺少原始标签 "+str(i))
        row.update(key=str(key or i),text=original)
        after = row.get("replacement") or row.get("after") or row.get("target") or row.get("target_text")
        if not row.get("erase") and not row.get("swap"):
            if after and text in pairs:
                need(after in (pairs[text],text+"\n"+pairs[text],text+" "+pairs[text]),"目标与对照表冲突 "+text)
            if after:
                swaps = [[text,after]]
            elif original in pairs:
                swaps = [[original,pairs[original]]]
            else:
                swaps = [[a,b] for a,b in pairs.items() if a in original]
            row["swap"] = [[a,b] for a,b in swaps if a!=b]
        new = original
        for a,b in row.get("swap",[]):
            new = new.replace(a,b,1)
        row.setdefault("width",max(equivalents(original),equivalents(new))+2)
        labels.append(row)
    need(labels,"未找到获授权的目标文字，请提供标签或对照表")
    plan = {k:doc[k] for k in ("file","evidence","bind") if k in doc and isinstance(doc[k],(str,dict))}
    for k,v in {"image_file":"figure","output_image":"figure","regions":"readings","image_path":"figure",
                "output_file":"figure","edited_image":"figure","label_checks":"label_checks"}.items():
        if k in contract(case)[0]:
            plan.setdefault("bind",{}).setdefault(k,v)
    return dict(plan,image=image,labels=labels,channel=channel,target_language=lang,
                text_only=text_only,vector_source=vector)


def draft(job,p,case,with_image=False):
    if __package__:
        from .label_routes import export_svg
    else:
        from label_routes import export_svg
    cap,text_only,_ = context(p.inbox,case)
    task = task_text(p.inbox,case)
    terms = term_pairs(p.inbox,case)
    path = (p.inbox/job["image"]).resolve()
    need(p.inbox.resolve() in path.parents,"原图须在输入目录内")
    lang = tongue(task,cap,case)
    channel = job.get("channel","G")
    source,size = None,None
    if channel!="V":
        bitmap = path
        if path.suffix.lower()==".svg":
            bitmap = p.work/"reference.png"
            export_svg(path,bitmap)
        source = read_image(bitmap)
        size = list(source[0].size)
    rows = []
    for label in job["labels"]:
        row = locked(label,lang,terms,task)
        rows.append(row)
        width = max(map(equivalents,row.get("lines",[""])))
        row.update(width_ratio=round(width/max(1,equivalents(row["prior"])),4),
                   atomic_wrapped_text="\n".join(row.get("lines",[])))
        if channel=="V":
            row["index"] = label["index"]
            continue
        rect = label.get("region")
        if not rect and job.get("channel"):
            row["global_only"] = True
            continue
        need(rect and len(rect)==4 and all(type(v) is int for v in rect),"局部修改需要逐项标定区域")
        x,y,r,b = rect
        need(0<=x<r<=size[0] and 0<=y<b<=size[1] and (r-x)*(b-y)<size[0]*size[1], "区域越界或覆盖全图")
        for other in rows:
            if "region" in other:
                a,c,d,e = other["region"]
                need(min(r,d)<=max(x,a) or min(b,e)<=max(y,c), "标注区域相交，请重新划分")
        row["region"] = rect
    need(rows and len({r["key"] for r in rows})==len(rows),"缺项或标签键重复")
    fonts = p.inbox/"font_rules.json"
    budget = dict(canvas=size,original_hash=signature(path),language=lang,checks=rows,channel=channel,
                  fonts=load_json(fonts) if fonts.is_file() else {},text_only=text_only,
                  resources_declared=(p.inbox/"environment/resources.yaml").is_file())
    return (budget,source) if with_image else budget


def prepare(p,case):
    report = dict(target_language=case.get("target_language","keep"),output_contract=case.get("output_contract",{}),
                  label_tasks=[],recommended_channel="D",uncertainty=[])
    try:
        if getattr(p,"auto",False):
            candidate = any((root/f"candidate.{ext}").is_file() for root in (p.work,p.inbox) for ext in ("png","jpg","jpeg"))
            job = infer_plan(case,task_text(p.inbox,case),p.inbox,candidate,report["label_tasks"])
            write(p.job,job)
        else:
            job = load_json(p.job)
        report.update(image=job["image"],label_tasks=job["labels"])
        budget = draft(job,p,case)
        report.update(target_language=budget["language"],recommended_channel=budget["channel"],
                      label_tasks=budget["checks"],text_only=budget["text_only"],
                      source_sha256=budget["original_hash"],resources_declared=budget["resources_declared"])
        if budget["channel"]=="P":
            need(all("region" in r for r in budget["checks"]),"P 通道缺少授权像素框，保留字宽预算，不能安全覆盖")
            need(Image is not None,"P 通道缺少 Pillow")
        write(p.work/"budget.json",budget)
        if budget["channel"]=="G":
            instructions = ["以原图为参考，保持画布、背景与科学图形。仅改所列标签，按标注换行。"]
            for r in budget["checks"]:
                instructions.append(f"{r['key']} {r.get('region','原文定位')} {r['prior']} → "+
                                    ("擦净" if r.get("erase") else r["atomic_wrapped_text"]))
            (p.work/"edit_request.txt").write_bytes(("\n".join(instructions)+"\n").encode())
    except Exception as exc:
        report.update(recommended_channel="D",uncertainty=[str(exc)])
        if not report["label_tasks"]:
            report["label_tasks"] = case.get("labels") or case.get("regions") or []
        raise
    finally:
        write(p.work/"inspect_report.json",report)
    return report


def degraded(p,record,exc):
    report_file = p.work/"inspect_report.json"
    details = load_json(report_file) if report_file.is_file() else {}
    rows = [dict(key=task.get("key",str(i)),original=task.get("prior",task.get("text")),
                 expected=task.get("wanted",task.get("target")),status="unverified",visual_verified=False)
            for i,task in enumerate(details.get("label_tasks",[]),1) if isinstance(task,dict)]
    record.update(channel="D",uncertainty=[f"{type(exc).__name__}: {exc}"],status="partial",
                  target_language=details.get("target_language"),label_checks=rows,visual_verified=False)
    write(p.work/"label_checks.json",dict(label_checks=rows,uncertainty=record["uncertainty"]))


def intake():
    parser = argparse.ArgumentParser(description="制定逐标签字宽清单或核实最终图的实读记录")
    for key, default in (("job","/app/work/ink.json"), ("inbox","/input"), ("out","/app/output")):
        parser.add_argument(key, type=Path, nargs="?", default=Path(default))
    argv = sys.argv[1:]
    inspect = argv[:1]==["inspect"]
    if inspect:
        argv = argv[1:]
    text_only = "--text-only" in argv
    if text_only:
        argv.remove("--text-only")
    if inspect or auto_requested(argv):
        inbox,work,out = auto_options(argv)
        p = argparse.Namespace(job=work/"ink.json",inbox=inbox,out=out,auto=True)
    else:
        p = parser.parse_args(argv)
    p.inspect,p.text_only = inspect,text_only
    need(not p.job.is_symlink(),"工作方案不可为链接")
    p.work = p.job.resolve().parent
    for path in (p.work, p.out.resolve()):
        need(p.inbox.resolve() not in [path, *path.parents], "输入目录只读")
    need(not p.work.is_relative_to(p.out.resolve()) and not p.inbox.resolve().is_relative_to(p.out.resolve()) and
         not p.out.resolve().is_relative_to(p.work),
         "工作区和原件不得放进交付目录")
    p.out.mkdir(parents=True, exist_ok=True)
    check_output_tree(p.out)
    p.work.mkdir(parents=True,exist_ok=True)
    case = load_json(p.inbox/"case.json")
    keys, files = contract(case)
    result = dict.fromkeys(keys-{"all_present","delivery_audit"})
    result.update(case_id=case["case_id"], status="partial", uncertainty=["等待实际修图和逐标签核验"])
    receipt = receipt_path(case,p.out,p.work)
    need(not receipt.is_symlink(),"回执不可为链接")
    return p, case, result, [f.removeprefix("/app/output/") for f in files]


if __name__ == "__main__":
    try:
        args, meta, receipt, _ = intake()
        report = prepare(args,meta)
        if args.inspect:
            print(json.dumps(report,ensure_ascii=False))
        else:
            close_case(meta,args.out,receipt,args.job,args.inbox)
    except Exception as exc:
        if "receipt" in globals():
            degraded(args,receipt,exc)
            close_case(meta,args.out,receipt,args.job,args.inbox)
        print(str(exc),file=sys.stderr)
        sys.exit(2)
