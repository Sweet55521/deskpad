import sys; sys.dont_write_bytecode = True
import csv, hashlib, io, json, math, re
from contextlib import redirect_stdout
from importlib import metadata
from statistics import fmean, quantiles
from xml.etree import ElementTree as ET

CSV_FILES = ("raw_snapshot.csv","cleaned.csv","row_quality.csv","descriptives.csv","posthoc.csv")
EVIDENCE = (*CSV_FILES,"assumptions.json","analysis_evidence.json")
METHODS = {alias:route for route,aliases in {
    "welch": "welch_t t_test ttest ttest_ind welch_t_test",
    "student": "student_t student_t_test pooled_t",
    "rank": "mann_whitney mann_whitney_u mwu rank_sum",
    "anova": "oneway_anova one_way_anova", "kruskal": "kruskal_wallis kw",
    "paired_t": "paired_t_test ttest_rel", "wilcoxon": "wilcoxon_signed_rank signed_rank",
    "pearson": "pearson_r pearsonr", "spearman": "spearman_r spearmanr",
    "chi_square": "chi2 chisq chi_squared", "fisher": "fisher_exact",
    "ols": "linear_regression lm hc3", "describe": "summary descriptives"
}.items() for alias in aliases.split()}


def environment():
    versions = {"python":sys.version.split()[0]}
    for name in ("numpy","scipy"):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def conditions(where):
    """只接受声明式比较。名称是否存在由读取原表的入组步骤核对。"""
    if isinstance(where,dict):
        where = [dict(column=k,op="in" if isinstance(v,list) else "==",value=v) for k,v in where.items()]
    if not isinstance(where,list) or not where:
        raise ValueError("where 须为非空字典或条件列表")
    for item in where:
        if not isinstance(item,dict) or set(item)!={"column","op","value"}:
            raise ValueError("where 条件须含且仅含 column、op、value")
        column,op,value = item["column"],item["op"],item["value"]
        if not isinstance(column,str) or not column.strip() or op not in ("==","!=",">",">=","<","<=","in","not_in"):
            raise ValueError("where 列名或操作符无效")
        values = value if op in ("in","not_in") else [value]
        if not isinstance(values,list) or not values or any(
                not isinstance(v,(str,int,float)) or isinstance(v,float) and not math.isfinite(v) for v in values):
            raise ValueError("where 比较值应为标量，in / not_in 应提供非空标量列表")
    return where


def options(raw):
    cfg = dict(raw)
    for alias,name in (("method","route"),("outcome","measure"),("y","measure"),("group","factor"),
                       ("x","predictor"),("id_column","id"),("group_order","sequence"),("subject_key","subject")):
        if alias in cfg:
            cfg.setdefault(name,cfg.pop(alias))
    if isinstance(cfg.get("route"),str):
        route = cfg["route"].strip().lower()
        cfg["route"] = METHODS.get(route,route)
    if cfg.get("route")=="auto":
        cfg["route"] = "diagnose" if cfg.get("factor") else "describe"
    return cfg


def questions(plan):
    """同一原始数据快照，每问独立确定入组列和分析单位。"""
    base = options(plan)
    if "analyses" in base and "questions" in base:
        raise ValueError("analyses 和 questions 只指定一份")
    entries = base.pop("analyses",base.pop("questions",[{}]))
    if not isinstance(entries,list) or not entries:
        raise ValueError("analyses 或 questions 须为非空问题列表")
    result,seen = [],set()
    for i,entry in enumerate(entries,1):
        if not isinstance(entry,dict):
            raise ValueError(f"第 {i} 问须为 JSON 对象")
        q = dict(entry)
        tag = str(q.pop("analysis_id",q.pop("question_id",q.pop("id",q.get("name",f"q{i}")))))
        if not re.fullmatch(r"[\w-]+",tag) or tag.casefold() in seen:
            raise ValueError("问题标识应唯一且仅含字母、数字、下划线或短横线")
        seen.add(tag.casefold())
        cfg = dict(base,**options(q),analysis_id=tag)
        cfg.setdefault("route","diagnose" if cfg.get("factor") else "describe")
        cfg.setdefault("unit","未注明")
        if "where" in cfg:
            cfg["where"] = [item for part in (base,q) if "where" in part for item in conditions(part["where"])]
        for key in ("unit_column","subject","condition"):
            if key in cfg and (not isinstance(cfg[key],str) or not cfg[key].strip()):
                raise ValueError(f"{key} 应为非空列名")
        if cfg["route"] in ("paired","paired_t","wilcoxon") and ("subject" in cfg or "condition" in cfg):
            cfg.setdefault("condition",cfg.get("factor"))
            seq = cfg.get("sequence")
            if (not cfg.get("subject") or not cfg["condition"] or cfg["condition"]==cfg["subject"]
                    or not isinstance(seq,list) or len(seq)!=2 or seq[0]==seq[1]):
                raise ValueError("长表配对须指定不同的 subject、condition 列及两个不同条件的 sequence")
        if result and any(cfg.get(k)!=result[0].get(k) for k in ("dataset","db_table","missing_codes","id")):
            raise ValueError("各问须共用原表、观测键与缺测码")
        result.append(cfg)
    return result


