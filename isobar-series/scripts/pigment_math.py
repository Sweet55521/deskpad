import sys; sys.dont_write_bytecode = True
import argparse, colorsys, contextlib, hashlib, io, re, shutil, subprocess
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

# CSS named colors. Aliases sharing the same RGB triplet are expanded below.
NAMES = dict(token.split("=") for token in """
aliceblue=F0F8FF antiquewhite=FAEBD7 aqua=00FFFF aquamarine=7FFFD4 azure=F0FFFF
beige=F5F5DC bisque=FFE4C4 black=000000 blanchedalmond=FFEBCD blue=0000FF
blueviolet=8A2BE2 brown=A52A2A burlywood=DEB887 cadetblue=5F9EA0 chartreuse=7FFF00
chocolate=D2691E coral=FF7F50 cornflowerblue=6495ED cornsilk=FFF8DC crimson=DC143C
cyan=00FFFF darkblue=00008B darkcyan=008B8B darkgoldenrod=B8860B darkgray=A9A9A9
darkgreen=006400 darkkhaki=BDB76B darkmagenta=8B008B darkolivegreen=556B2F darkorange=FF8C00
darkorchid=9932CC darkred=8B0000 darksalmon=E9967A darkseagreen=8FBC8F darkslateblue=483D8B
darkslategray=2F4F4F darkturquoise=00CED1 darkviolet=9400D3 deeppink=FF1493 deepskyblue=00BFFF
dimgray=696969 dodgerblue=1E90FF firebrick=B22222 floralwhite=FFFAF0 forestgreen=228B22
fuchsia=FF00FF gainsboro=DCDCDC ghostwhite=F8F8FF gold=FFD700 goldenrod=DAA520
gray=808080 green=008000 greenyellow=ADFF2F honeydew=F0FFF0 hotpink=FF69B4
indianred=CD5C5C indigo=4B0082 ivory=FFFFF0 khaki=F0E68C lavender=E6E6FA
lavenderblush=FFF0F5 lawngreen=7CFC00 lemonchiffon=FFFACD lightblue=ADD8E6 lightcoral=F08080
lightcyan=E0FFFF lightgoldenrodyellow=FAFAD2 lightgray=D3D3D3 lightgreen=90EE90 lightpink=FFB6C1
lightsalmon=FFA07A lightseagreen=20B2AA lightskyblue=87CEFA lightslategray=778899 lightsteelblue=B0C4DE
lightyellow=FFFFE0 lime=00FF00 limegreen=32CD32 linen=FAF0E6 magenta=FF00FF
maroon=800000 mediumaquamarine=66CDAA mediumblue=0000CD mediumorchid=BA55D3 mediumpurple=9370DB
mediumseagreen=3CB371 mediumslateblue=7B68EE mediumspringgreen=00FA9A mediumturquoise=48D1CC mediumvioletred=C71585
midnightblue=191970 mintcream=F5FFFA mistyrose=FFE4E1 moccasin=FFE4B5 navajowhite=FFDEAD
navy=000080 oldlace=FDF5E6 olive=808000 olivedrab=6B8E23 orange=FFA500
orangered=FF4500 orchid=DA70D6 palegoldenrod=EEE8AA palegreen=98FB98 paleturquoise=AFEEEE
palevioletred=DB7093 papayawhip=FFEFD5 peachpuff=FFDAB9 peru=CD853F pink=FFC0CB
plum=DDA0DD powderblue=B0E0E6 purple=800080 rebeccapurple=663399 red=FF0000
rosybrown=BC8F8F royalblue=4169E1 saddlebrown=8B4513 salmon=FA8072 sandybrown=F4A460
seagreen=2E8B57 seashell=FFF5EE sienna=A0522D silver=C0C0C0 skyblue=87CEEB
slateblue=6A5ACD slategray=708090 snow=FFFAFA springgreen=00FF7F steelblue=4682B4
tan=D2B48C teal=008080 thistle=D8BFD8 tomato=FF6347 turquoise=40E0D0
violet=EE82EE wheat=F5DEB3 white=FFFFFF whitesmoke=F5F5F5 yellow=FFFF00 yellowgreen=9ACD32
""".split())
NAMES.update({s.replace("gray","grey"):v for s,v in NAMES.items() if "gray" in s})


def alpha(value):
    token = str(value).strip()
    a = Decimal(token.rstrip("%")) / (100 if token.endswith("%") else 1)
    if not a.is_finite() or not 0 <= a <= 1:
        raise ValueError("透明度应在 0 到 1 之间")
    return a


