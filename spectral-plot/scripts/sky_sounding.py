import sys; sys.dont_write_bytecode = True
import argparse, base64, csv, datetime, io, itertools, json, math, re, statistics, warnings
from pathlib import Path
from xml.etree import ElementTree as ET
if __package__:
    from .flight_io import load_json, read_text
else:
    from flight_io import load_json, read_text

TYPES = {"名义":"nominal","有序":"ordinal","时间":"time","连续":"continuous","标识":"identifier",
         "id":"identifier","categorical":"nominal","numeric":"continuous","date":"time"}
VIEWS = {"compare":"bar","spread":"box","relation":"scatter","trend":"line","shear":"violin",
         "bins":"histogram","strata":"stacked","isotherm":"heatmap"}
EXTRA = {"shear","bins","strata","isotherm"}


def diagnosis(rows,inbox,case):
    hints = {}
    for name in ("dictionary.json","data_dictionary.json","codebook.json","dictionary.csv","字典.csv"):
        p = inbox/name
        if not p.is_file():
            continue
        if p.suffix==".csv":
            for row in csv.DictReader(io.StringIO(read_text(p))):
                hints[row.get("field") or row.get("column") or row.get("字段")] = row.get("type") or row.get("role") or row.get("类型")
        else:
            doc = load_json(p)
            hints.update(doc.get("columns",doc))
    hints.update(case.get("dictionary",{}))
    roles = {}
    for key in rows[0]:
        vals = [str(r[key]).strip() for r in rows if r[key] is not None]
        unique = set(vals)
        hint = hints.get(key)
        if isinstance(hint,dict):
            hint = hint.get("role") or hint.get("type")
        if hint:
            role = TYPES.get(hint,str(hint).lower())
            if role not in set(TYPES.values()):
                raise ValueError("未知字典类型 "+str(hint))
        elif re.search(r"(^|_)(id|code)$|编号|序号|站号",key,re.I):
            role = "identifier"
        elif re.search(r"date|time|hour|year|minute|时刻|日期|时间|年份",key,re.I) or (
                vals and all(re.fullmatch(r"\d{4}-\d\d-\d\d(?:[T ].*)?",v) for v in vals)):
            role = "time"
        elif re.search(r"grade|rank|level|等级|级别",key,re.I):
            role = "ordinal"
        elif vals and all(re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[Ee][+-]?\d+)?",v) for v in vals):
            role = "nominal" if re.search(r"(?:^|_)(?:group|zone|site|class)(?:_|$)|组|站点",key,re.I) else "continuous"
        else:
            role = "nominal"
        roles[key] = dict(role=role,observed=len(vals),distinct=len(unique),basis="字典" if hint else "推断")
    kinds = [v["role"] for v in roles.values()]
    best = ("trend" if "time" in kinds else "spread" if "nominal" in kinds or "ordinal" in kinds else
            "relation" if kinds.count("continuous")>1 else "bins")
    alternatives = {"pie":"无序类别缺少共同总体及完备分母，扇区面积不能代替观测分布",
                    "compare":"时序需要保留间隔与顺序，拒绝并列柱" if "time" in kinds else "均值柱会遮蔽组内分布",
                    "trend":"没有可靠时间方向时连线暗示虚假顺序",
                    "relation":"散点需要两列可配对的连续观测，不展示完整组分布",
                    "spread":"箱线汇总不体现时间顺序或连续变量间的斜率",
                    "shear":"核密度需要足够的组内样本，带宽影响形态",
                    "bins":"分箱会丢失组别或逐时观测关系","strata":"缺少已确认可加总且互斥的组分",
                    "isotherm":"热图需要两个有意义的网格维度及每格汇总规则"}
    alternatives.pop(best)
    return dict(columns=roles,recommendation=best,rejected=alternatives,priority="字典定义优先于自动推断")


def guide(infer,columns):
    ap = argparse.ArgumentParser(description="观测列画像与图型取舍")
    ap.add_argument("--input",type=Path,default=Path("/input"))
    ap.add_argument("--work",type=Path,default=Path("/app/work"))
    p = ap.parse_args(sys.argv[2:])
    if p.work.resolve().is_relative_to(p.input.resolve()):
        raise ValueError("画像不得写入原件")
    case = load_json(p.input/"case.json")
    plot = case.get("plot",{})
    name = plot.get("dataset") or case.get("dataset")
    if not name:
        files = [f for f in p.input.rglob("*") if f.suffix.lower() in (".csv",".tsv",".db",".sqlite",".sqlite3")
                 and not re.search("dict|字典|codebook",f.stem,re.I)]
        if len(files)!=1:
            raise ValueError("请明确 dataset")
        name = files[0].relative_to(p.input).as_posix()
    plan = dict(case,**plot)
    plan["dataset"] = name
    if Path(name).suffix.lower() not in (".csv",".tsv") and "db_table" not in plan:
        plan = infer(case,"",p.input)
    rows,_ = columns(p.input,plan)
    if not rows:
        raise ValueError("空表无法推荐图型")
    summary = diagnosis(rows,p.input,case)
    p.work.mkdir(parents=True,exist_ok=True)
    (p.work/"wind_rose.json").write_bytes((json.dumps(summary,ensure_ascii=False,indent=2, allow_nan=False)+"\n").encode())
    print(json.dumps(summary,ensure_ascii=False, allow_nan=False))
    return 0


