import sys; sys.dont_write_bytecode = True
import csv, itertools, json, math, re, statistics
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET

ISOBARS = {
    "crosswind_welch":"Welch t","crosswind_pooled":"等方差 t","crosswind_rank":"Mann–Whitney U",
    "sector_welch":"Welch 方差分析","sector_pooled":"单因素方差分析","sector_rank":"Kruskal–Wallis",
    "twin_t":"配对 t","twin_signed":"Wilcoxon 符号秩","coflow_pearson":"Pearson 相关",
    "coflow_spearman":"Spearman 相关","windline_ols":"OLS 线性回归",
    "occurrence_fisher":"Fisher 精确检验","occurrence_chi":"Pearson 卡方检验",
    "describe":"描述统计","exploratory":"探索性分析"}
ALIASES = dict(welch_t="crosswind_welch",student_t="crosswind_pooled",mann_whitney="crosswind_rank",
               anova="sector_pooled",welch_anova="sector_welch",kruskal="sector_rank",paired_t="twin_t",
               wilcoxon="twin_signed",pearson="coflow_pearson",spearman="coflow_spearman",
               ols="windline_ols",fisher="occurrence_fisher",chi_square="occurrence_chi")
PAIRED = {"twin_t","twin_signed"}
CONTINUOUS = {"coflow_pearson","coflow_spearman","windline_ols"}
MISSING = {"","na","n/a","null","none","nd","nan","<lod","<loq",">uloq","未检出"}


def is_missing(raw,plan):
    '''Compare sentinels as decimal values. Business keys never pass through this function.'''
    token = str(raw).strip().casefold().replace("−","-")
    if token in MISSING:
        return True
    labels = [str(v).strip().casefold().replace("−","-") for v in plan.get("missing") or ()]
    if token in labels:
        return True
    try:
        value = Decimal(token)
    except InvalidOperation:
        return False
    if not value.is_finite():
        return value.is_nan()
    if value == -999:
        return True
    for label in labels:
        try:
            d = Decimal(label)
            if d.is_finite() and d == value:
                return True
        except InvalidOperation:
            continue
    return False


def science():
    try:
        from scipy import stats
    except (ImportError,OSError) as exc:
        raise ValueError("预设推断需要 SciPy，请运行 python3 -B -m pip install scipy") from exc
    return stats


def flight_plan(plan):
    flights = plan.get("soundings",[])
    if not isinstance(flights,list):
        raise ValueError("soundings 应为按研究问题预设的数组")
    seen = set()
    for i,raw in enumerate(flights,1):
        if not isinstance(raw,dict):
            raise ValueError("每个 sounding 须为对象")
        flight = dict(raw)
        for name,choices in (("wind_test",("method","type")),("sounding_id",("id","analysis_id")),
                             ("x",("x_col",)),("y",("y_col",)),("group",("by",)),
                             ("read",("outcome","value")),("airmass_order",("levels",))):
            for alias in choices:
                if alias in raw:
                    flight.setdefault(name,raw[alias])
        requested = str(flight.get("wind_test","")).strip()
        code = ALIASES.get(requested.lower(),requested.lower())
        tag = flight.get("sounding_id",f"profile-{i}")
        if (code not in ISOBARS or not isinstance(tag,str) or not re.fullmatch("[A-Za-z0-9_-]{1,48}",tag)
                or tag.lower() in seen):
            raise ValueError("检查 wind_test 与唯一 sounding_id")
        flight.update(wind_test=code,requested_method=requested)
        # A conventional x/y paired question asks for y minus x. airmatch keeps its historical sense.
        if code in PAIRED and "x" in flight and "y" in flight and "airmatch" not in flight:
            flight.update(read=flight["x"],airmatch=flight["y"])
        if "y" in flight:
            flight.setdefault("read",flight["y"])
        if "x" in flight:
            if code in PAIRED | CONTINUOUS:
                flight.setdefault("airmatch",flight["x"])
            elif code=="describe":
                flight.setdefault("read",flight["x"])
            elif code!="exploratory":
                flight.setdefault("group",flight["x"])
        if code=="windline_ols" and "predictors" in flight:
            names = flight["predictors"]
            if (not isinstance(names,list) or not names or not all(isinstance(x,str) and x for x in names)
                    or len(set(names))!=len(names)):
                raise ValueError("predictors 必须是互异的非空列名数组")
        elif code in PAIRED | CONTINUOUS and not flight.get("airmatch"):
            raise ValueError("配对或关联需指定 airmatch 的第二测量来源")
        seen.add(tag.lower())
        yield tag,code,flight


def key_columns(spec):
    key = spec.get("key",spec.get("composite_key"))
    if key is None:
        return []
    if isinstance(key,str):
        key = [key]
    if (not isinstance(key,list) or not all(isinstance(k,str) and k.strip() for k in key)
            or len(set(key))!=len(key)):
        raise ValueError('主键须为列名或不重复的有序列名，如 key: ["site_id","visit_date"]')
    return key


def composite_key(row,columns):
    '''Compound keys are reversible. Row IDs can only be assigned by the single-layer reader.'''
    if isinstance(columns,str):
        return row[columns]
    values = [row[k] for k in columns]
    if not values or not all(values):
        return ""
    return values[0] if len(values)==1 else json.dumps(values,ensure_ascii=False,separators=(",",":"))


