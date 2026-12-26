import sys; sys.dont_write_bytecode = True
import csv, hashlib, io, json, math, re
from statistics import fmean
from xml.etree import ElementTree as ET

CSV_FILES = ("raw_snapshot.csv","cleaned.csv","row_quality.csv","descriptives.csv","posthoc.csv")
EVIDENCE = (*CSV_FILES,"assumptions.json","analysis_evidence.json")


def options(raw):
    cfg = dict(raw)
    for alias,name in (("method","route"),("outcome","measure"),("y","measure"),("group","factor"),
                       ("x","predictor"),("id_column","id"),("group_order","sequence")):
        if alias in cfg:
            cfg.setdefault(name,cfg.pop(alias))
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


def figure(cfg,used,record):
    """逐点图保留观测键。列联图按组画目标事件比例。"""
    flow,fit = record["cohort"],record["estimates"]
    groups = flow["sequence"]
    by_group = bool(groups)
    events = any("events" in v for v in record["grouping"].values())
    columns = flow["columns"]
    title = cfg["measure"]+" ("+cfg["unit"]+")"
    if events:
        title = cfg["measure"]+" · "+str(fit.get("event",cfg.get("event","目标事件")))+" 占比"
    width = max(800,165*len(groups)+180)
    root = ET.Element("svg",xmlns="http://www.w3.org/2000/svg",viewBox=f"0 0 {width} 420")
    def node(kind,**attrs):
        return ET.SubElement(root,kind,{k.replace("_","-"):str(v) for k,v in attrs.items()})
    def label(x,y,words,size=14,align="middle"):
        node("text",x=x,y=y,fill="#19384B",font_size=size,text_anchor=align,font_family="sans-serif").text = str(words)
    node("rect",width=width,height=420,fill="white")
    label(25,33,f"{cfg['analysis_id']}   {title}     n = {len(used)}",19,"start")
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
            if events:
                pct = record["grouping"][g]["events"]/n
                node("rect",x=x-31,y=scale(pct),width=62,height=320-scale(pct),fill="#0072B2",data_group=g)
                label(x,scale(pct)-7,f"{pct:.1%}")
            else:
                for j,(key,v) in enumerate(series):
                    node("circle",cx=x+((j*7)%19-9)*2,cy=scale(v),r=4,fill="#0072B2",data_id=key)
                mid = scale(fmean(v for _,v in series))
                node("line",x1=x-35,y1=mid,x2=x+35,y2=mid,stroke="#BF4B10",stroke_width=3)
        label(width/2,394,columns[0]+("" if events else "    蓝点为原始观测，横线为组均值"))
    else:
        x0,x1 = min(xs),max(xs)
        if x0==x1:
            x0,x1 = x0-1,x1+1
        for v,(key,_,y) in zip(xs,used):
            node("circle",cx=left+(right-left)*(v-x0)/(x1-x0),cy=scale(y),r=4,fill="#0072B2",data_id=key)
        for k in range(5):
            label(left+(right-left)*k/4,350,f"{x0+(x1-x0)*k/4:.5g}")
        label(width/2,392,(columns[0]+"    原始观测关系" if columns else "纳入顺序"))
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
