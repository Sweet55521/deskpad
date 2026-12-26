import sys; sys.dont_write_bytecode = True
import itertools
import math
import statistics as summary
if __package__:
    from . import analysis_tables as tables
    from .contrast_lab import combined_report,combined_stats
    from .flight_io import check_receipt, receipt_path, review_root, workdir
    from .contrast_lab import check_report_trace, products, stat_sheet, CORR, EVENT, GROUP, PAIRED
    from .contrast_lab import cohort, decode, demands, fingerprint, level, libraries, locate, narrative, raw_ledgers, scan, switches
else:
    import analysis_tables as tables
    from contrast_lab import combined_report,combined_stats
    from flight_io import check_receipt, receipt_path, review_root, workdir
    from contrast_lab import check_report_trace, products, stat_sheet, CORR, EVENT, GROUP, PAIRED
    from contrast_lab import cohort, decode, demands, fingerprint, level, libraries, locate, narrative, raw_ledgers, scan, switches


def require(condition, cause):
    if not condition:
        raise ValueError("复算差异 " + cause)


def compare(actual, expected, name):
    require(np.shape(actual) == np.shape(expected) and np.allclose(actual, expected, rtol=2e-7, atol=1e-10),
            name)


def compare_groups(block, groups, preset):
    require(block["descriptive"].keys() == groups.keys(), "分组")
    deviations = []
    for tag, v in groups.items():
        saved = block["descriptive"][tag]
        compare([saved[k] for k in ("n", "mean", "sd", "median")],
                [len(v), summary.mean(v), summary.stdev(v), summary.median(v)], tag)
        if 3 <= len(v) <= 5000:
            compare(saved["shapiro"], st.shapiro(sorted(v)), "Shapiro")
        else:
            require(saved["shapiro"] is None, "Shapiro 适用范围")
        mid = summary.median(v)
        deviations.append([abs(y-mid) for y in v])
    checks = block["diagnostics"]
    if any(len(set(v)) > 1 for v in deviations):
        compare(checks["levene"], st.f_oneway(*deviations), "Levene")
    else:
        require(checks["levene"] is None, "Levene 退化")
    normal = all(s["shapiro"] and s["shapiro"][1]>=.05 for s in block["descriptive"].values())
    equal = checks["levene"] and checks["levene"][1]>=.05
    selected = ("student" if equal else "welch") if normal else "rank"
    require(checks["selected"] == (selected if preset=="diagnose" else GROUP[preset]), "预设检验路由")
    size = len(groups)
    if size > 2:
        compare(checks["kruskal"], st.kruskal(*reversed(list(groups.values()))), "Kruskal")
        wt = [len(v)/summary.variance(v) for v in groups.values()]
        center = sum(w*summary.mean(v) for w, v in zip(wt, groups.values()))/sum(wt)
        df = (size**2-1)/(3*sum((1-w/sum(wt))**2/(len(v)-1) for w, v in zip(wt, groups.values())))
        score = sum(w*(summary.mean(v)-center)**2 for w, v in zip(wt, groups.values()))
        f = score/((size-1)*(1+2*(size-2)/(3*df)))
        compare(checks["welch_F"], [f, size-1, df, st.f.sf(f, size-1, df)], "Welch 总体")
        all_y = list(itertools.chain.from_iterable(groups.values()))
        within = sum(summary.variance(g)*(len(g)-1) for g in groups.values())
        total = summary.variance(all_y)*(len(all_y)-1)
        classic = (total-within)*(len(all_y)-size)/(within*(size-1))
        compare(checks["anova_F"],[classic,size-1,len(all_y)-size,st.f.sf(classic,size-1,len(all_y)-size)], "ANOVA")
        compare(checks["eta_squared"], 1-within/total, "eta_squared")
        compare(checks["epsilon_squared"], max(0.,(checks["kruskal"][0]-size+1)/(len(all_y)-size)), "epsilon_squared")
    lines = block["contrasts"]
    require(len(lines) == math.comb(size, 2), "比较族大小")
    for row, (first, second) in zip(lines, itertools.combinations(groups, 2)):
        require(row["order"] == [first, second], "方向")
        a, b = groups[first], groups[second]
        m, n = len(a), len(b)
        diff = summary.mean(a)-summary.mean(b)
        test = st.ttest_ind(a, b, equal_var=False)
        var1, var2 = summary.variance(a)/m, summary.variance(b)/n
        df = (var1+var2)**2/(var1**2/(m-1)+var2**2/(n-1))
        compare([row["gap"], row["welch"]["df"], row["welch"]["t"], row["welch"]["p"]],
                [diff, df, test.statistic, test.pvalue], "异方差检验")
        welch_ci = st.t.interval(.95,df,loc=diff,scale=math.sqrt(var1+var2))
        compare(row["welch"]["gap95"],welch_ci,"Welch 均值差 CI")
        equal = st.ttest_ind(a,b,equal_var=True)
        compare([row["student"][k] for k in ("t","p","df")],[equal.statistic,equal.pvalue,m+n-2],"Student t")
        pooled_var = ((m-1)*summary.variance(a)+(n-1)*summary.variance(b))/(m+n-2)
        student_ci = st.t.interval(.95,m+n-2,loc=diff,scale=math.sqrt(pooled_var*(1/m+1/n)))
        compare(row["student"]["gap95"],student_ci,"Student 均值差 CI")
        compare(row["gap95"],student_ci if checks["selected"]=="student" else welch_ci,"主分析均值差 CI")
        mu_a, mu_b = summary.mean(a), summary.mean(b)
        sq = sum((x-mu_a)**2 for x in a) + sum((x-mu_b)**2 for x in b)
        d = diff*math.sqrt((m+n-2)/sq)
        g = d*(4*(m+n)-12)/(4*(m+n)-9)
        compare(row["cohen_d"],d,"Cohen d")
        compare(row["hedges_g"], g, "Hedges g")
        compare(row["g95_normal"], st.norm.interval(.95, loc=g, scale=math.sqrt((m+n)/(m*n)+g**2/(2*(m+n-2)))),
                "效应区间")
        rev = st.mannwhitneyu(b, a, alternative="two-sided", method="asymptotic")
        u = m*n-rev.statistic
        compare([row["rank"]["U"], row["rank"]["p"], row["rank"]["superiority"]],
                [u, rev.pvalue, u/(m*n)], "Mann-Whitney")
        compare(row["cliffs_delta"],1-2*rev.statistic/(m*n),"Cliff delta")
    for branch in ("welch", "student", "rank"):
        ordered = sorted((r[branch] for r in lines), key=lambda r: r["p"])
        scores = np.array([p["p"] for p in ordered])*np.arange(len(lines), 0, -1)
        compare([p["holm"] for p in ordered], np.minimum(1, np.maximum.accumulate(scores)), "Holm")