def layers_for(plan):
    layers = []
    for spec in plan["layers"]:
        if "key" not in spec and "composite_key" not in spec:
            spec = dict(spec,key=plan.get("key",plan.get("composite_key")))
        if len(plan["layers"])>1 and not key_columns(spec):
            raise ValueError("多表联接必须指定主键")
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
    if not key_columns(spec) or len(key_columns(spec))!=len(key_columns(primary)):
        raise ValueError("跨表复测与首测须使用相同维数的业务主键")
    return spec


def number(raw,plan,bounds=None):
    if is_missing(raw,plan):
        return None
    try:
        value = Decimal(str(raw).strip().replace("−","-"))
        if not value.is_finite() or not math.isfinite(float(value)):
            return None
        if bounds and not Decimal(str(bounds[0])) <= value <= Decimal(str(bounds[1])):
            return None
        return float(value)
    except (ValueError,InvalidOperation,OverflowError):
        return None


def match_values(rows,spec,plan):
    '''Index one independent channel by physical observation key, never by row number.'''
    valid,failed,seen = {},{},{}
    codes = {"missing":list(plan.get("missing") or [])+list(spec.get("missing") or [])}
    columns = key_columns(spec)
    for row in rows:
        key = composite_key(row,columns)
        if not key:
            continue
        value = number(row[spec["read"]],codes,spec.get("bounds"))
        if seen.setdefault(key,row)!=row:
            failed[key] = "复测键冲突"
        elif any(row[k] not in v for k,v in spec.get("qc",{}).items()):
            failed[key] = "复测质控未通过"
        elif value is None:
            failed[key] = "复测缺测、无效或越界"
        else:
            valid[key] = value
    return {k:v for k,v in valid.items() if k not in failed},failed


def feature_names(wide,flight,plan):
    selected = flight.get("features",flight.get("columns",flight.get("predictors")))
    if selected is not None:
        if (not isinstance(selected,list) or not selected or not all(isinstance(c,str) for c in selected)
                or len(set(selected))!=len(selected)):
            raise ValueError("探索特征须为不重复的列名数组")
        return selected
    excluded = {flight.get("group")}
    for spec in layers_for(plan):
        excluded.update(key_columns(spec))
        excluded.update(spec.get("qc",{}))
        excluded.add(spec.get("group"))
    names = []
    for col in next(iter(wide.values()),{}):
        if col in excluded:
            continue
        values = [r[col] for r in wide.values() if not is_missing(r[col],plan)]
        if values and all(number(v,plan) is not None for v in values):
            names.append(col)
    return names


def bind_airmass(inbox,plan,kept,removed,flight,read_layer):
    '''Use the QC-aligned wide cohort, then apply this question's own completeness rules.'''
    if __package__:
        from .sample_weaver import matches_where
    else:
        from sample_weaver import matches_where
    code = flight["wind_test"]
    primary = plan["layers"][0]["read"]
    read = flight.get("read",primary)
    group_col = flight.get("group",next((s["group"] for s in plan["layers"] if "group" in s),None))
    levels = [str(x) for x in flight.get("airmass_order",[])]
    if levels and len(levels)!=len(set(levels)):
        raise ValueError("airmass_order 分组重复")
    if levels and code in PAIRED | CONTINUOUS:
        raise ValueError("配对与连续分析使用本次合格键全集，不接受分组顺序筛选")
    wide = getattr(kept,"wide",None)
    if wide is None:
        wide = {k:{primary:str(y),group_col:g} for k,(g,y) in kept.items()}
    match = flight.get("airmatch")
    external = isinstance(match,dict)
    other = match.get("read") if external else match
    predictors = flight.get("predictors") if code=="windline_ols" else None
    xcols = predictors or ([other] if other else [])
    features = feature_names(wide,flight,plan) if code=="exploratory" else []
    needed = set(features if code=="exploratory" else [read])
    if group_col:
        needed.add(group_col)
    if not external:
        needed.update(xcols)
    if wide and not needed.issubset(next(iter(wide.values()))):
        raise ValueError("推断来源缺列 "+", ".join(sorted(needed-next(iter(wide.values())).keys())))
    if code=="windline_ols" and not external and read in xcols:
        raise ValueError("回归自变量与因变量不得使用同一列")
    flight["_sources"] = dict(outcome=read if code!="exploratory" else None,group=group_col,
                               predictors=xcols,x=xcols[0] if xcols else None,y=read,features=features)
    lost = {k:"|".join(r) for k,r in removed["rejected"].items() if k not in wide}
    extra,failed = {},{}
    if external:
        spec = companion(plan,flight)
        raw,_ = read_layer(inbox,spec)
        extra,failed = match_values(raw,spec,plan)
        for key in extra.keys() | failed.keys():
            if key not in wide:
                lost.setdefault(key,"无合格主测量")
    obs,first,second = {},[],[]
    grouping = code.startswith(("crosswind_","sector_","occurrence_")) or "group" in flight or bool(levels)
    for key,row in wide.items():
        if "where" in flight and not matches_where(row,flight["where"]):
            lost[key] = "不符合本题筛选条件"
            continue
        group = str(row.get(group_col,"全部")) if group_col else "全部"
        if grouping and (not group or (levels and group not in levels)):
            lost[key] = "未进入预设分组"
            continue
        group = group or "未分组"
        if code=="exploratory":
            xs = [number(row[c],plan) for c in features]
            if any(v is not None for v in xs):
                obs[key] = [group,None,xs]
            else:
                lost[key] = "全部特征缺测"
            continue
        y = number(row[read],plan,plan.get("bounds") if read==primary else None)
        xs = [extra.get(key)] if external else [number(row[c],plan) for c in xcols]
        if y is not None:
            first.append(y)
        if xs and xs[0] is not None:
            second.append(xs[0])
        if y is None:
            lost[key] = "本题测量缺测、无效或越界"
        elif None in xs:
            lost[key] = failed.get(key,"缺复测键" if external else "本题协变量或复测缺测")
        else:
            obs[key] = [group,y,xs if len(xs)>1 else xs[0] if xs else None]
    margins = {}
    if external and "where" not in flight:
        second = list(extra.values())
    if code in PAIRED and first and second:
        margins = dict(first_n=len(first),return_n=len(second),
                       margin_gap=statistics.fmean(second)-statistics.fmean(first))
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
    adjust(pairs)
    return dict(score=float(score),probability=float(p),sector_pairs=pairs)