def moment(value):
    try:
        return float(value)
    except (TypeError,ValueError):
        dt = datetime.datetime.fromisoformat(str(value).replace("Z","+00:00"))
        if dt.tzinfo:
            dt = dt.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        return (dt-datetime.datetime(1970,1,1)).total_seconds()/86400


def lab():
    try:
        import numpy as np
        from scipy import stats
    except ImportError as exc:
        raise RuntimeError("显著性和拟合区间需要 NumPy 与 SciPy") from exc
    return np,stats


def radius(v,mode):
    if len(v)<2:
        return None
    sd = statistics.stdev(v)
    if mode=="SD":
        return sd
    return sd/math.sqrt(len(v))*(float(lab()[1].t.ppf(.975,len(v)-1)) if mode=="CI95" else 1)


def comparisons(bands,cfg):
    if not cfg.get("front_test"):
        return None
    if cfg["view"] not in ("compare","spread","shear"):
        raise ValueError("显著性括号只接受独立分组图")
    names = sorted(bands)
    alpha = float(cfg.get("front_alpha",.05))
    if not 0<alpha<1:
        raise ValueError("front_alpha 必须在零与一之间")
    raw = [[p[1] for p in bands[k]] for k in names]
    report = dict(alpha=alpha,method=None,p=None,pairs=[],n=[len(v) for v in raw])
    if len(raw)<2 or min(map(len,raw))<3:
        return dict(report,reason="未运行检验，组数不足或任一组 n < 3")
    if any(len(set(v))<2 for v in raw):
        return dict(report,reason="未运行检验，组内零方差")
    np,st = lab()
    groups = [np.asarray(v,float) for v in raw]
    sw = [float(st.shapiro(v).pvalue) if len(v)<=5000 else None for v in groups]
    with np.errstate(all="ignore"):
        lev = float(st.levene(*groups,center="median").pvalue)
    lev = lev if math.isfinite(lev) else None
    normal = all(p is not None and p>=alpha for p in sw)
    equal = lev is not None and lev>=alpha
    report.update(shapiro=sw,levene=lev)
    mode = cfg["front_test"]
    pairs = list(itertools.combinations(range(len(groups)),2))
    if len(groups)==2:
        method = (("student" if equal else "welch") if normal else "mann") if mode in (True,"auto") else mode
        if method not in ("welch","student","mann"):
            raise ValueError("两组检验可用 welch、student 或 mann")
        p = float((st.mannwhitneyu(*groups,alternative="two-sided") if method=="mann" else
                   st.ttest_ind(*groups,equal_var=method=="student")).pvalue)
        title = {"welch":"Welch t","student":"Student t","mann":"Mann-Whitney U"}[method]
        adjusted = [p]
    else:
        method = ("tukey" if normal and equal else "dunn") if mode in (True,"auto") else mode
        if method=="tukey":
            title = "ANOVA + Tukey HSD"
            p = float(st.f_oneway(*groups).pvalue)
            test = st.tukey_hsd(*groups)
            adjusted = [float(test.pvalue[i,j]) for i,j in pairs]
        elif method=="dunn":
            title = "Kruskal-Wallis + Dunn (Holm)"
            p = float(st.kruskal(*groups).pvalue)
            all_values = np.concatenate(groups)
            ranks = st.rankdata(all_values)
            starts = np.cumsum([0,*map(len,groups)])
            means = [ranks[a:b].mean() for a,b in zip(starts,starts[1:])]
            variance = len(ranks)*(len(ranks)+1)/12*st.tiecorrect(ranks)
            unadjusted = [float(2*st.norm.sf(abs(means[i]-means[j])/math.sqrt(
                variance*(1/len(groups[i])+1/len(groups[j]))))) for i,j in pairs]
            adjusted,last = [0.]*len(pairs),0.
            for rank,idx in enumerate(sorted(range(len(pairs)),key=unadjusted.__getitem__)):
                last = min(1.,max(last,(len(pairs)-rank)*unadjusted[idx]))
                adjusted[idx] = last
        else:
            raise ValueError("多组检验可用 tukey 或 dunn")
    if not all(math.isfinite(x) and 0<=x<=1 for x in [p,*adjusted]):
        raise ValueError("检验概率不可估")
    for (i,j),pv in zip(pairs,adjusted):
        mark = "ns" if pv>=alpha or p>=alpha else "***" if pv<.001 else "**" if pv<.01 else "*"
        report["pairs"].append(dict(i=i,j=j,p=pv,mark=mark))
    return dict(report,method=title,p=p)