def check_events(table, used, seq, focus):
    require(table["event"] == focus and len(seq) == 2, "事件编码")
    (a, b), (c, d) = cells = [[sum(x[0] == g and (y == focus) == col for _, x, y in used)
                              for col in (True, False)] for g in seq]
    require(table["counts"] == cells, "列联表")
    law = st.hypergeom(len(used), a+c, a+b)
    prob = law.pmf(np.arange(max(0, a-d), min(a+c, a+b)+1))
    compare(table["fisher_p"], prob[prob <= law.pmf(a)*(1+1e-12)].sum(), "Fisher")
    if b*c:
        compare(table["OR"], a*d/(b*c), "OR")
    else:
        require(table["OR"] is None, "OR 未定义")
    offset = 0 if a*b*c*d else .5
    require(table["ci_offset"] == offset, "零格修正")
    adj = np.ravel(cells)+offset
    center = np.log(adj) @ [1, -1, -1, 1]
    compare(table["or95_log"], np.exp(st.norm.interval(.95, loc=center, scale=np.sqrt((1/adj).sum()))), "OR CI")
    rd = a/(a+b)-c/(c+d)
    compare(table["RD"], rd, "RD")
    left, right = [st.binomtest(x, x+y).proportion_ci(method="wilson") for x, y in cells]
    compare(table["rd95_score"], [rd-math.hypot(a/(a+b)-left.low, right.high-c/(c+d)),
                                  rd+math.hypot(left.high-a/(a+b), c/(c+d)-right.low)], "RD CI")


def check_categories(answer, used, order, cfg):
    events = sorted({v for _,_,v in used})
    focus = level(cfg["event"]) if "event" in cfg else events[0]
    events = [focus]+[e for e in events if e!=focus]
    grid = np.zeros((len(order),len(events)),dtype=int)
    for _,x,y in used:
        grid[order.index(x[0]),events.index(y)] += 1
    require(grid.tolist()==answer["counts"] and events==answer["events"] and answer["event"]==focus, "列联表")
    expected = np.outer(grid.sum(axis=1),grid.sum(axis=0))/len(used)
    chi = ((grid-expected)**2/expected).sum()
    df = (len(events)-1)*(len(order)-1)
    compare([answer[k] for k in ("chi_square","chi_p","chi_df","min_expected","cramers_v")],
            [chi,st.chi2.sf(chi,df),df,expected.min(),math.sqrt(chi/len(used)/(min(grid.shape)-1))],"卡方与 Cramér V")
    mode = cfg["route"]
    if mode=="contingency":
        mode = "fisher" if grid.shape==(2,2) and expected.min()<5 else "chi_square"
    require(mode==answer["primary"],"列联检验路由")
    if grid.shape==(2,2):
        check_events(answer,used,order,focus)


