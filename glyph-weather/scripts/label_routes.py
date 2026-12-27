import sys; sys.dont_write_bytecode = True
import contextlib, difflib, hashlib, os, re, shutil, subprocess
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.parsers import expat
from xml.sax.saxutils import escape, quoteattr
if __package__:
    from .label_budget import HAN, need, signature
else:
    from label_budget import HAN, need, signature


def svg_labels(raw):
    """Map decoded text to byte spans. Never serialize the surrounding XML tree."""
    raw.decode("utf-8-sig")
    need(not re.search(rb"<!DOCTYPE|<!ENTITY|<\?xml-stylesheet",raw,re.I), "SVG 不接受外部声明")
    root = ET.fromstring(raw)
    need(root.tag.split("}")[-1]=="svg","根节点不是 SVG")
    for elem in root.iter():
        need(elem.tag.split("}")[-1] not in ("script","foreignObject"), "SVG 含动态内容")
        for key,value in elem.attrib.items():
            key = key.split("}")[-1].lower()
            need(not key.startswith("on") and (key!="href" or value.startswith(("#","data:image/png;","data:image/jpeg;"))),
                 "SVG 含外部引用或事件")
    need(not re.search(rb"""@import|url\s*\(\s*['"]?\s*[^#\s'"\)]""",raw,re.I), "SVG 不支持外链样式")
    parser = expat.ParserCreate("utf-8")
    nodes, current, depth, hidden = [], None, 0, 0
    ancestry = []
    ignored = {"defs","symbol","marker","clipPath","mask","pattern","metadata","style","desc","title"}

    def start(qname,attrs):
        nonlocal current,depth,hidden
        name = qname.split(":")[-1]
        ancestry.append([attrs[k] for k in ("id","aria-label","data-panel","inkscape:label") if k in attrs])
        if hidden or name in ignored or attrs.get("display")=="none":
            hidden += 1
        elif name=="text":
            need(current is None,"嵌套 text 无法确定目标")
            current = dict(key=attrs.get("id") or f"text-{len(nodes)+1}", text="", spans=[],
                           prefix=qname[:-4], x=attrs.get("x"), ids=[], depth=depth,
                           anchors=[key for group in ancestry for key in group])
            nodes.append(current)
        if current is not None and not hidden:
            if attrs.get("id"):
                current["ids"].append(attrs["id"])
            if not current["x"] and attrs.get("x"):
                current["x"] = attrs["x"]
        depth += 1

    def chars(value):
        if not current or hidden:
            return
        pos = parser.CurrentByteIndex
        for ch in value:
            if raw[pos:pos+1]==b"&":
                end = raw.index(b";",pos)+1
            elif raw[pos:pos+2]==b"\r\n":
                end = pos+2
            else:
                end = pos+len(ch.encode())
            current["spans"].append((pos,end))
            pos = end
        current["text"] += value

    def end(qname):
        nonlocal current,depth,hidden
        depth -= 1
        ancestry.pop()
        if hidden:
            hidden -= 1
        elif current is not None and depth==current["depth"]:
            current["end"] = parser.CurrentByteIndex
            current = None

    def cdata():
        need(current is None,"请先将文字 CDATA 转成普通文本")
    parser.StartElementHandler,parser.EndElementHandler = start,end
    parser.CharacterDataHandler,parser.StartCdataSectionHandler = chars,cdata
    parser.Parse(raw,True)
    return [n for n in nodes if n["text"].strip()]