def test_caption(test):
    if not test:
        return ""
    if not test["method"]:
        return test["reason"]+"。Descriptive only. No significance test.\n"
    s = f"{test['method']}, p={test['p']:.6g}, alpha={test['alpha']:g}. "
    return s+" ".join(f"{r['i']+1} vs {r['j']+1}: p={r['p']:.6g} ({r['mark']})" for r in test["pairs"])+"\n"


def journal_size(cfg):
    width = float(cfg.get("column_inches",7.0))
    if not (3.3<=width<=3.5 or width==7):
        raise ValueError("单栏宽 3.3–3.5 in，双栏宽 7.0 in")
    count = 1+len(cfg.get("air_panels",[]))
    if count>8:
        raise ValueError("单页子图过多，请拆页")
    return width, (3.25 if width<4 else 4.3)*count


def print_stats(fig,ax,test,tag):
    if not test or not test["method"]:
        return
    low,high = ax.get_ylim()
    gap = (high-low)*.11
    shown = [r for r in test["pairs"] if r["mark"]!="ns" or len(test["pairs"])==1]
    if len(shown)>14:
        raise ValueError("显著配对过多，请按预设问题分面")
    for n,r in enumerate(shown):
        i,j = r["i"],r["j"]
        y = high+gap*(n+.2)
        ax.plot([i,i,j,j],[y,y+.2*gap,y+.2*gap,y],lw=.9,color="#222222",gid=f"{tag}front{n}")
        ax.text((i+j)/2,y+.2*gap,r["mark"],ha="center",va="bottom",fontsize=9,gid=f"{tag}star{n}")
    ax.set_ylim(low,high+gap*(len(shown)+.4))


def draw_extra(ax,kind,bands,summary,prefix,colors,patterns,cfg):
    names = list(summary)
    ticks = [f"{tag} (N={summary[tag]['n']})" for tag in names]
    if kind=="shear":
        for i,tag in enumerate(names):
            v = [p[1] for p in bands[tag]]
            if len(set(v))<2:
                raise ValueError("小提琴密度需要至少两个不同观测")
            poly = ax.violinplot(v,positions=[i],showmedians=True)["bodies"][0]
            poly.set_facecolor(colors[i%len(colors)])
            poly.set_hatch(patterns[i%len(patterns)])
            poly.set_gid(prefix+"mark"+str(i))
    elif kind=="bins":
        for i,tag in enumerate(names):
            vals = [p[1] for p in bands[tag]]
            _,_,patches = ax.hist(vals,bins=cfg.get("cloud_bins","auto"),label=ticks[i],
                                  color=colors[i%len(colors)],hatch=patterns[i%len(patterns)],
                                  edgecolor="black",alpha=.78)
            patches[0].set_gid(prefix+"mark"+str(i))
        ax.legend(frameon=False,fontsize=8)
        ax.set_ylabel("Frequency (observations)")
        ax.set_xlabel(cfg["ordinate"]+" ("+cfg["yunit"]+")")
        return
    elif kind in ("strata","isotherm"):
        xvals = cfg.get("_wind_columns",[])
        totals = [0.]*len(xvals)
        grid = []
        for i,tag in enumerate(names):
            indices = {a for a,_ in bands[tag]}
            if len(indices)!=len(bands[tag]) or len(indices)!=len(xvals):
                raise ValueError("每个网格须恰有一条观测，请先明确缺格或重复格处理")
            z = [v for _,v in sorted(bands[tag])]
            grid.append(z)
            if kind=="strata":
                if min(z)<0:
                    raise ValueError("堆叠构成量不可为负")
                bars = ax.bar(range(len(totals)),z,bottom=totals,label=ticks[i],
                              color=colors[i%len(colors)],hatch=patterns[i%len(patterns)],edgecolor="#202020")
                bars[0].set_gid(prefix+"mark"+str(i))
                totals = [x+y for x,y in zip(totals,z)]
        if kind=="isotherm":
            mesh = ax.pcolormesh(grid,cmap="cividis",edgecolors="white",linewidth=.3)
            mesh.set_gid(prefix+"temperature")
            ax.set_yticks([i+.5 for i in range(len(names))],ticks)
            ax.set_xticks([i+.5 for i in range(len(xvals))],xvals,rotation=40 if len(xvals)>8 else 0)
            ax.figure.colorbar(mesh,ax=ax,pad=.03)
        else:
            ax.legend(frameon=False,fontsize=8)
            ax.set_xticks(range(len(xvals)),xvals,rotation=45 if len(xvals)>8 else 0)
        return
    ax.set_xticks(range(len(names)),ticks,rotation=60 if len(names)>8 else 0)