def role(cfg,column):
    labels = cfg.get("column_roles",{})
    if not isinstance(labels,dict):
        raise ValueError("column_roles 须为列名与角色的对应表")
    if isinstance(labels.get(column),str):
        return labels[column].lower()
    return next((k.lower() for k,v in labels.items() if isinstance(v,list) and column in v),"")


def warnings(rows,cfg):
    notes = []
    for name in rows[0]:
        if name==cfg.get("id") or role(cfg,name) in ("categorical","factor","group","nominal","ordinal","id","分类","分组"):
            continue
        xs = {v for row in rows if (v:=row[name])}
        if (xs and all(re.fullmatch(r"[+-]?\d+(?:\.0+)?",v) for v in xs)
                and 2<=len({v.split(".")[0] for v in xs})<=6):
            notes.append(f"{name} 为 2–6 水平整数列，未声明分类角色。请对照字典核定分组编码或连续测量含义。")
    return notes


def csv_data(lines):
    output = io.StringIO(newline="")
    csv.writer(output,lineterminator="\n").writerows(lines)
    return output.getvalue().encode()


def packed(data):
    return (json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)+"\n").encode()


def _regression_plot(node,label,used,model):
    """由完整系数和原始入组值计算拟合值，按入组顺序绘制影响距离。"""
    beta = model["beta"]
    fitted = [math.fsum([beta[0],*(x*b for x,b in zip(xs,beta[1:]))]) for _,xs,_ in used]
    residuals = [y-mu for (_,_,y),mu in zip(used,fitted)]
    cutoff,cooks = model["cutoff"],model["cook_d"]
    red,blue = "#BF3039","#006C97"

    def panel(left,title,caption,xmin,xmax,ymin,ymax):
        width,top,bottom = 415,104,344
        if xmin==xmax:
            xmin,xmax = xmin-1,xmax+1
        x = lambda v:left+width*(v-xmin)/(xmax-xmin)
        y = lambda v:bottom-(bottom-top)*(v-ymin)/(ymax-ymin)
        label(left,80,title,17,"start")
        for k in range(5):
            value = ymin+(ymax-ymin)*k/4
            node("line",x1=left,y1=y(value),x2=left+width,y2=y(value),stroke="#D7E3EA")
            label(left-10,y(value)+4,f"{value:.4g}",12,"end")
        for k in range(5):
            value = xmin+(xmax-xmin)*k/4
            if caption=="观测顺序" and not value.is_integer():
                continue
            label(x(value),bottom+24,f"{value:.5g}",12)
        label(left+width/2,bottom+55,caption)
        return x,y

    limit = max(map(abs,residuals)) or 1
    x,y = panel(100,"残差 vs 拟合值","拟合值",min(fitted),max(fitted),-limit*1.05,limit*1.05)
    node("line",x1=100,y1=y(0),x2=515,y2=y(0),stroke="#435B69",stroke_width=1.6,
         stroke_dasharray="7 5",id="residual-zero")
    for (key,_,_),mu,e in zip(used,fitted,residuals):
        node("circle",cx=x(mu),cy=y(e),r=3.2,fill=blue,fill_opacity=.62,data_id=key)
    x,y = panel(645,"Cook 距离","观测顺序",1,len(used),0,max(cutoff,max(cooks.values()))*1.08)
    label(1060,80,f"红线  4/n = {cutoff:.5g}",14,"end")
    for i,(key,_,_) in enumerate(used,1):
        d = cooks[key]
        node("line",x1=x(i),x2=x(i),y1=y(0),y2=y(d),stroke=red if d>cutoff else blue,
             stroke_width=1 if len(used)>300 else 2,data_id=key)
    node("line",x1=645,y1=y(cutoff),x2=1060,y2=y(cutoff),stroke=red,stroke_width=1.8,id="cook-cutoff")


