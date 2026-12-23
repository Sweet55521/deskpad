import sys; sys.dont_write_bytecode = True
import contextlib, csv, math
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from xml.etree import ElementTree as ET
if __package__:
    from .sample_weaver import arguments, digest, envelope, load, milestone, output_names, read_layer, stamp_run
    from .sample_weaver import check_report_trace, report_policy, report_values
    from .flight_io import check_receipt, contract, review_root, run_cli
else:
    from sample_weaver import arguments, digest, envelope, load, milestone, output_names, read_layer, stamp_run
    from sample_weaver import check_report_trace, report_policy, report_values
    from flight_io import check_receipt, contract, review_root, run_cli


def require(ok, what):
    if not ok:
        raise ValueError("对账不符：" + what)


def replay(inbox, plan):
    indices, stamps, blanks, issues = [], [], [], defaultdict(set)
    flow, mirrors = [], []
    text_codes = tuple(str(c).strip() for c in plan.get("missing", []))
    sentinels = []
    for label in text_codes:
        try:
            value = Decimal(label)
            if value.is_finite():
                sentinels.append(value)
        except InvalidOperation:
            pass
    for n, spec in enumerate(plan["layers"], 1):
        rows, stamp = read_layer(inbox, spec)
        stamps.append(stamp)
        index = defaultdict(list)
        for i, row in enumerate(rows, 1):
            key = row[spec["key"]]
            bad = [k for k, domain in spec.get("qc", {}).items() if row[k] not in domain]
            if key:
                repeated = key in index and row == index[key][0]
                index[key].append(row)
                flow.append([n, i, key, ["repeat"] if repeated else []])
                for k in bad:
                    issues[key].add(f"qc:{n}:{k}")
            else:
                blanks.append([n, i, bad])
                flow.append([n, i, key, ["keyless"] + [f"qc:{n}:{k}" for k in bad]])
        stamp["keys"] = len(index)
        if n > 1 and "read" in spec:
            a, b = indices[0], index
            conflicts = []
            for key in sorted(a.keys() & b.keys()):
                pair = [a[key][0][plan["layers"][0]["read"]], b[key][0][spec["read"]]]
                if pair[0] != pair[1]:
                    try:
                        if Decimal(pair[0]) == Decimal(pair[1]):
                            continue
                    except InvalidOperation:
                        pass
                    conflicts.append(key)
            mirrors.append(dict(layer=n, absent=sorted(a.keys()-b.keys()), extra=sorted(b.keys()-a.keys()),
                                different=conflicts))
        indices.append(index)
    expected = {}
    for key in sorted(set().union(*indices)):
        names, nums = [], []
        for i, (spec, lookup) in enumerate(zip(plan["layers"], indices), 1):
            if key not in lookup:
                issues[key].add(f"absent:{i}")
                continue
            row, *others = lookup[key]
            if any(other != row for other in others):
                issues[key].add(f"duplicate:{i}")
            if "group" in spec:
                names.append(row[spec["group"]])
            if "read" in spec:
                raw = row[spec["read"]]
                try:
                    x = Decimal(raw)
                    bounds = plan.get("bounds", ["-Infinity", "Infinity"])
                    if raw in text_codes or not x.is_finite() or x in sentinels or not math.isfinite(float(x)) or not (
                            Decimal(str(bounds[0])) <= x <= Decimal(str(bounds[1]))):
                        raise ValueError
                    nums.append(x)
                except (ValueError, InvalidOperation):
                    issues[key].add(f"invalid:{i}")
        if names and (not all(names) or any(v != names[0] for v in names)):
            issues[key].add("stratum")
        if any(x != nums[0] for x in nums):
            issues[key].add("mirror")
        if key not in issues:
            expected[key] = (names[0] if names else "全部", nums[0])
    for n, i, key, reasons in flow:
        if key in issues:
            reasons[:0] = sorted(issues[key])
        if not reasons:
            reasons.append("sample" if n == 1 else "linked")
    return expected, {"rejected": {k: sorted(v) for k, v in issues.items()}, "keyless": blanks}, stamps, flow, mirrors