def adjust(entries):
    valid = sorted((r for r in entries if r["probability"] is not None),key=lambda r:r["probability"])
    for row in entries:
        row["holm"] = row["bh"] = None
    last = 0
    m = len(valid)
    for i,row in enumerate(valid):
        last = row["holm"] = min(1,max(last,(m-i)*row["probability"]))
    last = 1
    for i in range(m,0,-1):
        row = valid[i-1]
        last = row["bh"] = min(last,m*row["probability"]/i)


def distribution(v,st):
    n = len(v)
    if not n:
        return dict(n=0,mean=None,avg=None,sd=None,median=None,q1=None,q3=None,iqr=None,
                    min=None,max=None,ci95=None,ci_method=None)
    avg = statistics.mean(v)
    sd = statistics.stdev(v) if n>1 else None
    q1,median,q3 = statistics.quantiles(v,n=4,method="inclusive") if n>1 else [v[0]]*3
    ci,method = None,None
    if n>1:
        critical = float(st.t.ppf(.975,n-1)) if st else statistics.NormalDist().inv_cdf(.975)
        half = critical*sd/math.sqrt(n)
        ci,method = [avg-half,avg+half],"student_t" if st else "normal_approximation"
    return dict(n=n,mean=avg,avg=avg,sd=sd,median=median,q1=q1,q3=q3,iqr=q3-q1,
                min=min(v),max=max(v),ci95=ci,ci_method=method)


def normality(values,st):
    if not 3<=len(values)<=5000 or len(set(values))==1:
        return None
    w,p = st.shapiro(values)
    return dict(statistic=float(w),p_value=float(p))


def group_checks(groups,flavor,st):
    values = list(groups.values())
    flat = list(itertools.chain.from_iterable(values))
    n,k = len(flat),len(values)
    center = statistics.fmean(flat)
    between = sum(len(v)*(statistics.fmean(v)-center)**2 for v in values)
    total = sum((x-center)**2 for x in flat)
    varying = any(len({abs(x-statistics.median(v)) for x in v})>1 for v in values)
    levene = None
    if varying:
        f,p = st.levene(*values,center="median")
        if math.isfinite(f) and math.isfinite(p):
            levene = dict(statistic=float(f),p_value=float(p),center="median")
    h = float(st.kruskal(*values).statistic)
    note = {"rank":"预设秩检验比较分布，均值差区间单独按 t 分布估计。",
            "welch":"预设 Welch 检验，允许各组方差不同。",
            "pooled":"预设合并方差模型，需核查各组独立性和方差齐性。"}[flavor]
    return dict(shapiro_wilk={g:normality(v,st) for g,v in groups.items()},levene=levene,
                eta_squared=between/total,epsilon_squared=max(0,(h-k+1)/(n-k)),
                groups_by_stratum={g:distribution(v,st) for g,v in groups.items()},method_note=note)


def centered_ranks(values):
    '''Twice the centered midrank is integral even with ties.'''
    offset = 0
    ranks = {}
    for value,count in sorted(Counter(values).items()):
        ranks[value] = 2*offset+count-len(values)
        offset += count
    return tuple(ranks[t] for t in values)


@lru_cache(maxsize=128)
def rank_null(a,b):
    # DP by subset of labeled positions. Repeated ranks preserve their full multiplicities.
    n = len(a)
    states = [Counter() for _ in range(1<<n)]
    states[0][0] = 1
    for mask,counts in enumerate(states[:-1]):
        weight = a[mask.bit_count()]
        for j,v in enumerate(b):
            if mask & (1<<j):
                continue
            dest = states[mask | (1<<j)]
            for dot,freq in counts.items():
                dest[dot+weight*v] += freq
    return states[-1]


def spearman(x,y,st):
    n = len(x)
    a,b = centered_ranks(x),centered_ranks(y)
    dot = sum(u*v for u,v in zip(a,b))
    score = dot/math.sqrt(sum(u*u for u in a)*sum(v*v for v in b))
    if n<=9:
        null = rank_null(tuple(sorted(a)),tuple(sorted(b)))
        p = sum(c for v,c in null.items() if abs(v)>=abs(dot))/math.factorial(n)
        return dict(score=score,probability=p,p_method="exact_permutation")
    t = abs(score)*math.sqrt((n-2)/((1-score)*(1+score))) if abs(score)<1 else math.inf
    return dict(score=score,probability=float(2*st.t.sf(t,n-2)),p_method="asymptotic_t")