def check_bivariate(answer, used, mode):
    x,y = zip(*((a[0],v) for _,a,v in used))
    n = len(y)
    def normality(saved, values):
        if n>5000 or len(set(values))==1:
            require(saved is None,"正态性适用范围")
            return False
        actual = st.shapiro(sorted(values))
        compare(saved,actual,"正态性")
        return actual.pvalue>=.05
    if mode in PAIRED:
        d = [v-u for u,v in zip(x,y)]
        normal = normality(answer["shapiro"],d)
        chosen = ("paired_t" if normal else "wilcoxon") if mode=="paired" else mode
        mu, sd = summary.mean(d), summary.stdev(d)
        compare([answer["gap"],answer["cohen_d"],answer["hedges_g"]],
                [mu,mu/sd,mu/sd*(1-3/(4*n-5))],"配对效应")
        compare(answer["gap95"],st.t.interval(.95,n-1,loc=mu,scale=sd/math.sqrt(n)),"配对 CI")
        test = st.ttest_1samp(d,0)
        compare(answer["paired_t"],[test.statistic,test.pvalue],"配对 t")
        compare(answer["wilcoxon"],st.wilcoxon(x,y),"Wilcoxon")
    else:
        passed = [normality(a,b) for a,b in zip(answer["shapiro"],(x,y))]
        chosen = ("pearson" if all(passed) else "spearman") if mode=="correlation" else mode
        for name,u,v in (("pearson",x,y),("spearman",st.rankdata(x),st.rankdata(y))):
            r = float(np.corrcoef(u,v)[0,1])
            p = 0. if abs(r)>=1 else st.f.sf((n-2)*r*r/(1-r*r),1,n-2)
            obj = answer[name]
            compare(obj["r"],r,name)
            # Perfectly monotone triples can differ by a rounding unit in r and ~1e-8 in p.
            if n==3 and abs(r)>1-1e-14:
                require(0<=obj["p"]<1e-7,name+" p")
            else:
                compare(obj["p"],p,name+" p")
            if n<=3:
                require(obj["ci95"] is None,"相关区间适用范围")
            else:
                ci = [r,r] if abs(r)>=1 else np.tanh(st.norm.interval(.95,loc=np.arctanh(r),scale=1/math.sqrt(n-3)))
                compare(obj["ci95"],ci,"相关 CI")
    require(chosen==answer["primary"],"双变量检验路由")


def check_regression(block, used):
    x = np.column_stack((np.ones(len(used)), [a for _, a, y in used]))
    y = np.array([v for _, _, v in used])
    n, size = x.shape
    df = n-size
    projection = np.linalg.pinv(x)
    beta = projection @ y
    fitted = x @ beta
    err = y-fitted
    sse = np.linalg.norm(err)**2
    leverage = np.einsum("ij,ji->i", x, projection)
    loo = err/(1-leverage)
    cov = (projection*loo**2) @ projection.T
    se = np.sqrt(np.diag(cov))
    compare([block["n"], block["df"], block["cutoff"], block["r2"]],
            [n, df, 4/n, 1-sse/((n-1)*summary.variance(y.tolist()))], "拟合优度")
    compare(block["beta"], beta, "回归系数")
    compare(block["HC3"], se, "HC3")
    compare(block["p"], 2*st.t.cdf(-abs(beta/se), df), "回归 p")
    compare(block["beta95"], np.array(st.t.interval(.95, df, loc=beta, scale=se)).T, "回归 CI")
    cooks = loo**2*leverage/(size*(sse/df))
    require(set(block["cook_d"]) == {i for i, _, _ in used}, "影响点编号")
    compare([block["cook_d"][i] for i, _, _ in used], cooks, "Cook D")
    extra = (fitted-fitted.mean())**2
    if np.linalg.matrix_rank(np.column_stack((x, extra))) > size:
        resid = extra - x @ (projection @ extra)
        gain = (resid @ err)**2 / (resid @ resid)
        if sse-gain > np.finfo(float).eps*sse:
            stat = gain*(df-1)/(sse-gain)
            compare(block["reset2"], [stat, 1, df-1, st.f.sf(stat, 1, df-1)], "RESET-2")
        else:
            require(block["reset2"] is None, "RESET 饱和")
    else:
        require(block["reset2"] is None, "RESET 秩亏")
    return [row[0] for row, d in zip(used, cooks) if d > 4/n]


