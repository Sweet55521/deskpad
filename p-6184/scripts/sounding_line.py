import sys; sys.dont_write_bytecode = True
import csv, itertools, json, math, re, statistics
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET

ISOBARS = {
    "crosswind_welch":"Welch t","crosswind_pooled":"等方差 t","crosswind_rank":"Mann–Whitney U",
    "sector_welch":"Welch 方差分析","sector_pooled":"单因素方差分析","sector_rank":"Kruskal–Wallis",
    "twin_t":"配对 t","twin_signed":"Wilcoxon 符号秩","coflow_pearson":"Pearson 相关",
    "coflow_spearman":"Spearman 相关","windline_ols":"OLS 直线回归",
    "occurrence_fisher":"Fisher 精确检验","occurrence_chi":"Pearson 卡方检验"}
PAIRED = {"twin_t","twin_signed"}
CONTINUOUS = {"coflow_pearson","coflow_spearman","windline_ols"}


def science():
    try:
        from scipy import stats
    except ImportError as exc:
        raise ValueError("预设推断需要 SciPy，请运行 python3 -B -m pip install scipy") from exc
    return stats


def flight_plan(plan):
    flights = plan.get("soundings",[])
    if not isinstance(flights,list):
        raise ValueError("soundings 应为按研究问题预设的数组")
    seen = set()
    for i,flight in enumerate(flights,1):
        code = flight.get("wind_test")
        tag = flight.get("sounding_id",f"profile-{i}")
        if code not in ISOBARS or not re.fullmatch("[A-Za-z0-9_-]{1,48}",tag) or tag.lower() in seen:
            raise ValueError("检查 wind_test 与唯一 sounding_id")
        if code in PAIRED | CONTINUOUS and not flight.get("airmatch"):
            raise ValueError("配对或关联需指定 airmatch 的第二测量来源")
        seen.add(tag.lower())
        yield tag,code,flight


def key_columns(spec):
    """主键只接受非空列名或有序的非空列名列表。"""
    key = spec.get("key",spec.get("composite_key"))
    if isinstance(key,str):
        key = [key]
    if (not isinstance(key,list) or not key or not all(isinstance(k,str) and k.strip() for k in key)
            or len(set(key))!=len(key)):
        raise ValueError('主键须为列名或不重复的有序列名，如 key: ["site_id","visit_date"]')
    return key


def composite_key(row, columns):
    """保持单列原串。复合键编码为可逆 JSON 数组，任一分量为空时不得联接。"""
    if isinstance(columns,str):
        return row[columns]
    values = [row[k] for k in columns]
    if not all(values):
        return ""
    return values[0] if len(values)==1 else json.dumps(values,ensure_ascii=False,separators=(",",":"))


def layers_for(plan):
    layers = []
    for spec in plan["layers"]:
        if "key" not in spec and "composite_key" not in spec:
            spec = dict(spec,key=plan.get("key",plan.get("composite_key")))
        if layers and len(key_columns(spec))!=len(key_columns(layers[0])):
            raise ValueError("各层主键列数必须一致，按相同语义顺序排列")
        layers.append(spec)
    return layers


def companion(plan,flight):
    spec = flight["airmatch"]
    primary = layers_for(plan)[0]
    if isinstance(spec,str):
        return dict(primary,read=spec)
    if "key" not in spec and "composite_key" not in spec:
        spec = dict(spec,key=key_columns(primary))
    if len(key_columns(spec))!=len(key_columns(primary)):
        raise ValueError("复测与首测主键列数必须一致")
    return spec


def match_values(rows, spec, plan):
    """Index one independent channel by physical observation key, never by row number."""
    valid,failed,seen = {},{},{}
    missing = {str(x).strip() for x in spec.get("missing",plan.get("missing",[]))}
    markers = set()
    for v in missing:
        try:
            d = Decimal(v)
            if d.is_finite():
                markers.add(d)
        except InvalidOperation:
            pass
    columns = key_columns(spec)
    for row in rows:
        key = composite_key(row,columns)
        if not key:
            continue
        raw = row[spec["read"]]
        if seen.setdefault(key,row)!=row:
            failed[key] = "复测键冲突"
        elif any(row[k] not in v for k,v in spec.get("qc",{}).items()):
            failed[key] = "复测质控未通过"
        else:
            try:
                value = Decimal(raw)
                if raw in missing or not value.is_finite() or value in markers or not math.isfinite(float(value)):
                    raise ValueError
                if "bounds" in spec and not Decimal(str(spec["bounds"][0]))<=value<=Decimal(str(spec["bounds"][1])):
                    raise ValueError
                valid[key] = float(value)
            except (ValueError,InvalidOperation):
                failed[key] = "复测缺测、无效或越界"
    return {k:v for k,v in valid.items() if k not in failed},failed


