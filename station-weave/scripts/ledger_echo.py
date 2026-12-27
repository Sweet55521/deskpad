import sys; sys.dont_write_bytecode = True
import contextlib, csv, math
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from xml.etree import ElementTree as ET
if __package__:
    from . import sounding_line as sky
    from .sample_weaver import arguments, digest, envelope, load, milestone, output_names, read_layer, stamp_run
    from .sample_weaver import check_report_trace, report_policy, report_values, research_report, quality_tables, checked_report, disposition
    from .flight_io import scientific_record, contract, review_root, run_cli
else:
    import sounding_line as sky
    from sample_weaver import arguments, digest, envelope, load, milestone, output_names, read_layer, stamp_run
    from sample_weaver import check_report_trace, report_policy, report_values, research_report, quality_tables, checked_report, disposition
    from flight_io import scientific_record, contract, review_root, run_cli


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
    for n, spec in enumerate(sky.layers_for(plan), 1):
        columns = sky.key_columns(spec)
        rows, stamp = read_layer(inbox, spec)
        stamps.append(stamp)
        index = defaultdict(list)
        for i, row in enumerate(rows, 1):
            key = sky.composite_key(row,columns)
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
        if (sum(len(index.get(key,()))>1 for index in indices)>1 and
                any(reason.startswith("duplicate:") for reason in issues.get(key,()))):
            issues[key].add("many_to_many")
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
    except ImportError:
        return "geometry-only: 无栅格器"
    except OSError:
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


def close(obtained,expected,label):
    if isinstance(expected,dict):
        require(isinstance(obtained,dict) and set(obtained)==set(expected),label+" 字段")
        for k,v in expected.items():
            close(obtained[k],v,label+"."+k)
    elif isinstance(expected,(tuple,list)):
        require(isinstance(obtained,(tuple,list)) and len(obtained)==len(expected),label+" 项数")
        for a,b in zip(obtained,expected):
            close(a,b,label)
    elif isinstance(expected,(int,float)):
        require(type(obtained) in (int,float) and math.isclose(obtained,expected,rel_tol=2e-7,abs_tol=1e-11),label)
    else:
        require(obtained==expected,label)


def review_pair(a,b,style,st):
    from statistics import mean,variance
    n,m = len(a),len(b)
    gap = mean(a)-mean(b)
    x,y = variance(a),variance(b)
    common = ((n-1)*x+(m-1)*y)/(n+m-2)
    same = style=="pooled"
    se = math.sqrt(common*(1/n+1/m) if same else x/n+y/m)
    df = n+m-2 if same else se**4/((x/n)**2/(n-1)+(y/m)**2/(m-1))
    half = st.t.isf(.025,df)*se
    score,p = gap/se,2*st.t.cdf(-abs(gap/se),df)
    if style=="rank":
        reverse = st.mannwhitneyu(b,a,alternative="two-sided",method="asymptotic")
        score,p = n*m-reverse.statistic,reverse.pvalue
    d = gap/math.sqrt(common)
    return dict(score=float(score),probability=float(p),gap=gap,half_span=float(half),interval=[gap-half,gap+half],
                cohen_d=d,hedges_g=d*(1-3/(4*(n+m)-9)))


def review_ols(rows,st):
    from statistics import mean
    n = len(rows)
    x,y = [a[2] for a in rows.values()],[a[1] for a in rows.values()]
    center = mean(x)
    scale = sum((t-center)**2 for t in x)
    slope = sum((t-center)*(v-mean(y)) for t,v in zip(x,y))/scale
    offset = mean(y)-slope*center
    residual = {k:v-offset-slope*t for k,(_,v,t) in rows.items()}
    lev = {k:1/n+(t-center)**2/scale for k,(_,v,t) in rows.items()}
    se = math.sqrt(sum(r*r for r in residual.values())/(n-2)/scale)
    half = st.t.isf(.025,n-2)*se
    return dict(intercept=offset,score=slope/se,probability=float(2*st.t.cdf(-abs(slope/se),n-2)),
                gap=slope,half_span=float(half),interval=[slope-half,slope+half]),residual,lev


