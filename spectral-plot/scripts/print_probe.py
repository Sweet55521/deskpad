import sys; sys.dont_write_bytecode = True
import math
import fnmatch
from hashlib import sha256
import contextlib
import re
import statistics
import xml.etree.ElementTree as ET
if __package__:
    from . import sky_sounding as sky
    from .trace_palette import panels_for, panel_caption
    from .flight_io import check_receipt, receipt_path, review_root, workdir
    from .trace_palette import arguments, binding, checklist, columns, digest, figure_names, read_json
    from .trace_palette import svg_layout, root_geometry, coordinates
else:
    import sky_sounding as sky
    from trace_palette import panels_for, panel_caption
    from flight_io import check_receipt, receipt_path, review_root, workdir
    from trace_palette import arguments, binding, checklist, columns, digest, figure_names, read_json
    from trace_palette import svg_layout, root_geometry, coordinates
from collections import defaultdict

SVG = "{http://www.w3.org/2000/svg}"


def demand(test, reason):
    if not test:
        raise ValueError(reason)


def vertices(group):
    path = group.find(".//" + SVG + "path").get("d")
    return [(float(a), float(b)) for a, b in re.findall(r"[ML]\s*([\d.e+-]+)[, ]+([\d.e+-]+)", path)]


def raster(file, size=(2080,1376), samples=None):
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("验收 PNG 需要 Pillow") from exc
    with Image.open(file) as canvas:
        demand(canvas.format == "PNG" and min(canvas.info.get("dpi", [0])) >= 300, "PNG 分辨率不足")
        demand(canvas.size == size, "画布尺寸不符")
        if samples is not None:
            demand(canvas.mode=="RGB" and canvas.tobytes()==samples,"PNG 与根坐标 SVG 渲染不一致")
        lightness = canvas.convert("L")
        demand(lightness.getextrema()[0] < 80 and sum(lightness.histogram()[:240]) > 5000, "空白图")
        ink = lightness.point(lambda tone: 255 if tone < 246 else 0).getbbox()
        demand(ink and min(ink[0], ink[1], canvas.width-ink[2], canvas.height-ink[3]) >= 3, "PNG 边墨可能被裁切")


def overlap_fraction(a, b):
    x, y, r, t = a
    u, v, s, w = b
    smaller = min((r-x)*(t-y), (s-u)*(w-v))
    demand(smaller > 0 and r > x and s > u, "PDF 字框尺寸异常")
    return max(0, min(r,s)-max(x,u))*max(0, min(t,w)-max(y,v))/smaller


def paper(file, source_sheet=None):
    with contextlib.redirect_stdout(sys.stderr):
        try:
            import pymupdf as pdf
        except ImportError:
            try:
                import fitz as pdf
            except ImportError as exc:
                raise RuntimeError("已导出 PDF，缺 PyMuPDF 无法查验字形与边界") from exc
        with pdf.open(file) as doc:
            demand(len(doc) == 1 and doc[0].get_drawings(), "PDF 缺矢量图")
            page = doc[0]
            if source_sheet is not None:
                svg, png, contact = source_sheet
                scale = 2080/page.rect.width
                demand(scale*page.rect.height<=12000 and not page.get_images(),"PDF 画幅或矢量结构异常")
                pixels = page.get_pixmap(matrix=pdf.Matrix(scale,scale),alpha=False)
                raw = pixels.samples
                demand(sha256(svg+raw).hexdigest()==contact,"PDF 与根坐标 SVG 渲染不一致")
                raster(png,(pixels.width,pixels.height),raw)
            spans = [s for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])
                     for s in line["spans"] if s["text"].strip()]
            demand(spans and all("\ufffd" not in s["text"] for s in spans), "PDF 缺字")
            boxes = [pdf.Rect(s["bbox"]) for s in spans]
            for i, box in enumerate(boxes):
                demand(page.rect.contains(box), "PDF 文字越界")
                for other in boxes[:i]:
                    demand(overlap_fraction(box, other) < .20, "PDF 文字叠印")
            preview = page.get_pixmap(matrix=pdf.Matrix(2, 2), colorspace=pdf.csGRAY)
            pixels, step = preview.samples, preview.stride
            demand(min(pixels[:step] + pixels[-step:] + pixels[::step] + pixels[step-1::step]) > 245,
                   "PDF 边缘存在墨迹")