def _boxplot(node,x,scale,series):
    vals = [v for _,v in series]
    q1,median,q3 = quantiles(vals,method="inclusive") if len(vals)>1 else vals*3
    fence = 1.5*(q3-q1)
    whiskers = [v for v in vals if q1-fence<=v<=q3+fence]
    ink = "#305F73"
    lo,hi = scale(min(whiskers)),scale(max(whiskers))
    node("line",x1=x,x2=x,y1=lo,y2=hi,stroke=ink)
    for wh in (lo,hi):
        node("line",x1=x-13,x2=x+13,y1=wh,y2=wh,stroke=ink)
    node("rect",x=x-26,y=scale(q3),width=52,height=scale(q1)-scale(q3),fill="#DCEFF5",
         stroke=ink,data_stat="IQR")
    for j,(key,v) in enumerate(series):
        node("circle",cx=x+((j*.61803399+.5)%1-.5)*42,cy=scale(v),r=3.7,
             fill="#0072B2",fill_opacity=.72,data_id=key)
    for stat,value,span,color in [("median",median,26,ink),("mean",fmean(vals),36,"#C0480A")]:
        node("line",x1=x-span,x2=x+span,y1=scale(value),y2=scale(value),stroke=color,stroke_width=2.5,data_stat=stat)


def figure(cfg,used,record):
    """保留逐点观测键。列联图按组画事件比例，回归图按问展示残差和影响距离。"""
    flow,fit = record["cohort"],record["estimates"]
    groups = flow["sequence"]
    by_group = bool(groups)
    events = any("events" in v for v in record["grouping"].values())
    columns = flow["columns"]
    title = cfg["measure"]+" ("+cfg["unit"]+")"
    if events:
        title = cfg["measure"]+" · "+str(fit.get("event",cfg.get("event","目标事件")))+" 占比"
    model = fit.get("full",{}) if cfg["route"]=="ols" else {}
    width = 1110 if model else max(800,165*len(groups)+180)
    root = ET.Element("svg",xmlns="http://www.w3.org/2000/svg",width=str(width),height="420",viewBox=f"0 0 {width} 420")
    def node(kind,**attrs):
        return ET.SubElement(root,kind,{k.replace("_","-"):str(round(v,4) if isinstance(v,float) else v)
                                        for k,v in attrs.items()})
    def label(x,y,words,size=14,align="middle"):
        node("text",x=x,y=y,fill="#19384B",font_size=size,text_anchor=align,font_family="sans-serif").text = str(words)
    node("rect",width=width,height=420,fill="white")
    label(25,33,f"{cfg['analysis_id']}   {title}     n = {len(used)}",19,"start")
    if not used or flow.get("unit_conflicts") or not record["grouping"]:
        label(35,145,"不可估",20,"start")
        reason = fit.get("undefined","无可用观测")
        for j,start in enumerate(range(0,len(reason),45)):
            label(35,186+j*24,reason[start:start+45],15,"start")
        return ET.tostring(root,encoding="utf-8",xml_declaration=True)+b"\n"
    if model:
        _regression_plot(node,label,used,model)
        return ET.tostring(root,encoding="utf-8",xml_declaration=True)+b"\n"
    left,right = 110,width-45
    xs = [v[0] if columns and not by_group else i for i,(_,v,_) in enumerate(used,1)]
    ys = [v for _,_,v in used]
    low,high = (0,1) if events else (min(ys),max(ys))
    if low==high:
        low,high = low-1,high+1
    scale = lambda v: 320-240*(v-low)/(high-low)
    for k in range(5):
        val = low+(high-low)*k/4
        y = round(scale(val),4)
        node("line",x1=left,y1=y,x2=right,y2=y,stroke="#CBD7E0")
        label(left-10,y+5,f"{val:.5g}",13,"end")
    if by_group:
        for i,g in enumerate(groups):
            x = left+(right-left)*(i+.5)/len(groups)
            series = [(key,val) for key,values,val in used if values[0]==g]
            n = len(series)
            label(x,355,f"{g}  (n={n})")
            if not n:
                continue
            if events:
                pct = record["grouping"][g]["events"]/n
                node("rect",x=x-31,y=scale(pct),width=62,height=320-scale(pct),fill="#0072B2",data_group=g)
                label(x,scale(pct)-7,f"{pct:.1%}")
            else:
                _boxplot(node,x,scale,series)
        label(width/2,394,columns[0]+("" if events else "    蓝点为观测，箱体为 IQR，深色线为中位数，橙线为均值"))
    else:
        x0,x1 = min(xs),max(xs)
        if x0==x1:
            x0,x1 = x0-1,x1+1
        for v,(key,_,y) in zip(xs,used):
            node("circle",cx=left+(right-left)*(v-x0)/(x1-x0),cy=scale(y),r=4,fill="#0072B2",data_id=key)
        for k in range(5):
            label(left+(right-left)*k/4,350,f"{x0+(x1-x0)*k/4:.5g}")
        axis = str(flow["pairing"]["sequence"][0]) if "pairing" in flow else (columns[0] if columns else "纳入顺序")
        label(width/2,392,axis)
    return ET.tostring(root,encoding="utf-8",xml_declaration=True)+b"\n"