def edit_svg(source, checks, destination):
    """Apply disjoint text splices and independently re-read the result."""
    raw = source.read_bytes()
    nodes = svg_labels(raw)
    edits, expected = [], [n["text"] for n in nodes]
    for check in checks:
        idx = check["index"]
        node = nodes[idx]
        text,spans = node["text"],node["spans"]
        start = len(text)-len(text.lstrip())
        prior = check["prior"]
        need(text.strip()==prior,"原图标签已改变 "+check["key"])
        lines = check.get("lines",[""])
        one = lines[0]
        for op,a,b,c,d in difflib.SequenceMatcher(None,prior,one,autojunk=False).get_opcodes():
            if op=="equal":
                continue
            val = escape(one[c:d]).encode()
            if a==b:
                pos = spans[start+a][0] if a<len(prior) else spans[start+a-1][1]
                edits.append((pos,pos,val))
            else:
                for j in range(a,b):
                    left,right = spans[start+j]
                    edits.append((left,right,val if j==a else b""))
        expected[idx] = text[:start]+one+text[start+len(prior):]
        for line in lines[1:]:
            tag = node["prefix"]+"tspan"
            x = quoteattr(node["x"] or "0")
            size = ' font-size="85%"' if check.get("bilingual") else ""
            child = f'<{tag} x={x} dy="1.2em"{size}>{escape(line)}</{tag}>'
            edits.append((node["end"],node["end"],child.encode()))
            expected[idx] += line
    stream, cursor, protected, chunks = bytearray(), 0, hashlib.sha256(), []
    for a,b,replacement in sorted(edits,key=lambda op:op[0])+[(len(raw),len(raw),b"")]:
        need(cursor<=a<=b,"文字替换范围重叠")
        unchanged = raw[cursor:a]
        protected.update(unchanged)
        chunks.append((len(stream),len(stream)+len(unchanged)))
        stream.extend(unchanged+replacement)
        cursor = b
    need(all(c.get("retain_only") for c in checks) or raw!=stream, "未发现可执行的 SVG 改动")
    destination.write_bytes(stream)
    actual = destination.read_bytes()
    digest = hashlib.sha256()
    for a,b in chunks:
        digest.update(actual[a:b])
    need(digest.digest()==protected.digest(),"非目标 SVG 字节漂移")
    # Re-read by element as well as checking protected byte ranges, including erased nodes.
    readback = [n["text"] for n in svg_labels(actual)]
    need(readback==[s for s in expected if s.strip()],"SVG 回读与核定标签不符")
    rows = []
    for check in checks:
        row = dict(key=check["key"],source="SVG:XML",status="xml_verified",
                   original=check["prior"],expected=check.get("wanted",""),xml_verified=True)
        if check.get("erase"):
            row["erased"] = True
        else:
            row["observed_text"] = expected[check["index"]].strip()
        rows.append(row)
    return rows,dict(protected_sha256=protected.hexdigest(),source_nodes=len(nodes),svg_sha256=signature(destination))


def export_svg(source, target):
    """Render from one verified SVG, falling through on missing or broken engines."""
    raw,fmt = source.read_bytes(),target.suffix.lower()[1:]
    need(fmt in ("png","pdf"),"仅支持 SVG、PNG、PDF")
    errors = []
    for engine in ("PyMuPDF","CairoSVG","resvg-py","rsvg-convert"):
        try:
            with contextlib.redirect_stdout(sys.stderr):
                if engine=="PyMuPDF":
                    try:
                        import pymupdf as fitz
                    except ImportError:
                        import fitz
                    with fitz.open(stream=raw,filetype="svg") as doc:
                        if fmt=="pdf":
                            data = doc.convert_to_pdf()
                        else:
                            pix = doc[0].get_pixmap(matrix=fitz.Matrix(3,3))
                            pix.set_dpi(300,300)
                            data = pix.tobytes("png")
                elif engine=="CairoSVG":
                    import cairosvg
                    convert = cairosvg.svg2png if fmt=="png" else cairosvg.svg2pdf
                    data = convert(bytestring=raw,scale=3 if fmt=="png" else 1)
                elif engine=="resvg-py":
                    if fmt=="pdf":
                        continue
                    import resvg_py
                    data = resvg_py.svg_to_bytes(svg_string=raw.decode("utf-8-sig"),zoom=3)
                else:
                    exe = shutil.which("rsvg-convert")
                    need(exe,"未安装")
                    data = subprocess.run([exe,"-f",fmt,"-z","3" if fmt=="png" else "1"],input=raw,
                                          capture_output=True,timeout=45,check=True).stdout
            need(data.startswith(b"%PDF-" if fmt=="pdf" else b"\x89PNG\r\n\x1a\n"),"导出格式异常")
            target.write_bytes(data)
            return engine
        except Exception as exc:
            errors.append(f"{engine} {type(exc).__name__} {exc}")
    raise ValueError("缺少可用的 "+fmt+" 导出引擎，已保留 SVG，"+" / ".join(errors))