def ruler(groups, dim):
    marks = []
    for gid, layer in groups.items():
        if gid.startswith(dim + "tick_"):
            text = layer.find(".//" + SVG + "text")
            val = float("".join(text.itertext()).strip().replace("−", "-"))
            marks.append((val, float(layer.find(".//" + SVG + "use").get(dim))))
    demand(len(marks) >= 2, "缺刻度")
    v, y = marks[0]
    slope = (marks[-1][1]-y)/(marks[-1][0]-v)
    convert = lambda z: y + (z-v)*slope
    demand((slope < 0) == (dim == "y") and all(abs(convert(n)-p) < .01 for n, p in marks), "刻度方向或间距异常")
    return convert


def audit_root(files, root, layout, cfg, rows, data, expected):
    """Verify same-source pixels, then check delivered geometry against raw group statistics."""
    nodes = list(root.iter())
    banned = {"transform","clip-path","mask","clipPath","style","use","image","script","foreignObject"}
    demand(root.tag==SVG+"svg" and all(
        node.tag.rsplit("}",1)[-1] not in banned and all(
            k.rsplit("}",1)[-1] not in banned and not re.search(r"url\s*\(",v,re.I) for k,v in node.attrib.items())
        for node in nodes),"根坐标 SVG 含禁用属性或节点")
    ids = [e.get("id") for e in nodes if "id" in e.attrib]
    demand(len(ids)==len(set(ids)),"SVG 节点标识重复")
    bands,summary,_,err = coordinates(rows,cfg)
    for tag,vals in expected.items():
        record = data["sample_bands"][tag]
        mean = math.fsum(vals)/len(vals)
        demand(record["n"]==len(vals) and math.isclose(record["mean"],mean),"根坐标图分组统计漂移")
        if err in ("SD","SEM") and len(vals)>1:
            sd = math.sqrt(math.fsum((v-mean)**2 for v in vals)/(len(vals)-1))
            radius = sd/math.sqrt(len(vals)) if err=="SEM" else sd
            demand(math.isclose(record["radius"],radius,abs_tol=1e-12),"根坐标误差棒口径漂移")
    view, area, limits = root_geometry(layout,bands,summary,cfg["view"])
    demand(root.get("viewBox")==" ".join(format(v,".12g") for v in view),"根坐标画幅变化")
    for pattern in layout.get("required_ids",[]):
        demand(any(fnmatch.fnmatchcase(v,pattern) for v in ids),"合同节点缺失 "+pattern)
    labels = {n.text for n in root.iter(SVG+"text")}
    for tag,vals in expected.items():
        demand(f"{tag} (N={len(vals)})" in labels,"根坐标分组样本量不符")
    if cfg["view"]=="compare":
        _,top,_,bottom = area
        _,_,lo,hi = limits
        rects = list(root.iter(SVG+"rect"))
        demand(len(rects)==len(summary),"根坐标柱数不符")
        for rect,tag in zip(rects,summary):
            avg = math.fsum(expected[tag])/len(expected[tag])
            y = bottom-(max(0,avg)-lo)*(bottom-top)/(hi-lo)
            height = abs(avg)*(bottom-top)/(hi-lo)
            demand(math.isclose(float(rect.get("height")),height,abs_tol=1e-7) and
                   math.isclose(float(rect.get("y")),y,abs_tol=1e-7),"根坐标柱高或基线不符")
    paper(files[3],(files[0].read_bytes(),files[1],data["solar_contact"]))


