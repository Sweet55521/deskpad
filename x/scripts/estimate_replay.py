import sys; sys.dont_write_bytecode = True
import itertools
import math
import statistics as summary
if __package__:
    from .flight_io import check_receipt, receipt_path, review_root, workdir
    from .contrast_lab import check_report_trace, products, stat_sheet
    from .contrast_lab import cohort, decode, demands, fingerprint, level, libraries, locate, narrative, raw_ledgers, scan, switches
else:
    from flight_io import check_receipt, receipt_path, review_root, workdir
    from contrast_lab import check_report_trace, products, stat_sheet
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
    diagnostics = [checks["levene"]] + [v["shapiro"] for v in block["descriptive"].values()]
    selected = "welch" if all(test and test[1] >= .05 for test in diagnostics) else "rank"
    require(checks["selected"] == (selected if preset == "diagnose" else preset), "预设检验路由")
    size = len(groups)
    if size > 2:
        compare(checks["kruskal"], st.kruskal(*reversed(list(groups.values()))), "Kruskal")
        wt = [len(v)/summary.variance(v) for v in groups.values()]
        center = sum(w*summary.mean(v) for w, v in zip(wt, groups.values()))/sum(wt)
        df = (size**2-1)/(3*sum((1-w/sum(wt))**2/(len(v)-1) for w, v in zip(wt, groups.values())))
        score = sum(w*(summary.mean(v)-center)**2 for w, v in zip(wt, groups.values()))
        f = score/((size-1)*(1+2*(size-2)/(3*df)))
        compare(checks["welch_F"], [f, size-1, df, st.f.sf(f, size-1, df)], "Welch 总体")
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
        compare(row["gap95"], st.t.interval(.95, df, loc=diff, scale=math.sqrt(var1+var2)), "均值差 CI")
        mu_a, mu_b = summary.mean(a), summary.mean(b)
        sq = sum((x-mu_a)**2 for x in a) + sum((x-mu_b)**2 for x in b)
        d = diff*math.sqrt((m+n-2)/sq)
        g = d*(4*(m+n)-12)/(4*(m+n)-9)
        compare(row["hedges_g"], g, "Hedges g")
        compare(row["g95_normal"], st.norm.interval(.95, loc=g, scale=math.sqrt((m+n)/(m*n)+g**2/(2*(m+n-2)))),
                "效应区间")
        rev = st.mannwhitneyu(b, a, alternative="two-sided", method="asymptotic")
        u = m*n-rev.statistic
        compare([row["rank"]["U"], row["rank"]["p"], row["rank"]["superiority"]],
                [u, rev.pvalue, u/(m*n)], "Mann-Whitney")
    for branch in ("welch", "rank"):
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


def reconcile(design, source, dest):
    global np, st
    dest = review_root(design,source,dest)
    cfg, case, record = decode(design), decode(source / "case.json"), decode(dest / "result.json")
    keys, files = demands(case)
    strict, fields, paired, targets = products(case,source,cfg,dest)
    require(keys <= record.keys() and record["case_id"] == case["case_id"], "任务契约")
    if "delivery_audit" in record and record["delivery_audit"] is not None:
        check_receipt(case, dest, record)
    if record["status"] == "completed":
        present = {"result.json", targets["report"], *record["ledgers"].values()}
        if paired:
            present.add(targets["stats"])
        require(all(record[k] is not None for k in keys) and all(n in present for n in files if isinstance(n, str)),
                "空字段或缺附件")
    for dest_key, ref in cfg.get("bind", {}).items():
        require(dest_key in keys and record[dest_key] == locate(record, ref), "契约字段错配")
    require(record["design_sha"] == fingerprint(design) and record["route"] == cfg["route"]
            and record["unit"] == cfg["unit"], "预定方法或单位")
    rows, raw = scan(source, cfg)
    require(record["raw_audit"] == raw and raw["hash_before"] == raw["hash_after"], "数据指纹或原始列")
    books = raw_ledgers(rows, cfg)
    require(record["ledgers"] == {k: targets[k] for k in books}, "审计文件名")
    for k, items in books.items():
        require(decode(dest / targets[k]) == items, "审计账本 "+k)
    used, flow = cohort(rows, raw["inventory"], cfg)
    require(flow == record["cohort"] and flow["n"] + len(flow["omitted"]) == len(rows), "样本流")
    answer, order = record["estimates"], flow["sequence"]
    require(record["grouping"].keys() == set(order or ["全部"]), "组别总表")
    for g, item in record["grouping"].items():
        v = [y for _, x, y in used if not order or x[0] == g]
        require(item["n"] == len(v), "组分母")
        if cfg["route"] == "fisher":
            require(item["events"] == v.count(level(cfg["event"])), "事件数")
        else:
            mu = math.fsum(v)/len(v)
            sd = math.sqrt(math.fsum((x-mu)**2 for x in v)/(len(v)-1)) if len(v)>1 else None
            require(math.isclose(mu, item["mean"], abs_tol=1e-10) and item["median"] == summary.median(v)
                    and (sd == item["sd"] or (sd is not None and math.isclose(sd, item["sd"]))), "描述统计")
    def verify_prose():
        require(record["report"] == targets["report"], "报告路径")
        report = dest/targets["report"]
        if paired:
            sheet = stat_sheet(used,flow,record["grouping"],answer,cfg,fields)
            require(record["stats"] == targets["stats"] and decode(dest/targets["stats"]) == sheet,"统计量对账")
            require(all(record[k] == sheet[k] for k in keys & sheet.keys()),"内联统计量")
        if strict:
            check_report_trace(report, dest/targets["stats"])
        else:
            expected = narrative(cfg, flow, record["grouping"], answer, answer.get("undefined", ""))
            require(report.read_bytes() == expected.encode(), "报告正文")
    if cfg["route"] == "describe":
        require(answer == {"descriptive_only": True}, "描述性口径")
        return verify_prose()
    if "undefined" in answer:
        require(record["status"] == "partial" and bool(answer["undefined"]), "不可估时状态不实")
        return verify_prose()
    np, st = libraries()
    if cfg["route"] == "fisher":
        check_events(answer, used, order, level(cfg["event"]))
        return verify_prose()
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
        limits = {g: summary.quantiles(v, n=4, method="inclusive") for g, v in groups.items()}
        flags = []
        for i, x, y in used:
            lo, _, hi = limits[x[0]]
            if y < lo-1.5*(hi-lo) or y > hi+1.5*(hi-lo):
                flags.append(i)
        require(flags == answer["beyond_iqr"], "四分位距敏感性集合")
        if flags:
            keep = {g: [y for i, x, y in used if x[0] == g and i not in flags] for g in order}
            if any(len(set(v)) < 2 for v in keep.values()):
                require(bool(answer["refit"].get("undefined")), "敏感性不可估")
            else:
                compare_groups(answer["refit"], keep, answer["primary"])
    if not flags:
        require(answer["refit"] == {"same_cohort": True}, "无异常值时样本应相同")
    verify_prose()


if __name__ == "__main__":
    try:
        args = switches()
        reconcile(**vars(args))
        meta = decode(args.source/"case.json")
        receipt = receipt_path(meta,args.dest,workdir(args.design,args.source,args.dest))
        require(decode(receipt)["status"] == "completed", "合同仍有未决项")
    except Exception as exc:
        sys.exit(str(exc))