def independent_estimate(code,rows,levels,flight):
    from statistics import mean,stdev,variance
    from itertools import combinations
    st = sky.science()
    x = [row[2] for row in rows.values()]
    y = [row[1] for row in rows.values()]
    n = len(rows)
    groups = [[r[1] for r in rows.values() if r[0]==name] for name in levels]
    style = code.split("_")[-1]
    if code.startswith("crosswind_"):
        return review_pair(*groups,style,st)
    if code.startswith("sector_"):
        k = len(groups)
        if style=="rank":
            score,p = st.kruskal(*reversed(groups))
        elif style=="pooled":
            between = sum(len(g)*(mean(g)-mean(y))**2 for g in groups)
            within = sum((len(g)-1)*variance(g) for g in groups)
            score = between*(n-k)/(within*(k-1))
            p = st.f.sf(score,k-1,n-k)
        else:
            weights = [len(g)/variance(g) for g in groups]
            shares = [v/sum(weights) for v in weights]
            weighted = sum(mean(g)*w for g,w in zip(groups,shares))
            spread = sum(w*(mean(g)-weighted)**2 for g,w in zip(groups,weights))/(k-1)
            df = (k*k-1)/(3*sum((1-w)**2/(len(g)-1) for w,g in zip(shares,groups)))
            score = spread/(1+2*(k-2)/(3*df))
            p = st.f.sf(score,k-1,df)
        pairs = [dict(sectors=[levels[i],levels[j]],**review_pair(groups[i],groups[j],style,st))
                 for i,j in combinations(range(k),2)]
        order = sorted(pairs,key=lambda b:b["probability"])
        scaled = [r["probability"]*(len(pairs)-j) for j,r in enumerate(order)]
        for j,r in enumerate(order):
            r["holm"] = min(1,max(scaled[:j+1]))
        return dict(score=float(score),probability=float(p),sector_pairs=pairs)
    if code in sky.PAIRED:
        differences = [v-u for v,u in zip(x,y)]
        gap = mean(differences)
        se = stdev(differences)/math.sqrt(n)
        half = st.t.isf(.025,n-1)*se
        score,p = (st.ttest_1samp(differences,0) if code=="twin_t"
                   else st.wilcoxon([-d for d in differences],alternative="two-sided"))
        return dict(score=float(score),probability=float(p),gap=gap,half_span=float(half),
                    interval=[gap-half,gap+half])
    if code=="windline_ols":
        main,residual,lev = review_ols(rows,st)
        flagged = [k for k,h in lev.items() if h>4/n]
        refit = {k:v for k,v in rows.items() if k not in flagged}
        second = None
        if flagged:
            if len(refit)<3 or any(len({r[j] for r in refit.values()})<2 for j in (1,2)):
                second = {"hold_reason":"回归需至少三个完整键和非恒定变量"}
            elif st.linregress([r[2] for r in refit.values()],[r[1] for r in refit.values()]).stderr<=0:
                second = {"hold_reason":"回归完全拟合，误差不可估"}
            else:
                second = review_ols(refit,st)[0]
        return dict(main,residuals=residual,leverage=lev,high_leverage=flagged,
                    refit_members=list(refit),wind_refit=second)
    if code in sky.CONTINUOUS:
        score,p = (st.pearsonr if code=="coflow_pearson" else st.spearmanr)(y,x)
        return dict(score=float(score),probability=float(p))
    event = float(flight.get("event_mark",1))
    a,c = [sum(v==event for v in g) for g in groups]
    b,d = len(groups[0])-a,len(groups[1])-c
    odds = a*d/(b*c) if b*c else None
    score = (a*d-b*c)**2*n/((a+b)*(c+d)*(a+c)*(b+d))
    if code=="occurrence_chi":
        require(min(a+b,c+d)*min(a+c,b+d)>=5*n,"稀疏表不得报告卡方")
        p = st.chi2.sf(score,1)
    else:
        score,p = odds,st.fisher_exact([[d,c],[b,a]],alternative="two-sided")[1]
    return dict(cells=[[a,b],[c,d]],score=score,probability=float(p),odds_ratio=odds,
                risk_difference=a/(a+b)-c/(c+d),event=event)