def bind_airmass(inbox,plan,kept,removed,flight,read_layer):
    code = flight["wind_test"]
    lost = {k:"|".join(r) for k,r in removed["rejected"].items()}
    extra = {}
    if code in PAIRED | CONTINUOUS:
        spec = companion(plan,flight)
        raw,_ = read_layer(inbox,spec)
        extra,failed = match_values(raw,spec,plan)
        for k in extra.keys() | failed.keys():
            if k not in kept:
                lost.setdefault(k,"无合格主测量")
        for k in kept.keys()-extra.keys():
            lost[k] = failed.get(k,"缺复测键")
    levels = [str(x) for x in flight.get("airmass_order",[])]
    if levels and len(levels)!=len(set(levels)):
        raise ValueError("airmass_order 分组重复")
    if levels and code in PAIRED | CONTINUOUS:
        raise ValueError("配对与连续分析使用本次合格键全集，不接受分组顺序筛选")
    for k,(group,_) in kept.items():
        if levels and group not in levels:
            lost[k] = "未进入预设气团组"
    obs = {k:[group,float(y),extra.get(k)] for k,(group,y) in kept.items() if k not in lost}
    margins = {}
    if code in PAIRED and kept and extra:
        margins = dict(first_n=len(kept),return_n=len(extra),
                       margin_gap=statistics.fmean(extra.values())-statistics.fmean(float(y) for _,y in kept.values()))
    return obs,dict(sorted(lost.items())),margins,levels or sorted({r[0] for r in obs.values()})


def interval(gap,se,df,st):
    half = float(st.t.ppf(.975,df)*se)
    return dict(gap=float(gap),half_span=half,interval=[float(gap-half),float(gap+half)])


def two_groups(u,v,flavor,st):
    a,b = len(u),len(v)
    gap = statistics.fmean(u)-statistics.fmean(v)
    var1,var2 = statistics.variance(u),statistics.variance(v)
    df = a+b-2
    pool = ((a-1)*var1+(b-1)*var2)/df
    if pool<=0:
        raise ValueError("组内无变异，标准化效应不可估")
    if flavor=="pooled":
        se = math.sqrt(pool*(1/a+1/b))
    else:
        x,y = var1/a,var2/b
        df = (x+y)**2/(x*x/(a-1)+y*y/(b-1))
        se = math.sqrt(x+y)
    if flavor=="rank":
        score,p = st.mannwhitneyu(u,v,alternative="two-sided",method="asymptotic")
    else:
        score,p = st.ttest_ind(u,v,equal_var=flavor=="pooled")
    d = gap/math.sqrt(pool)
    return dict(score=float(score),probability=float(p),cohen_d=d,hedges_g=d*(1-3/(4*(a+b-2)-1)),
                **interval(gap,se,df,st))


def sectors(groups, flavor, st):
    values = list(groups.values())
    k = len(values)
    if k<3 or any(len(x)<2 or statistics.variance(x)<=0 for x in values):
        raise ValueError("多组推断至少三组，每组至少两条且须有变异")
    if flavor=="rank":
        score,p = st.kruskal(*values)
    elif flavor=="pooled":
        score,p = st.f_oneway(*values)
    else:
        weights = [len(v)/statistics.variance(v) for v in values]
        means = [statistics.fmean(v) for v in values]
        total = sum(weights)
        center = sum(w*x for w,x in zip(weights,means))/total
        adjustment = sum((1-w/total)**2/(len(v)-1) for w,v in zip(weights,values))/(k*k-1)
        score = sum(w*(x-center)**2 for w,x in zip(weights,means))/(k-1)/(1+2*(k-2)*adjustment)
        p = st.f.sf(score,k-1,1/(3*adjustment))
    pairs = [dict(sectors=[a,b],**two_groups(groups[a],groups[b],flavor,st))
             for a,b in itertools.combinations(groups,2)]
    last = 0
    for i,entry in enumerate(sorted(pairs,key=lambda r:r["probability"])):
        last = min(1,max(last,(len(pairs)-i)*entry["probability"]))
        entry["holm"] = last
    return dict(score=float(score),probability=float(p),sector_pairs=pairs)


def linear_fit(rows,st):
    x = [r[2] for r in rows.values()]
    y = [r[1] for r in rows.values()]
    if len(rows)<3 or len(set(x))<2 or len(set(y))<2:
        raise ValueError("回归需至少三个完整键和非恒定变量")
    fit = st.linregress(x,y)
    if fit.stderr<=0:
        raise ValueError("回归完全拟合，误差不可估")
    return dict(intercept=float(fit.intercept),score=float(fit.slope/fit.stderr),probability=float(fit.pvalue),
                **interval(float(fit.slope),float(fit.stderr),len(rows)-2,st))