def check_render(path, stats):
    root = ET.parse(path).getroot()
    w, h = int(root.get("width")), int(root.get("height"))
    require(root.get("viewBox") == f"0 0 {w} {h}" and root.get("font-size") == "16", "画布")
    last = -20
    for i, node in enumerate(root.findall("{*}text")):
        x, y = int(node.get("x")), int(node.get("y"))
        require(x == (12 if i < 2 else 325) and y-last >= 20 and y+5 < h
                and x+16*len(node.text or "") < w, "标签重叠或越界")
        last = y
    require(all(8 < float(e.get("cx")) < 310 and 8 < float(e.get("cy")) < h-8 and
                e.get("r") == "6" for e in root.findall("{*}circle")), "点标记裁切")
    try:
        with contextlib.redirect_stdout(sys.stderr):
            import pymupdf
    except (ImportError, OSError):
        return "geometry-only: 无栅格器"
    if w*h > 16000000:
        return "geometry-only: 画布超出像素预算"
    with contextlib.redirect_stdout(sys.stderr):
        with pymupdf.open(stream=path.read_bytes(), filetype="svg") as doc:
            page = doc[0]
            scale = pymupdf.Matrix(w/page.rect.width, h/page.rect.height)
            pix = page.get_pixmap(matrix=scale, alpha=False)
            require(pix.width >= w and pix.height >= h, "渲染尺寸")
            pixels = pix.samples
            require(min(pixels) < 160 and min(pixels[:pix.stride]+pixels[-pix.stride:]) > 245, "空图或上下裁切")
            require(all(min(pix.pixel(x, y)) > 245 for x in (0,w-1) for y in range(h)), "左右裁切")
            for node in root.findall("{*}circle"):
                x, y = round(float(node.get("cx"))), int(node.get("cy"))
                require(min(pix.pixel(x, y)) < 170, "渲染点缺失")
            for node in root.findall("{*}text"):
                x, y = int(node.get("x")), int(node.get("y"))
                require(any(min(pixels[j*pix.stride+3*x:(j+1)*pix.stride]) < 190
                            for j in range(y-15, y+2)), "渲染文字缺失")
    return "PyMuPDF: 检查边墨、点位和文字行"


def moments(xs):
    n, total = len(xs), sum(xs)
    result = {"n": n, "avg": float(format(float(total / n), ".10g")), "sd": None}
    if n > 1:
        variance = (sum(x*x for x in xs) - total*total/n) / (n-1)
        sd = (Decimal(variance.numerator) / Decimal(variance.denominator)).sqrt()
        result["sd"] = float(format(float(sd), ".10g"))
    return result


def reconstruct(records):
    by_name = defaultdict(dict)
    for key, (group, value) in records.items():
        by_name[group][key] = Fraction(value)
    findings = []
    for name, bag in sorted(by_name.items()):
        series = sorted(bag.values())
        def quartile(k):
            whole, rem = divmod((len(series) - 1) * k, 4)
            return (series[whole]*(4-rem) + series[whole+1]*rem) / 4
        flagged = set()
        if len(series) >= 4:
            q1, q3 = quartile(1), quartile(3)
            flagged = {k for k, x in bag.items() if 2*x < 5*q1-3*q3 or 2*x > 5*q3-3*q1}
        findings.append(dict(stratum=name, full=moments(series), outside=sorted(flagged),
                             screened=moments([v for k, v in bag.items() if k not in flagged])))
    return findings