def verify_profiles(inbox,out,plan,expected,excluded,names,packet):
    """Reconstruct estimates and chart members without trusting digests or saved p-values."""
    flights = list(sky.flight_plan(plan))
    if not flights:
        return []
    blocks = load(out/names["sounding_archive"])
    require(len(blocks)==len(flights) and packet.get("soundings")==blocks,"推断附件与回执")
    for (tag,code,flight),entry in zip(flights,blocks):
        rows,lost,margins,levels = sky.bind_airmass(inbox,plan,expected,excluded,flight,read_layer)
        require(set(rows).isdisjoint(lost) and set(rows)<=expected.keys(),"推断纳入键")
        require(list(entry["station_readings"])==list(rows) and entry["profile_n"]==len(rows),"推断分母")
        estimates = entry["wind_estimate"]
        if "hold_reason" in estimates:
            try:
                sky.wind_fit(code,rows,levels,flight)
            except ValueError as exc:
                require(estimates=={"hold_reason":str(exc)},"停估理由")
            else:
                raise ValueError("推断可估，拒绝无故跳过")
        else:
            close(estimates,independent_estimate(code,rows,levels,flight),tag)
        canonical = dict(sounding_id=tag,wind_test=code,station_readings=rows,left_at_station=lost,
                         airmass_order=levels,profile_n=len(rows),chart=names["trace_"+tag],
                         wind_estimate=estimates,**margins)
        require(entry==canonical,"推断来源、边缘均值或测量值")
        svg = (out/entry["chart"]).read_bytes()
        markers = ET.fromstring(svg).findall("{*}circle")
        require([node.get("data-station") for node in markers]==list(rows),"推断图的观测键与实际纳入成员不同")
        require(svg==sky.sounding_chart(canonical,plan["metric"],plan["unit"]),"推断图坐标或标记")
    with (out/names["station_passage"]).open(encoding="utf-8",newline="") as f:
        require(list(csv.reader(f))==list(sky.passages(blocks)),"逐项推断成员与排除理由")
    return blocks


def verify_metrics(out,names,case,plan,keys,stats,expected,sources,excluded,flights,packet,strict):
    values = {}
    if "stats" in names:
        outside = {key for row in stats for key in row["outside"]}
        raw = {key:Fraction(value) for key,(_,value) in expected.items()}
        screened = [v for key,v in raw.items() if key not in outside]
        values = report_values(case,plan,keys,stats,sources,excluded,
                               moments(list(raw.values())) if raw else {"n":0},
                               moments(screened) if screened else {"n":0},flights)
        require(load(out/names["stats"]) == values and packet.get("metrics")==values,"原表复算指标")
        if strict:
            check_report_trace(out/names["report"],out/names["stats"])
    return values


def check_science(recipe,inbox,out):
    """Substantive source replay only. This function deliberately never consults file hashes."""
    plan,case = load(recipe),load(inbox/"case.json")
    strict,keys = report_policy(case,inbox)
    packet = load(out/"result.json")
    names = output_names(case,out,strict,bool(packet.get("png")))
    sky.flight_names(plan,names)
    expected,excluded,sources,_,_ = replay(inbox,plan)
    stats = reconstruct(expected)
    require(packet["comparisons"]==stats,"主指标和分母")
    flights = verify_profiles(inbox,out,plan,expected,excluded,names,packet)
    verify_metrics(out,names,case,plan,keys,stats,expected,sources,excluded,flights,packet,strict)
    return True