def export(header,raw,rows,audit,contexts):
    """将多问的行级去向、估计和图件按问题标识连接。"""
    clean = [r.copy() for r in rows]
    quality = [["analysis_id","source_row","row_id","included","missing","invalid_numeric",
                "exact_duplicate","duplicate_of","outlier","tukey","modified_z"]]
    desc = [["analysis_id","measure","unit","group","n","mean","sd","median","events"]]
    pairs = [["analysis_id","group_a","group_b","method","mean_diff","ci_low","ci_high","p_value","holm_p",
              "hedges_g","cliffs_delta"]]
    proofs,diagnoses,figures,outputs = [],[],[],{}
    for cfg,used,books,rec in contexts:
        tag,fit = cfg["analysis_id"],rec["estimates"]
        members = {key for key,_,_ in used}
        holes = {n:cols for n,_,cols in books["missing"]}
        repeats = {n:first for n,_,first in books["duplicates"]}
        invalid,flags = {},{}
        for n,_,col,_ in books["invalid_numeric"]:
            invalid.setdefault(n,[]).append(col)
            clean[n-1][col] = ""
        for n,_,col,_,_,methods in books["outliers"]:
            for method in methods:
                flags.setdefault((n,method),[]).append(col)
        for n,row in enumerate(rows,1):
            key = row.get(cfg.get("id"),str(n))
            tukey,z = ("|".join(flags.get((n,k),[])) for k in ("tukey","modified_z"))
            quality.append([tag,n,key,int(key in members),"|".join(holes.get(n,[])),"|".join(invalid.get(n,[])),
                            int(n in repeats),repeats.get(n,""),int(bool(tukey or z)),tukey,z])
        for g,stats in rec["grouping"].items():
            desc.append([tag,cfg["measure"],cfg["unit"],g,*(stats.get(k) for k in ("n","mean","sd","median","events"))])
        full = fit.get("full",{})
        primary = fit.get("primary",cfg["route"])
        for pair in full.get("contrasts",[]):
            test = pair[primary]
            pairs.append([tag,*pair["order"],primary,pair["gap"],*pair["gap95"],test["p"],test["holm"],
                          pair["hedges_g"],pair["cliffs_delta"]])
        diagnostic = dict(analysis_id=tag,method=primary,n=len(used),warnings=rec["warnings"],
                          **{k:fit[k] for k in ("shapiro","min_expected","high_cook","undefined","decision") if k in fit})
        if "diagnostics" in full:
            diagnostic.update(full["diagnostics"])
            diagnostic["shapiro"] = {k:v["shapiro"] for k,v in full["descriptive"].items()}
        if cfg["route"]=="ols":
            diagnostic.update({k:full[k] for k in ("HC3","cutoff","reset2") if k in full})
        diagnoses.append(diagnostic)
        name = f"figures/{tag}.svg"
        raw_svg = figure(cfg,used,rec)
        outputs[name] = raw_svg
        figures.append(dict(analysis_id=tag,path=name,sha256=hashlib.sha256(raw_svg).hexdigest(),n=len(used)))
        proofs.append(dict(rec,figure=figures[-1],members=[k for k,_,_ in used]))
    for name,lines in zip(CSV_FILES,([header,*raw],[header,*[list(r.values()) for r in clean]],quality,desc,pairs)):
        outputs[name] = csv_data(lines)
    outputs["assumptions.json"] = packed(dict(analyses=diagnoses))
    hashes = {name:hashlib.sha256(body).hexdigest() for name,body in outputs.items()}
    outputs["analysis_evidence.json"] = packed(dict(source_sha256=audit["hash_before"],analyses=proofs,
                                                   files=hashes,figures=figures))
    return outputs,dict(tables=list(CSV_FILES),figures=figures,assumptions="assumptions.json",
                        analysis_evidence="analysis_evidence.json")