def font_files(rules,with_index=False):
    """显式白名单不追加系统备用字库。家族名仅在本机字体目录匹配。"""
    from importlib.util import find_spec
    win = Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts"
    mpl_fonts = []
    if (pkg := find_spec("matplotlib")) and pkg.origin:
        mpl_dejavu = Path(pkg.origin).parent/"mpl-data"/"fonts"/"ttf"/"DejaVuSans.ttf"
        if mpl_dejavu.is_file():
            mpl_fonts.append(mpl_dejavu)
    defaults = ("DejaVuSans.ttf",*mpl_fonts,"NotoSansCJK-Regular.ttc",win/"cambria.ttc",win/"msyh.ttc",
                win/"simsun.ttc",win/"arial.ttf","/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc")
    allowed = next((rules[k] for k in ("approved_fonts","allowed_fonts","allowed_families","font_paths","fonts","font_family","family","fallbacks") if k in rules),None)
    strict_whitelist = allowed is not None
    if allowed is None:
        preferred = []
        if rules.get("primary_font"):
            preferred.append(rules["primary_font"])
        fb = rules.get("fallback_fonts")
        if isinstance(fb,str):
            preferred.append(fb)
        elif isinstance(fb,list):
            preferred.extend(fb)
        allowed = tuple(preferred) + defaults
    if isinstance(allowed,dict):
        allowed = list(allowed.values())
    for name in [allowed] if isinstance(allowed,str) else allowed:
        index = rules.get("font_index")
        explicit_item_index = False
        if isinstance(name,dict):
            explicit_item_index = "font_index" in name
            index = name.get("font_index",index)
            name = name.get("path") or name.get("family") or name.get("name")
        if not name:
            continue
        def _eff_index(candidate_name):
            if index is None or explicit_item_index:
                return index
            cname = Path(str(candidate_name)).name
            suffix = Path(str(candidate_name)).suffix.lower()
            if suffix in (".ttf",".otf"):
                return 0
            if not strict_whitelist and not re.fullmatch(r"NotoSansCJK.*\.ttc",cname,re.I):
                return 0
            return index
        yield (name,_eff_index(name)) if with_index else name
        if Path(str(name)).suffix.lower() in (".ttf",".otf",".ttc"):
            continue
        key = re.sub(r"[\W_]","",str(name).casefold())
        aliases = {"microsoftyahei":"msyh","微软雅黑":"msyh","宋体":"simsun","simsun":"simsun",
                   "timesnewroman":"times","notosanscjksc":"notosanscjk","dejavusans":"dejavusans"}
        search_dirs = [win,Path("/usr/share/fonts"),Path("/usr/local/share/fonts")] + [p.parent for p in mpl_fonts]
        for directory in search_dirs:
            if not directory.is_dir():
                continue
            for path in sorted(directory.rglob("*")):
                if path.suffix.lower() not in (".ttf",".ttc",".otf"):
                    continue
                stem = re.sub(r"[\W_]","",path.stem.casefold()).removesuffix("regular")
                if stem==aliases.get(key,key):
                    yield (path,_eff_index(path)) if with_index else path


def glyph_runs(lines,width,height,rules):
    """按批准顺序为每个字符选字体，同一行按统一基线量取真实边界。"""
    try:
        from PIL import ImageFont
    except ImportError as exc:
        raise ValueError("P 通道测量字体需要 Pillow") from exc
    text = "".join(lines)
    chinese = bool(re.search(HAN,text))
    pending = {c for c in text if not c.isspace()}
    fonts,face = [],{}
    for name,index in font_files(rules,with_index=True):
        if index is None:
            index = 2 if chinese and re.fullmatch(r"NotoSansCJK.*\.ttc",Path(name).name,re.I) else 0
        need(type(index) is int and index>=0,"font_index 须为非负整数")
        try:
            base = ImageFont.truetype(str(name),size=24,index=index)
            missing = bytes(base.getmask("\U0010ffff"))
            supported = {ch for ch in pending if (ink:=bytes(base.getmask(ch))) and ink!=missing and any(ink)}
        except (OSError,ValueError):
            continue
        if supported:
            face.update(dict.fromkeys(supported,len(fonts)))
            fonts.append(base)
            pending -= supported
        if not pending:
            break
    need(fonts and not pending,"批准字体不能覆盖完整科学字符 "+''.join(sorted(pending)))
    from itertools import groupby
    runs = [[(i,"".join(g)) for i,g in groupby(line,key=lambda ch:face.get(ch,0))] for line in lines]
    for size in range(min(int(rules.get("max_px",96)),height),max(1,int(rules.get("min_px",8)))-1,-1):
        chosen = [font.font_variant(size=size) for font in fonts]
        layout = []
        for line in runs:
            pen,draw = 0,[]
            for i,text in line:
                font = chosen[i]
                l,t,r,b = font.getbbox(text,anchor="ls")
                draw.append((round(pen),font,text,round(pen)+l,t,round(pen)+r,b))
                pen += font.getlength(text)
            left = min(a[3] for a in draw)
            top = min(a[4] for a in draw)
            w = max(a[5] for a in draw)-left
            h = max(a[6] for a in draw)-top
            layout.append((w,h,[(x-left,-top,font,text) for x,font,text,*_ in draw]))
        total = sum(line[1] for line in layout)+2*(len(lines)-1)
        if max(row[0] for row in layout)<=width and total<=height:
            return layout,total,size,[font.getname()[0] for font in chosen]
    raise ValueError("授权框不足，无法在规定字号下排入完整文字")


def luminance(rgb):
    return sum(w*(c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4)
               for w,c in zip((.2126,.7152,.0722),(v/255 for v in rgb)))