def reconcile(recipe, inbox, out, pending=False):
    case, plan = load(inbox / "case.json"), load(recipe)
    if not pending:
        out = review_root(recipe, inbox, out)
    strict, keys = report_policy(case,inbox)
    names = output_names(case,out,strict)
    packet = load(out / "result.json")
    expected, excluded, sources, flow, mirrors = replay(inbox, plan)
    require(load(out / names["exclusions"]) == excluded, "未联接、缺键与质控排除项")
    with (out / names["ledger"]).open(encoding="utf-8", newline="") as f:
        require(list(csv.reader(f)) == [["layer","row","id","disposition"]] +
                [[str(i), str(n), k, "|".join(reason)] for i,n,k,reason in flow], "逐行去向台账")
    with (out / names["members"]).open(encoding="utf-8", newline="") as f:
        require(list(csv.reader(f)) == [["id", "stratum", "reading"]] +
                [[k, g, str(x)] for k, (g, x) in expected.items()], "成员和测量值")
    stats = reconstruct(expected)
    values = {}
    if "stats" in names:
        outside = {key for row in stats for key in row["outside"]}
        raw = {key:Fraction(value) for key,(_,value) in expected.items()}
        screened = [v for key,v in raw.items() if key not in outside]
        values = report_values(case,plan,keys,stats,sources,excluded,
                               moments(list(raw.values())) if raw else {"n":0},
                               moments(screened) if screened else {"n":0})
        require(load(out/names["stats"]) == values,"原表复算指标")
        if strict:
            check_report_trace(out/names["report"],out/names["stats"])
    rendering = check_render(out / names["figure"], stats)
    folder, sources_sha = stamp_run(recipe, inbox, out, plan)
    members = [[k, g, str(x)] for k, (g, x) in expected.items()]
    outputs = {n: digest(out / n) for n in names.values()}
    seal = None
    for i, content in enumerate([sources_sha, sources, [members, excluded, flow, mirrors], stats, outputs], 1):
        seal = milestone(folder, i, seal, content, check=True)
    payload = dict(comparisons=stats, lineage=sources, protocol=digest(recipe), metric=plan["metric"],
                   unit=plan["unit"], report=names["report"], figure=names["figure"], ledger=names["ledger"],
                   exclusions=names["exclusions"], readings=names["members"], row_flow=flow,
                   mirrors=mirrors, run_seal=seal, rendering=rendering)
    if values:
        payload.update(stats=names["stats"],metrics=values)
        payload.update({k:values[k] for k in contract(case)[0] & values.keys() if k not in payload})
    warnings = [] if stats else ["没有有效观测"]
    if any(m["different"] for m in mirrors):
        warnings.append("镜像读数冲突，已隔离")
    if any(m["absent"] or m["extra"] for m in mirrors):
        warnings.append("镜像键集不一致，未匹配项已隔离")
    wanted = envelope(case, plan, payload, out, warnings)
    if pending:
        wanted.update(status="partial", uncertainty=wanted["uncertainty"] + ["等待复算"])
    else:
        check_receipt(case, out, packet)
        for key in ("all_present", "delivery_audit"):
            packet.pop(key, None)
            wanted.pop(key, None)
    require(packet == wanted, "结果、契约或输入指纹")
    title = "{} ({})".format(plan["metric"], plan["unit"])
    means, labels = [], []
    for item in stats:
        for field, tag in (("full", "主分析"), ("screened", "敏感性")):
            s = item[field]
            means.append(s["avg"])
            labels.append("{} · {}   N={}   均值={}   SD={}".format(
                item["stratum"], tag, s["n"], s["avg"], "—" if s["sd"] is None else s["sd"]))
    if not strict:
        report = (out / names["report"]).read_text(encoding="utf-8")
        require(report == "\n\n".join(["# " + title, "组内 1.5×IQR 筛查，仅敏感性轨剔除。SD 为样本标准差。",
                                       *labels]) + "\n", "报告数字")
    svg = ET.parse(out / names["figure"]).getroot()
    extent = max(map(abs, means), default=0) or 1
    require(svg.tag == "{http://www.w3.org/2000/svg}svg", "SVG 命名空间")
    require([node.text for node in svg.findall(".//{*}text")] ==
            [title, f"组均值，横向范围 ±{extent}，中线为零", *labels], "图中文字")
    dots = svg.findall(".//{*}circle")
    require(len(dots) == len(means), "图中点数")
    for i, (dot, mean) in enumerate(zip(dots, means)):
        require(abs(float(dot.get("cx")) - (160 + (mean/extent)*140)) < .000051
                and float(dot.get("cy")) == 80 + i*34, "点坐标")
    return packet["status"] == "completed"


if __name__ == "__main__":
    sys.exit(run_cli(reconcile, **vars(arguments())))