def reconcile(recipe, inbox, out, pending=False):
    case, plan = load(inbox / "case.json"), load(recipe)
    if not pending:
        out = review_root(recipe, inbox, out)
    strict, keys = report_policy(case,inbox)
    packet = load(out / "result.json")
    names = output_names(case,out,strict,bool(packet.get("png")))
    sky.flight_names(plan,names)
    expected, excluded, sources, flow, mirrors = replay(inbox, plan)
    book = dict(excluded)
    if names["report"]!="tracks.md":
        book["rows"] = [{"layer":i,"row":n,"id":key,"reasons":reasons}
                        for i,n,key,reasons in flow if not set(reasons).intersection({"linked","sample"})]
    require(load(out / names["exclusions"]) == book, "未联接、重复、缺键与质控排除项")
    counts = defaultdict(lambda:[0]*len(sources))
    for layer,_,key,_ in flow:
        if key:
            counts[key][layer-1] += 1
    common = {k:v for k,v in counts.items() if min(v)>0}
    raw_join = sum(math.prod(v) for v in common.values())
    audit = dict(primary_rows=sources[0]["count"],primary_keys=sources[0]["keys"],
                 matched_keys=len(common), raw_join_rows=raw_join, excess_rows=raw_join-len(common),
                 many_to_many=sorted(k for k,v in common.items() if len(v)-v.count(1)>=2),
                 eligible_keys=len(expected),unique_members=True)
    require(packet.get("station_census")==audit and expected.keys()<=common.keys(),"联表基数或多对多膨胀")
    with (out / names["ledger"]).open(encoding="utf-8", newline="") as f:
        require(list(csv.reader(f)) == [["layer","row","id","disposition"]] +
                [[str(i), str(n), k, "|".join(reason)] for i,n,k,reason in flow], "逐行去向台账")
    with (out / names["members"]).open(encoding="utf-8", newline="") as f:
        require(list(csv.reader(f)) == [["id", "stratum", "reading"]] +
                [[k, g, str(x)] for k, (g, x) in expected.items()], "成员和测量值")
    stats = reconstruct(expected)
    for name,raw in quality_tables(inbox,plan,stats,flow):
        require((out/names[name]).read_bytes()==raw,"质量台账 "+name)
    for svg,png in sky.plot_pairs(names):
        sky.check_png(out/png,digest(out/svg))
    checked_report((out/names["report"]).read_text("utf-8"))
    flights = verify_profiles(inbox,out,plan,expected,excluded,names,packet)
    values = verify_metrics(out,names,case,plan,keys,stats,expected,sources,excluded,flights,packet,strict)
    rendering = check_render(out / names.get("domain_figure",names["figure"]), stats)
    folder, sources_sha = stamp_run(recipe, inbox, out, plan)
    members = [[k, g, str(x)] for k, (g, x) in expected.items()]
    outputs = {n: digest(out / n) for n in names.values()}
    seal = None
    for i, content in enumerate([sources_sha, sources, [members, excluded, flow, mirrors], stats, outputs], 1):
        seal = milestone(folder, i, seal, content, check=True)
    payload = dict(comparisons=stats, lineage=sources, protocol=digest(recipe), metric=plan["metric"],
                   unit=plan["unit"], report=names["report"], figure=names["figure"], ledger=names["ledger"],
                   exclusions=names["exclusions"], readings=names["members"], row_flow=flow,
                   mirrors=mirrors, station_census=audit, reflight=names["reflight"], run_seal=seal, rendering=rendering)
    if "png" in names:
        payload["png"] = names["png"]
    if flights:
        payload.update(soundings=flights,sounding_archive=names["sounding_archive"],
                       domain_figure=names["domain_figure"],station_passage=names["station_passage"])
    if values:
        payload.update(stats=names["stats"],metrics=values)
        payload.update({k:values[k] for k in contract(case)[0] & values.keys() if k not in payload})
    wanted = envelope(case, plan, payload, out, disposition(payload))
    if pending:
        wanted.update(status="partial", uncertainty=wanted["uncertainty"] + ["等待复算"])
    else:
        scientific_record(case,out,packet,wanted)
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
        require(report==research_report(plan,stats,audit,sources,mirrors,excluded,flights),"队列和报告数字")
    svg = ET.parse(out / names.get("domain_figure",names["figure"])).getroot()
    extent = max(map(abs, means), default=0) or 1
    require(svg.tag == "{http://www.w3.org/2000/svg}svg", "SVG 命名空间")
    require([node.text for node in svg.findall(".//{*}text")] ==
            [title, f"总体口径，分组均值，横向范围 ±{extent}，中线为零", *labels], "图中文字")
    dots = svg.findall(".//{*}circle")
    require(len(dots) == len(means), "图中点数")
    for i, (dot, mean) in enumerate(zip(dots, means)):
        require(abs(float(dot.get("cx")) - (160 + (mean/extent)*140)) < .000051
                and float(dot.get("cy")) == 80 + i*34, "点坐标")
    return packet["status"] == "completed"


def verify(recipe,inbox,out):
    if __package__:
        from .flight_io import verify_delivery, verify_status, workdir
    else:
        from flight_io import verify_delivery, verify_status, workdir
    reconcile(recipe,inbox,out)
    case = load(inbox/"case.json")
    receipt = verify_delivery(case,inbox,out,workdir(recipe,inbox,out))
    return verify_status(case,receipt)


if __name__ == "__main__":
    sys.exit(run_cli(verify, **vars(arguments())))
