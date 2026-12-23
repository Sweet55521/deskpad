import sys; sys.dont_write_bytecode = True
import argparse, difflib, hashlib, json, re, struct, unicodedata, zlib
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
    forced = {aliases.get(d["target_language"],d["target_language"]) for d in (cap, case) if d.get("target_language")}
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
    def width(s):
        return sum(0 if unicodedata.combining(ch) else 2 if unicodedata.east_asian_width(ch) in "WF"
                   else 1 for ch in s)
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
        if explicit and unicodedata.normalize("NFKC", new) == unicodedata.normalize("NFKC", old):
            reference = reference.replace(old, new, 1)
        target = target.replace(old, new, 1)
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
    return dict(key=row["key"], prior=original, wanted=target, lines=wrap_line(target, row["width"]))


def draft(job, p, case, with_image=False):
    def optional(name):
        file = p.inbox/name
        return load_json(file) if file.is_file() else {}
    task = read_text(p.inbox/"task.md")
    cap, terms = optional("capability_scope.json"), optional("terms.json")
    path = (p.inbox/job["image"]).resolve()
    need(p.inbox.resolve() in path.parents, "原图须在输入目录内")
    source = read_image(path)
    size = list(source[0].size)
    lang = tongue(task, cap, case)
    rows = [locked(row, lang, terms, task) for row in job["labels"]]
    need(rows and len({r["key"] for r in rows}) == len(rows), "缺项或标签键重复")
    for row, label in zip(rows, job["labels"]):
        rect = label.get("region", [])
        need(len(rect)==4 and all(type(v) is int for v in rect), "须人工标定每个目标区域")
        x,y,r,b = rect
        need(0<=x<r<=size[0] and 0<=y<b<=size[1] and (r-x)*(b-y)<size[0]*size[1], "区域越界或覆盖全图")
        for other in rows:
            if "region" in other:
                a,c,d,e = other["region"]
                need(min(r,d)<=max(x,a) or min(b,e)<=max(y,c), "标注区域相交，请重新划分")
        row["region"] = rect
    resources = p.inbox/"environment/resources.yaml"
    budget = dict(canvas=size, original_hash=signature(path), language=lang, checks=rows,
                  fonts=optional("font_rules.json"), resources_declared=resources.is_file())
    return (budget,source) if with_image else budget


def infer_plan(case, task, inbox):
    """Use supplied label annotations only. Inferring boxes from artwork would authorize edits."""
    doc = case.get("ink",case)
    image = doc.get("image") or doc.get("source_image")
    if not image:
        images = [p.relative_to(inbox).as_posix() for p in sorted(inbox.rglob("*"))
                  if p.suffix.lower() in (".png",".jpg",".jpeg") and p.stem.lower()!="candidate" and not p.is_symlink()]
        named = [s for s in images if s in task]
        if len(named)==1:
            images = named
        need(len(images)==1,"原图不唯一，请在 case.json 用 image 标明原图")
        image = images[0]
    annotations = doc.get("labels") or doc.get("regions")
    for file in ("labels.json","regions.json"):
        if not annotations and (inbox/file).is_file():
            annotations = load_json(inbox/file)
            if isinstance(annotations,dict):
                annotations = annotations.get("labels") or annotations.get("regions")
    need(annotations,"缺人工标注，请在 case.json 或 labels.json 提供 text、region 和 swap")
    labels = []
    for i,item in enumerate(annotations,1):
        row = dict(item)
        row.setdefault("key",row.get("id",str(i)))
        row.setdefault("text",row.get("original",row.get("before")))
        row.setdefault("region",row.get("bbox"))
        need(row["text"] and row["region"],"标注缺原文或像素范围 "+str(i))
        after = row.get("replacement",row.get("after",row.get("target")))
        if after and after!=row["text"] and not row.get("swap"):
            row["swap"] = [[row["text"],after]]
        row.setdefault("width",sum(2 if unicodedata.east_asian_width(c) in "WF" else 1
                                   for c in (after or row["text"]))+2)
        labels.append(row)
    plan = {k:doc[k] for k in ("file","evidence","bind") if k in doc and isinstance(doc[k],(str,dict))}
    for k,v in {"image_file":"figure","output_image":"figure","regions":"readings"}.items():
        if k in contract(case)[0]:
            plan.setdefault("bind",{}).setdefault(k,v)
    return dict(plan,image=image,labels=labels)


def prepare(p,case):
    if getattr(p,"auto",False):
        spec = infer_plan(case,read_text(p.inbox/"task.md"),p.inbox)
        write(p.job,spec)
    budget = draft(load_json(p.job),p,case)
    write(p.work/"budget.json",budget)
    instructions = ["以原图为参考，保持画布、非目标像素和科学图形。仅改下列区域，按标注换行。"]
    for r in budget["checks"]:
        instructions.append(f"{r['key']} {r['region']} "+("擦净" if r.get("erase") else "\n".join(r["lines"])))
    (p.work/"edit_request.txt").write_bytes(("\n".join(instructions)+"\n").encode())


def intake():
    parser = argparse.ArgumentParser(description="制定逐标签字宽清单或核实最终图的实读记录")
    for key, default in (("job","/app/work/ink.json"), ("inbox","/input"), ("out","/app/output")):
        parser.add_argument(key, type=Path, nargs="?", default=Path(default))
    if auto_requested():
        inbox,work,out = auto_options()
        p = argparse.Namespace(job=work/"ink.json",inbox=inbox,out=out,auto=True)
    else:
        p = parser.parse_args()
    p.work = p.job.resolve().parent
    for path in (p.work, p.out.resolve()):
        need(p.inbox.resolve() not in [path, *path.parents], "输入目录只读")
    need(not p.work.is_relative_to(p.out.resolve()) and not p.inbox.resolve().is_relative_to(p.out.resolve()),
         "工作区和原件不得放进交付目录")
    p.out.mkdir(parents=True, exist_ok=True)
    check_output_tree(p.out)
    case = load_json(p.inbox/"case.json")
    keys, files = contract(case)
    result = dict.fromkeys(keys-{"all_present","delivery_audit"})
    result.update(case_id=case["case_id"], status="partial", uncertainty=["等待实际修图和逐标签核验"])
    receipt = receipt_path(case,p.out,p.work)
    need(not receipt.is_symlink(),"回执不可为链接")
    write(receipt,result)
    return p, case, result, [f.removeprefix("/app/output/") for f in files]


if __name__ == "__main__":
    try:
        args, meta, receipt, _ = intake()
        prepare(args,meta)
        close_case(meta,args.out,receipt,args.job,args.inbox)
    except Exception as exc:
        if "receipt" in globals():
            receipt["uncertainty"] = [str(exc)]
            close_case(meta,args.out,receipt,args.job,args.inbox)
        print(str(exc),file=sys.stderr)
        sys.exit(2)