def regression_band(ax,x,y,tag,color):
    np,st = lab()
    x,y = np.asarray(x,float),np.asarray(y,float)
    if len(x)<3 or np.ptp(x)==0:
        raise ValueError("回归带至少需要三个点及非恒定横坐标")
    fit = st.linregress(x,y)
    centre = fit.intercept+fit.slope*x
    residual = np.sum((y-centre)**2)/(len(x)-2)
    half = st.t.ppf(.975,len(x)-2)*np.sqrt(residual*(1/len(x)+(x-x.mean())**2/np.sum((x-x.mean())**2)))
    ax.plot(x,centre,color=color,lw=1.2,gid=tag+"fit")
    ax.fill_between(x,centre-half,centre+half,alpha=.16,color=color,gid=tag+"band")


def bind_fonts(svg,fonts):
    # PDF uses Type 42. SVG text stays editable and carries subset TrueType resources.
    try:
        from fontTools import subset
        from fontTools.ttLib import TTFont
    except ImportError as exc:
        raise RuntimeError("SVG 内嵌字体需要 fontTools") from exc
    raw = svg.read_text("utf-8")
    root = ET.fromstring(raw)
    chars = set(ord(c) for n in root.iter() if n.tag.endswith("}text") for c in "".join(n.itertext()))
    rules = []
    for name,path in fonts:
        if not chars:
            break
        with TTFont(path,fontNumber=0) as font:
            available = chars & font.getBestCmap().keys()
            if not available:
                continue
            opts = subset.Options()
            opts.drop_tables += ["FFTM","DSIG"]
            builder = subset.Subsetter(options=opts)
            builder.populate(unicodes=available)
            builder.subset(font)
            buf = io.BytesIO()
            font.save(buf)
            data = base64.b64encode(buf.getvalue()).decode()
            rules.append("@font-face{font-family:'"+name+"';src:url(data:font/ttf;base64,"+data+") format('truetype')}")
            chars.difference_update(available)
    if not rules or chars-set(map(ord," \n\t")):
        raise ValueError("字体栈未覆盖图中全部字符")
    svg.write_bytes(raw.replace("<defs>","<defs><style type=\"text/css\">"+"".join(rules)+"</style>",1).encode())


def export_record(panels):
    head = ["# 观测图版核查","","|分图|图型|分组|n|均值|纵轴单位|","|---|---|---|---:|---:|---|"]
    buf = io.StringIO(newline="")
    writer = csv.writer(buf,lineterminator="\n")
    writer.writerow(["panel","group","n","mean","half_width","unit"])
    notes = []
    for j,(spec,bands,summary,missing,err,test) in enumerate(panels):
        key = chr(65+j)
        for name,row in summary.items():
            writer.writerow([key,name,row["n"],repr(row["mean"]),row.get("radius",""),spec["yunit"]])
            head.append(f"|{key}|{VIEWS[spec['view']]}|{name.replace('|','/')}|{row['n']}|{row['mean']:.8g}|{spec['yunit']}|")
        notes += [f"分图 {key} 纳入 {sum(v['n'] for v in summary.values())} 条，缺失 {len(missing)} 条。误差定义为 {err}。",
                  test_caption(test).strip() or "该图未启用组间推断。"]
    return {"radiance_rows.csv":buf.getvalue().encode(),"sky_proof.md":("\n".join(head+["",*notes,"",
        "只在同一观测单位内比较。各组独立性与重复测量设计需回查记录，图中关联不支持因果归因。"])+"\n").encode()}


def grayscale(palette):
    tones = [round(sum(int(v[i:i+2],16)*w for i,w in ((1,.299),(3,.587),(5,.114))),3) for v in palette]
    return dict(luminance=tones,close_pairs=[[i,j] for i,j in itertools.combinations(range(len(tones)),2)
                if abs(tones[i]-tones[j])<25],fallback="纹理、点型与直接标记")