def exploration(obs,names,st):
    if not names or not obs:
        raise ValueError("探索性分析未找到有效数值特征")
    columns = list(zip(*(r[2] for r in obs.values())))
    descriptions = {name:distribution([x for x in series if x is not None],st)
                    for name,series in zip(names,columns)}
    size = len(names)
    matrices = {method:[[None]*size for _ in names] for method in ("pearson","spearman")}
    for matrix in matrices.values():
        for i,name in enumerate(names):
            if descriptions[name]["sd"]:
                matrix[i][i] = 1.0
    pairs = []
    for i,j in itertools.combinations(range(size),2):
        complete = [(u,v) for u,v in zip(columns[i],columns[j]) if None not in (u,v)]
        n = len(complete)
        pair = dict(x=names[i],y=names[j],n=n)
        x,y = zip(*complete) if n else ([],[])
        if n>=3 and len(set(x))>1 and len(set(y))>1:
            r,p = st.pearsonr(x,y)
            pair.update(pearson=dict(n=n,score=float(r),probability=float(p)),
                        spearman=dict(n=n,**spearman(x,y,st)))
        else:
            for method in matrices:
                pair[method] = dict(n=n,score=None,probability=None)
        for method,matrix in matrices.items():
            matrix[i][j] = matrix[j][i] = pair[method]["score"]
        pairs.append(pair)
    for method in matrices:
        adjust([row[method] for row in pairs])
    return dict(features=names,descriptions=descriptions,pairs=pairs,
                pearson_matrix=matrices["pearson"],spearman_matrix=matrices["spearman"])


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


def ols_diagnostics(obs,names,st):
    '''QR on standardized predictors. Back-transform the coefficient covariance and HC3.'''
    import numpy as np
    n,p = len(obs),len(names)
    y = np.array([r[1] for r in obs.values()],dtype=float)
    x = np.array([r[2] for r in obs.values()],dtype=float).reshape(n,p)
    if n<=p+1 or np.ptp(y)==0 or np.any(np.ptp(x,axis=0)==0):
        raise ValueError("回归完整观测不足或变量恒定")
    center,scale = x.mean(axis=0),x.std(axis=0)
    z = np.column_stack((np.ones(n),(x-center)/scale))
    if np.linalg.matrix_rank(z)<p+1:
        raise ValueError("设计矩阵不满秩，无法唯一估计回归系数")
    q,r = np.linalg.qr(z,mode="reduced")
    transform = np.diag(np.r_[1.,1/scale])
    transform[0,1:] = -center/scale
    influence = transform @ np.linalg.solve(r,q.T)
    beta = influence @ y
    pred = q @ (q.T @ y)
    residual = y-pred
    ss = float(residual @ residual)
    total = float((y-y.mean()) @ (y-y.mean()))
    if ss <= total*1e-28:
        raise ValueError("回归完全拟合，误差不可估")
    df = n-p-1
    mse = ss/df
    leverage = (q*q).sum(axis=1)
    if np.any(1-leverage<=1e-12):
        raise ValueError("存在杠杆值为 1 的观测，HC3 不可估")
    se = np.sqrt(mse*(influence**2).sum(axis=1))
    scaled = residual/(1-leverage)
    robust = np.sqrt(((influence*scaled)**2).sum(axis=1))
    coefficients = {}
    for j,name in enumerate(["intercept",*names]):
        b,s,h = map(float,(beta[j],se[j],robust[j]))
        coefficients[name] = dict(estimate=b,se=s,p=float(2*st.t.sf(abs(b/s),df)),
                                  hc3_se=h,hc3_p=float(2*st.t.sf(abs(b/h),df)) if h else None)
    vif = {name:float(n*np.sum(np.linalg.inv(r)[i+1]**2)) for i,name in enumerate(names)}
    f = max(0.,(total-ss)/p/mse)
    fp = float(st.f.sf(f,p,df))
    cook = scaled**2 * leverage/((p+1)*mse)
    reset = None
    if df>1 and np.std(pred)>np.finfo(float).eps*max(np.std(y),1e-300):
        square = ((pred-pred.mean())/pred.std())**2
        orthogonal = square-q @ (q.T @ square)
        if np.linalg.norm(orthogonal)>1e-10*np.linalg.norm(square):
            gain = float((residual @ orthogonal)**2/(orthogonal @ orthogonal))
            if ss-gain>ss*1e-14:
                test = gain*(df-1)/(ss-gain)
                reset = dict(f_statistic=test,f_p_value=float(st.f.sf(test,1,df-1)))
    result = dict(n=n,predictors=names,r_squared=1-ss/total,adj_r_squared=1-(ss/total)*(n-1)/df,
                  rmse=math.sqrt(ss/n),mae=float(np.mean(np.abs(residual))),f_statistic=f,f_p_value=fp,
                  coefficients=coefficients,vif=vif,fitted=dict(zip(obs,pred.tolist())),
                  cooks_d=dict(zip(obs,cook.tolist())),cook_threshold=4/n,
                  influential_keys=[k for k,c in zip(obs,cook) if c>4/n],reset_2=reset,
                  residual_shapiro_wilk=normality(residual.tolist(),st))
    if p>1:
        result.update(score=f,probability=fp,intercept=float(beta[0]),residuals=dict(zip(obs,residual.tolist())),
                      leverage=dict(zip(obs,leverage.tolist())),high_leverage=[k for k,h in zip(obs,leverage) if h>4/n])
    return result


