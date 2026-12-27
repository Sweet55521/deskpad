import sys; sys.dont_write_bytecode = True
import argparse
import itertools
import json
import math
import re
import sqlite3
import statistics
from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from pathlib import Path
if __package__:
    from . import analysis_tables as tables
    from . import flight_io
    from .flight_io import contract, load_json as decode, publish_guard, read_text, run_cli, sha as fingerprint, stamp as checkpoint
    from .flight_io import allowed_files, auto_requested, auto_run, resolve_output_targets
else:
    import analysis_tables as tables
    import flight_io
    from flight_io import contract, load_json as decode, publish_guard, read_text, run_cli, sha as fingerprint, stamp as checkpoint
    from flight_io import allowed_files, auto_requested, auto_run, resolve_output_targets

REPORT_RULE = ('最高优先级：case.json["output_contract"] 的报告格式严格高于一切默认叙述模板。'
               '合同或 task.md 要求逐行 key = value 时，report.md 只写 stats.json 同名同值契约行，'
               '禁止额外数字、百分比、样本量句和统计总表。')


GROUP = {"student": "student", "anova": "student", "welch": "welch", "welch_anova": "welch",
         "rank": "rank", "kruskal": "rank", "diagnose": "diagnose"}
PAIRED = {"paired", "paired_t", "wilcoxon"}
CORR = {"correlation", "pearson", "spearman"}
EVENT = {"fisher", "chi_square", "contingency"}
NUMERIC = PAIRED | CORR | {"ols"}


def sqlite_authorizer(action, table, column, database, trigger):
    """Permit raw SELECTs and read-only table metadata. Deny functions, writes and ATTACH."""
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA and table.lower() in {"table_info", "table_xinfo"}:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def readonly_db(path):
    """Use with closing(). Connection.execute also rejects a second SQL statement."""
    path = Path(path).resolve()
    if Path(str(path)+"-wal").exists():
        raise ValueError("需提供已合并 WAL 的只读快照")
    db = sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1", uri=True)
    db.execute("PRAGMA query_only=ON")
    db.set_authorizer(sqlite_authorizer)
    return db


def switches():
    parser = argparse.ArgumentParser(description=REPORT_RULE)
    for key, default in (("design", "/app/work/hypothesis.json"), ("source", "/input"), ("dest", "/app/output")):
        parser.add_argument(key, type=Path, nargs="?", default=Path(default))
    return parser.parse_args()


def libraries():
    try:
        import numpy
        from scipy import stats
    except ImportError as exc:
        raise RuntimeError("数值推断需安装 NumPy 和 SciPy") from exc
    return numpy, stats


def demands(case):
    keys, files = contract(case)
    return keys, [p.removeprefix("/app/output/") for p in files]


def check_report_trace(report_path, stats_json_path):
    """Reject omissions, duplicate keys, prose, extra digits and untraceable values."""
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("stats.json 含重复键")
        return dict(pairs)
    raw = json.loads(read_text(Path(stats_json_path)), object_pairs_hook=unique,
                     parse_float=Decimal, parse_int=Decimal, parse_constant=Decimal)
    if not isinstance(raw, dict) or not raw:
        raise ValueError("stats.json 必须含实际统计键")
    checked = set()
    for n, line in enumerate(read_text(Path(report_path)).splitlines(), 1):
        key, sep, value = line.partition(" = ")
        if (not sep or not key or key != key.strip() or key in checked or key not in raw
                or not re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?", value)
                or not isinstance(raw[key], Decimal) or not raw[key].is_finite() or Decimal(value) != raw[key]):
            raise ValueError(f"报告第 {n} 行含未溯源数字或不符合 key = value")
        checked.add(key)
    if checked != set(raw):
        raise ValueError("报告缺少 stats.json 契约键")
    return True


def reporting(case, source, cfg):
    contract_spec = case.get("output_contract", {})
    task = read_text(source/"task.md") if (source/"task.md").is_file() else ""
    policy = json.dumps(contract_spec, ensure_ascii=False)
    form = str(contract_spec.get("report_format","")) if isinstance(contract_spec,dict) else ""
    prose = re.search(r"叙述|自然语言|科研报告|narrative|prose",form,re.I)
    hints = policy if prose else policy+"\n"+task
    strict = bool(re.search(r"(?:key|键名?|字段名?)[>\x60\]\s]*(?:=|＝)[<\x60\[\s]*(?:value|数?值|数字)|"
                            r"key[_ -]?value|逐行键值", hints, re.I))
    files = set(demands(case)[1]) | set(allowed_files(case) or [])
    keys = []
    def gather(obj, scope=""):
        if isinstance(obj, list):
            for v in obj:
                gather(v, scope)
        elif isinstance(obj, dict):
            scope = Path(str(obj.get("path",obj.get("name",scope)))).name.lower()
            for k, v in obj.items():
                if isinstance(v,(list,str,dict)) and (k in ("stats_keys","required_stats_keys","report_keys","stats_fields") or
                        (scope in ("stats.json","report.md","stats","report") and
                         k in ("keys","required","required_keys","fields","required_fields"))):
                    if isinstance(v, str):
                        v = re.split(r"[,，\s]+",v.strip())
                    for field in v:
                        key = field if isinstance(field,str) else field["name"]
                        if key not in keys:
                            keys.append(key)
                else:
                    gather(v, k if k in ("stats.json","report.md","stats","report") else scope)
    gather(contract_spec)
    if strict and not keys:
        names = re.search(r"(?i)(?:stats\.json|report\.md|统计键|stats_keys)[^\n。]{0,35}?"
                          r"(?:键名?|字段|keys?|fields?)\s*(?:为|是|包括|如下)?\s*[:：]?\s*"
                          r"([\x60\w.-]+(?:\s*[,，、]\s*[\x60\w.-]+)+)",task)
        if names:
            keys = [k.strip("\x60") for k in re.split(r"\s*[,，、]\s*",names[1])]
    if strict and not keys:
        for match in re.finditer(r"(?im)^\s*[-*]?\s*['\x60]?([\w.-]+)['\x60]?\s*=\s*(?:<[^>]+>|value|数值|数字|[-+\d.])", task):
            if match[1].lower() not in {"key","键","键名"} and match[1] not in keys:
                keys.append(match[1])
    use_pair = strict or bool(keys) or any(Path(n).name in {"stats.json","report.md","statistics.json","estimates.json"}
                                           for n in files) or bool(cfg.get("auto_export"))
    return strict, keys or cfg.get("stats_keys", []), use_pair


def products(case, source, cfg, dest):
    strict, fields, paired = reporting(case, source, cfg)
    defaults = {"report": "report.md" if paired else "findings.md", "stats":"stats.json",
                **{k:k+".json" for k in ("missing","invalid_numeric","duplicates","outliers","unmatched")}}
    names = resolve_output_targets(case,dest,{**defaults,**{k:k for k in tables.EVIDENCE}})
    names = {k:names[k] for k in defaults}
    if len(set(names.values())) != len(names) or "result.json" in names.values():
        raise ValueError("统计产物重名")
    for target in names.values():
        if dest.resolve() not in (dest/target).resolve().parents:
            raise ValueError("统计产物路径越界")
    return strict, fields, paired or not allowed_files(case) or bool(cfg.get("analyses") or cfg.get("questions")), names


