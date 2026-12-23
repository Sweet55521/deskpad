import sys; sys.dont_write_bytecode = True
import contextlib, difflib, hashlib, os, re, shutil, subprocess
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.parsers import expat
from xml.sax.saxutils import escape, quoteattr
if __package__:
    from .label_budget import need, signature
else:
    from label_budget import need, Image, signature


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
    ignored = {"defs","symbol","marker","clipPath","mask","pattern","metadata","style","desc","title"}

    def start(qname,attrs):
        nonlocal current,depth,hidden
        name = qname.split(":")[-1]
        if hidden or name in ignored or attrs.get("display")=="none":
            hidden += 1
        elif name=="text":
            need(current is None,"嵌套 text 无法确定目标")
            current = dict(key=attrs.get("id") or f"text-{len(nodes)+1}", text="", spans=[],
                           prefix=qname[:-4], x=attrs.get("x"), ids=[], depth=depth)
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
    need(raw!=stream, "未发现可执行的 SVG 改动")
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
                   original=check["prior"],expected=check.get("wanted",""),visual_verified=False)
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


def safe_font(lines, width, height, fonts):
    try:
        from PIL import ImageFont
    except ImportError as exc:
        raise ValueError("P 通道测量字体需要 Pillow，请运行 python3 -B -m pip install Pillow") from exc
    win = Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts"
    candidates = [*fonts,"NotoSansCJK-Regular.ttc","/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                  "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",win/"msyh.ttc",win/"simsun.ttc",
                  "DejaVuSans.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",win/"arial.ttf"]
    for name in candidates:
        try:
            base = ImageFont.truetype(str(name),size=24)
            missing = bytes(base.getmask("\U0010ffff"))
            if any(not (mask:=bytes(base.getmask(ch))) or mask==missing or not any(mask)
                   for ch in set("".join(lines)) if not ch.isspace()):
                continue
            for size in range(min(96,height//len(lines)),7,-1):
                font = base.font_variant(size=size)
                boxes = [font.getbbox(s) for s in lines]
                if (max(r-l for l,t,r,b in boxes)<=width and
                        sum(b-t for l,t,r,b in boxes)+2*(len(lines)-1)<=height):
                    return font,boxes
        except (OSError,ValueError):
            continue
    raise ValueError("区域不足或缺少能覆盖全部字符的安全字体")


def pillow_edit(image, budget, destination):
    try:
        from PIL import ImageDraw
    except ImportError as exc:
        raise ValueError("P 通道局部改字需要 Pillow，请运行 python3 -B -m pip install Pillow") from exc
    edited = image.copy()
    draw = ImageDraw.Draw(edited)
    for row in budget["checks"]:
        x,y,r,b = row["region"]
        need(r-x>=5 and b-y>=5,"背景采样区域太小")
        border = [image.getpixel((i,j)) for i in range(x,r) for j in (y,b-1)]
        border.extend(image.getpixel((i,j)) for j in range(y,b) for i in (x,r-1))
        need(all(max(v)-min(v)<=12 for v in zip(*border)),"边框穿过曲线或背景不均，拒绝覆盖")
        bg = tuple(round(sum(v)/len(v)) for v in zip(*border))
        draw.rectangle((x+1,y+1,r-2,b-2),fill=bg)
        if not row.get("erase"):
            font,boxes = safe_font(row["lines"],r-x-4,b-y-4,budget["fonts"].get("fallbacks",[]))
            ink = "black" if sum(bg)>380 else "white"
            top = y+(b-y-sum(h-t for l,t,w,h in boxes)-2*(len(boxes)-1))//2
            for line,(left,t,right,bottom) in zip(row["lines"],boxes):
                draw.text((x+2-left,top-t),line,font=font,fill=ink)
                top += bottom-t+2
    edited.save(destination,format="PNG")