def sampled_ink(tile):
    """按原框两像素边缘估计纸色，仅统计明显偏离底色的内部墨迹。"""
    from PIL import Image, ImageChops, ImageStat
    rim = Image.new("L",tile.size,255)
    rim.paste(0,(2,2,tile.width-2,tile.height-2))
    paper = tuple(ImageStat.Stat(tile,rim).median)
    r,g,b = ImageChops.difference(tile,Image.new("RGB",tile.size,paper)).split()
    contrast = ImageChops.lighter(r,ImageChops.lighter(g,b))
    contrast.paste(0,mask=rim)
    ink = ImageStat.Stat(tile,contrast.point(lambda d: 255 if d>30 else 0))
    if ink.count[0]>=8:
        return tuple(ink.median)


def pillow_edit(image,budget,destination,clean=None):
    try:
        from PIL import Image, ImageDraw, ImageOps
    except ImportError as exc:
        raise ValueError("本地排版需要 Pillow") from exc
    plate = None
    if clean:
        with Image.open(clean) as src:
            w,h = src.size
            need(src.format in ("PNG","JPEG") and w*h<=40_000_000,"清底板格式或尺寸异常")
            src = ImageOps.exif_transpose(src).convert("RGBA")
            w,h = src.size
            need(abs(w*image.height/(h*image.width)-1)<=.050001,"清底板宽高比偏差超过 5%")
            plate = Image.new("RGB",src.size,"white")
            plate.paste(src,mask=src.getchannel("A"))
            if plate.size!=image.size:
                plate = plate.resize(image.size,2)
    edited = image.copy()
    proof = {"labels":[],"outside_changed_pixels":0}
    if clean:
        proof["clean_sha256"] = signature(clean)
    for row in budget["checks"]:
        if row.get("retain_only"):
            continue
        x,y,r,b = row["region"]
        w,h = r-x,b-y
        need(w>=5 and h>=5,"背景采样区域太小")
        if plate is None:
            border = [image.getpixel((i,j)) for i in range(x,r) for j in (y,b-1)]
            border.extend(image.getpixel((i,j)) for j in range(y,b) for i in (x,r-1))
            need(all(max(v)-min(v)<=12 for v in zip(*border)),"边框穿过曲线或背景不均，拒绝覆盖")
            patch = Image.new("RGB",(w,h),tuple(round(sum(v)/len(v)) for v in zip(*border)))
        else:
            patch = plate.crop((x,y,r,b))
            need(patch.tobytes()!=image.crop((x,y,r,b)).tobytes() or all(a==b for a,b in patch.getextrema()),
                 "清底板目标框与原图完全相同，请先擦除旧字 "+row["key"])
        entry = dict(label_id=row["key"],box=row["region"],actual_text="")
        if not row.get("erase"):
            lines = row["lines"]
            layout,total,size,faces = glyph_runs(lines,w-4,h-4,budget["fonts"])
            mask = Image.new("L",patch.size)
            draw = ImageDraw.Draw(mask)
            top = (h-total)//2
            for width,height,runs in layout:
                for dx,dy,font,text in runs:
                    draw.text(((w-width)//2+dx,top+dy),text,font=font,fill=255,anchor="ls")
                top += height+2
            bounds = mask.getbbox()
            need(bounds and bounds[0]>0 and bounds[1]>0 and bounds[2]<w and bounds[3]<h,"排字越界或无有效墨迹")
            samples = [luminance(patch.getpixel((i,j))) for j in range(bounds[1],bounds[3])
                       for i in range(bounds[0],bounds[2]) if mask.getpixel((i,j))>=64]
            need(samples,"排字无有效墨迹")
            minimum = float(budget["fonts"].get("min_contrast",4.5))
            explicit = row.get("color",budget["fonts"].get("color"))
            if explicit is None:
                color = sampled_ink(image.crop(row["region"]))
            else:
                color = Image.new("RGB",(1,1),tuple(explicit) if isinstance(explicit,list) else explicit).getpixel((0,0))
            ratio = 0
            if color is not None:
                light = luminance(color)+.05
                ratio = min(max(light,v+.05)/min(light,v+.05) for v in samples)
            if explicit is None and ratio<minimum:
                black,white = (min(samples)+.05)/.05,1.05/(max(samples)+.05)
                ratio,color = max((black,(0,0,0)),(white,(255,255,255)))
            need(ratio>=minimum,"文字与清底板对比度不足")
            patch.paste(color,(0,0,w,h),mask)
            entry.update(actual_text="\n".join(lines),contrast=round(ratio,4),color=list(color),font=faces[0],fonts=faces,
                         size_px=size,ink_pixels=len(samples),ink_bounds=[x+bounds[0],y+bounds[1],x+bounds[2],y+bounds[3]])
        edited.paste(patch,(x,y))
        proof["labels"].append(entry)
    edited.save(destination,format="PNG")
    return proof