def wind_fit(code,obs,levels,flight):
    st = science()
    groups = {level:[r[1] for r in obs.values() if r[0]==level] for level in levels}
    n = len(obs)
    y = [r[1] for r in obs.values()]
    x = [r[2] for r in obs.values()]
    if code.startswith("crosswind_"):
        if len(groups)!=2 or min(map(len,groups.values()))<2:
            raise ValueError("独立比较需恰好两组，每组至少两个观测")
        return two_groups(*groups.values(),code.split("_")[1],st)
    if code.startswith("sector_"):
        return sectors(groups,code.split("_")[1],st)
    if code in PAIRED:
        diff = [a-b for a,b in zip(x,y)]
        if n<2 or len(set(diff))<2:
            raise ValueError("完整配对不足或差值恒定")
        score,p = st.ttest_rel(x,y) if code=="twin_t" else st.wilcoxon(diff,alternative="two-sided")
        return dict(score=float(score),probability=float(p),
                    **interval(statistics.fmean(diff),statistics.stdev(diff)/math.sqrt(n),n-1,st))
    if code in CONTINUOUS:
        if n<3 or len(set(x))<2 or len(set(y))<2:
            raise ValueError("完整键不足或变量恒定")
        if code!="windline_ols":
            score,p = (st.pearsonr if code=="coflow_pearson" else st.spearmanr)(x,y)
            return dict(score=float(score),probability=float(p))
        fit = linear_fit(obs,st)
        mean = statistics.fmean(x)
        ss = sum((v-mean)**2 for v in x)
        leverage = {k:1/n+(v[2]-mean)**2/ss for k,v in obs.items()}
        residuals = {k:v[1]-fit["intercept"]-fit["gap"]*v[2] for k,v in obs.items()}
        selected = [k for k,h in leverage.items() if h>4/n]
        refit = {k:v for k,v in obs.items() if k not in selected}
        try:
            sensitivity = linear_fit(refit,st) if selected else None
        except ValueError as exc:
            sensitivity = {"hold_reason":str(exc)}
        return dict(fit,leverage=leverage,residuals=residuals,high_leverage=selected,wind_refit=sensitivity,
                    refit_members=list(refit))
    if len(groups)!=2 or not all(groups.values()) or len(set(y))!=2:
        raise ValueError("列联分析须有两个非空组和两种事件，空边际停估")
    event = float(flight.get("event_mark",1))
    if event not in y:
        raise ValueError("预设事件在样本中不存在")
    table = [[v.count(event),len(v)-v.count(event)] for v in groups.values()]
    (a,b),(c,d) = table
    chi,p,_,exp = st.chi2_contingency(table,correction=False)
    if code=="occurrence_chi" and exp.min()<5:
        raise ValueError("稀疏列联表停用卡方近似，请预设 Fisher 精确检验")
    if code=="occurrence_fisher":
        _,p = st.fisher_exact(table,alternative="two-sided")
    odds = a*d/(b*c) if b*c else None
    return dict(cells=table,score=odds if code=="occurrence_fisher" else float(chi),
                probability=float(p),odds_ratio=odds,risk_difference=a/(a+b)-c/(c+d),event=event)