def verify_table(table, used, order, cfg):
    require(table.keys() == set(order or ["全部"]), "组别总表")
    for g, item in table.items():
        v = [y for _, x, y in used if not order or x[0] == g]
        require(item["n"] == len(v), "组分母")
        if cfg["route"] in EVENT:
            require(item["events"] == v.count(level(cfg["event"]) if "event" in cfg else sorted({y for _,_,y in used})[0]), "事件数")
        else:
            mu = math.fsum(v)/len(v)
            sd = math.sqrt(math.fsum((x-mu)**2 for x in v)/(len(v)-1)) if len(v)>1 else None
            require(math.isclose(mu, item["mean"], abs_tol=1e-10) and item["median"] == summary.median(v)
                    and (sd == item["sd"] or (sd is not None and math.isclose(sd, item["sd"]))), "描述统计")


def verify_analysis(answer, used, flow, cfg):
    global np, st
    order = flow["sequence"]
    if cfg["route"]=="describe":
        require(answer=={"descriptive_only":True},"描述性口径")
        return
    np, st = libraries()
    if cfg["route"] in EVENT:
        return check_categories(answer,used,order,cfg)
    if cfg["route"] in PAIRED | CORR:
        return check_bivariate(answer,used,cfg["route"])
    if cfg["route"] == "ols":
        flags = check_regression(answer["full"], used)
        require(flags == answer["high_cook"], "Cook 剔除集")
        if flags:
            keep = [r for r in used if r[0] not in flags]
            if "undefined" in answer["refit"]:
                x = np.array([[1., *r[1]] for r in keep])
                y = np.array([r[2] for r in keep])
                require(len(keep) <= len(flow["columns"])+2 or np.linalg.matrix_rank(x) < x.shape[1]
                        or np.any(np.einsum("ij,ji->i", x, np.linalg.pinv(x)) >= 1-1e-12)
                        or np.allclose(x @ np.linalg.lstsq(x, y, rcond=None)[0], y), "无故跳过回归重拟合")
            else:
                check_regression(answer["refit"], keep)
    else:
        groups = {g: [y for _, v, y in used if v[0] == g] for g in order}
        compare_groups(answer["full"], groups, cfg["route"])
        require(answer["primary"] == answer["full"]["diagnostics"]["selected"], "主方法")
        flags, iqr = [], []
        limits = {}
        for g,v in groups.items():
            if len(v)<4:
                continue
            q1,mid,q3 = np.percentile(v,[25,50,75])
            mad = np.median(np.abs(np.array(v)-mid))
            limits[g] = (q1-1.5*(q3-q1),q3+1.5*(q3-q1),mid,mad)
        for i,x,y in used:
            if x[0] not in limits:
                continue
            lo,hi,mid,mad = limits[x[0]]
            if y<lo or y>hi:
                iqr.append(i)
            if y<lo or y>hi or (mad and st.norm.ppf(.75)*abs(y-mid)/mad>=3.5):
                flags.append(i)
        require(iqr==answer["beyond_iqr"] and flags==answer["flagged"], "离群敏感性集合")
        if flags:
            keep = {g: [y for i, x, y in used if x[0] == g and i not in flags] for g in order}
            if any(len(set(v)) < 2 for v in keep.values()):
                require(bool(answer["refit"].get("undefined")), "敏感性不可估")
            else:
                compare_groups(answer["refit"], keep, answer["primary"])
    if not flags:
        require(answer["refit"] == {"same_cohort": True}, "无异常值时样本应相同")


