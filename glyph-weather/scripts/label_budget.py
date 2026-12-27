import sys; sys.dont_write_bytecode = True
import csv, argparse, difflib, hashlib, json, os, re, struct, unicodedata, zlib
from collections import Counter
from pathlib import Path
if __package__:
    from .flight_io import receipt_path, resolve_output_targets, permitted, artifact_path
    from .flight_io import contract, load_json, read_text, close_case, check_output_tree
else:
    from flight_io import auto_options, auto_requested, receipt_path, resolve_output_targets, permitted, artifact_path
    from flight_io import contract, load_json, read_text, close_case, check_output_tree
try:
    from PIL import Image, ImageOps, ImageFilter
except ImportError:
    Image = ImageFilter = None

HAN = r"[\u3400-\u9fff]"
NUMBER = r"[+−-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
UNIT = r"(?:[µμunm]?M(?![A-Za-z])|m/s|[μµumn]?g(?:/m[³3]|\s+m⁻³)|[μµun]?mol(?:/m[²2]/s|\s+m⁻²\s+s⁻¹)|°C|℃|K(?![A-Za-z])|[µμunmkM]?W(?![A-Za-z])|[cmk]?m[²³⁻¹]+|[cmk]?m(?![A-Za-z])|pp[mb]\b|hPa\b|m/s|%|nm\b)"
MEASURE = re.compile(r"(?:[nNpP]\s*[=<>≤≥]\s*|[<>≤≥]=?\s*)?"+NUMBER+
                     r"(?:\s*±\s*"+NUMBER+r")?(?:\s*"+UNIT+r")?"
                     r"|(?:[A-Za-z]+[-_]?)?[₀-₉⁰¹²³⁴-⁹⁺⁻]+|(?<![A-Za-z])"+UNIT+r"|[α-ωΑ-Ω±≤≥<>]")


def need(condition, message):
    if not condition:
        raise ValueError(message)