def wind_fit(code,obs,levels,flight):
    groups = {level:[r[1] for r in obs.values() if r[0]==level] for level in levels}
    n = len(obs)
    y = [r[1] for r in obs.values()]
    x = [r[2] for r in obs.values()]
    if code=="describe":
        try:
            st = science()
        except ValueError:
            st = None
        return dict(distribution(y,st),groups_by_stratum={g:distribution(v,st) for g,v in groups.items()})
    if code=="coflow_spearman" and 3<=n<=9 and len(set(x))>1 and len(set(y))>1:
        return spearman(x,y,None)
    st = science()
    if code=="exploratory":
        return exploration(obs,flight["_sources"]["features"],st)
    if code.startswith(("crosswind_","sector_")):
        flavor = code.split("_")[1]
        if code.startswith("crosswind_"):
            if len(groups)!=2 or min(map(len,groups.values()))<2:
                raise ValueError("独立比较需恰好两组，每组至少两个观测")
            result = two_groups(*groups.values(),flavor,st)
        else:
            result = sectors(groups,flavor,st)
        return dict(result,**group_checks(groups,flavor,st))
    if code in PAIRED:
        diff = [a-b for a,b in zip(x,y)]
        if n<2 or len(set(diff))<2:
            raise ValueError("完整配对不足或差值恒定")
        score,p = st.ttest_rel(x,y) if code=="twin_t" else st.wilcoxon(diff,alternative="two-sided")
        return dict(score=float(score),probability=float(p),
                    **interval(statistics.fmean(diff),statistics.stdev(diff)/math.sqrt(n),n-1,st))
    if code in CONTINUOUS:
        if code=="windline_ols":
            names = flight.get("_sources",{}).get("predictors") or flight.get("predictors") or ["x"]
            diagnostics = ols_diagnostics(obs,names,st)
            if len(names)>1:
                return diagnostics
        if n<3 or len(set(x))<2 or len(set(y))<2:
            raise ValueError("完整键不足或变量恒定")
        if code=="coflow_spearman":
            return spearman(x,y,st)
        if code=="coflow_pearson":
            score,p = st.pearsonr(x,y)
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
                    refit_members=list(refit),**diagnostics)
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
    """Draw with a small SVG vocabulary shared by the vector and 300 dpi exports."""
    code,rows,fit = block["wind_test"],block["station_readings"],block["wind_estimate"]
    columns = block.get("source_columns",{})
    levels = block["airmass_order"]
    ink,muted,grid,blue,orange = "#18344A","#456278","#DCE5EB","#086992","#B43B15"
    root = ET.Element("svg",xmlns="http://www.w3.org/2000/svg",**{
        "font-size":"15","font-family":"Microsoft YaHei, Noto Sans CJK SC, sans-serif",
        "data-sounding":block["sounding_id"],"data-method":code})

    def text(x,y,label,size=15,anchor="start",color=ink,angle=0):
        attrs = {"x":f"{x:.4f}","y":f"{y:.4f}","text-anchor":anchor,"fill":color,"font-size":str(size)}
        if angle:
            attrs["transform"] = f"rotate({angle} {x:.4f} {y:.4f})"
        ET.SubElement(root,"text",attrs).text = str(label)

    def line(x,y,u,v,color=grid,size=1,role="grid"):
        ET.SubElement(root,"line",x1=f"{x:.4f}",y1=f"{y:.4f}",x2=f"{u:.4f}",y2=f"{v:.4f}",
                      stroke=color,**{"stroke-width":str(size),"data-role":role})

    def rect(x,y,w,h,fill,role,stroke="none"):
        return ET.SubElement(root,"rect",x=f"{x:.4f}",y=f"{y:.4f}",width=f"{w:.4f}",height=f"{h:.4f}",
                             fill=fill,stroke=stroke,**{"data-role":role})

    def marker(k,x,y,title,flag=False,r=4):
        point = ET.SubElement(root,"circle",cx=f"{x:.5f}",cy=f"{y:.5f}",r=str(5 if flag else r),
                              fill=orange if flag else blue,**{"data-station":k,"fill-opacity":"0.83"})
        if flag:
            point.set("data-influential","true")
        ET.SubElement(point,"title").text = f"{k} · {title}"

    def span(s,size=15):
        return math.ceil(sum(1.04 if ord(c)>255 else .77 for c in str(s))*size)

    def number(x):
        return "NA" if x is None else f"{x:.10g}"

    def finish(w,h):
        w,h = math.ceil(w),math.ceil(h)
        root.attrib.update(width=str(w),height=str(h),viewBox=f"0 0 {w} {h}")
        return ET.tostring(root,encoding="utf-8")

    p = fit.get("probability")
    ols = code=="windline_ols"
    scatter = code in PAIRED | CONTINUOUS
    heat = code=="exploratory"
    yname = columns.get("outcome") or columns.get("y") or metric
    xname = columns.get("x") or "自变量"
    if code in PAIRED:
        xname,yname = f"首测 {yname}",f"复测 {xname}"
    if ols:
        xname,yname = f"预测值 · {yname}",f"实测值 · {yname}"
    title = f'{ISOBARS[code]}  ·  {block["sounding_id"]}  ·  n = {len(rows)}'
    if "hold_reason" in fit:
        note = "停止估计  ·  "+fit["hold_reason"]
    elif heat:
        note = "相关性热力图    下三角 Pearson r    上三角 Spearman rho    灰色为不可估"
    elif ols:
        note = (f"R² = {number(fit.get('r_squared'))}    Adj R² = {number(fit.get('adj_r_squared'))}"
                f"    RMSE = {number(fit.get('rmse'))}    橙色点为 Cook's D > 4/n")
    elif code in PAIRED:
        note = f"同一观测的首测与复测  ·  参考线为 1:1  ·  p = {number(p)}"
    elif scatter:
        coef = "r" if code=="coflow_pearson" else "rho"
        note = f"{coef} = {number(fit.get('score'))}    p = {number(p)}    橙线为原尺度线性趋势"
    else:
        note = "散点为观测值    箱体为四分位距    橙色为均值与 95% CI"
        if p is not None:
            note += f"    p = {number(p)}"
    text(26,32,title,21)
    text(26,63,note,15,color=muted)
    width = max(765,span(title,21)+58,span(note)+58)
    if heat:
        features = fit.get("features",[])
        pad = max((span(s,14) for s in features),default=18)
        cell = 51
        left,top = max(115,pad+24),104+pad
        side = len(features)*cell
        width = max(width,left+side+pad+25)
        left = max(left,(width-side)//2)
        for i,name in enumerate(features):
            text(left-12,top+(i+.5)*cell+5,name,14,"end")
            text(left+(i+.5)*cell,top-10,name,14,angle=-55)
            for j,other in enumerate(features):
                method = "pearson" if i>=j else "spearman"
                value = fit[method+"_matrix"][i][j]
                fill,label,color = "#DEE3E7","NA",muted
                if value is not None:
                    v = min(abs(value),1.)
                    end = (12,86,127) if value>=0 else (171,61,23)
                    fill = "#%02x%02x%02x"%tuple(round(249*(1-v)+c*v) for c in end)
                    label = f"{value:.2f}" if not 0<abs(value)<.005 else f"{value:.1g}"
                    color = "#FFFFFF" if v>.63 else ink
                a,b = left+j*cell,top+i*cell
                node = rect(a,b,cell-1,cell-1,fill,"heatmap")
                node.set("data-method",method)
                ET.SubElement(node,"title").text = f"{method} · {name} × {other} · {number(value)}"
                text(a+cell/2,b+cell/2+4,label,12 if len(label)<=6 else 9,"middle",color)
        y = top+side+37
        text(26,y,"各样本有效特征比例（按观测顺序）",14,color=muted)
        for label,dy in (("100%",23),("0%",65)):
            line(100,y+dy,width-35,y+dy)
            text(86,y+dy+4,label,12,"end")
        for i,(key,row) in enumerate(rows.items()):
            values = row[2] or []
            n = sum(v is not None for v in values)
            marker(key,100+(width-135)*(i+.5)/len(rows),y+65-42*n/max(1,len(values)),f"{n}/{len(values)}",r=2.6)
        return finish(width,y+92)

    # A held regression has no fitted values. Its observations remain traceable.
    held_ols = ols and "fitted" not in fit
    if held_ols:
        xname = "观测顺序"
    xlabel = xname if scatter else (columns.get("group") or "分组")
    ylabel = f"{yname} ({unit})" if unit else str(yname)
    width = max(width,span(xlabel)+48,span(ylabel)+52)
    left,top,bottom = 120,116,462
    if not scatter:
        slot = max(150,max((span(s)+36 for s in levels),default=0))
        width = max(width,left+40+slot*len(levels))
    right = width-40
    text(26,95,ylabel,15,color=muted)
    if not rows:
        return finish(width,152)
    xy,boxes,yrange = {},{},[]
    if scatter:
        for i,(key,(_,y,x)) in enumerate(rows.items()):
            if ols:
                x = i+1 if held_ols else fit["fitted"][key]
            if code in PAIRED:
                x,y = y,x
            xy[key] = x,y
        yrange = [y for _,y in xy.values()]
        xs = [x for x,_ in xy.values()]
        if (ols and not held_ols) or code in PAIRED:
            xs = yrange = xs+yrange
    else:
        for j,group in enumerate(levels):
            series = sorted(v for g,v,_ in rows.values() if g==group)
            if not series:
                continue
            lo,med,hi = (statistics.quantiles(series,n=4,method="inclusive") if len(series)>1 else series*3)
            whiskers = [v for v in series if lo-1.5*(hi-lo)<=v<=hi+1.5*(hi-lo)]
            summary = fit.get("groups_by_stratum",{}).get(group,{})
            ci = summary.get("ci95")
            if not ci or None in ci:
                ci = []
            yrange.extend(series+list(ci))
            mid = left+(right-left)*(j+.5)/len(levels)
            boxes[group] = (mid,len(series),min(whiskers),lo,med,hi,max(whiskers),statistics.fmean(series),ci)

    def limits(values):
        lo,hi = min(values),max(values)
        pad = (hi-lo)*.07 if hi!=lo else max(.5,abs(lo)*.05)
        return lo-pad,hi+pad

    lo,hi = limits(yrange)
    def sy(v):
        return bottom-(bottom-top)*(v-lo)/(hi-lo)
    def tick(v):
        return "0" if v==0 else f"{v:.5g}"
    for i in range(6):
        v = lo+(hi-lo)*i/5
        line(left,sy(v),right,sy(v))
        text(left-12,sy(v)+5,tick(v),13,"end",muted)
    line(left,bottom,right,bottom,muted,1.2,"axis")
    if scatter:
        west,east = limits(xs)
        def sx(v):
            return left+(right-left)*(v-west)/(east-west)
        for i in range(5):
            v = west+(east-west)*(i+.5)/5
            text(sx(v),bottom+25,tick(v),13,"middle",muted)
        if (ols and not held_ols) or code in PAIRED:
            line(left,bottom,right,top,muted,2,"identity")
            text(right-10,top-9,"1:1",14,"end",muted)
        elif not held_ols and len(set(xs))>1:
            slope,intercept = statistics.linear_regression(xs,yrange)
            a,b = min(xs),max(xs)
            if slope:
                lower,upper = sorted(((lo-intercept)/slope,(hi-intercept)/slope))
                a,b = max(a,lower),min(b,upper)
            line(sx(a),sy(intercept+slope*a),sx(b),sy(intercept+slope*b),orange,2.5,"trend")
        flagged = set(fit.get("influential_keys",[]))
        for key,(x,y) in xy.items():
            caption = f"{xname} {number(x)} · {yname} {number(y)}"
            if ols and not held_ols:
                caption += f" · Cook's D {number(fit['cooks_d'][key])}"
            marker(key,sx(x),sy(y),caption,key in flagged)
    else:
        for j,g in enumerate(levels):
            if g not in boxes:
                text(left+(right-left)*(j+.5)/len(levels),bottom+25,g,15,"middle")
                text(left+(right-left)*(j+.5)/len(levels),bottom+46,"n = 0",13,"middle",muted)
                continue
            x,n,low,q1,med,q3,high,mean,ci = boxes[g]
            line(x,sy(low),x,sy(high),muted,1.3,"whisker")
            for v in (low,high):
                line(x-10,sy(v),x+10,sy(v),muted,1.3,"whisker")
            rect(x-16,sy(q3),32,sy(q1)-sy(q3),"#D6EBF4","box",blue)
            line(x-16,sy(med),x+16,sy(med),ink,2.4,"median")
            if ci:
                line(x+36,sy(ci[0]),x+36,sy(ci[1]),orange,2,"ci95")
                for endpoint in ci:
                    line(x+29,sy(endpoint),x+43,sy(endpoint),orange,2,"ci95")
            rect(x+32,sy(mean)-4,8,8,orange,"mean")
            text(x,bottom+25,g,15,"middle")
            text(x,bottom+46,f"n = {n}",13,"middle",muted)
        order = defaultdict(int)
        for key,(group,value,_) in rows.items():
            jitter = ((order[group]*7)%13-6)*2.45
            order[group] += 1
            marker(key,boxes[group][0]-42+jitter,sy(value),f"{group} · {number(value)}")
    text((left+right)/2,bottom+72,xlabel,15,"middle",muted)
    return finish(width,bottom+94)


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
    """Project the checked SVG geometry directly, preserving mark order and provenance."""
    try:
        from matplotlib.figure import Figure
        from matplotlib import font_manager
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.patches import Circle,Rectangle
    except (ImportError,OSError) as exc:
        raise ValueError("输出 PNG 需要 Matplotlib") from exc
    root = ET.parse(svg).getroot()
    w,h = (int(root.get(k)) for k in ("width","height"))
    ratio = min(8/w,16/h)
    fig = Figure(figsize=(w*ratio,h*ratio),dpi=300)
    canvas = FigureCanvasAgg(fig)
    axes = fig.add_axes([0,0,1,1],xlim=(0,w),ylim=(h,0))
    axes.set_axis_off()
    fonts = {f.name for f in font_manager.fontManager.ttflist}
    family = next((s for s in ("Noto Sans CJK SC","Microsoft YaHei","SimHei","Source Han Sans SC","WenQuanYi Zen Hei")
                   if s in fonts),"DejaVu Sans")
    scale = ratio*72
    for index,node in enumerate(root):
        kind = node.tag.split("}")[-1]
        def coords(*keys):
            return tuple(float(node.get(k)) for k in keys)
        fill = node.get("fill","#172E40")
        lw = float(node.get("stroke-width","1"))*scale
        stroke = node.get("stroke","none")
        if kind=="text":
            align = {"middle":"center","end":"right"}.get(node.get("text-anchor"),"left")
            angle = node.get("transform","rotate(0 0 0)").split()[0].split("(")[1]
            axes.text(*coords("x","y"),node.text or "",fontfamily=family,
                      fontsize=scale*float(node.get("font-size",root.get("font-size"))),color=fill,
                      ha=align,va="baseline",rotation=-float(angle),rotation_mode="anchor",
                      parse_math=False,zorder=index)
        elif kind=="circle":
            axes.add_patch(Circle(coords("cx","cy"),float(node.get("r")),facecolor=fill,
                                  alpha=float(node.get("fill-opacity","1")),lw=0,zorder=index))
        elif kind=="rect":
            axes.add_patch(Rectangle(coords("x","y"),*coords("width","height"),facecolor=fill,
                                     edgecolor=stroke,lw=lw,zorder=index))
        elif kind=="line":
            axes.plot(coords("x1","x2"),coords("y1","y2"),color=stroke,lw=lw,zorder=index)
        elif kind=="path":
            # The overall figure has a vertical zero line. Older charts also used an L-shaped axis.
            d = node.get("d")
            x,y,z,*edge = map(float,re.findall(r"[\d.]+",d))
            bottom = y+z if "v" in d else z
            axes.plot([x,x,*edge],[y,bottom,*([bottom] if edge else [])],color=stroke,lw=.65,zorder=index)
    dest = Path(dest)
    dest.parent.mkdir(parents=True,exist_ok=True)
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


def question_metadata(code,flight,levels,fit):
    labels = {"crosswind_rank":"U","sector_rank":"H","twin_signed":"W","coflow_pearson":"r",
              "coflow_spearman":"rho","occurrence_fisher":"odds_ratio","occurrence_chi":"chi_square",
              "describe":"mean","exploratory":"correlation_matrix"}
    sources = flight["_sources"]
    label = labels.get(code,"F" if code.startswith("sector_") else "t")
    if code in PAIRED:
        direction = f'{sources["x"]} − {sources["y"]}（复测减首测）'
    elif code=="windline_ols":
        direction = sources["outcome"]+" ~ "+" + ".join(sources["predictors"])
        if len(sources["predictors"])>1:
            label = "F"
    elif code in CONTINUOUS:
        direction = f'{sources["x"]} ↔ {sources["y"]}'
    elif code in ("describe","exploratory"):
        direction = "按列描述" if code=="describe" else "双侧相关"
    else:
        direction = " − ".join(levels) if len(levels)==2 else "按组序逐对计算先组减后组"
    return dict(requested_method=flight["requested_method"],applied_method=code,primary_statistic_label=label,
                primary_p_value=fit.get("probability"),contrast_direction=direction,source_columns=sources)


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
        block.update(question_metadata(code,flight,levels,block["wind_estimate"]))
        (out/block["chart"]).write_bytes(sounding_chart(block,plan["metric"],plan["unit"]))
        blocks.append(block)
    if blocks:
        save(out/names["sounding_archive"],blocks)
        with (out/names["station_passage"]).open("w",encoding="utf-8",newline="") as stream:
            csv.writer(stream,lineterminator="\n").writerows(passages(blocks))
    return blocks


def findings(blocks,unit):
    def show(number):
        return "不可估" if number is None else f"{number:.10g}"
    messages = []
    for block in blocks:
        code,fit = block["wind_test"],block["wind_estimate"]
        header = f'{block["sounding_id"]} 的{ISOBARS[code]}纳入 {block["profile_n"]} 个观测样本'
        if "hold_reason" in fit:
            messages.append(header+"，停止估计。"+fit["hold_reason"]+"。")
            continue
        if code=="describe":
            ci = " 至 ".join(map(show,fit["ci95"])) if fit["ci95"] else "不可估"
            method = "正态近似" if fit["ci_method"]=="normal_approximation" else "t 分布"
            messages.append(f'{header}。{block["source_columns"]["outcome"]} 的均值为 {show(fit["mean"])}，'
                            f'标准差为 {show(fit["sd"])}，中位数为 {show(fit["median"])}，'
                            f'四分位距为 {show(fit["iqr"])}。均值的 95% 区间为 {ci}（{method}）。')
            if len(fit["groups_by_stratum"])>1:
                table = ["|分组|样本量|均值|标准差|中位数|四分位距|","|---|---:|---:|---:|---:|---:|"]
                for group,row in fit["groups_by_stratum"].items():
                    name = group.replace("|",r"\|")
                    table.append("|"+name+"|"+"|".join(show(row[k]) for k in ("n","mean","sd","median","iqr"))+"|")
                messages.append("\n".join(table))
            continue
        if code=="exploratory":
            messages.append(f'{header}。完整扫描 {len(fit["features"])} 个数值特征和 {len(fit["pairs"])} 对组合。'
                            '按每对变量的有效观测计算 Pearson 与 Spearman 相关，在各方法内分别做 Holm 与 BH 校正。')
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
            details += (f'。R² = {show(fit["r_squared"])}，调整 R² = {show(fit["adj_r_squared"])}，'
                        f'RMSE = {show(fit["rmse"])}，MAE = {show(fit["mae"])}。'
                        f'高杠杆观测有 {len(fit["high_leverage"])} 个，'
                        f'Cook 距离超过 4/n 的观测有 {len(fit["influential_keys"])} 个')
            if fit.get("wind_refit"):
                details += f'，剔除高杠杆点后斜率为 {show(fit["wind_refit"].get("gap"))}'
        if code=="coflow_spearman":
            details += "，采用双侧精确排列检验" if fit["p_method"]=="exact_permutation" else "，采用渐近 t 检验"
        if "risk_difference" in fit:
            details += f'，比值比为 {show(fit["odds_ratio"])}，风险差为 {show(fit["risk_difference"])}'
        message = (f'{header}，{block["primary_statistic_label"]} = {show(fit["score"])}，'
                   f'p = {show(fit["probability"])}{details}。')
        if "method_note" in fit:
            message += fit["method_note"]+f'η² = {show(fit["eta_squared"])}，秩 ε² = {show(fit["epsilon_squared"])}。'
            message += "中位数中心 Levene 检验 p = "+show((fit["levene"] or {}).get("p_value"))+"。"
        if code=="twin_signed":
            message += "符号秩检验针对配对差的秩，均值差区间另按 t 分布估计。"
        messages.append(message)
        if "sector_pairs" in fit:
            table = ["|先组减后组|均值差|95% 区间|Hedges g|原始 p|Holm p|BH p|","|---|---:|---|---:|---:|---:|---:|"]
            for item in fit["sector_pairs"]:
                pair = " − ".join(item["sectors"]).replace("|",r"\|")
                ci = " 至 ".join(map(show,item["interval"]))
                table.append(f'|{pair}|{show(item["gap"])}|{ci}|{show(item["hedges_g"])}|'
                             f'{show(item["probability"])}|{show(item["holm"])}|{show(item["bh"])}|')
            messages.append("\n".join(table))
    return "\n\n".join(messages)


def wind_warnings(blocks):
    return [b["sounding_id"]+"："+b["wind_estimate"]["hold_reason"] for b in blocks
            if "hold_reason" in b["wind_estimate"]]