def color(value):
    if not isinstance(value,str):
        raise ValueError("颜色须为 CSS 色值字符串")
    s = value.strip().lower()
    if s == "transparent":
        return "#000000", Decimal(0)
    if s in NAMES:
        return "#"+NAMES[s], Decimal(1)
    if re.fullmatch(r"#[a-f0-9]{3,4}|#[a-f0-9]{6}(?:[a-f0-9]{2})?", s):
        h = s[1:]
        if len(h) in (3,4):
            h = "".join(ch*2 for ch in h)
        return "#"+h[:6].upper(), Decimal(int(h[6:] or "ff",16))/255
    m = re.fullmatch(r"hsla?\(([^()]*)\)",s)
    if m:
        nums = re.split(r"[,\s/]+",m[1].strip())
        if len(nums) in (3,4) and all(x.endswith("%") for x in nums[1:3]):
            hue = float(nums[0].removesuffix("deg")) % 360
            rgb = colorsys.hls_to_rgb(hue/360,float(alpha(nums[2])),float(alpha(nums[1])))
            return "#"+"".join(f"{int(v*255+.5):02X}" for v in rgb), alpha(nums[3] if len(nums)>3 else 1)
    m = re.fullmatch(r"rgba?\(([^()]*)\)",s)
    if m:
        nums = re.split(r"[,\s/]+",m[1].strip())
        if len(nums) in (3,4):
            vals = [alpha(k)*255 if k.endswith("%") else Decimal(k) for k in nums[:3]]
            if all(0<=v<=255 for v in vals):
                return "#"+"".join(f"{int(v+Decimal('.5')):02X}" for v in vals), alpha(nums[3] if len(nums)>3 else 1)
    raise ValueError("颜色无法解析 "+s)


def pixel_record(png):
    """Compare decoded samples, independently of PNG compression and metadata."""
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("预览不是 PNG")
    try:
        from PIL import Image
    except ImportError:
        with contextlib.redirect_stdout(sys.stderr):
            pymupdf = mupdf()
            pix = pymupdf.Pixmap(png)
            if not pix.alpha:
                pix = pymupdf.Pixmap(pix,1)
            if pix.n != 4 or pix.is_unicolor:
                raise ValueError("预览空白或颜色通道异常")
            w,h,buf = pix.width, pix.height, pix.samples
    else:
        with Image.open(io.BytesIO(png)) as im:
            rgba = im.convert("RGBA")
            if all(a==b for a,b in rgba.getextrema()):
                raise ValueError("渲染为空白页")
            w,h = rgba.size
            buf = rgba.tobytes()
    mask = buf[3::4]
    if not any(mask):
        raise ValueError("渲染全透明")
    base = buf[:4]
    edges = [buf[i:i+4]!=base for i in (*range(0,4*w,4),*range(4*w*(h-1),4*w*h,4),
             *range(0,4*w*h,4*w),*range(4*w-4,4*w*h,4*w))]
    return dict(pixels=[w,h], rgba_sha256=hashlib.sha256(buf).hexdigest(), edge_pixels=sum(a>0 for a in edges),
                warning="边缘有墨，核对背景和裁边" if any(edges) else "")


def mupdf():
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf
        except ImportError as exc:
            raise ImportError("未安装 PyMuPDF") from exc
    return pymupdf


def render(engine, text):
    if engine=="PyMuPDF":
        pdf = mupdf()
        with pdf.open(stream=text.encode(), filetype="svg") as doc:
            return doc[0].get_pixmap(matrix=pdf.Matrix(2,2),alpha=True).tobytes("png")
    if engine=="CairoSVG":
        try:
            import cairosvg
        except ImportError as exc:
            raise ImportError("未安装 CairoSVG") from exc
        return cairosvg.svg2png(bytestring=text.encode(),scale=2)
    if engine=="resvg-py":
        try:
            import resvg_py
        except ImportError as exc:
            raise ImportError("未安装 resvg-py") from exc
        return resvg_py.svg_to_bytes(svg_string=text,zoom=2.0)
    exe = shutil.which("rsvg-convert")
    if not exe:
        raise ImportError("未安装 rsvg-convert")
    return subprocess.run([exe,"-z","2"],input=text.encode(),capture_output=True,check=True,timeout=30).stdout


@lru_cache(maxsize=1)
def line_features():
    """A nonblank page can still lose arrowheads or draw every dash as a solid line."""
    probe = b"""<svg xmlns="http://www.w3.org/2000/svg" width="64" height="32" viewBox="0 0 64 32">
    <defs><marker id="m" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse"
      refX="0" refY="4" orient="auto"><path d="M0 0 H8 V8 H0 Z" fill="red"/></marker></defs>
    <path d="M4 8 H52" stroke="black" stroke-width="4" fill="none" marker-end="url(#m)"/>
    <path d="M4 24 H52" stroke="black" stroke-width="4" fill="none" stroke-dasharray="8 8"/></svg>"""
    with mupdf().open(stream=probe,filetype="svg") as doc:
        pix = doc[0].get_pixmap(alpha=True)
        return bool(pix.pixel(56,8)[-1]), bool(pix.pixel(8,24)[-1] and not pix.pixel(16,24)[-1])