def signature(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, data):
    path.write_bytes((json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode())


def equivalence(s):
    """仅忽略普通空格、制表符和排版换行，原样比较其他 Unicode 码位。"""
    return re.sub(r"[ \t\r\n]+", "", s)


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


LANGUAGE_ALIASES = {"bilingual":"both","zh-en":"both","en-zh":"both","preserve_original":"keep",
                    "chinese":"zh","english":"en","中文":"zh","英文":"en","双语":"both"}
LANGUAGE_FIELDS = ("requested_language_mode","language_mode","output_language","target_language","edition")
KEEP_ENGLISH = (r"(?:保持|保留)英文(?!\s*(?:缩写|简称|专名|专有名词|术语|字母|标识|代码|单位|符号|[A-Za-z]))"
                r"|(?:仅用|只用)英文|keep (?:the )?(?:figure )?in english")


def scope_languages(cap):
    """保留原始双语顺序，非语言版本号不参与语言锁。"""
    for key in LANGUAGE_FIELDS:
        value = cap.get(key)
        if isinstance(value,dict):
            value = value.get("value",value.get("const"))
        if value:
            value = str(value).strip().lower()
            if key!="edition" or value in LANGUAGE_ALIASES or value in ("both","zh","en","keep"):
                yield value


def tongue(task, cap, case):
    spec = case.get("output_contract",{})
    rule = spec.get("target_language") if isinstance(spec,dict) else None
    if isinstance(rule,dict):
        rule = rule.get("value",rule.get("const"))
    values = list(scope_languages(cap))
    if case.get("target_language"):
        values.append(case["target_language"])
    if isinstance(rule,str) and (rule in LANGUAGE_ALIASES or rule in ("both","zh","en","keep")):
        values.append(rule)
    forced = {LANGUAGE_ALIASES.get(v,v) for v in values}
    if re.search(KEEP_ENGLISH,task,re.I):
        need(not forced.intersection({"both","zh"}), "英文保留要求与翻译配置冲突")
        forced.add("keep" if "en" not in forced else "en")
    need(len(forced) <= 1, "语言要求冲突")
    request = re.sub(r"(?:严禁|禁止|无需|不要|不必|勿|不得|不用|不允许|不翻|不译|不输出|不改|do not|don't|never|no translation)[^。，；\n,.]*", "", task, flags=re.I)
    lang = "keep"
    for code, pattern in (("both",r"中英双语|英中双语|(?<!no )\bbilingual\b|\b(?:zh-en|en-zh)\b"),
                              ("zh",r"(?:译成|改为|翻成|译为|输出|翻译为|翻译成)中文|translate (?:in)?to chinese"),
                              ("en",r"(?:译成|改为|翻成|译为|输出|翻译为|翻译成)英文|translate (?:in)?to english")):
        if re.search(pattern, request, re.I):
            lang = code
            break
    if forced:
        need(lang=="keep" or lang in forced,"任务与方案的目标语言冲突")
        lang = forced.pop()
    if lang == "keep":
        return "keep"
    need(lang in ("zh", "en", "both"), "未知目标语言")
    return lang


def language_lock(task,cap,case,doc):
    rule = doc.get("target_language",doc.get("language"))
    language = tongue(task,cap,case)
    if rule:
        want = tongue("",{},{"target_language":rule})
        if language!="keep" or case.get("target_language") or any(scope_languages(cap)) or re.search(
                KEEP_ENGLISH+r"|不翻译|不要翻译|keep .*english|do not translate",task,re.I):
            need(language==want,"方案与任务语言冲突")
        language = want
    orders = {v for v in scope_languages(cap) if v in ("zh-en","en-zh")}
    for src in (case,doc,cap,case.get("output_contract",{})):
        if not isinstance(src,dict):
            continue
        for name in ("bilingual_order","language_order","order","target_language"):
            value = src.get(name)
            if isinstance(value,dict):
                value = value.get("value")
            if name in ("bilingual_order","language_order") and value:
                need(value in ("zh-en","en-zh"),"双语顺序须为 zh-en 或 en-zh")
            if value in ("zh-en","en-zh"):
                orders.add(value)
    for order,pat in (("zh-en",r"中文在[上前]|先中后英|\bzh-en\b"),("en-zh",r"英文在[上前]|先英后中|\ben-zh\b")):
        if language=="both" and re.search(pat,task,re.I):
            orders.add(order)
    need(len(orders)<=1 and (language=="both" or not orders),"双语顺序冲突")
    return language,next(iter(orders),None)


def latex_hints(text):
    """只建议排版转写；是否采纳仍以任务和术语表为准。"""
    hints = {}
    for match in re.finditer(r"\\mu(?![A-Za-z])|[A-Za-z]+(?:[_^](?:\{[+\-0-9]+\}|[+\-0-9]+))+",text):
        raw = match[0]
        def glyph(token):
            table = "₀₁₂₃₄₅₆₇₈₉₊₋" if token[1]=="_" else "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻"
            return token[2].strip("{}").translate(str.maketrans("0123456789+-",table))
        hints[raw] = "µ" if raw==r"\mu" else re.sub(r"([_^])(\{[+\-0-9]+\}|[+\-0-9]+)",glyph,raw)
    return hints


def font_rules(inbox,case):
    rel = case.get("font_rules_file")
    if isinstance(rel,str) and rel.strip():
        path = (inbox/rel.strip().removeprefix("/input/")).resolve()
        need(inbox.resolve() in path.parents and path.is_file(),"font_rules_file 须位于输入目录内 "+rel)
        rules = load_json(path)
    else:
        path = inbox/"font_rules.json"
        rules = load_json(path) if path.is_file() else case.get("font_rules",{})
    need(isinstance(rules,dict),"font_rules 应为对象")
    return rules


def direct_candidate(p,case):
    """接收合同路径中的新原生输出，重跑时区分已合成图与原始候选。"""
    if getattr(p,"inspect",False):
        return None
    filename = case.get("ink",case).get("file")
    default = filename if isinstance(filename,str) and filename.lower().endswith(".png") else "figure.png"
    name = resolve_output_targets(case,p.out,{"png":default})["png"]
    if not permitted(case,name) or not name.lower().endswith(".png"):
        return None
    path = artifact_path(case,p.out,p.work,name)
    if not path.is_file():
        return None
    receipt = receipt_path(case,p.out,p.work)
    last = load_json(receipt) if receipt.is_file() else {}
    if last.get("digest")!=signature(path):
        return path
    need(last.get("case_id")==case["case_id"],"合同路径已有其他任务成稿，请提供本次候选")
    saved = p.work/"native_candidate.png"
    if (last.get("case_id")==case["case_id"] and last.get("channel")=="G" and saved.is_file()
            and last.get("candidate_sha256")==signature(saved)):
        return saved
    return None


def label_action(row):
    if row.get("erase") or row.get("delete") or row.get("action") in ("erase","delete","remove"):
        return "erase"
    if row.get("retain_only") is True or row.get("action")=="retain":
        return "retain"
    return "absent_skip" if row.get("not_in_figure") else "replace"


def request_body(budget):
    body = dict(target_language=budget["language"],bilingual_order=budget.get("bilingual_order"),scenario=budget["scenario"],
                source_sha256=budget["original_hash"],font_rules=budget["fonts"],
                instruction="仅在干净原图上单批全画幅直接改字，锁定目标语言与双语先后顺序（单图双语默认中文在上、英文在下，除非另有指定）。禁止新增原图不存在的标签。"
                            "只改指定面板或箭头位置，同词其他位置保持原样。保留原尺寸与宽幅图两端边距，锁定地图投影、等值线、等压线、填色场、色标、坐标轴、风矢、箭头、引线、图例与配色 100% 不变。"
                            "逐条照录目标文本的 Unicode 码位，仅可调整空白和换行。保留条件、数值、上下标与单位大小写，避开旋转/竖排坐标轴标题与标注引线。"
                            "严禁互换 0/O、l/1、α/a、µ/μ、−/-、′/'、×/x、≤/<、°C/℃、CO₂/CO2 或全半角标点。删除项清理悬空标点并按原色原宽接续穿框线条，禁止残影或新增水印、引号和数字。",
                labels=[dict(label_id=r["key"],source_text=r["prior"],target_text=r.get("wanted",""),
                             action=label_action(r),region=r.get("region"),
                             panel_anchor=r.get("panel_anchor",""),keep_others=r.get("keep_others",False),
                             atomic_wrapped_text=r["atomic_wrapped_text"],layout_tier=r["layout_tier"])
                        for r in budget["checks"] if not r.get("retain_only")])
    if budget.get("keep_as_english"):
        exceptions = {}
        if budget.get("scoped_overrides"):
            body["scoped_overrides"] = budget["scoped_overrides"]
            for item in body["scoped_overrides"]:
                where = item["panel_anchor"] or item["region"]
                exceptions.setdefault(item["source_text"],[]).append(f'[{item["label_id"]}] at {where}')
        body["keep_as_english"] = [word+(" (except explicitly targeted "+", ".join(exceptions[word])+")"
                                         if word in exceptions else "") for word in budget["keep_as_english"]]
        body["instruction"] += "仅在明确标出的例外位置改动 keep_as_english 所列英文，其他位置均按原样保留。"
    return body


def wrap_line(line, budget):
    width = equivalents
    if width(line) <= budget:
        return [line]
    spans = [m.span() for m in MEASURE.finditer(line)]
    spans += [m.span() for m in re.finditer(r"[（(]\s*[nN]\s*=\s*\d+\s*[)）]|\bp\s*[<=>≤≥]\s*\.?\d+(?:\.\d+)?",line,re.I)]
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
    if row.get("retain_only") is True or row.get("action")=="retain":
        need(not (row.get("erase") or row.get("delete") or row.get("not_in_figure") or row.get("swap")
                  or row.get("override_protected")) and row.get("target_text") in (None,"",original),
             "保留项不得兼作修改或缺席项 "+row["key"])
        return dict(key=row["key"],prior=original,wanted=original,lines=[original],retain_only=True)
    if row.get("not_in_figure"):
        return dict(key=row["key"],prior=original,wanted="",not_in_figure=True,glossary_target=row.get("target_text",""))
    if row.get("erase") is True:
        need(not row.get("swap") and not row.get("target_text"), "删除项不得兼作替换")
        clauses = re.split(r"[\n。；，,;]",task)
        del_verb = r"删除|删去|擦除|移除|去掉|\b(?:remove|erase|delete)\b"
        forbid = r"严禁|禁止|不要|不得|不可|不删|勿|保留|do not|never|don't"
        exact_ok = any(equivalence(original) in equivalence(s) and re.search(del_verb,s,re.I)
                       and not re.search(forbid,s,re.I) for s in clauses)
        is_threshold = bool(re.search(r"阈值|threshold|cutoff|[<>≤≥]", original, re.I))
        cat_ok = is_threshold and any(re.search(r"阈值|threshold|cutoff", s, re.I) and re.search(del_verb,s,re.I)
                                      and not re.search(forbid,s,re.I) for s in clauses)
        need(exact_ok or cat_ok, "删除须有原任务逐项授权 "+original)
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
        normalized = old
        for raw,glyph in latex_hints(old).items():
            normalized = normalized.replace(raw,glyph)
        # 只放行经授权的普通数字升降标与标准 ASCII->Unicode 科学符号升级，既有上下标和单位仍逐字符锁定。
        def _formula_norm(text):
            t = unicodedata.normalize("NFKC", text).replace("℃", "°C").replace("µ", "μ").replace("−", "-").replace("×", "x")
            t = t.replace("<=", "≤").replace(">=", "≥").replace("+/-", "±")
            t = re.sub(r"(?<![A-Za-z])u(?=(?:mol|g|m|L|S|M|A|V|W|Pa)\b)", "μ", t)
            t = re.sub(r"[\^_]\{?([+-]?\d+)\}?", r"\1", t)
            return equivalence(t)
        a,b = equivalence(normalized),equivalence(new)
        scripts = dict(zip("₀₁₂₃₄₅₆₇₈₉₊₋⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻","0123456789+-"*2))
        glyph_only = (len(a)==len(b) and all(x==y or scripts.get(y)==x for x,y in zip(a,b))) or (
            _formula_norm(normalized)==_formula_norm(new)
            and not (Counter(re.findall(r"[₀-₉⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]", old)) - Counter(re.findall(r"[₀-₉⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]", new))))
        if (explicit or terms.get(old)==new) and glyph_only:
            reference = reference.replace(old, new, 1)
        target = target.replace(old, new, 1)
    secondary = None
    if lang=="both" and target!=original:
        secondary = target.removeprefix(original).removesuffix(original).strip()
        need(secondary and bool(re.search(HAN,secondary))!=bool(re.search(HAN,original)),"双语副行缺失")
        primary = original
        order = row.get("bilingual_order")
        if order and (order=="zh-en")!=bool(re.search(HAN,original)):
            primary,secondary = secondary,original
        target = primary+" "+secondary
    def tokens(t):
        return Counter(equivalence(m[0]) for m in MEASURE.finditer(t))
    need(not (tokens(reference) - tokens(target)), "条件、单位或上下标丢失")
    for station in re.findall(r"\b[A-Z]{1,6}[-_]\d+\b", original):
        need(station in target, "站号改变")
    if lang in ("keep","en") and not re.search(HAN,original):
        qualifiers = r"\b(?:only|not|without|except|excluding|non[- ]?\w+|upwind|downwind|daytime|nighttime|above|below|before|after|during|under|over|at least|at most)\b"
        need(not (Counter(re.findall(qualifiers,original.lower()))-Counter(re.findall(qualifiers,target.lower()))),
             "限定语遗漏 "+row["key"])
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
        if not dst_zh:
            residue = MEASURE.sub("", target)
            words = re.findall("[A-Za-z]+", residue)
            ok_symbol = bool(target.strip()) and all(
                len(w) == 1 or w in ("Cmax", "Tmax", "pH", "kDa", "mRNA", "qPCR", "siRNA", "miRNA", "cDNA")
                or (w.isupper() and len(w) <= 6) or bool(re.fullmatch(r"[A-Z]{2,5}s", w))
                for w in words) and not re.search(r"[A-Z]{2,}\s+[A-Z]{2,}", residue)
            need(ok_symbol, "未按要求翻译")
    if lang in ("zh", "both"):
        for term, translation in terms.items():
            if term in original:
                need(translation in target or lang=="both" and translation.replace(term,"").strip() in target, "遗漏术语 " + term)
    lines = [primary]+wrap_line(secondary,row["width"]) if secondary else wrap_line(target,row["width"])
    return dict(key=row["key"],prior=original,wanted=target,lines=lines,bilingual=bool(secondary))


def task_text(inbox,case):
    for key in ("task_file","task_path","prompt_file"):
        rel = case.get(key)
        if isinstance(rel,str) and rel.strip():
            candidate = (inbox/rel.strip().removeprefix("/input/")).resolve()
            need(inbox.resolve() in candidate.parents and candidate.is_file(),"task_file 须位于输入目录内 "+rel)
            return read_text(candidate)
    path = inbox/"task.md"
    return read_text(path) if path.is_file() else case.get("task","")


VISION = ("vision","visual","vlm","vision_available","visual_reading","can_view_images")
EDIT = ("edit","image_generation","image_edit","image_editing","image_gen","native_image_edit",
        "image_model","image_tools","image_editing_available","image_generation_tools",
        "image_editing_tools","imagegen","image_generation_available")


def resource_file(inbox):
    path = inbox/"environment/resources.yaml"
    return path if path.is_file() else inbox/"resources.yaml"


def resource_flags(path):
    """只读取能力标量和列表。enabled 仅作用于当前缩进块，绝不执行 YAML 标签。"""
    flags,active = {},None
    for line in read_text(path).splitlines():
        line = line.split("#",1)[0].rstrip().lower().replace("'","").replace('"',"")
        if not line.strip():
            continue
        indent = len(line)-len(line.lstrip())
        if active and indent<=active[0]:
            active = None
        key,sep,value = line.strip().lstrip("- {[").partition(":")
        key,value = key.strip().replace("-","_"),value.strip()
        if key in ("enabled","available","status") and active:
            flags[active[1]] = value
        elif key in VISION+EDIT:
            active = (indent,key)
            state = re.search(r"(?:enabled|available|status)\s*:\s*([\w-]+)",value)
            flags[key] = state[1] if state else value or "true"
        elif key in ("mode","text_only","ocr","tools"):
            flags[key] = value
        if key in ("resources","capabilities","tools","name","type","id","resource") or not sep:
            items = re.sub(r"\b(?:name|type|id)\s*:\s*","",value if sep else key)
            for name,state in re.findall(r"\b([\w-]+)\b(?:(?:\s*,\s*(?:enabled|available))?\s*:\s*(\w+))?",items):
                name = name.replace("-","_")
                if name in VISION+EDIT:
                    active = (indent,name)
                    flags[name] = state or "true"
    return flags


def context(inbox,case,auto=True):
    cap_rel = case.get("capability_scope_file") if isinstance(case,dict) else None
    if isinstance(cap_rel,str) and cap_rel.strip():
        cap_path = (inbox/cap_rel.strip().removeprefix("/input/")).resolve()
        need(inbox.resolve() in cap_path.parents and cap_path.is_file(),"capability_scope_file 须位于输入目录内 "+cap_rel)
        cap = load_json(cap_path)
    elif (inbox/"capability_scope.json").is_file():
        cap = load_json(inbox/"capability_scope.json")
    elif isinstance(case,dict) and isinstance(case.get("capability_scope"),dict):
        cap = case["capability_scope"]
    else:
        cap = {}
    path = resource_file(inbox)
    flags = resource_flags(path) if path.is_file() else {}
    for obj in (cap,case.get("environment"),case):
        if isinstance(obj,dict):
            flags.update({k.lower().replace("-","_"):str(v).lower() for k,v in obj.items() if isinstance(v,(str,bool,int))})
    yes,no = {"true","yes","1","available","enabled","on"},{"false","no","0","none","unavailable","disabled","[]","null","off"}
    vision = next((flags[k] not in no for k in VISION if k in flags),None)
    text = (flags.get("text_only") in yes or flags.get("mode") in ("text_only","text-only")
            or vision is False or (vision is None and (path.is_file() or flags.get("ocr") in no)))
    model = next((flags[k] not in no for k in EDIT if k in flags),None)
    return cap,text,model is False or (model is None and (flags.get("tools") in no or vision is not None and path.is_file()))


def resource_digest(path):
    """摘录资源标量，不执行 YAML 标签，也不展开环境变量。"""
    fields = re.compile(
        r'''(?:^|[{,]|-\s+)\s*["']?([\w.-]+)["']?\s*:\s*'''
        r'''("(?:\\.|[^"\\])*"|'(?:''|[^'])*'|\[(?:\$\{\w+\}|[^\[\]{}])*\]|(?:\$\{\w+\}|[^,{}\[\]])*)''')
    secret = re.compile(r"(?:key|token|secret|password|passwd|authorization|credential|auth|bearer)s?(?:_value|_literal)?$")
    pointer = re.compile(r"(?:(?i:Bearer)\s+)?(?:\$\{[A-Za-z_]\w*\}|[A-Z_][A-Z0-9_]*)")

    def redact(key,value):
        key = key.lower().replace("-","_")
        if value.startswith("[") and value.endswith("]"):
            items = re.findall(r'''"(?:\\.|[^"\\])*"|'(?:''|[^'])*'|[^,\s][^,]*''',value[1:-1])
            return "["+", ".join(redact(key,item.strip().strip("'\"")) for item in items)+"]"
        if (secret.search(key) and not key.endswith(("_env","_var","_name"))
                and len(value)>=8 and not pointer.fullmatch(value)):
            return "[REDACTED]"
        return value

    digest,section,depth = [],"",-1
    for source in read_text(path).splitlines():
        line = re.split(r"(?:^|\s)#",source.strip(),1)[0]
        if not line:
            continue
        indent = len(source)-len(source.lstrip())
        if indent<=depth and not line.startswith("- "):
            section = ""
        if re.fullmatch(r'''-\s+["']?[\w.{}$-]+["']?''',line):
            digest.append("- "+redact(section,line[1:].strip().strip("'\"")))
        for key,raw in fields.findall(line):
            value = raw.strip().strip("'\"")
            if not value:
                section,depth = key,indent
                digest.append(key+":")
            elif not re.fullmatch(r"[|>][-+]?",value):
                # 保留端点，仅遮盖 URL 中的密码和密钥参数。
                value = re.sub(r"(://[^/?#@:\s]*:)([^/?#@\s]+)@",
                               lambda m: m[1]+redact("password",m[2])+"@",value)
                value = re.sub(r"([?&])([\w.-]+)=([^&#\s]+)",
                               lambda m: m[1]+m[2]+"="+redact(m[2],m[3]),value)
                field = section if key.lower() in ("value","literal","raw") else key
                digest.append(key+": "+redact(field,value))
    return "\n".join(digest)


def tool_summary(inbox,case):
    """汇总能力及脱敏后的资源配置。"""
    path = resource_file(inbox)
    flags = resource_flags(path) if path.is_file() else {}
    cap,text_only,_ = context(inbox,case)
    yes = {"true","yes","1","enabled","available","on"}
    mounted = os.environ.get("GLYPH_EDIT_AVAILABLE","").lower() in yes
    for group in (flags,cap,case.get("environment"),case):
        if not isinstance(group,dict):
            continue
        for name,value in group.items():
            if name.lower().replace("-","_") in EDIT and str(value).lower() in yes:
                mounted = True
        tools = group.get("tools",[])
        if isinstance(tools,list):
            mounted |= any(str(t.get("name","") if isinstance(t,dict) else t).lower() in EDIT
                           and (not isinstance(t,dict) or t.get("enabled") is not False) for t in tools)
    summary = dict(EDIT=mounted,VISION=not text_only,declared=path.is_file())
    if path.is_file():
        summary["digest"] = resource_digest(path)
    return summary


class Glossary(dict):
    """可替换词对之外，分别记录定位信息、词表来源及保留英文的原词。"""
    def __init__(self,ledger):
        super().__init__()
        self.entries = [] if ledger is None else ledger
        self.sources = set()
        self.confirmed_count = 0
        self.keep_as_english = []


def term_pairs(inbox,case,ledger=None):
    pairs = Glossary(ledger)
    groups = ("confirmed_translations","translations","mapping","glossary_map","terms","entries","glossary","labels")
    keep = ("keep_as_english","preserve_english","do_not_translate","protected_terms")
    left = ("source","source_text","original","original_text","from","before","old","text","term","en","english","原文","英文","源词","原标签","原词")
    right = ("target","target_text","translation","translated","replacement","after","to","new","zh","chinese","译文","中文","目标","目标文本","替换")

    def preserve(items):
        if isinstance(items,dict):
            source = next((items[k] for k in (*left,"name") if isinstance(items.get(k),str)),None)
            items = [source] if source else [v if k in groups+keep else k for k,v in items.items()]
        if isinstance(items,list):
            for item in items:
                preserve(item)
        else:
            need(isinstance(items,str) and items.strip(),"保留英文项须为非空原词")
            pairs.keep_as_english.append(items.strip())

    def add(a,b,meta=None,confirmed=False,glossary=True):
        meta = meta or {}
        if glossary and isinstance(a,str) and isinstance(b,str) and b.strip():
            pairs.sources.add(a.strip())
            if confirmed:
                pairs.confirmed_count += 1
        if meta.get("panel_anchor") or meta.get("override_protected") or label_action(meta)!="replace":
            need(isinstance(a,str) and a.strip(),"缺少原始标签")
            pairs.entries.append(dict(meta,text=a,target=b or ""))
            return
        need(isinstance(a,str) and isinstance(b,str) and a.strip() and b.strip(),"术语需提供非空的原文、目标文本")
        a,b = a.strip(),b.strip()
        pairs.entries.append(dict(meta,text=a,target=b))
        need(pairs.setdefault(a,b)==b,"对照表硬冲突 "+a)

    def records(items,confirmed=False):
        if isinstance(items,list):
            if len(items)==2 and all(isinstance(v,str) for v in items):
                add(*items,confirmed=confirmed)
                return
            for row in items:
                records(row,confirmed)
            return
        need(isinstance(items,dict),"术语表须为词对字典或条目列表")
        grouped = False
        for key,value in items.items():
            if key in keep:
                preserve(value)
            elif key == "not_in_figure" and isinstance(value,list):
                grouped = True
                for item in value:
                    if isinstance(item,str) and item.strip():
                        add(item.strip(),"",{"not_in_figure":True},confirmed=False,glossary=False)
            elif key in groups and isinstance(value,(dict,list)):
                grouped = True
                records(value,confirmed or key=="confirmed_translations")
        if grouped:
            return  # 外层版本号、说明等元数据不是待改标签。
        source = next((items[k] for k in left if items.get(k)),None)
        target = next((items[k] for k in right if items.get(k)),None)
        if source and (target or label_action(items)!="replace" or items.get("panel_anchor")):
            add(source,target,items,confirmed)
            return
        for a,b in items.items():
            if a in keep:
                continue
            if isinstance(b,dict):
                add(a,next((b[k] for k in right if b.get(k)),None),b,confirmed)
            else:
                add(a,b,confirmed=confirmed)

    records(case.get("terms",{}))
    if case.get("keep_as_english"):
        preserve(case["keep_as_english"])
    for row in case.get("labels") or case.get("regions") or case.get("label_tasks") or case.get("edits") or []:
        if isinstance(row,dict):
            a,b = next((row[k] for k in left if row.get(k)),None),next((row[k] for k in right if row.get(k)),None)
            if a and b:
                add(a,b,row,glossary=False)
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
                    header = low
                    columns = [next(low.index(k) for k in keys if k in low) for keys in (left,right)]
                elif not cells:
                    columns = None
                elif columns and len(cells)>max(columns) and not all(re.fullmatch("[: -]*",v) for v in cells):
                    flags = ("keep_others","not_in_figure","delete","retain_only","override_protected")
                    meta = {k:v for k,v in zip(header,cells) if k in ("panel_anchor","id","action",*flags)}
                    for key in flags:
                        if key in meta:
                            meta[key] = meta[key].lower() in ("true","yes","1","是")
                    add(*(cells[i] for i in columns),meta)
                elif not columns and ext==".csv" and path.stem=="terms" and len(cells)==2:
                    add(*cells)
    protected = dict.fromkeys(pairs.keep_as_english)
    pairs.keep_as_english = list(protected)
    for word in protected:
        pairs.pop(word,None)
    if protected:
        pairs.entries[:] = [r for r in pairs.entries if r["text"] not in protected or
                            label_action(r) in ("retain","absent_skip") or r.get("override_protected")]
        pairs.sources.difference_update(protected)
    return pairs


def equivalents(s):
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def scenario_for(job,case,task,labels=(),lang="keep",glossary=None):
    """优先采用方案和任务声明。只推断审计情景，不扩大获准修改的范围。"""
    for doc in (job,case,case.get("ink"),case.get("output_contract")):
        value = doc.get("scenario") if isinstance(doc,dict) else None
        if isinstance(value,dict):
            value = value.get("value")
        if isinstance(value,str) and value.strip():
            return value.strip().lower().replace("-","_")
    if glossary is not None and (glossary.confirmed_count>=8 or
                                 lang in ("zh","both") and len(glossary.sources)>1):
        return "glossary_translate"
    request = re.sub(r"(?:禁止|不得|勿|不要|无需|不必|do not|never)[^。；，\n,.]*","",task,flags=re.I)
    if re.search(r"(?:全图|整图|全幅|所有标签).{0,12}(?:翻译|译为|译成)|翻译(?:全图|整图|所有标签)|词表全译|translate (?:the )?(?:entire|whole|all)",request,re.I):
        return "glossary_translate"
    title = re.search(r"标题|\btitle\b",request,re.I) or any(
        re.search(r"标题|title",str(row.get("key","")),re.I) for row in labels)
    if title and (re.search(r"长标题|换行|两行|删|移除|long title|two.line|wrap|remove|delete",request,re.I)
                  or any(row.get("erase") for row in labels)):
        return "long_title_remove"
    swaps = [pair for row in labels for pair in row.get("swap",[])]
    if lang!="keep" and not any(r.get("keep_others") or r.get("panel_anchor") for r in labels) and (
            re.search(r"翻译|译为|译成|术语表|词表|glossary|translate",request,re.I)
            or any(bool(re.search(HAN,a))!=bool(re.search(HAN,b)) for a,b in swaps)):
        return "glossary_translate"
    marks = re.compile(r"[₀-₉⁰¹²³⁴-⁹⁺⁻=±≤≥]")
    if re.search(r"公式|上标|下标|上下标|方程|formula|equation|subscript|superscript",request,re.I) or any(
            marks.findall(a)!=marks.findall(b) for a,b in swaps):
        return "formula"
    return "correction"


def artwork(doc,task,inbox):
    image = doc.get("image") or doc.get("source_image") or doc.get("original_image") or doc.get("figure")
    if not isinstance(image,str) or not image:
        images = [p.relative_to(inbox).as_posix() for p in sorted(inbox.rglob("*"))
                  if p.suffix.lower() in (".svg",".png",".jpg",".jpeg") and p.stem.lower() not in ("candidate","clean") and not p.is_symlink()]
        images = [s for s in images if s in task] or images
        need(len(images)==1,"原图不唯一或缺失，请在方案 image 中指明原图")
        image = images[0]
    path = (inbox/image.removeprefix("/input/")).resolve()
    need(inbox.resolve() in path.parents and path.is_file(),"原图须在输入目录内")
    return path.relative_to(inbox.resolve()).as_posix()


def protected_words(terms,doc):
    extra = doc.get("keep_as_english",[])
    need(isinstance(extra,list) and all(isinstance(t,str) and t.strip() for t in extra),"保留英文项须为非空原词列表")
    return list(dict.fromkeys(terms.keep_as_english+[t.strip() for t in extra]))


def infer_plan(case,task,inbox,has_candidate=False,ledger=None,plan=None,glossary=None):
    if __package__:
        from .label_routes import svg_labels
    else:
        from label_routes import svg_labels
    doc = dict(case.get("ink",case))
    if plan is not None:
        need(isinstance(plan,dict),"方案须为 JSON 对象")
        need(plan.get("case_id",case["case_id"])==case["case_id"],"方案与任务编号不符")
        doc.update(plan)
    image = artwork(doc,task,inbox)
    path = inbox/image
    cap,text_only,no_model = context(inbox,case)
    lang,order = language_lock(task,cap,case,doc)
    pairs = term_pairs(inbox,case,ledger) if glossary is None else glossary
    protected = protected_words(pairs,doc)
    entries = pairs.entries
    omitted = {r["text"] for r in entries if r.get("not_in_figure")}
    def labels_of(obj):
        return next((obj[k] for k in ("labels","regions","label_tasks","edits","items") if obj.get(k)),None)
    items = labels_of(plan or {}) or labels_of(doc)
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
    if channel=="G" and (has_candidate or tool_summary(inbox,case)["EDIT"]):
        forced,no_model = "G",False
    if channel=="G" and forced!="G" and (forced=="P" or (no_model and not has_candidate)):
        need(not vector,"无原生生图或可用的局部位图工具链")
        channel = "P"
    need(forced!="D" and not (channel=="G" and forced=="G" and no_model and not has_candidate),
         "任务所需的原生图像编辑不可用")
    need(channel!="V" or len({n["key"] for n in nodes})==len(nodes),"SVG 标签 id 重复")
    if not items:
        scoped = [r for r in entries if r.get("panel_anchor") or label_action(r)!="replace" or r.get("override_protected")]
        if channel=="V":
            items = [dict(key=n["key"],text=n["text"].strip()) for n in nodes if any(k in n["text"] for k in pairs)]+scoped
        else:
            items = list({(r["text"],r.get("panel_anchor"),r.get("id")):r for r in entries}.values())
    else:
        def identity(r):
            return r.get("key") or r.get("id") or r.get("label_id")
        names = {r.get("text") or r.get("source_text") or r.get("source") for r in items}
        keys = {identity(r) for r in items}
        items = list(items)+[r for r in entries if (r.get("not_in_figure") and r["text"] not in names) or
                            (label_action(r)=="retain" and (identity(r) not in keys if identity(r) else r["text"] not in names))]
    labels,seen = [],set()
    for i,item in enumerate(items,1):
        row = dict(item)
        key = row.get("key",row.get("id",row.get("label_id")))
        text = row.get("text") or row.get("source_text") or row.get("original") or row.get("before") or row.get("source")
        for flag in ("not_in_figure","delete","keep_others","retain_only","override_protected"):
            need(flag not in row or isinstance(row[flag],bool),flag+" 须为布尔值")
        anchor = str(row.get("panel_anchor") or "").strip()
        if anchor:
            row.update(panel_anchor=anchor,keep_others=True)
        if label_action(row)=="erase":
            row["erase"] = True
        if row.get("action")=="retain":
            row["retain_only"] = True
        if text in omitted:
            need(row.get("not_in_figure",True),"缺席标记与待改项冲突 "+text)
            row["not_in_figure"] = True
        if row.get("not_in_figure"):
            need(text and not row.get("erase"),"缺席词条须有原词且不可兼作删除项")
            if channel=="V":
                need(not any(text in n["text"] for n in nodes),"标为缺席的词实际出现在 SVG 中 "+text)
            row.update(text=text,key=str(key or i),target_text=row.get("target_text") or row.get("target",""))
            labels.append(row)
            continue
        if channel=="V":
            by_id = [(j,n) for j,n in enumerate(nodes) if key and (key==n["key"] or key in n["ids"])]
            matches = by_id or [(j,n) for j,n in enumerate(nodes) if text and text in n["text"]]
            if anchor:
                scoped = [(j,n) for j,n in matches if anchor.lstrip("#") in n["anchors"]]
                need(scoped or not any(anchor.lstrip("#") in n["anchors"] for n in nodes),"面板锚点与目标文字不符")
                if scoped or len(matches)>1:
                    matches = scoped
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
            row["region"] = row.get("region") or row.get("bbox") or row.get("box")
        need(original,"缺少原始标签 "+str(i))
        row.update(key=str(key or i),text=original)
        after = row.get("replacement") or row.get("after") or row.get("target") or row.get("target_text")
        if row.get("retain_only"):
            need(not after or after==original,"保留项不得兼作替换 "+row["key"])
            labels.append(row)
            continue
        if row.get("override_protected"):
            need((anchor or row.get("region")) and after and after!=original and not row.get("erase"),
                 "保护词例外须指定位置和替换目标 "+row["key"])
            row["keep_others"] = True
        elif original in protected:
            need(not row.get("erase") and not row.get("swap") and (not after or after==original),
                 "须保留英文 "+original)
            continue
        if row.get("erase"):
            need(not after,"删除项不得兼作替换")
        if not row.get("erase") and not row.get("swap"):
            if "target_text" in row:
                need(isinstance(row["target_text"],str) and row["target_text"].strip(),"请填写目标文本或注明删除 "+row["key"])
            if after and text in pairs:
                need(after==pairs[text] or lang=="both" and equivalence(after) in {equivalence(text+pairs[text]),equivalence(pairs[text]+text)},"目标与对照表冲突 "+text)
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
        if after:
            row.update(target_text=after,explicit_pair=[text,after])
        if order:
            row["bilingual_order"] = order
        row.setdefault("width",max(equivalents(original),equivalents(new))+2)
        labels.append(row)
    need(labels or protected,"未找到获授权的目标文字，请提供标签或对照表")
    groups = {}
    for row in labels:
        if not row.get("not_in_figure"):
            groups.setdefault(row["text"],[]).append(row)
    for group in groups.values():
        if len(group)>1 and channel!="V":
            anchors = {tuple(r.get("region") or []) or r.get("panel_anchor") for r in group}
            need(all(anchors) and len(anchors)==len(group),"同词须提供不同面板锚点或像素框 "+group[0]["text"])
    plan = {k:doc[k] for k in ("file","evidence","bind") if k in doc and isinstance(doc[k],(str,dict))}
    if doc.get("composite") is True or doc.get("local_composite") is True:
        plan["composite"] = True
    for k,v in {"image_file":"figure","output_image":"figure","regions":"readings","image_path":"figure",
                "output_file":"figure","edited_image":"figure","label_checks":"label_checks"}.items():
        if k in contract(case)[0]:
            plan.setdefault("bind",{}).setdefault(k,v)
    return dict(plan,image=image,labels=labels,channel=channel,target_language=lang,keep_as_english=protected,
                scenario=scenario_for(doc,case,task,labels,lang,pairs),
                text_only=text_only,vector_source=vector,bilingual_order=order)


def draft(job,p,case,with_image=False,glossary=None):
    if __package__:
        from .label_routes import export_svg
    else:
        from label_routes import export_svg
    cap,text_only,_ = context(p.inbox,case,getattr(p,"auto",False))
    text_only = text_only or getattr(p,"text_only",False) or job.get("text_only") is True
    task = task_text(p.inbox,case)
    terms = term_pairs(p.inbox,case) if glossary is None else glossary
    path = (p.inbox/job["image"]).resolve()
    need(p.inbox.resolve() in path.parents,"原图须在输入目录内")
    lang,order = language_lock(task,cap,case,job)
    channel = job.get("channel","G")
    source,size = None,None
    if channel!="V":
        bitmap = path
        if path.suffix.lower()==".svg":
            bitmap = p.work/"reference.png"
            export_svg(path,bitmap)
        source = read_image(bitmap)
        size = list(source[0].size)
    protected = protected_words(terms,job)
    rows,absent,overrides = [],[],[]
    for label in job["labels"]:
        local = dict(terms)
        if label.get("explicit_pair"):
            a,b = label["explicit_pair"]
            need(a not in local or local[a]==b or lang=="both","方案与原始术语冲突 "+a)
            local[a] = b
        row = locked(label,lang,local,task)
        if not row.get("not_in_figure"):
            for word in protected:
                pattern = r"(?<![A-Za-z0-9_])"+re.escape(word)+r"(?![A-Za-z0-9_])"
                count = len(re.findall(pattern,row["prior"]))
                remaining = len(re.findall(pattern,row.get("wanted","")))
                if remaining<count and label.get("override_protected") is True:
                    anchor,box = label.get("panel_anchor") or "",label.get("region")
                    need((anchor.strip() or box) and count==1 and label.get("target_text") and
                         row.get("wanted") and row["wanted"]!=row["prior"],"保护词例外须指定单处位置和替换目标 "+word)
                    overrides.append(dict(label_id=row["key"],source_text=word,panel_anchor=anchor,region=box))
                    row["override_protected"] = True
                else:
                    need(remaining>=count,"须保留英文 "+word)
        row["action"] = label_action(row)
        for key in ("panel_anchor","keep_others","bilingual_order","color"):
            if key in label:
                row[key] = label[key]
        (absent if row.get("not_in_figure") else rows).append(row)
        width = max(map(equivalents,row.get("lines",[""])))
        row.update(width_ratio=round(width/max(1,equivalents(row["prior"])),4),
                   atomic_wrapped_text="\n".join(row.get("lines",[])))
        tier = "bilingual_leader" if row.get("bilingual") and (len(row["lines"])>2 or label.get("leader")) else (
            "wrap" if len(row.get("lines",[]))>1 else "regular")
        row.update(label_id=row["key"],layout_tier=tier,
                   latex_to_unicode_hints=latex_hints(row["prior"]+" "+row.get("wanted","")))
        if row.get("not_in_figure"):
            continue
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
    need((rows or absent or protected) and len({r["key"] for r in rows+absent})==len(rows+absent),"缺项或标签键重复")
    budget = dict(canvas=size,original_hash=signature(path),language=lang,checks=rows,channel=channel,
                  fonts=font_rules(p.inbox,case),text_only=text_only,absent=absent,bilingual_order=order,
                  label_order=[r["key"] for r in job["labels"]],
                  scenario=scenario_for(job,case,task,job["labels"],lang,terms),
                  resources_declared=resource_file(p.inbox).is_file())
    if protected:
        budget["keep_as_english"] = protected
    if overrides:
        budget["scoped_overrides"] = overrides
    if isinstance(cap,dict):
        forbid_comp = (any(cap.get(f) is False for f in ("allow_composite","allow_local_composite","composite_allowed","allow_patch_composite"))
                       or cap.get("model_only") is True or cap.get("model_only_edit") is True
                       or any(isinstance(cap.get(k),list) and any(
                              isinstance(v,str) and v.strip().lower() in ("composite","local_composite","pixel_composite","patch_composite")
                              for v in cap[k]) for k in ("forbidden_operations","disallowed_operations","prohibited_operations")))
        if forbid_comp:
            budget["allow_composite"] = False
    if job.get("composite") is True or job.get("local_composite") is True or case.get("composite") is True:
        budget["composite"] = True
    return (budget,source) if with_image else budget


def starter_plan(report,job=None):
    """工作稿只保留可编辑字段，不把预算或回读记录当成任务指令。"""
    plan = {k:report[k] for k in ("case_id","image","target_language","bilingual_order") if report.get(k)}
    plan["keep_as_english"] = report.get("keep_as_english",[])
    plan["scenario"] = report["scenario_hint"]
    labels = []
    if job:
        for key in ("file","evidence","bind"):
            if key in job:
                plan[key] = job[key]
        if job.get("composite") is True:
            plan["composite"] = True
        for row in job["labels"]:
            target = row["text"]
            for old,new in row.get("swap",[]):
                target = target.replace(old,new,1)
            entry = dict(id=row["key"],panel_anchor=row.get("panel_anchor",""),source_text=row["text"],
                         target_text="" if row.get("erase") else row.get("target_text",target),
                         delete=bool(row.get("erase")),box=row.get("region"),not_in_figure=bool(row.get("not_in_figure")))
            if row.get("retain_only"):
                entry["action"] = "retain"
            for key in ("width","retain","keep_others","leader","override_protected","color"):
                if key in row:
                    entry[key] = row[key]
            labels.append(entry)
    plan["labels"] = labels if job else [dict(id="label-1",panel_anchor="",source_text="",target_text="",
                                     delete=False,box=None,not_in_figure=False,keep_others=True)]
    return plan


def picture_size(path):
    if path.suffix.lower()==".svg":
        from xml.etree import ElementTree as ET
        root = ET.fromstring(path.read_bytes())
        parts = re.split(r"[,\s]+",root.get("viewBox","").strip())
        size = parts[2:] if len(parts)==4 else [root.get(k,"").removesuffix("px") for k in ("width","height")]
        return [round(float(v)) for v in size] if all(size) else None
    if Image:
        with Image.open(path) as image:
            return list(image.size[::-1] if image.getexif().get(274) in (5,6,7,8) else image.size)
    return list(read_image(path)[0].size)


def prepare(p,case):
    report = dict(case_id=case.get("case_id"),target_language=case.get("target_language","keep"),
                  output_contract=case.get("output_contract",{}),agent_tool_override_hint=True,
                  resources={},font_rules={},pre_budget=[],keep_as_english=[],task_excerpt="",figure_size=None,wide_banner=False,
                  scenario_hint="correction",label_tasks=[],recommended_channel="D",needs_manual_plan=True,
                  uncertainty=list(getattr(p,"intake_notes",[])))
    job = None
    try:
        task = task_text(p.inbox,case)
        report.update(task_excerpt=task[:2400],scenario_hint=scenario_for({},case,task))
        report["resources"] = tool_summary(p.inbox,case)
        report["font_rules"] = font_rules(p.inbox,case)
        raw = load_json(p.job) if p.use_plan else None
        if isinstance(raw,list):
            raw = {"labels":raw}
        doc = {**case.get("ink",case),**(raw or {})}
        lang,order = language_lock(task,context(p.inbox,case)[0],case,doc)
        report.update(target_language=lang,bilingual_order=order)
        glossary = term_pairs(p.inbox,case,report["label_tasks"])
        report.update(keep_as_english=glossary.keep_as_english,
                      scenario_hint=scenario_for(doc,case,task,lang=lang,glossary=glossary))
        image = artwork(doc,task,p.inbox)
        report["image"] = image
        size = picture_size(p.inbox/image)
        report.update(figure_size=size,wide_banner=bool(size and size[0]>=1.8*size[1]))
        if p.auto:
            p.direct = None if p.inspect or p.compile or p.clean or p.candidate else direct_candidate(p,case)
            candidate = bool(p.candidate or p.clean or p.direct) or any(
                (root/f"candidate.{ext}").is_file() for root in (p.work,p.inbox) for ext in ("png","jpg","jpeg"))
            job = infer_plan(case,task,p.inbox,candidate,plan=raw,glossary=glossary)
            if p.clean:
                need(not job["vector_source"],"清底板只适用于位图")
                job["channel"] = "G+P"
            if not (p.inspect or p.use_plan):
                p.job = p.work/"ink.inferred.json"
                write(p.job,starter_plan(dict(report,scenario_hint=job["scenario"]),job))
        else:
            job = raw
        p.normalized = job
        report.update(label_tasks=job["labels"],scenario_hint=job.get("scenario") or report["scenario_hint"])
        budget = draft(job,p,case,glossary=glossary)
        all_rows = budget["checks"]+budget["absent"]
        report.update(target_language=budget["language"],recommended_channel=budget["channel"],
                      keep_as_english=budget.get("keep_as_english",[]),scoped_overrides=budget.get("scoped_overrides",[]),
                      text_only=budget["text_only"],scenario=budget["scenario"],scenario_hint=budget["scenario"],
                      source_sha256=budget["original_hash"],resources_declared=budget["resources_declared"])
        report["pre_budget"] = [{k:r[k] for k in ("label_id","atomic_wrapped_text","width_ratio","latex_to_unicode_hints","layout_tier")}
                                for r in all_rows]
        report["label_tasks"] = [dict(item,pre_budget=cost) for item,cost in zip(all_rows,report["pre_budget"])]
        if budget["channel"]!="V":
            target = p.work/"edit_request.txt"
            body = request_body(budget)
            previous = p.work/"inspect_report.json"
            if p.auto and not (p.inspect or p.compile) and previous.is_file() and budget["channel"]=="G":
                prior = load_json(previous)
                if prior.get("case_id")==case["case_id"] and prior.get("prompt_sha256"):
                    report["prompt_sha256"] = prior["prompt_sha256"]
                    need(target.is_file() and signature(target)==prior["prompt_sha256"] and load_json(target)==body,
                         "单批编辑清单或授权内容改变，请重新 compile 并核对候选")
            write(target,body)
            report["prompt_sha256"] = signature(target)
        if budget["channel"] in ("P","G+P"):
            need(all("region" in r for r in budget["checks"]),"排版缺少授权像素框，保留字宽预算，不能安全覆盖")
            need(Image is not None,"本地排版缺少 Pillow")
        report["needs_manual_plan"] = bool(p.intake_notes)
        write(p.work/"budget.json",budget)
    except Exception as exc:
        report.update(recommended_channel="D",needs_manual_plan=True)
        report["uncertainty"].append(str(exc))
        if not report["label_tasks"]:
            report["label_tasks"] = case.get("labels") or case.get("regions") or []
        if not p.inspect:
            raise
    finally:
        if p.inspect:
            write(p.work/"ink.starter.json",starter_plan(report,job))
        write(p.work/"inspect_report.json",report)
    return report


def degraded(p,record,exc):
    report_file = p.work/"inspect_report.json"
    details = load_json(report_file) if report_file.is_file() else {}
    rows = [dict(key=task.get("key",str(i)),original=task.get("prior",task.get("text")),action=label_action(task),
                 expected=task.get("wanted",task.get("target")),sent_text=task.get("wanted",""),actual_text=None,
                 status="needs_review",visual_verified=False)
            for i,task in enumerate(details.get("label_tasks",[]),1) if isinstance(task,dict)]
    record.update(channel="D",uncertainty=[f"{type(exc).__name__}: {exc}"],status="needs_review" if getattr(p,"auto",False) else "partial",scenario=details.get("scenario"),
                  target_language=details.get("target_language"),label_checks=rows,all_verified=False,visual_verified=False)
    write(p.work/"label_checks.json",dict(label_checks=rows,uncertainty=record["uncertainty"]))


def intake(gate=False):
    argv = sys.argv[1:]
    mode = argv[0] if argv and argv[0] in ("compile","inspect") else ""
    modern = bool(mode or any(a.split("=")[0] in ("--auto","--input","--output","--work","--plan","--candidate","--clean","--readback","--preview-only") for a in argv))
    parser = argparse.ArgumentParser(description="盘点气象图、编译逐项改字方案或核对交付图")
    parser.add_argument("--text-only",action="store_true")
    parser.add_argument("--auto",action="store_true")
    parser.add_argument("--plan",type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--clean",type=Path)
    group.add_argument("--candidate",type=Path)
    parser.add_argument("--readback",type=Path)
    if gate:
        parser.add_argument("--preview-only",action="store_true",help="按交付像素生成 3× 切片，不签收")
        parser.add_argument("--composite","--local-composite",dest="composite",action="store_true",
                            help="显式启用局部羽化回贴（仅在 capability_scope 允许且需抢救小字时使用）")
    if modern:
        parser.add_argument("--input",dest="inbox",type=Path,default=Path("/input"))
        parser.add_argument("--output",dest="out",type=Path,default=Path("/app/output"))
        parser.add_argument("--work",type=Path)
    else:
        for key,default in (("job","/app/work/ink.json"),("inbox","/input"),("out","/app/output")):
            parser.add_argument(key,type=Path,nargs="?",default=Path(default))
    p = parser.parse_args(argv[1:] if mode else argv)
    p.auto,p.inspect,p.compile = modern,mode=="inspect",mode=="compile"
    if modern:
        p.work = (p.work or (p.plan.parent if p.plan else Path("/app/work"))).resolve()
        p.job = p.plan or p.work/"ink.json"
    else:
        p.work = p.job.resolve().parent
    p.use_plan = not modern or bool(p.plan) or (not p.inspect and p.job.is_file())
    need(not p.job.is_symlink(),"工作方案不可为链接")
    p.inbox,p.out = p.inbox.resolve(),p.out.resolve()
    for a,b in ((p.inbox,p.work),(p.inbox,p.out),(p.work,p.out)):
        need(not a.is_relative_to(b) and not b.is_relative_to(a),"输入、工作和交付目录须分开")
    need(not p.job.resolve().is_relative_to(p.out),"方案不可放进交付目录")
    p.work.mkdir(parents=True,exist_ok=True)
    if not (p.inspect or p.compile or getattr(p,"preview_only",False)):
        p.out.mkdir(parents=True,exist_ok=True)
        check_output_tree(p.out)
    p.intake_notes = []
    try:
        case = load_json(p.inbox/"case.json")
        need(isinstance(case,dict) and case.get("case_id"),"缺少 case_id")
        keys,files = contract(case)
    except Exception as exc:
        if not p.inspect:
            raise
        p.intake_notes.append("请核实 case.json "+str(exc))
        case,keys,files = {"case_id":None},set(),[]
    result = dict.fromkeys(keys-{"all_present","delivery_audit"})
    result.update(case_id=case["case_id"],status="partial",uncertainty=["等待实际修图和逐标签核验"])
    return p,case,result,[f.removeprefix("/app/output/") for f in files]


if __name__ == "__main__":
    try:
        args,meta,receipt,_ = intake()
        report = prepare(args,meta)
        if args.inspect or args.compile:
            print(json.dumps(report,ensure_ascii=True))
        else:
            close_case(meta,args.out,receipt,args.job,args.inbox)
    except Exception as exc:
        if sys.argv[1:2]==["inspect"]:
            print("[WARN]",str(exc),file=sys.stderr)
            sys.exit(0)
        if "receipt" in globals() and not args.compile:
            degraded(args,receipt,exc)
            close_case(meta,args.out,receipt,args.job,args.inbox)
        print("[ERROR]",str(exc),file=sys.stderr)
        sys.exit(2)