def sounding_chart(block,metric,unit):
    code,rows = block["wind_test"],block["station_readings"]
    groups = block["airmass_order"]
    xy = []
    for key,(zone,y,x) in rows.items():
        if code in PAIRED:
            xy.append((key,y,x))
        elif code in CONTINUOUS:
            xy.append((key,x,y))
        else:
            xy.append((key,float(groups.index(zone)),y))
    caption = f'{ISOBARS[code]} · 实际纳入 {len(rows)} 个观测键 · {metric} ({unit})'
    if code in PAIRED:
        legend = "横轴为首测，纵轴为复测。每点代表同一键的完整配对。"
    elif code in CONTINUOUS:
        legend = "横轴为配对自变量，纵轴为主测量。每点代表一个完整观测键。"
    else:
        legend = "横轴从左至右为 "+"、".join(groups)+"。纵轴为主测量，重合点按键保留。"
    width = max(720,100+18*max(len(caption),len(legend)),len(groups)*150)
    root = ET.Element("svg",xmlns="http://www.w3.org/2000/svg",width=str(width),height="390",
                      viewBox=f"0 0 {width} 390",**{"font-size":"15","data-sounding":block["sounding_id"]})
    ET.SubElement(root,"text",x="20",y="25").text = caption
    ET.SubElement(root,"text",x="20",y="51").text = legend
    ET.SubElement(root,"path",d=f"M90 75 V335 H{width-35}",stroke="#444",fill="none")
    if xy:
        _,xs,ys = zip(*xy)
        lo,hi = min(ys),max(ys)
        west,east = min(xs),max(xs)
        for label,y in ((lo,"320"),(hi,"93")):
            ET.SubElement(root,"text",x="83",y=y,**{"text-anchor":"end"}).text = f"{label:.4g}"
        if code in PAIRED | CONTINUOUS:
            for v,x in ((west,110),(east,width-55)):
                ET.SubElement(root,"text",x=str(x),y="360",**{"text-anchor":"middle"}).text = f"{v:.5g}"
        for key,x,y in xy:
            cx = 110+(width-165)*((x-west)/(east-west) if east!=west else .5)
            cy = 316-227*((y-lo)/(hi-lo) if hi!=lo else .5)
            marker = ET.SubElement(root,"circle",cx=f"{cx:.5f}",cy=f"{cy:.5f}",r="5",
                                   fill="#0072B2",**{"data-station":key,"fill-opacity":"0.75"})
            ET.SubElement(marker,"title").text = f"{key} · {rows[key][0]} · {x:g}, {y:g}"
    return ET.tostring(root,encoding="utf-8")


def flight_names(plan,files):
    flights = list(flight_plan(plan))
    if flights:
        files.update(sounding_archive="airmass_soundings.json",station_passage="station_passage.csv",
                     domain_figure="network_climatology.svg")
    for i,(tag,_,_) in enumerate(flights):
        files["trace_"+tag] = files["figure"] if i==0 else "sounding_"+tag+".svg"
    if "png" in files:
        for key,svg in list(files.items()):
            if (key=="domain_figure" or key.startswith("trace_")) and svg!=files["figure"]:
                files["png_"+key] = str(Path(svg).with_suffix(".png"))
    if len(set(files.values()))!=len(files)-int(bool(flights)):
        raise ValueError("推断图或分析账本文件名发生冲突")


def can_rasterize():
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
    except (ImportError,OSError):
        return False
    return True


def plot_pairs(names):
    for key,name in names.items():
        if key=="png" or key.startswith("png_"):
            yield names["figure" if key=="png" else key[4:]],name


def write_png(svg,dest,digest):
    """按本包可编辑 SVG 的同一组坐标投影，保留点位与页面比例。"""
    try:
        from matplotlib.figure import Figure
        from matplotlib import font_manager
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.patches import Circle
    except ImportError as exc:
        raise ValueError("输出 PNG 需要 Matplotlib") from exc
    root = ET.parse(svg).getroot()
    w,h = (int(root.get(k)) for k in ("width","height"))
    ratio = min(7/w,16/h)
    fig = Figure(figsize=(w*ratio,h*ratio),dpi=300)
    canvas = FigureCanvasAgg(fig)
    axes = fig.add_axes([0,0,1,1],xlim=(0,w),ylim=(h,0))
    axes.set_axis_off()
    fonts = {f.name for f in font_manager.fontManager.ttflist}
    family = next((s for s in ("Noto Sans CJK SC","Microsoft YaHei","SimHei","Source Han Sans SC","WenQuanYi Zen Hei")
                   if s in fonts),"DejaVu Sans")
    size = float(root.get("font-size"))*ratio*72
    for node in root:
        kind = node.tag.split("}")[-1]
        if kind=="text":
            align = {"middle":"center","end":"right"}.get(node.get("text-anchor"),"left")
            axes.text(float(node.get("x")),float(node.get("y")),node.text,fontfamily=family,
                      fontsize=size,ha=align,va="baseline",parse_math=False)
        elif kind=="circle":
            axes.add_patch(Circle((float(node.get("cx")),float(node.get("cy"))),float(node.get("r")),
                                  facecolor=node.get("fill"),alpha=float(node.get("fill-opacity","1")),lw=0))
        elif kind=="path":
            # 仅两类受控路径，分别是总体图的竖直零线与推断图的折线坐标轴。
            d = node.get("d")
            x,y,z,*edge = map(float,re.findall(r"[\d.]+",d))
            bottom = y+z if "v" in d else z
            axes.plot([x,x,*edge],[y,bottom,*([bottom] if edge else [])],color=node.get("stroke"),lw=.65)
    canvas.print_png(dest,metadata={"SVG-SHA256":digest})
    fig.clear()