def preview(svg, dest=None):
    text = svg.read_text(encoding="utf-8")
    if re.search(r"""(?:href\s*=\s*["']|url\(\s*["']?)(?!#|data:)[a-zA-Z0-9./\\]""",text):
        raise ValueError("请先内联图稿外部依赖")
    errors, fallback = [], None
    markers = re.search(r"marker-(?:start|mid|end)\s*(?:=|:)\s*[\"']?url\(",text)
    dashes = re.search(r"stroke-dasharray\s*(?:=|:)\s*[\"']?[.\d]",text)
    for engine in ("PyMuPDF","CairoSVG","resvg-py","rsvg-convert"):
        try:
            with contextlib.redirect_stdout(sys.stderr):
                png = render(engine,text)
                report = dict(engine=engine, **pixel_record(png))
                if engine=="PyMuPDF" and (markers or dashes):
                    arrows_ok,dashes_ok = line_features()
                    if (markers and not arrows_ok) or (dashes and not dashes_ok):
                        fallback = (png,dict(report,caution="本机 PyMuPDF 可能遗漏箭头或虚线，请用 SVG 阅读器复查端点"))
                        continue
            break
        except ImportError:
            continue
        except (ValueError,RuntimeError,OSError,subprocess.SubprocessError) as exc:
            errors.append(engine+" "+str(exc))
    else:
        if fallback:
            png,report = fallback
        elif errors:
            raise ValueError("无法获得可核验的预览 "+", ".join(errors))
        else:
            return {"engine":"geometry","warning":"缺渲染或 PNG 解码依赖，仅完成 XML 复核"}
    if dest is not None:
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(png)
        if any(report[k]!=v for k,v in pixel_record(dest.read_bytes()).items()):
            raise ValueError("落盘预览像素变化")
    return report


def contact_sheet(previews, dest):
    """只拼接本轮成功解码的面板，标注交付相对路径。结果仅留在复检工作区。"""
    if len(previews)<2:
        dest.unlink(missing_ok=True)
        return False
    if __package__:
        from .flight_io import atomic_write
    else:
        from flight_io import atomic_write
    columns = min(4,len(previews))
    rows = (len(previews)+columns-1)//columns
    width,height,gap = 640,480,16
    labels = [[name[i:i+40] for i in range(0,len(name),40)] for name,_ in previews]
    caption = 20*max(map(len,labels))+12
    stride = height+caption+gap
    size = (columns*(width+gap)+gap,rows*stride+gap)
    def tiles():
        for index,(_,path) in enumerate(previews):
            line,col = divmod(index,columns)
            x,y = gap+col*(width+gap),gap+line*stride
            yield x,y,path,labels[index]
    try:
        pdf = mupdf()
    except ImportError:
        # 其他三个引擎可配合 Pillow 直接解码预览。
        from PIL import Image, ImageDraw, ImageFont
        canvas = Image.new("RGB",size,"#EFF4F8")
        draw = ImageDraw.Draw(canvas)
        try:
            font = ImageFont.load_default(size=15)
        except TypeError:
            font = ImageFont.load_default()
        for x,y,path,lines in tiles():
            draw.rectangle((x,y,x+width-1,y+height-1),fill="white")
            with Image.open(path) as src:
                tile = src.convert("RGBA")
                tile.thumbnail((width,height))
                canvas.paste(tile,(x+(width-tile.width)//2,y+(height-tile.height)//2),tile)
            for i,line in enumerate(lines):
                draw.text((x,y+height+6+i*20),line,font=font,fill="#173858")
        buffer = io.BytesIO()
        canvas.save(buffer,format="PNG")
        png = buffer.getvalue()
    else:
        with pdf.open() as doc:
            page = doc.new_page(width=size[0],height=size[1])
            page.draw_rect(page.rect,color=None,fill=(.94,.96,.98))
            for x,y,path,lines in tiles():
                frame = pdf.Rect(x,y,x+width,y+height)
                page.draw_rect(frame,color=None,fill=(1,1,1))
                page.insert_image(frame,stream=path.read_bytes(),keep_proportion=True)
                for i,line in enumerate(lines):
                    page.insert_text((x,y+height+19+i*20),line,fontsize=15,
                                     fontname="helv" if line.isascii() else "china-s",color=(.09,.22,.35))
            png = page.get_pixmap().tobytes("png")
    dest.parent.mkdir(parents=True,exist_ok=True)
    atomic_write(dest,png)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="将 CSS 标准色名或 RGB 色值转换为 RGB 和透明度")
    parser.add_argument("value")
    try:
        print(*color(parser.parse_args().value))
    except ValueError as exc:
        parser.error(str(exc))