def scrutinize(recipe, source, dest):
    dest = review_root(recipe,source,dest)
    cfg, case, data = read_json(recipe), read_json(source / "case.json"), read_json(dest / "result.json")
    keys, needed = checklist(case)
    demand(keys <= data.keys() and case["case_id"] == data["case_id"], "契约缺键或案例错配")
    if "delivery_audit" in data and data["delivery_audit"] is not None:
        check_receipt(case, dest, data)
    rows, sha = columns(source, cfg)
    demand(data["ink_sha"] == sha and data["recipe_sha"] == digest(recipe), "源数据或设定已变更")
    files = [data[k] for k in ("svg", "png", "caption", "pdf")]
    demand(files == figure_names(case,cfg,dest), "合同图件文件名改变")
    if data["status"] == "completed":
        demand(all(data[k] is not None for k in keys) and all(k in files + ["result.json","sky_proof.md","radiance_rows.csv","sky_return.py"] for k in needed if isinstance(k, str)), "虚假完成")
    demand(all(dest.resolve() in (dest / n).resolve().parents and digest(dest / n) == data["print_sha"][n]
               for n in files), "导出物发生变更")
    for target, field in cfg.get("bind", {}).items():
        demand(target in keys and data[target] == binding(data, field), "契约映射变更")
    layout = svg_layout(source,case)
    if layout is None:
        raster(dest / files[1],tuple(int(v*320) for v in sky.journal_size(cfg)))
        paper(dest / files[3])
    root = ET.parse(dest / files[0]).getroot()
    groups = {e.get("id"): e for e in root.iter() if e.get("id")}
    visible = ["".join(t.itertext()) for t in root.iter(SVG + "text")]
    note = (dest / files[2]).read_text(encoding="utf-8")
    panels = panels_for(rows,cfg)
    demand(data.get("gray_audit")==sky.grayscale(("#0072B2","#D55E00","#009E73","#CC79A7","#E69F00","#56B4E9","#000000")),"灰度审计漂移")
    demand(data["N"]==len(rows)-len(panels[0][3]),"总样本数不符")
    demand(note==panel_caption(panels),"图注或样本计数不符")
    demand(data["sample_bands"]==panels[0][2],"主图 N、均值或区间不符")
    demand(data["soundings"]==[dict(bands=s,omitted=m,front=t,view=c["view"]) for c,b,s,m,e,t in panels],
           "分图或检验结果不符")
    for name,raw in sky.export_record(panels).items():
        demand((dest/name).read_bytes()==raw,"分图数据或报告漂移")
    if layout is None:
        demand("data:font/ttf" in (dest/files[0]).read_text("utf-8"),"SVG 字体资源丢失")
        for j,(spec,bands,stats,excluded,error,test) in enumerate(panels):
            key = chr(65+j)
            prefix = key+"-" if len(panels)>1 else ""
            if prefix:
                demand(prefix+"letter" in groups and key in visible,"子图字母丢失")
            local = groups.get("axes_"+str(j+1)) if len(panels)==1 else groups.get(prefix+"panel")
            demand(local is not None,"分图缺失")
            panel_text = ["".join(n.itertext()) for n in local.iter(SVG+"text")]
            for i,(tag,row) in enumerate(stats.items()):
                values = [y for x,y in bands[tag]]
                demand(row["n"]==len(values) and math.isclose(row["mean"],math.fsum(values)/len(values)),
                       "分图样本或均值不符")
                demand(f"{tag} (N={len(values)})" in panel_text,"分图样本标记缺失")
                element = "temperature" if spec["view"]=="isotherm" else "mark"+str(i)
                demand(prefix+element in groups,"分图数据图元缺失")
            if test and test["method"]:
                marks = [r["mark"] for r in test["pairs"] if r["mark"]!="ns" or len(test["pairs"])==1]
                for n,mark in enumerate(marks):
                    star = groups.get(prefix+"star"+str(n))
                    demand(prefix+"front"+str(n) in groups and star is not None and
                           "".join(star.itertext()).strip()==mark,"显著性符号或括号漂移")
        if len(panels)>1 or cfg["view"] in sky.EXTRA or cfg.get("_date_axis"):
            return
    for col, unit in (("abscissa", "xunit"), ("ordinate", "yunit")):
        axis = f"{cfg[col]} ({cfg[unit]})"
        demand(axis in visible and axis in note, "轴标签或单位缺失")
    role = cfg["view"]
    chart = {"compare": "bar", "spread": "box", "trend": "line", "relation": "scatter"}[role]
    err = cfg.get("whisker", "SD" if chart == "bar" else "none")
    demand(chart == data["chart"] and data["whisker"] == err and f"Error bars: {err}." in note, "图型或误差定义漂移")
    expected, points, empty = defaultdict(list), defaultdict(list), []
    for i, rec in enumerate(rows, 1):
        x, y = rec[cfg["abscissa"]], rec[cfg["ordinate"]]
        label = x if role in ("compare", "spread") else (rec[cfg["layer"]] if cfg.get("layer") else cfg["ordinate"])
        if all(t is not None and str(t).strip() for t in (x, y, label)):
            expected[str(label)].append(float(y))
            if chart in ("line", "scatter"):
                points[str(label)].append((float(x), float(y)))
        else:
            empty.append(i)
    total = sum(map(len, expected.values()))
    demand(data["N"] == total and data["omitted_rows"] == empty, "总样本数不符")
    structure = {"bar": "mean", "line": "ordered observations", "scatter": "paired points",
                 "box": "median, quartiles, whiskers to 1.5 IQR"}[chart]
    counts = ", ".join(f"{k} N={len(v)}" for k, v in sorted(expected.items()))
    definition, chinese, rule = {"SD": ("sample standard deviation", "样本标准差", "sample SD (ddof=1)"),
                                 "SEM": ("standard error of the mean", "均值标准误", "sample SD / sqrt(N)"),
                                 "CI95": ("95% t confidence interval for the mean","均值的 95% t 置信区间","t(0.975,n-1) * sample SD / sqrt(N)"),
                                 "none": ("none", "无", "none")}[err]
    demand(data["error_rule"] == rule, "误差棒口径")
    meaning = {"bar": "组均值", "line": "按横坐标排序的观测", "scatter": "成对观测",
               "box": "中位数和四分位数，须至 1.5 倍四分位距内的极值"}[chart]
    xlab, ylab = f"{cfg['abscissa']} ({cfg['xunit']})", f"{cfg['ordinate']} ({cfg['yunit']})"
    demand(note.startswith(f"{ylab} by {xlab}. {structure}. Error bars: {err}. Definition: {definition}. "
                    f"{counts}. N={total} total. Missing: {len(empty)}.\n"
                    f"纵轴为 {ylab}，横轴为 {xlab}。展示{meaning}。误差棒为{chinese}。各组观测数为 {counts}。"
                    f"共 {total} 条，缺测 {len(empty)} 条。\n"),
           "图注或样本计数不符")
    demand(expected.keys() == data["sample_bands"].keys(), "组别变化")
    if layout is not None:
        demand(data.get("render_mode")=="root_xml","严格合同须使用根坐标 SVG")
        return audit_root([dest/f for f in files],root,layout,cfg,rows,data,expected)
    convert = ruler(groups, "y")
    if chart == "bar":
        demand(all(abs(b-convert(0)) < .01 for a, b in vertices(groups["origin"])), "零线偏移")
    if points:
        horizontal = ruler(groups, "x")
    for j, (name, vals) in enumerate(sorted(expected.items())):
        n = len(vals)
        mean = math.fsum(vals) / n
        desc = data["sample_bands"][name]
        demand(desc["n"] == n and math.isclose(desc["mean"], mean)
               and f"{name} (N={n})" in visible, "组样本量或均值不符")
        mark = groups[f"mark{j}"]
        xml = ET.tostring(mark, encoding="unicode")
        color = ("0072b2", "d55e00", "009e73", "cc79a7", "e69f00", "56b4e9", "000000")[j%7]
        if chart in ("bar", "box"):
            fill = re.search(r"fill: url\(#([^)]+)\)", xml)
            demand(fill and color in ET.tostring(groups[fill[1]], encoding="unicode").lower(), "缺填纹或色彩不符")
        else:
            dots = list(mark.iter(SVG + "use"))
            demand(color in xml.lower() and len(dots) == n, "散点颜色或数量不符")
            demand((mark.find(SVG + "path") is not None) == (chart == "line"), "连线与图型不符")
            for dot, (x, y) in zip(dots, sorted(points[name])):
                demand(abs(float(dot.get("x"))-horizontal(x)) < .01 and abs(float(dot.get("y"))-convert(y)) < .01,
                       "观测点坐标偏移")
        if chart == "box":
            lo, mid, hi = statistics.quantiles(vals, n=4, method="inclusive") if n > 1 else vals*3
            demand(all(abs(p[1]-convert(v)) < .01 for p, v in zip(vertices(mark), (lo, lo, hi, hi)))
                   and all(abs(b-convert(mid)) < .01 for a, b in vertices(groups[f"mid{j}"])), "分位数漂移")
        if chart == "bar":
            if n<2:
                demand(desc["radius"] is None and f"range{j}" not in groups,"单观测不得画误差棒")
                continue
            sd = math.sqrt(math.fsum((z-mean)**2 for z in vals)/(n-1))
            span = sky.radius(vals,err) if err=="CI95" else sd/math.sqrt(n) if err == "SEM" else sd
            demand(math.isclose(desc["radius"], span, abs_tol=1e-12), "误差重算不符")
            heights = [p[1] for p in vertices(mark)]
            ends = [p[1] for p in vertices(groups[f"range{j}"])]
            demand(len(heights) >= 4 and all(abs(a-convert(b)) < .01 for a, b in
                   zip(heights, (0, 0, mean, mean))), "柱图基线或柱高不符")
            demand(len(ends) == 2 and all(abs(a-convert(b)) < .01 for a, b in
                   zip(ends, (mean-span, mean+span))), "误差棒端点不符")


if __name__ == "__main__":
    try:
        args = arguments()
        scrutinize(**vars(args))
        meta = read_json(args.source/"case.json")
        receipt = receipt_path(meta,args.dest,workdir(args.recipe,args.source,args.dest))
        demand(read_json(receipt)["status"] == "completed", "合同仍有未决项")
    except Exception as exc:
        sys.exit(str(exc))