def check_png(path,digest):
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError("检查 PNG 需要 Pillow") from exc
    with Image.open(path) as page:
        if (page.format!="PNG" or page.info.get("SVG-SHA256")!=digest or
                tuple(round(n) for n in page.info.get("dpi",()))!=(300,300) or
                page.convert("L").getextrema()[0]>=245):
            raise ValueError("PNG 为空白、来源不一致或未达到 300 DPI")


def passages(blocks):
    yield ["sounding_id","station_key","airmass","reading","airmatch","passage"]
    for block in blocks:
        tag = block["sounding_id"]
        for key,(group,reading,x) in block["station_readings"].items():
            yield [tag,key,group,str(reading),"" if x is None else str(x),"纳入"]
        for key,reason in block["left_at_station"].items():
            yield [tag,key,"","","",reason]


def run_soundings(inbox,out,plan,kept,removed,names,read_layer,save):
    blocks = []
    for tag,code,flight in flight_plan(plan):
        obs,lost,margins,levels = bind_airmass(inbox,plan,kept,removed,flight,read_layer)
        block = dict(sounding_id=tag,wind_test=code,station_readings=obs,left_at_station=lost,
                     airmass_order=levels,profile_n=len(obs),chart=names["trace_"+tag],**margins)
        try:
            block["wind_estimate"] = wind_fit(code,obs,levels,flight)
        except ValueError as exc:
            block["wind_estimate"] = {"hold_reason":str(exc)}
        (out/block["chart"]).write_bytes(sounding_chart(block,plan["metric"],plan["unit"]))
        blocks.append(block)
    if blocks:
        save(out/names["sounding_archive"],blocks)
        with (out/names["station_passage"]).open("w",encoding="utf-8",newline="") as stream:
            csv.writer(stream,lineterminator="\n").writerows(passages(blocks))
    return blocks


def findings(blocks,unit):
    def show(number):
        return "不可估" if number is None else f"{number:.6g}"
    messages = []
    for block in blocks:
        code,fit = block["wind_test"],block["wind_estimate"]
        header = f'{block["sounding_id"]} 的{ISOBARS[code]}纳入 {block["profile_n"]} 个观测键'
        if "hold_reason" in fit:
            messages.append(header+"，停止估计。"+fit["hold_reason"]+"。")
            continue
        details = ""
        if "interval" in fit:
            low,high = fit["interval"]
            if code in PAIRED:
                what = "完整配对均值差（复测减首测）"
            elif code=="windline_ols":
                what = "回归斜率"
            else:
                what = "减".join(block["airmass_order"])+"的均值差"
            scale = f"{unit}/自变量单位" if code=="windline_ols" else unit
            details = f'，{what}为 {show(fit["gap"])} {scale}，95% 区间为 {show(low)} 至 {show(high)} {scale}'
        if code in PAIRED:
            details += (f'。首测与复测分别有 {block["first_n"]} 和 {block["return_n"]} 个合格键，'
                        f'两时点边缘均值差为 {show(block["margin_gap"])} {unit}')
        if "cohen_d" in fit:
            details += f'，Cohen d 为 {show(fit["cohen_d"])}，Hedges g 为 {show(fit["hedges_g"])}'
        if code=="windline_ols":
            details += f'。高杠杆观测有 {len(fit["high_leverage"])} 个'
            if fit["wind_refit"]:
                details += f'，剔除后斜率为 {show(fit["wind_refit"].get("gap"))}'
        if "risk_difference" in fit:
            details += f'，比值比为 {show(fit["odds_ratio"])}，风险差为 {show(fit["risk_difference"])}'
        message = (f'{header}，统计量为 {show(fit["score"])}，p = {show(fit["probability"])}'
                   f'{details}。')
        if code in ("twin_signed","crosswind_rank","sector_rank"):
            message += "秩检验针对分布或配对差的秩，均值差区间另按 t 分布估计。"
        messages.append(message)
        if "sector_pairs" in fit:
            table = ["|先组减后组|均值差|95% 区间|Hedges g|原始 p|Holm p|","|---|---:|---|---:|---:|---:|"]
            for item in fit["sector_pairs"]:
                pair = " − ".join(item["sectors"]).replace("|",r"\|")
                ci = " 至 ".join(map(show,item["interval"]))
                table.append(f'|{pair}|{show(item["gap"])}|{ci}|{show(item["hedges_g"])}|'
                             f'{show(item["probability"])}|{show(item["holm"])}|')
            messages.append("\n".join(table))
    return "\n\n".join(messages)


def wind_warnings(blocks):
    return [b["sounding_id"]+"："+b["wind_estimate"]["hold_reason"] for b in blocks
            if "hold_reason" in b["wind_estimate"]]