def verify_run(rows,raw,cfg,record,status):
    for field in ("analysis_id","measure","unit","route"):
        require(record[field]==cfg[field],"预定方法、问题标识或单位")
    books = raw_ledgers(rows,cfg,raw)
    require(record["outlier_policy"]=="flag_and_retain" and
            record["ledger_counts"]=={k:len(v) for k,v in books.items()},"离群处理或账本计数")
    used, flow = cohort(rows, raw["inventory"], cfg)
    require(flow == record["cohort"] and flow["n"] + len(flow["omitted"]) == len(rows), "样本流")
    answer, order = record["estimates"], flow["sequence"]
    verify_table(record["grouping"],used,order,cfg)
    if "undefined" in answer:
        require(status=="partial" and bool(answer["undefined"]),"不可估时状态不实")
    else:
        verify_analysis(answer,used,flow,cfg)
    dual = record["duplicate_sensitivity"]
    require(dual["policy"]=="retain" and dual["retain"]=={"n":len(used),"grouping":record["grouping"]},"重复行主口径")
    dropped = {str(i) for i,_ in raw["exact_duplicates"]}
    subset = [r for r in used if r[0] not in dropped]
    alt = dual["drop_exact"]
    require(alt["n"]==len(subset),"去重分母")
    if len(subset)==len(used):
        require(alt.get("same_cohort") is True,"去重集合")
    else:
        verify_table(alt["grouping"],subset,order,cfg)
        if "undefined" not in alt["estimates"]:
            verify_analysis(alt["estimates"],subset,flow,cfg)
        elif cfg["route"] in GROUP and "undefined" not in answer:
            require(any(len(set(y for _,x,y in subset if x[0]==g))<2 for g in order),"无故跳过去重复算")
    return cfg,used,books,record


def reconcile(design, source, dest):
    dest = review_root(design,source,dest)
    plan,case,record = decode(design),decode(source/"case.json"),decode(dest/"result.json")
    jobs = tables.questions(plan)
    keys,files = demands(case)
    strict,fields,paired,targets = products(case,source,plan,dest)
    require(keys <= record.keys() and record["case_id"]==case["case_id"],"任务契约")
    if record.get("delivery_audit") is not None:
        check_receipt(case,dest,record)
    for dest_key,ref in plan.get("bind",{}).items():
        require(dest_key in keys and record[dest_key]==locate(record,ref),"契约字段错配")
    require(record["design_sha"]==fingerprint(design),"方案指纹")
    rows,raw,header,source_rows = scan(source,jobs[0],snapshot=True)
    require(record["raw_audit"]==raw and raw["hash_before"]==raw["hash_after"],"数据指纹或原始列")
    require(len(record["analyses"])==len(jobs),"问题数量")
    # 首问也从兼容字段独立复算，禁止只改一侧的统计结果。
    contexts = []
    for i,(cfg,item) in enumerate(zip(jobs,record["analyses"])):
        if i==0:
            verify_run(rows,raw,cfg,record,record["status"])
            require(all(record.get(k)==v for k,v in item.items() if k!="warnings"),"首问统计与回执不符")
        require(item["warnings"]==tables.warnings(rows,cfg),"字段类型提示")
        contexts.append(verify_run(rows,raw,cfg,item,record["status"]))
    require(record["warnings"]==list(dict.fromkeys(w for c in contexts for w in c[3]["warnings"])),"字段告警缺失")
    books = contexts[0][2]
    require(record["ledgers"]=={k:targets[k] for k in books},"审计文件名")
    for k,items in books.items():
        require(decode(dest/targets[k])==items,"审计账本 "+k)
    outputs,refs = tables.export(header,source_rows,rows,raw,contexts)
    require(all(record.get(k)==v for k,v in refs.items()),"图件哈希或证据清单")
    for name,body in outputs.items():
        require((dest/name).read_bytes()==body,"原表复算与附件不符 "+name)
    if record["status"]=="completed":
        present = {"result.json",targets["report"],*record["ledgers"].values(),*outputs}
        if paired:
            present.add(targets["stats"])
        require(all(record[k] is not None for k in keys) and all(n in present for n in files),"空字段或缺附件")
    require(record["report"]==targets["report"],"报告路径")
    report = dest/targets["report"]
    if paired:
        sheet = combined_stats(contexts,fields)
        require(record["stats"]==targets["stats"] and decode(dest/targets["stats"])==sheet,"统计量对账")
        require(all(record[k]==sheet[k] for k in keys & sheet.keys()),"内联统计量")
    if strict:
        check_report_trace(report,dest/targets["stats"])
    else:
        require(report.read_bytes()==combined_report(contexts).encode(),"报告正文")


if __name__ == "__main__":
    try:
        args = switches()
        reconcile(**vars(args))
        meta = decode(args.source/"case.json")
        receipt = receipt_path(meta,args.dest,workdir(args.design,args.source,args.dest))
        require(decode(receipt)["status"] == "completed", "合同仍有未决项")
    except Exception as exc:
        sys.exit(str(exc))