def infer_plan(case, task, inbox):
    analysis = case.get("analysis") if isinstance(case.get("analysis"),dict) else {}
    cfg = tables.options(analysis)
    requested_route = analysis.get("route",analysis.get("method",case.get("route",case.get("method"))))
    for field in ("analyses","questions","column_roles"):
        if field in case:
            cfg.setdefault(field,case[field])
    if "analyses" in cfg or "questions" in cfg:
        shared = {k:v for k,v in case.items() if k not in ("analyses","questions","analysis")}
        shared.update(cfg)
        source_plan = {k:v for k,v in shared.items() if k in (
            "dataset","measure","factor","sequence","unit","route","predictors","db_table","id","event","missing_codes",
            "stats_keys","bind","paired_with","predictor","analyses","questions","column_roles",
            "where","unit_column","subject","subject_key","condition")}
        jobs = []
        for item in tables.questions(source_plan):
            job = infer_plan(dict(case_id=case.get("case_id"),analysis=item,units=case.get("units",{})),task,inbox)
            if "id" in job:
                job["id_column"] = job.pop("id")
            jobs.append(job)
        return dict(analyses=jobs,auto_export=True,bind=source_plan.get("bind",{}),stats_keys=source_plan.get("stats_keys",[]))
    case = tables.options(case)
    for key in ("dataset","measure","factor","sequence","unit","route","predictors","db_table","id","event",
                "missing_codes","stats_keys","bind","paired_with","predictor","where","unit_column","subject","condition"):
        if key in case:
            cfg.setdefault(key,case[key])
    candidates = [p for p in inbox.rglob("*") if p.is_file() and p.suffix.lower() in (".csv",".tsv",".db",".sqlite",".sqlite3")]
    explicit = [p for p in candidates if p.name in task or p.relative_to(inbox).as_posix() == cfg.get("dataset")]
    source = explicit or [p for p in candidates if not re.search("dict|字典|meta|codebook",p.stem,re.I)]
    if not cfg.get("dataset"):
        if len(source) != 1:
            raise ValueError("请输入唯一主表名，禁止拼接多份观测")
        cfg["dataset"] = source[0].relative_to(inbox).as_posix()
    path = (inbox/cfg["dataset"]).resolve()
    if inbox.resolve() not in path.parents:
        raise ValueError("主表不在原始输入目录内")
    if path.suffix.lower() in (".db",".sqlite",".sqlite3") and not cfg.get("db_table"):
        with closing(readonly_db(path)) as db:
            names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
                     if not r[0].startswith("sqlite_")]
        names = [n for n in names if n in task] or names
        if len(names) != 1:
            raise ValueError("未指定数据库主表")
        cfg["db_table"] = names[0]
    rows, audit = scan(inbox, cfg)
    columns = list(audit["inventory"])
    def mentioned(keys):
        return [k for k in keys if re.search(r"(?<![a-zA-Z0-9_])"+re.escape(k)+r"(?![a-zA-Z0-9_])",task,re.I)]
    def unique(keys):
        choices = mentioned(keys) or keys
        return choices[0] if len(choices)==1 else None
    ids = [k for k in columns if re.fullmatch(r"(?:sample|row|record|obs|station|site)?[ _-]?id|编号|站号",k,re.I)]
    declared_ids = [k for k in columns if tables.role(cfg,k) in ("id","identifier","标识","编号")]
    if len(declared_ids)==1:
        cfg.setdefault("id",declared_ids[0])
    if "id" not in cfg and len(ids)==1 and all(r[ids[0]] for r in rows) and len({r[ids[0]] for r in rows})==len(rows):
        cfg["id"] = ids[0]
    unit_columns = [k for k in columns if k.lower() in ("unit","units","单位","测量单位")]
    others = [k for k in columns if k!=cfg.get("id") and k not in unit_columns]
    targets = [k for k in others if tables.role(cfg,k) in ("outcome","response","measure","因变量","指标")]
    if len(targets)==1:
        cfg.setdefault("measure",targets[0])
    roles = audit["inventory"]
    numeric = [k for k in others if roles[k]["numeric"] and roles[k]["numeric"] >= .7*roles[k]["nonempty"]]
    coded = [k for k in others if roles[k]["integer_factor"] and tables.role(cfg,k) not in ("numeric","continuous","连续")]
    declared = [k for k in others if tables.role(cfg,k) in ("categorical","factor","group","nominal","ordinal","分类","分组")]
    likely = [k for k in others if k != cfg.get("measure") and
              (k in coded or (k not in numeric and 2 <= roles[k]["levels"] <= min(12, len(rows)//2)))]
    factor = cfg.get("factor") or unique([k for k in declared if k!=cfg.get("measure")]) or unique([k for k in likely if re.search(
        r"group|type|class|zone|site|类别|组|站型|站点",k,re.I)]) or unique(likely)
    mode = cfg.get("route")
    if requested_route=="auto":
        mode = "diagnose" if factor else "describe"
    if not mode:
        rules = [(r"\bOLS\b|线性回归|regression", "ols"), ("Wilcoxon|符号秩","wilcoxon"),
                 ("配对|paired","paired"), ("Fisher","fisher"), ("卡方|chi.square","chi_square"),
                 ("列联","contingency"), ("Spearman","spearman"), ("Pearson","pearson"),
                 ("相关分析|correlation","correlation"), ("非参数|秩和|Mann.?Whitney|Kruskal","rank"),
                 ("Welch","welch"), ("Student","student"), ("t 检验|均值差|组间比较|方差分析|ANOVA","diagnose")]
        mode = next((name for pattern,name in rules if re.search(pattern,task,re.I)),
                    "diagnose" if factor and not re.search("仅描述|描述统计|descriptive",task,re.I) else "describe")
    long_pair = mode in PAIRED and cfg.get("subject")
    if long_pair:
        cfg.setdefault("condition",factor)
    elif mode in NUMERIC:
        cfg.pop("factor",None)
        marked = [k for k in others if tables.role(cfg,k) in ("predictor","covariate","自变量","协变量")]
        if marked and not any(cfg.get(k) for k in ("predictors","paired_with","predictor")):
            cfg["predictors"] = marked
        if not cfg.get("predictors") and (cfg.get("paired_with") or cfg.get("predictor")):
            cfg["predictors"] = [cfg.get("paired_with") or cfg["predictor"]]
    elif factor:
        cfg["factor"] = factor
    selected = [k for k in (others if mode in EVENT else numeric)
                if k != factor and k not in cfg.get("predictors",[])]
    continuous = [k for k in selected if k not in coded and k not in declared]
    y = cfg.get("measure") or unique(mentioned(selected)) or unique(continuous or selected)
    if not y and mode not in EVENT:
        air = [k for k in continuous or selected if re.fullmatch(
            r"(?:pm(?:[._]?2[._]?5|10)?|o3|ozone|flux|concentration|temperature|reading|value|浓度|读数|臭氧|气温|温度)",k,re.I)]
        y = unique(air)
    if not y:
        named = [k for k in selected if re.search(r"(?:因变量|结局|指标|目标|outcome|measure|response|y)\s*(?:为|是|[=:：])?\s*[\x60'\"]?"+re.escape(k),task,re.I)]
        y = unique(named)
    if not y:
        raise ValueError("无法确定要分析的观测列，请指定 measure")
    if mode in NUMERIC and not long_pair and not cfg.get("predictors"):
        xs = [k for k in numeric if k != y and k not in coded and k != factor and k not in declared]
        cfg["predictors"] = mentioned(xs) or xs
        low = [k for k in coded if k!=y and k not in declared and 2<=roles[k]["levels"]<=6]
        if not cfg["predictors"] and len(low)==1 and not case.get("factor"):
            cfg["predictors"] = low
        if not cfg["predictors"]:
            raise ValueError("未找到连续自变量，低基数整数按分类编码处理，请核对分组或显式指定 predictors")
    units = case.get("units",{})
    known = units.get(y) if isinstance(units,dict) else None
    selected_rows = select_rows(rows,columns,cfg)
    raw_units = measurement_units(selected_rows,columns,cfg,y)
    if len(raw_units)>1:
        raise ValueError(unit_error({y:raw_units}))
    unit = next(iter(raw_units),None)
    for text in (y,task):
        if unit:
            break
        # “95% 区间”是置信水平，不能据此把通量单位写成百分数。
        matches = set(re.findall(r"(?:[µμunm]?g/m[3³]|pp[mb]|°C|℃|\bK\b|%|nmol/m[²2]/s)",re.sub(r"\d\s*%","",text)))
        if len(matches)==1:
            unit = matches.pop()
    cfg.update(measure=y,route=mode,auto_export=True)
    cfg["warnings"] = tables.warnings(rows,cfg)
    cfg.setdefault("unit",known or unit or "未注明")
    aliases = {"report_path":"report","stats_path":"stats","report_file":"report","stats_file":"stats",
               "sample_size":"cohort.n","N":"cohort.n","signal":"estimates"}
    cfg.setdefault("bind",{}).update({k:aliases[k] for k in demands(case)[0] & aliases.keys() if k not in cfg.get("bind",{})})
    return cfg


def stat_sheet(used, flow, table, answer, cfg, requested):
    """Select numeric facts only. Resolve explicit names against measured quantities."""
    stats = {"n":len(used), "n_missing":len(flow["omitted"])-len(flow["invalid"]),
             "n_invalid":len(flow["invalid"]), "n_total":len(used)+len(flow["omitted"])}
    if cfg["route"] not in EVENT:
        v = [y for _, _, y in used]
        stats.update(mean=statistics.fmean(v), median=statistics.median(v), min=min(v), max=max(v))
        if len(v) > 1:
            stats["sd"] = statistics.stdev(v)
            stats["variance"] = statistics.variance(v)
            stats["q1"], _, stats["q3"] = statistics.quantiles(v,method="inclusive")
    aliases = {"N":"n","n_valid":"n","count":"n","std":"sd","std_dev":"sd","sample_sd":"sd",
               "missing_count":"n_missing","total_n":"n_total","overall_mean":"mean"}
    for name in ("n","mean","sd","median","min","max"):
        aliases[f"{name}_{cfg['measure']}"] = aliases[f"{cfg['measure']}_{name}"] = name
    if len(flow["sequence"]) == 2 and cfg["route"] not in EVENT:
        left, right = flow["sequence"]
        stats["mean_diff"] = table[left]["mean"]-table[right]["mean"]
        aliases.update(diff="mean_diff",difference="mean_diff",mean_difference="mean_diff")
    for i, (tag, row) in enumerate(table.items(),1):
        if not flow["sequence"]:
            break
        for key,val in row.items():
            if val is None:
                continue
            stats[f"group_{i}_{key}"] = val
            for alt in (f"{tag}_{key}",f"{key}_{tag}",f"group_{tag}_{key}",f"{key}{i}",f"{key}_{i}"):
                aliases.setdefault(alt,f"group_{i}_{key}")
    main = answer.get("full",{})
    if "contrasts" in main:
        for i, test in enumerate(main["contrasts"],1):
            stem = "" if len(main["contrasts"]) == 1 else f"pair_{i}_"
            stats.update({stem+k:v for k,v in {"mean_diff":test["gap"], "hedges_g":test["hedges_g"],
                         "ci_low":test["gap95"][0], "ci_high":test["gap95"][1], "welch_t":test["welch"]["t"],
                         "cohen_d":test["cohen_d"], "cliffs_delta":test["cliffs_delta"],
                         "student_t":test["student"]["t"],"student_p":test["student"]["p"],
                         "welch_p":test["welch"]["p"], "rank_p":test["rank"]["p"],
                         "df":test[answer["primary"]].get("df",test["welch"]["df"]),
                         "p_value":test[answer["primary"]]["p"], "holm_p":test[answer["primary"]]["holm"]}.items()})
        aliases.update(p="p_value",t="student_t" if answer["primary"]=="student" else "welch_t",
                       difference="mean_diff",mean_difference="mean_diff")
        diag = main["diagnostics"]
        if "welch_F" in diag:
            stats.update(welch_f=diag["welch_F"][0],welch_p=diag["welch_F"][3],rank_p=diag["kruskal"][1],
                         anova_f=diag["anova_F"][0],student_p=diag["anova_F"][3],kruskal_h=diag["kruskal"][0],
                         eta_squared=diag["eta_squared"],epsilon_squared=diag["epsilon_squared"])
            stats["p_value"] = stats[answer["primary"]+"_p"]
    elif "chi_p" in answer:
        stats.update({k:answer[k] for k in ("OR","RD","fisher_p","chi_square","chi_p","chi_df","cramers_v")
                      if answer.get(k) is not None})
        stats["p_value"] = answer["fisher_p" if answer["primary"]=="fisher" else "chi_p"]
        if "RD" in answer:
            stats.update(rd_low=answer["rd95_score"][0],rd_high=answer["rd95_score"][1],
                         or_low=answer["or95_log"][0],or_high=answer["or95_log"][1])
        aliases.update(odds_ratio="OR",risk_difference="RD")
    elif "paired_t" in answer:
        stats.update(mean_diff=answer["gap"],ci_low=answer["gap95"][0],ci_high=answer["gap95"][1],
                     cohen_d=answer["cohen_d"],hedges_g=answer["hedges_g"],paired_t=answer["paired_t"][0],
                     paired_p=answer["paired_t"][1],wilcoxon_w=answer["wilcoxon"][0],
                     wilcoxon_p=answer["wilcoxon"][1],p_value=answer[answer["primary"]][1])
    elif "pearson" in answer:
        test = answer[answer["primary"]]
        stats.update(r=test["r"],p_value=test["p"],pearson_r=answer["pearson"]["r"],spearman_r=answer["spearman"]["r"])
        if test["ci95"]:
            stats.update(ci_low=test["ci95"][0],ci_high=test["ci95"][1])
    elif "beta" in main:
        stats.update(r2=main["r2"],cook_cutoff=main["cutoff"],n_high_cook=len(answer["high_cook"]))
        if main["reset2"]:
            stats.update(reset2_f=main["reset2"][0],reset2_p=main["reset2"][3])
        for i,v in enumerate(main["beta"]):
            stats[f"beta_{i}"] = v
            stats[f"p_{i}"] = main["p"][i]
            stats[f"hc3_{i}"] = main["HC3"][i]
            stats[f"ci_low_{i}"],stats[f"ci_high_{i}"] = main["beta95"][i]
    aliases["p"] = "p_value"
    if not requested:
        return stats
    chosen = {}
    for key in requested:
        lookup = key if key in stats else aliases.get(key,key.lower())
        if lookup not in stats:
            raise ValueError("缺少契约统计量 "+key)
        chosen[key] = stats[lookup]
    return chosen


def locate(data, key):
    for step in key.split("."):
        data = data[int(step)] if isinstance(data, list) else data[step]
    return data


def level(raw):
    return re.sub(r"^([+-]?\d+)\.0+$", r"\1", str(raw).strip())


def marker(text):
    if re.fullmatch(r"[+-]?(?:0|[1-9]\d*)(?:\.\d*)?(?:[Ee][+-]?\d+)?", text):
        return Decimal(text)
    return text


def scan(source, cfg, snapshot=False, *, allow_empty=False):
    file = (source / cfg["dataset"]).resolve()
    if source.resolve() not in file.parents:
        raise ValueError("数据路径必须在输入内")
    before = fingerprint(file)
    sql, header_map = None, {}
    if file.suffix.lower() in (".db", ".sqlite", ".sqlite3"):
        sql = 'SELECT * FROM "' + cfg["db_table"].replace('"', '""') + '"'
        with closing(readonly_db(file)) as db:
            cursor = db.execute(sql)
            header, lines = [c[0] for c in cursor.description], list(cursor)
    else:
        header, lines, header_map = flight_io.read_delimited(file)
    if before != fingerprint(file) or (not lines and not allow_empty) or len(set(header)) != len(header):
        raise ValueError("原件发生变化、空表或重复列")
    if any(len(row) != len(header) for row in lines):
        raise ValueError("行列错位")
    blanks = {"", *(marker(str(code).strip()) for code in cfg.get("missing_codes", []))}
    def field(key, value):
        txt = "" if value is None else str(value).strip()
        return "" if key != cfg.get("id") and flight_io.is_missing(txt, blanks, marker) else txt
    rows = [{k: field(k, a) for k, a in zip(header, row)} for row in lines]
    profile = {}
    for col in header:
        values = [r[col] for r in rows if r[col]]
        distinct = set(values) if col == cfg.get("id") else set(map(level, values))
        coded = (2 <= len(distinct) <= min(12, len(values)//2)
                 and all(re.fullmatch(r"[+-]?\d+(?:\.0+)?", v) for v in distinct))
        profile[col] = dict(nonempty=len(values), levels=len(distinct), integer_factor=coded,
                            numeric=sum(isinstance(marker(v), Decimal) for v in values),
                            examples=list(dict.fromkeys(values))[:4])
    # Count exact source records before trimming, recoding sentinels or omitting incomplete rows.
    first, repeats = {}, []
    for pos, line in enumerate(lines, 1):
        signature = tuple((type(v),v) for v in line)
        seen = first.setdefault(signature, pos)
        if seen != pos:
            repeats.append([pos, seen])
    audit = dict(hash_before=before,hash_after=fingerprint(file),sql=sql,inventory=profile,
                 raw_n=len(rows),exact_duplicates=repeats,header_mapping=header_map)
    return (rows,audit,header,lines) if snapshot else (rows,audit)


def predictors(cfg):
    if cfg["route"] in PAIRED and cfg.get("subject"):
        return []
    xs = cfg.get("predictors")
    if xs is None:
        name = cfg.get("paired_with") or cfg.get("predictor")
        xs = [name] if name else []
    if not isinstance(xs, list) or not xs or len(set(xs)) != len(xs):
        raise ValueError("需要互异自变量 predictors")
    if cfg["route"] != "ols" and len(xs) != 1:
        raise ValueError("配对或相关分析只接受一个对应列")
    return xs


def outlier_rules(values):
    """Inclusive quartiles, median absolute deviation, no artificial MAD denominator."""
    if len(values) < 4:
        return lambda _: []
    q1, med, q3 = statistics.quantiles(values, method="inclusive")
    mad = statistics.median(abs(v-med) for v in values)
    def flags(v):
        hits = []
        if not q1-1.5*(q3-q1) <= v <= q3+1.5*(q3-q1):
            hits.append("tukey")
        if mad and .6744897501960817*abs(v-med)/mad >= 3.5:
            hits.append("modified_z")
        return hits
    return flags


def raw_ledgers(rows, cfg, audit=None):
    """Audit all original rows, even if another required column later excludes the row."""
    books = {k: [] for k in ("missing", "invalid_numeric", "duplicates", "outliers", "unmatched")}
    seen, classes, piles = {}, set(), defaultdict(list)
    paired_long = cfg["route"] in PAIRED and cfg.get("subject")
    factor = cfg.get("condition") if paired_long else cfg.get("factor") if cfg["route"] not in NUMERIC else None
    if not factor and cfg["route"] in GROUP.keys() | EVENT:
        options = []
        for field in rows[0]:
            v = [level(r[field]) for r in rows if r[field]]
            if (field not in (cfg.get("id"), cfg["measure"]) and 2 <= len(set(v)) <= min(12, len(v)//2)
                    and all(re.fullmatch(r"[+-]?\d+", t) for t in v)):
                options.append(field)
        if len(options) == 1:
            factor = options[0]
    planned = set(map(level, cfg.get("sequence", []))) if factor else set()
    repeats = dict(audit["exact_duplicates"]) if audit else {}
    fields = predictors(cfg) if cfg["route"] in NUMERIC else []
    if cfg["route"] not in EVENT:
        fields = [*fields, cfg["measure"]]
    for n, row in enumerate(rows, 1):
        key = row.get(cfg.get("id"), str(n))
        empty = [k for k, v in row.items() if not v]
        if empty:
            books["missing"].append([n, key, empty])
        original = repeats.get(n, n) if audit else seen.setdefault(tuple(row.items()), n)
        if original != n:
            books["duplicates"].append([n, key, original])
        group = level(row.get(factor, ""))
        classes.add(group)
        if not key or (factor and (not group or (planned and group not in planned))):
            books["unmatched"].append([n, key, group, "编号或组别不匹配"])
        for col in fields:
            if not row.get(col):
                continue
            try:
                x = reading(row[col])
                piles[group, col].append((n, key, x))
            except ValueError:
                books["invalid_numeric"].append([n, key, col, row[col]])
    for tag in sorted(planned-classes):
        books["unmatched"].append([None, None, tag, "预定组缺失"])
    for (group,col), series in piles.items():
        flag = outlier_rules([v for _,_,v in series])
        for n,key,x in series:
            hits = flag(x)
            if hits:
                books["outliers"].append([n,key,col,x,group,hits])
    return books


def summarize(used, order, cfg):
    groups = {g: [y for _, x, y in used if x[0] == g] for g in order} if order else {"全部": [y for _, _, y in used]}
    if cfg["route"] in EVENT:
        focus = level(cfg["event"]) if "event" in cfg else sorted({y for _,_,y in used})[0]
        return {k: {"n": len(v), "events": v.count(focus)} for k, v in groups.items()}
    return {k: dict(n=len(v), mean=statistics.fmean(v), median=statistics.median(v),
                    sd=statistics.stdev(v) if len(v) > 1 else None) for k, v in groups.items()}


def narrative(cfg, sample, table, result, caveat="", record=None):
    """Render only selected scalars. No raw Python containers enter the report."""
    def show(x):
        return "不可估" if x is None else f"{x:.7g}"
    def ci(values):
        return "不可估" if values is None else f"{show(values[0])} 至 {show(values[1])}"
    def safe(x):
        return str(x).replace("|", r"\|").replace("\n", " ").replace("\r", " ")
    def evidence(p):
        return "有统计证据支持差异" if p<.05 else "尚无充分证据支持差异"
    unit, route = safe(cfg["unit"]), cfg["route"]
    invalid = len(sample["invalid"])
    body = [f"# {safe(cfg['measure'])}（{unit}）", "", "## 样本与分组总表", "",
            f"纳入 {sample['n']} 个观测，因缺测排除 {len(sample['omitted'])-invalid} 个，"
            f"因非法或非有限读数排除 {invalid} 个。"]
    if route in EVENT:
        body.extend(["", "|组别|总数|目标事件数|事件率|", "|---|---:|---:|---:|"])
        for g,r in table.items():
            body.append(f"|{safe(g)}|{r['n']}|{r['events']}|{r['events']/r['n']:.2%}|")
    else:
        body.extend(["", "|组别|样本量|均值|样本标准差|中位数|", "|---|---:|---:|---:|---:|"])
        for g,r in table.items():
            body.append(f"|{safe(g)}|{r['n']}|{show(r['mean'])}|{show(r['sd'])}|{show(r['median'])}|")
    body.extend(["", "## 推断与效应量", ""])
    if caveat:
        body.append("仅报告描述结果。" + caveat)
    elif route=="describe":
        body.append("按任务仅描述观测分布，不作显著性推断。")
    elif route in EVENT:
        fisher = result["primary"]=="fisher"
        p = result["fisher_p" if fisher else "chi_p"]
        method = "双侧 Fisher 精确检验" if fisher else f"Pearson 卡方检验（χ²={show(result['chi_square'])}）"
        body.append(f"目标事件为 {safe(result['event'])}。{method} p={show(p)}，{evidence(p)}。"
                    f"Cramér’s V={show(result['cramers_v'])}。")
        if not fisher and result["min_expected"]<5:
            body.append("最小期望频数低于 5，卡方近似可能不稳。")
        if "RD" in result:
            body.append(f"首组对次组的比值比为 {show(result['OR'])}，95% 区间为 {ci(result['or95_log'])}。"
                        f"风险差为 {show(result['RD'])}，95% 区间为 {ci(result['rd95_score'])}。")
            if result["ci_offset"]:
                body.append("列联表含零格，仅在比值比区间中各格加 0.5。")
    elif route in PAIRED:
        test = result["primary"]
        name = "配对 t" if test=="paired_t" else "Wilcoxon 符号秩"
        p = result[test][1]
        body.append(f"同一行的结局减 {safe(sample['columns'][0])}，平均配对差为 {show(result['gap'])} {unit}，"
                    f"95% t 区间为 {ci(result['gap95'])} {unit}。{name}检验 p={show(p)}，{evidence(p)}。"
                    f"按差值标准差计算的 Cohen’s d={show(result['cohen_d'])}，Hedges’ g={show(result['hedges_g'])}。")
    elif route in CORR:
        name = result["primary"]
        test = result[name]
        body.append(f"{safe(sample['columns'][0])} 与结局的 {name.title()} 相关系数为 {show(test['r'])}，"
                    f"双侧 p={show(test['p'])}，Fisher 变换近似 95% 区间为 {ci(test['ci95'])}。"
                    "秩相关区间为大样本近似，小样本需谨慎解释。")
    elif route=="ols":
        full = result["full"]
        body.append(f"线性回归 R²={show(full['r2'])}。下列系数均以 {unit} 为响应单位。")
        for j,k in enumerate(["截距", *sample["columns"]]):
            body.append(f"- {safe(k)} 的系数为 {show(full['beta'][j])}，HC3 标准误 {show(full['HC3'][j])}，"
                        f"95% 区间为 {ci(full['beta95'][j])}，p={show(full['p'][j])}。")
        reset = full["reset2"]
        if reset:
            verdict = "需检查非线性或遗漏项" if reset[3]<.05 else "未检出明确的函数形式偏差"
            body.append(f"Ramsey RESET-2 检验 F({reset[1]}, {reset[2]})={show(reset[0])}，p={show(reset[3])}，{verdict}。")
        else:
            body.append("Ramsey RESET-2 增广模型秩亏或饱和，无法估计。")
    else:
        full, primary = result["full"], result["primary"]
        diag = full["diagnostics"]
        name = {"student":"Student t","welch":"Welch t","rank":"Mann–Whitney U"}[primary]
        body.append(result["decision"])
        sw = "、".join(f"{safe(g)} 组 {show(r['shapiro'][1] if r['shapiro'] else None)}"
                       for g,r in full["descriptive"].items())
        body.append(f"Shapiro–Wilk 检验 p 值为 {sw}。Levene 检验 p={show(diag['levene'][1] if diag['levene'] else None)}。")
        if "anova_F" in diag:
            method, key = {"student":("单因素 ANOVA","anova_F"),"welch":("Welch ANOVA","welch_F"),
                           "rank":("Kruskal–Wallis","kruskal")}[primary]
            overall = diag[key]
            body.append(f"{method} 总体检验统计量为 {show(overall[0])}，p={show(overall[-1])}，{evidence(overall[-1])}。"
                        f"均值分解 η²={show(diag['eta_squared'])}，秩效应 ε²={show(diag['epsilon_squared'])}。")
        body.append(f"组对按前组减后组计算，主检验为 {name}，组对 p 值经 Holm 校正。")
        for row in full["contrasts"]:
            label = " 与 ".join(map(safe,row["order"]))
            p = row[primary]["holm"]
            body.append(f"- {label} 的均值差为 {show(row['gap'])} {unit}，95% 区间为 {ci(row['gap95'])} {unit}。"
                        f"Cohen’s d={show(row['cohen_d'])}，Hedges’ g={show(row['hedges_g'])}，"
                        f"Cliff’s δ={show(row['cliffs_delta'])}。校正 p={show(p)}，{evidence(p)}。")
    body.extend(["", "## 敏感性对照", ""])
    if record:
        counts, alt = record["ledger_counts"],record["duplicate_sensitivity"]["drop_exact"]
        body.append(f"原表有 {counts['duplicates']} 条完全重复记录，主分析保留。仅保留首条后纳入 {alt['n']} 个观测。"
                    f"原始数值列标记 {counts['outliers']} 个离群读数，主分析保留。")
        if "grouping" in alt:
            field = "events" if route in EVENT else "mean"
            what = "事件数" if route in EVENT else f"均值（{unit}）"
            body.append("去重后的"+what+"为"+"、".join(f"{safe(g)} 组 {show(r[field])}" for g,r in alt["grouping"].items())+"。")
            other = alt["estimates"]
            if "undefined" in other:
                body.append("去重后不可估。" + other["undefined"])
            elif route in GROUP:
                for row in other["full"]["contrasts"]:
                    label = " 与 ".join(map(safe,row["order"]))
                    body.append(f"- 去重后 {label} 的均值差为 {show(row['gap'])} {unit}，"
                                f"95% 区间为 {ci(row['gap95'])} {unit}。")
            elif route=="ols":
                body.append("去重后按相同顺序拟合，系数为 " + "、".join(map(show,other["full"]["beta"])) + "。")
            elif route in PAIRED:
                body.append(f"去重后平均配对差为 {show(other['gap'])} {unit}。")
            elif route in CORR:
                body.append(f"去重后 {other['primary'].title()} 相关系数为 {show(other[other['primary']]['r'])}。")
            elif route in EVENT:
                body.append(f"去重后 Cramér’s V={show(other['cramers_v'])}。")
    if "refit" in result:
        stress = result["refit"]
        if route=="ols":
            body.append(f"Cook 距离超过 4/n 的观测共 {len(result['high_cook'])} 个。")
        else:
            body.append(f"组内 Tukey 或修正 Z 规则标记 {len(result['flagged'])} 个有效观测。")
        if "undefined" in stress:
            body.append("敏感性重算不可估。" + stress["undefined"])
        elif "contrasts" in stress:
            for row in stress["contrasts"]:
                body.append(f"- 去除标记值后，{' 与 '.join(map(safe,row['order']))} 的均值差为 {show(row['gap'])} {unit}。")
        elif "beta" in stress:
            body.append("剔除后按相同顺序重拟合，系数为 " + "、".join(map(show,stress["beta"])) + "。")
    body.extend(["", "## 方法局限", "",
                 "推断要求观测或配对单元独立。完整案例分析可能受缺测机制影响，预检结果也受样本量影响。"
                 "均值差区间描述原单位差异，秩检验针对分布。未检出差异不能证明等效，观察关联不能确定因果。"])
    return "\n".join(body) + "\n"


def cohort(rows, inventory, cfg):
    mode, target = cfg["route"], cfg["measure"]
    if mode not in GROUP.keys() | EVENT | NUMERIC | {"describe"} or not cfg["unit"].strip():
        raise ValueError("请预定推断方法和单位")
    if mode in NUMERIC:
        xs = predictors(cfg)
        if any(tables.role(cfg,k) in ("categorical","factor","group","nominal","ordinal","分类","分组") for k in xs):
            raise ValueError("分类编码不可直接作为连续自变量")
    elif mode == "describe":
        xs = [cfg["factor"]] if cfg.get("factor") else []
    else:
        candidates = [k for k, p in inventory.items() if p["integer_factor"] and k not in (target, cfg.get("id"))]
        if "factor" not in cfg and len(candidates) != 1:
            raise ValueError("请按字典指定唯一分组列 factor")
        xs = [cfg["factor"] if "factor" in cfg else candidates[0]]
    if target in xs or cfg.get("id") in xs:
        raise ValueError("变量角色冲突")
    used, dropped, seen, invalid = [], [], set(), []
    for pos, row in enumerate(rows, 1):
        label = row[cfg["id"]] if cfg.get("id") else str(pos)
        if not label or label in seen:
            raise ValueError("独立观测键缺失或重复")
        seen.add(label)
        if any(not row[c] for c in xs + [target]):
            dropped.append(label)
            continue
        try:
            factors = [float(row[c]) for c in xs] if mode in NUMERIC else [level(row[c]) for c in xs]
            y = level(row[target]) if mode in EVENT else float(row[target])
            if any(isinstance(v, float) and not math.isfinite(v) for v in [*factors,y]):
                raise ValueError
        except ValueError:
            invalid.append(label)
            dropped.append(label)
            continue
        used.append((label, factors, y))
    if not used:
        raise ValueError("非有限或非法数值，无可用观测" if invalid else "无可用观测")
    levels = []
    if mode not in NUMERIC and xs:
        actual = {v[0] for _, v, _ in used}
        levels = list(map(level, cfg.get("sequence", sorted(actual))))
        if set(levels) != actual or len(levels) != len(actual) or (mode != "describe" and len(levels) < 2):
            raise ValueError("组序与有效组别不符")
    return used, dict(columns=xs, sequence=levels, omitted=dropped, invalid=invalid, n=len(used))


def holm_family(rows, slot):
    last = 0.0
    for i, item in enumerate(sorted(rows, key=lambda r: r[slot]["p"])):
        last = min(1.0, max(last, (len(rows)-i)*item[slot]["p"]))
        item[slot]["holm"] = last


def means_and_ranks(groups, preset):
    if any(len(v) < 2 or np.ptp(v) == 0 for v in groups.values()):
        raise ValueError("两轨比较需要每组至少两条且有组内变异")
    design, pairs = {}, []
    for label, v in groups.items():
        n = len(v)
        sw = st.shapiro(v) if 3 <= n <= 5000 else None
        design[label] = dict(n=n, mean=float(np.mean(v)), sd=float(np.std(v, ddof=1)),
                             median=float(np.median(v)), shapiro=list(map(float, sw)) if sw else None)
    with np.errstate(invalid="ignore", divide="ignore"):
        lv = st.levene(*groups.values(), center="median")
    diagnostics = dict(levene=list(map(float, lv)) if np.isfinite(lv).all() else None)
    normal = all(x["shapiro"] and x["shapiro"][1] >= .05 for x in design.values())
    equal = diagnostics["levene"] and diagnostics["levene"][1] >= .05
    if preset == "diagnose":
        diagnostics["selected"] = ("student" if equal else "welch") if normal else "rank"
    else:
        diagnostics["selected"] = GROUP[preset]
    for a, b in itertools.combinations(groups, 2):
        u, v = groups[a], groups[b]
        m, n = len(u), len(v)
        delta = design[a]["mean"] - design[b]["mean"]
        x, y = design[a]["sd"]**2/m, design[b]["sd"]**2/n
        dof = (x+y)**2 / (x*x/(m-1)+y*y/(n-1))
        se = math.sqrt(x+y)
        half = st.t.ppf(.975, dof)*se
        t = delta/se
        pooled = math.sqrt(((m-1)*m*x+(n-1)*n*y)/(m+n-2))
        g = (1-3/(4*(m+n-2)-1))*delta/pooled
        width = st.norm.ppf(.975)*math.sqrt(1/m+1/n+g*g/(2*(m+n-2)))
        r = st.mannwhitneyu(u, v, alternative="two-sided", method="asymptotic", use_continuity=True)
        student_se = pooled*math.sqrt(1/m+1/n)
        student_half = st.t.ppf(.975,m+n-2)*student_se
        student = dict(t=delta/student_se, df=m+n-2, p=2*st.t.sf(abs(delta/student_se),m+n-2),
                       gap95=[delta-student_half,delta+student_half])
        welch = dict(t=t, df=dof, p=2*st.t.sf(abs(t), dof), gap95=[delta-half, delta+half])
        pairs.append(dict(order=[a, b], gap=delta, gap95=(student if diagnostics["selected"]=="student" else welch)["gap95"],
                          cohen_d=delta/pooled, hedges_g=g, cliffs_delta=2*float(r.statistic)/(m*n)-1,
                          g95_normal=[g-width, g+width], welch=welch, student=student,
                          rank=dict(U=float(r.statistic), p=float(r.pvalue), superiority=float(r.statistic)/(m*n))))
    for key in ("welch", "student", "rank"):
        holm_family(pairs, key)
    if len(groups) > 2:
        k = len(groups)
        w = np.array([p["n"]/p["sd"]**2 for p in design.values()])
        mu = np.array([p["mean"] for p in design.values()])
        correction = sum((1-w[i]/sum(w))**2/(len(v)-1) for i, v in enumerate(groups.values()))/(k*k-1)
        f = np.sum(w*(mu-np.average(mu, weights=w))**2)/(k-1)/(1+2*(k-2)*correction)
        df2 = 1/(3*correction)
        vectors = list(groups.values())
        raw = np.concatenate(vectors)
        ss = sum(len(v)*(np.mean(v)-raw.mean())**2 for v in vectors)
        h, hp = st.kruskal(*vectors)
        classic, cp = st.f_oneway(*vectors)
        diagnostics.update(welch_F=[f,k-1,df2,st.f.sf(f,k-1,df2)], anova_F=[classic,k-1,len(raw)-k,cp],
                           kruskal=[h,hp], eta_squared=ss/np.sum((raw-raw.mean())**2),
                           epsilon_squared=max(0.,(h-k+1)/(len(raw)-k)))
    return dict(descriptive=design, diagnostics=diagnostics, contrasts=pairs)


def dual_path(used, levels, preset):
    groups = {g: [y for _, z, y in used if z[0] == g] for g in levels}
    full = means_and_ranks(groups, preset)
    selected = full["diagnostics"]["selected"]
    why = ("各组正态性预检通过时，按方差齐性选择等方差或 Welch 检验，否则采用秩检验。"
           if preset == "diagnose" else "主方法预先指定，诊断用于说明局限。")
    checks = {g:outlier_rules(v) for g,v in groups.items()}
    flags = [i for i,z,v in used if checks[z[0]](v)]
    iqr = [i for i,z,v in used if "tukey" in checks[z[0]](v)]
    alternate = {g: [y for i, z, y in used if z[0] == g and i not in flags] for g in levels}
    try:
        stress = means_and_ranks(alternate, selected) if flags else {"same_cohort": True}
    except ValueError as exc:
        stress = {"undefined": str(exc)}
    return dict(full=full, beyond_iqr=iqr, flagged=flags, refit=stress, primary=selected, decision=why)


def event_table(used, levels, focus):
    events = {y for _, _, y in used}
    if len(levels) != 2 or len(events) != 2 or focus not in events:
        raise ValueError("须为两组二分类且指明事件值")
    grid = []
    for label in levels:
        vec = [y == focus for _, z, y in used if z[0] == label]
        grid.append([sum(vec), len(vec)-sum(vec)])
    (a, b), (c, d) = grid
    odds, p = st.fisher_exact(grid, alternative="two-sided")
    change = .5 if min(a, b, c, d) == 0 else 0
    z = st.norm.ppf(.975)
    lor = math.log((a+change)*(d+change)/((b+change)*(c+change)))
    width = z*math.sqrt(sum(1/(k+change) for k in (a, b, c, d)))
    x, y = a/(a+b), c/(c+d)
    def score(k, n):
        frac = k/n
        center = (k+z*z/2)/(n+z*z)
        span = z*math.sqrt(k*(1-frac)+z*z/4)/(n+z*z)
        return center-span, center+span
    l1, h1 = score(a, a+b)
    l2, h2 = score(c, c+d)
    return dict(event=focus, counts=grid, fisher_p=float(p), OR=float(odds) if math.isfinite(odds) else None,
                or95_log=[math.exp(lor-width), math.exp(lor+width)], ci_offset=change,
                RD=x-y, rd95_score=[x-y-math.hypot(x-l1, y-h2), x-y+math.hypot(h1-x, y-l2)])


def categorical(used, levels, cfg):
    events = sorted({y for _,_,y in used})
    focus = level(cfg["event"]) if "event" in cfg else events[0]
    if focus not in events or len(events) < 2:
        raise ValueError("事件缺失或结局零方差")
    events = [focus] + [v for v in events if v != focus]
    counts = [[sum(x[0]==g and y==e for _,x,y in used) for e in events] for g in levels]
    chi, p, df, expected = st.chi2_contingency(counts, correction=False)
    size = min(len(levels)-1,len(events)-1)
    binary = len(levels)==len(events)==2
    route = cfg["route"]
    if route=="fisher" and (not binary or "event" not in cfg):
        raise ValueError("Fisher 需两组二分类并指定 event")
    if route=="contingency":
        route = "fisher" if binary and expected.min()<5 else "chi_square"
    answer = dict(primary=route,event=focus,events=events,counts=counts,chi_square=chi,chi_p=p,chi_df=int(df),
                  min_expected=float(expected.min()),cramers_v=math.sqrt(chi/(len(used)*size)))
    if binary:
        answer.update(event_table(used, levels, focus))
    return answer


def paired_or_correlation(used, mode):
    x = np.array([a[0] for _,a,_ in used])
    y = np.array([v for _,_,v in used])
    n = len(x)
    if n < 3:
        raise ValueError("配对与相关分析需要至少三条完整观测")
    def normal(v):
        return list(map(float,st.shapiro(v))) if n<=5000 and np.ptp(v) else None
    if mode in PAIRED:
        diff = y-x
        if not np.ptp(diff):
            raise ValueError("配对差值零方差，无法估计检验和标准化效应")
        sw = normal(diff)
        primary = ("paired_t" if sw and sw[1]>=.05 else "wilcoxon") if mode=="paired" else mode
        gap, sd = float(np.mean(diff)), float(np.std(diff,ddof=1))
        half = st.t.ppf(.975,n-1)*sd/math.sqrt(n)
        d = gap/sd
        return dict(primary=primary,shapiro=sw,gap=gap,gap95=[gap-half,gap+half],cohen_d=d,
                    hedges_g=d*(1-3/(4*(n-1)-1)),paired_t=list(map(float,st.ttest_rel(y,x))),
                    wilcoxon=list(map(float,st.wilcoxon(diff))))
    if not np.ptp(x) or not np.ptp(y):
        raise ValueError("相关变量零方差，无法估计相关系数")
    sw = [normal(x), normal(y)]
    primary = ("pearson" if all(v and v[1]>=.05 for v in sw) else "spearman") if mode=="correlation" else mode
    answer = dict(primary=primary,shapiro=sw)
    for key,method in (("pearson",st.pearsonr),("spearman",st.spearmanr)):
        r,p = map(float,method(x,y))
        ci = None
        if n>3:
            half = st.norm.ppf(.975)/math.sqrt(n-3)
            ci = [r,r] if abs(r)>=1 else [math.tanh(math.atanh(r)+z) for z in (-half,half)]
        answer[key] = dict(r=r,p=p,ci95=ci)
    return answer


def fitted_model(used):
    mat = np.array([[1.0, *v] for _, v, _ in used])
    y = np.array([row[2] for row in used])
    n, p = mat.shape
    if n <= p+1 or np.linalg.matrix_rank(mat) != p or np.ptp(y) == 0:
        raise ValueError("残差自由度不足、秩亏或因变量恒定")
    q, r = np.linalg.qr(mat)
    beta = np.linalg.solve(r, q.T @ y)
    mu = mat @ beta
    e = y-mu
    rss = e @ e
    lev = (q*q).sum(axis=1)
    if np.any(lev >= 1-1e-12) or rss <= np.finfo(float).eps*np.sum((y-y.mean())**2):
        raise ValueError("杠杆为一或完全拟合，HC3 不可估计")
    influence = np.linalg.solve(r, q.T)*(e/(1-lev))
    se = np.linalg.norm(influence, axis=1)
    if np.any(se == 0):
        raise ValueError("标准误为零")
    dw = (e/(1-lev))**2*lev*(n-p)/(p*rss)
    extended = np.column_stack((mat, (mu-mu.mean())**2))
    reset = None
    if np.linalg.matrix_rank(extended) > p:
        diff = y - extended @ np.linalg.lstsq(extended, y, rcond=None)[0]
        rss2 = diff @ diff
        if rss2 > np.finfo(float).eps*rss:
            f = max(0., (rss-rss2)*(n-p-1)/rss2)
            reset = [f, 1, n-p-1, st.f.sf(f, 1, n-p-1)]
    ci = st.t.ppf(.975, n-p)*se
    return dict(n=n, df=n-p, beta=beta.tolist(), HC3=se.tolist(), p=(2*st.t.sf(abs(beta/se), n-p)).tolist(),
                beta95=np.column_stack((beta-ci, beta+ci)).tolist(), r2=1-rss/np.sum((y-y.mean())**2),
                cook_d={row[0]: float(d) for row, d in zip(used, dw)}, cutoff=4/n, reset2=reset)


def regression(used):
    full = fitted_model(used)
    drop = [k for k, v in full["cook_d"].items() if v > full["cutoff"]]
    try:
        fit = fitted_model([r for r in used if r[0] not in drop]) if drop else {"same_cohort": True}
    except ValueError as exc:
        fit = {"undefined": str(exc)}
    return dict(full=full, high_cook=drop, refit=fit)


def analyze(used, sample, cfg, table):
    global np, st
    route = cfg["route"]
    if route=="describe":
        return {"descriptive_only":True}
    if route in GROUP and any(r["sd"] in (0,None) for r in table.values()):
        raise ValueError("零方差或组内样本不足，无法可靠估计标准化效应和区间。")
    np, st = libraries()
    if route in EVENT:
        return categorical(used,sample["sequence"],cfg)
    if route=="ols":
        return regression(used)
    if route in PAIRED | CORR:
        return paired_or_correlation(used,route)
    return dual_path(used,sample["sequence"],route)


def duplicate_comparison(used, sample, cfg, table, books):
    repeats = {label for _,label,_ in books["duplicates"]}
    kept = [r for r in used if r[0] not in repeats]
    alt = dict(n=len(kept))
    if len(kept)==len(used):
        alt["same_cohort"] = True
    else:
        alt["grouping"] = summarize(kept,sample["sequence"],cfg)
        try:
            alt["estimates"] = analyze(kept,sample,cfg,alt["grouping"])
        except (ValueError, RuntimeError, ImportError) as exc:
            alt["estimates"] = {"undefined":str(exc)}
    return dict(policy="retain",retain=dict(n=len(used),grouping=table),drop_exact=alt)


def combined_stats(contexts,fields):
    """首问保留旧键，多问允许用 问题标识.统计键 逐一绑定。"""
    def stats(ctx,keys):
        cfg,used,_,record = ctx
        return stat_sheet(used,record["cohort"],record["grouping"],record["estimates"],cfg,keys)
    if len(contexts)==1:
        return stats(contexts[0],fields)
    index = {c[0]["analysis_id"]:c for c in contexts}
    result = {}
    if fields:
        for key in fields:
            label,sep,field = key.partition(".")
            ctx = index[label] if sep and label in index else contexts[0]
            if not sep or label not in index:
                field = key
            result[key] = stats(ctx,[field])[field]
    else:
        result.update(stats(contexts[0],[]))
        for tag,ctx in index.items():
            result.update({tag+"."+key:v for key,v in stats(ctx,[]).items()})
    return result


def combined_report(contexts):
    sections = []
    for cfg,_,_,record in contexts:
        fit = record["estimates"]
        body = narrative(cfg,record["cohort"],record["grouping"],fit,fit.get("undefined",""),record)
        if len(contexts)>1:
            body = "# "+cfg["analysis_id"]+" · "+body[2:]
        if record["warnings"]:
            body += "\n## 字段复查\n\n"+"\n".join("- "+w for w in record["warnings"])+"\n"
        sections.append(body)
    return "\n".join(sections)


@publish_guard
def execute(design, source, dest):
    if __package__:
        from .estimate_replay import reconcile
    else:
        from estimate_replay import reconcile
    case = decode(source / "case.json")
    keys, files = demands(case)
    if source.resolve() in (dest.resolve(), *dest.resolve().parents):
        raise ValueError("输出不可覆盖输入")
    dest.mkdir(exist_ok=True, parents=True)
    result = dict.fromkeys(sorted(keys))
    result.update(case_id=case["case_id"], status="partial", uncertainty=["待复算"])
    checkpoint(dest, result)
    try:
        plan = decode(design)
        jobs = tables.questions(plan)
        strict,fields,paired,targets = products(case,source,plan,dest)
        for path in targets.values():
            (dest/path).parent.mkdir(parents=True,exist_ok=True)
        rows,log,header,raw = scan(source,jobs[0],snapshot=True)
        result.update(raw_audit=log,design_sha=fingerprint(design),report=targets["report"],ledgers={})
        contexts,problems = [],[]
        for i,cfg in enumerate(jobs):
            books = raw_ledgers(rows,cfg,log)
            if i==0:
                for book,entries in books.items():
                    name = targets[book]
                    (dest/name).write_bytes(tables.packed(entries))
                    result["ledgers"][book] = name
                checkpoint(dest,result)
            used,sample = cohort(rows,log["inventory"],cfg)
            group_table = summarize(used,sample["sequence"],cfg)
            try:
                fit = analyze(used,sample,cfg,group_table)
            except (ValueError,RuntimeError,ImportError) as exc:
                problems.append(str(exc))
                fit = {"undefined":str(exc)}
            record = dict(analysis_id=cfg["analysis_id"],measure=cfg["measure"],route=cfg["route"],unit=cfg["unit"],
                          cohort=sample,grouping=group_table,estimates=fit,warnings=tables.warnings(rows,cfg),
                          outlier_policy="flag_and_retain",ledger_counts={k:len(v) for k,v in books.items()},
                          duplicate_sensitivity=duplicate_comparison(used,sample,cfg,group_table,books))
            contexts.append((cfg,used,books,record))
        result.update(contexts[0][3])
        result["analyses"] = [c[3] for c in contexts]
        result["warnings"] = list(dict.fromkeys(w for c in contexts for w in c[3]["warnings"]))
        outputs,refs = tables.export(header,raw,rows,log,contexts)
        result.update(refs)
        for file,body in outputs.items():
            if file in targets.values():
                raise ValueError("证据附件与报告或账本重名 "+file)
            (dest/file).parent.mkdir(parents=True,exist_ok=True)
            (dest/file).write_bytes(body)
        report = dest/targets["report"]
        if paired:
            sheet = combined_stats(contexts,fields)
            result["stats"] = targets["stats"]
            (dest/result["stats"]).write_bytes(tables.packed(sheet))
            for k in keys & set(sheet):
                if result.get(k) is None:
                    result[k] = sheet[k]
        if strict:
            report.write_bytes("".join(f"{k} = {json.dumps(v,allow_nan=False)}\n" for k,v in sheet.items()).encode())
            check_report_trace(report,dest/result["stats"])
        else:
            report.write_bytes(combined_report(contexts).encode())
        for key,field in plan.get("bind",{}).items():
            if key in keys and result[key] is None:
                result[key] = locate(result,field)
        checkpoint(dest,result)
        reconcile(design,source,dest)
        present = {"result.json",result["report"],*result["ledgers"].values(),*outputs}
        if paired:
            present.add(result["stats"])
        missing = problems+[k for k in keys-{"all_present","delivery_audit"} if result.get(k) is None]
        missing.extend(n for n in files if isinstance(n, str) and n not in present)
        result.update(status="partial" if missing else "completed", uncertainty=missing)
        checkpoint(dest, result)
        return 2 if missing else 0
    except Exception as exc:
        result.update(status="partial", uncertainty=[str(exc)])
        checkpoint(dest, result)
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    if __package__:
        from .flight_io import entry_tools
    else:
        from flight_io import entry_tools
    entry_tools(infer_plan)
    if auto_requested():
        sys.exit(auto_run(execute,"hypothesis.json",infer_plan))
    sys.exit(run_cli(execute, **vars(switches())))
