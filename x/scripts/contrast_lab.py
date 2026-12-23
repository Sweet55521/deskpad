import sys; sys.dont_write_bytecode = True
import argparse
import csv
import itertools
import io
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
    from .flight_io import contract, load_json as decode, publish_guard, read_text, run_cli, sha as fingerprint, stamp as checkpoint
    from .flight_io import allowed_files, auto_requested, auto_run, resolve_output_targets
else:
    from flight_io import contract, load_json as decode, publish_guard, read_text, run_cli, sha as fingerprint, stamp as checkpoint
    from flight_io import allowed_files, auto_requested, auto_run, resolve_output_targets

REPORT_RULE = ('最高优先级：case.json["output_contract"] 的报告格式严格高于一切默认叙述模板。'
               '合同或 task.md 要求逐行 key = value 时，report.md 只写 stats.json 同名同值契约行，'
               '禁止额外数字、百分比、样本量句和统计总表。')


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
    hints = policy+"\n"+task
    strict = bool(re.search(r"(?:key|键名?|字段名?)[>\x60\]\s]*(?:=|＝)[<\x60\[\s]*(?:value|数?值|数字)|"
                            r"key[_ -]?value|逐行键值|禁止未溯源数字|no untraced numbers", hints, re.I))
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
                **{k:k+".json" for k in ("missing","duplicates","outliers","unmatched")}}
    names = resolve_output_targets(case,dest,defaults)
    if len(set(names.values())) != len(names) or "result.json" in names.values():
        raise ValueError("统计产物重名")
    for target in names.values():
        if dest.resolve() not in (dest/target).resolve().parents:
            raise ValueError("统计产物路径越界")
    return strict, fields, paired, names


def infer_plan(case, task, inbox):
    cfg = dict(case.get("analysis", {})) if isinstance(case.get("analysis"),dict) else {}
    for key in ("dataset","measure","factor","sequence","unit","route","predictors","db_table","id","event","missing_codes","stats_keys","bind"):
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
        if Path(str(path)+"-wal").exists():
            raise ValueError("需提供已合并 WAL 的只读快照")
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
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
    if "id" not in cfg and len(ids)==1 and len({r[ids[0]] for r in rows}) == len(rows):
        cfg["id"] = ids[0]
    others = [k for k in columns if k != cfg.get("id")]
    counts = {k:{r[k] for r in rows if r[k]} for k in others}
    numeric = [k for k in others if counts[k] and all(isinstance(marker(x),Decimal) for x in counts[k])]
    likely = [k for k in others if 2 <= len(counts[k]) <= min(12,len(rows)//2) and
              (k not in numeric or audit["inventory"][k]["integer_factor"])]
    likely = [k for k in likely if k != cfg.get("measure") and (k not in numeric or len(numeric)>1)]
    factor = cfg.get("factor") or unique([k for k in likely if re.search(r"group|type|class|zone|site|类别|组|站型|站点",k,re.I)]) or unique(likely)
    mode = cfg.get("route")
    if not mode:
        mode = ("ols" if re.search(r"\bOLS\b|线性回归|regression", task,re.I) else
                "fisher" if re.search("fisher|列联",task,re.I) else
                "rank" if re.search("非参数|秩和|Mann.?Whitney|Kruskal",task,re.I) else
                "welch" if re.search("Welch|t 检验|均值差|组间比较",task,re.I) else "describe")
    if factor and mode!="ols":
        cfg["factor"] = factor
    selected = [k for k in (others if mode=="fisher" else numeric) if k != factor and k not in cfg.get("predictors",[])]
    y = cfg.get("measure") or unique(selected)
    if not y:
        named = [k for k in selected if re.search(r"(?:因变量|结局|指标|目标|outcome|measure|response|y)\s*(?:为|是|[=:：])?\s*[\x60'\"]?"+re.escape(k),task,re.I)]
        y = unique(named)
    if not y:
        raise ValueError("无法确定要分析的观测列，请指定 measure")
    if mode=="ols" and not cfg.get("predictors"):
        xs = [k for k in numeric if k != y]
        cfg["predictors"] = mentioned(xs) or xs
    units = case.get("units",{})
    known = units.get(y) if isinstance(units,dict) else None
    unit = re.search(r"(?:[µμunm]?g/m[3³]|pp[mb]|°C|℃|\bK\b|%|nmol/m2/s)",y+" "+task)
    cfg.update(measure=y,route=mode,auto_export=True)
    cfg.setdefault("unit",known or (unit[0] if unit else "未注明"))
    aliases = {"report_path":"report","stats_path":"stats","report_file":"report","stats_file":"stats",
               "sample_size":"cohort.n","N":"cohort.n","signal":"estimates"}
    cfg.setdefault("bind",{}).update({k:aliases[k] for k in demands(case)[0] & aliases.keys() if k not in cfg.get("bind",{})})
    return cfg


def stat_sheet(used, flow, table, answer, cfg, requested):
    """Select numeric facts only. Resolve explicit names against measured quantities."""
    stats = {"n":len(used), "n_missing":len(flow["omitted"]), "n_total":len(used)+len(flow["omitted"])}
    if cfg["route"] != "fisher":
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
    if len(flow["sequence"]) == 2 and cfg["route"] != "fisher":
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
                         "welch_p":test["welch"]["p"], "rank_p":test["rank"]["p"], "df":test["welch"]["df"],
                         "p_value":test[answer["primary"]]["p"], "holm_p":test[answer["primary"]]["holm"]}.items()})
        aliases.update(p="p_value",t="welch_t",difference="mean_diff",mean_difference="mean_diff")
        if "welch_F" in main["diagnostics"]:
            f, _, _, p = main["diagnostics"]["welch_F"]
            stats.update(welch_f=f,welch_p=p,rank_p=main["diagnostics"]["kruskal"][1])
            stats["p_value"] = stats[answer["primary"]+"_p"]
    elif "fisher_p" in answer:
        stats.update({k:answer[k] for k in ("OR","RD","fisher_p") if answer[k] is not None})
        aliases.update(odds_ratio="OR",risk_difference="RD",p_value="fisher_p")
    elif "beta" in main:
        stats["r2"] = main["r2"]
        for i,v in enumerate(main["beta"]):
            stats[f"beta_{i}"] = v
            stats[f"p_{i}"] = main["p"][i]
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


def scan(source, cfg):
    file = (source / cfg["dataset"]).resolve()
    if source.resolve() not in file.parents:
        raise ValueError("数据路径必须在输入内")
    before = fingerprint(file)
    sql = None
    if file.suffix.lower() in (".db", ".sqlite", ".sqlite3"):
        sql = 'SELECT * FROM "' + cfg["db_table"].replace('"', '""') + '"'
        if file.with_name(file.name + "-wal").exists():
            raise ValueError("检测到 WAL，请使用已合并日志的一致性快照")
        with closing(sqlite3.connect(file.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            cursor = db.execute(sql)
            header, lines = [c[0] for c in cursor.description], list(cursor)
    else:
        with io.StringIO(read_text(file), newline="") as f:
            stream = csv.reader(f, delimiter="\t" if file.suffix.lower() == ".tsv" else ",", strict=True)
            header, lines = next(stream), list(stream)
    if before != fingerprint(file) or not lines or len(set(header)) != len(header):
        raise ValueError("原件发生变化、空表或重复列")
    if any(len(row) != len(header) for row in lines):
        raise ValueError("行列错位")
    blanks = {"", *(marker(str(code).strip()) for code in cfg.get("missing_codes", []))}
    def field(key, value):
        txt = "" if value is None else str(value).strip()
        return "" if key != cfg.get("id") and marker(txt) in blanks else txt
    rows = [{k: field(k, a) for k, a in zip(header, row)} for row in lines]
    profile = {}
    for col in header:
        values = [r[col] for r in rows if r[col]]
        distinct = set(values) if col == cfg.get("id") else set(map(level, values))
        coded = (2 <= len(distinct) <= min(12, len(values)//2)
                 and all(re.fullmatch(r"[+-]?\d+(?:\.0+)?", v) for v in distinct))
        profile[col] = dict(nonempty=len(values), levels=len(distinct), integer_factor=coded,
                            examples=list(dict.fromkeys(values))[:4])
    return rows, dict(hash_before=before, hash_after=fingerprint(file), sql=sql, inventory=profile, raw_n=len(rows))


def raw_ledgers(rows, cfg):
    """Index the original observation order before calculating any effect."""
    books = {k: [] for k in ("missing", "duplicates", "outliers", "unmatched")}
    seen, classes, piles = {}, set(), defaultdict(list)
    factor = cfg.get("factor")
    if not factor and cfg["route"] != "ols":
        options = []
        for field in rows[0]:
            v = [level(r[field]) for r in rows if r[field]]
            if (field not in (cfg.get("id"), cfg["measure"]) and 2 <= len(set(v)) <= min(12, len(v)//2)
                    and all(re.fullmatch(r"[+-]?\d+", t) for t in v)):
                options.append(field)
        if len(options) == 1:
            factor = options[0]
    planned = set(map(level, cfg.get("sequence", [])))
    for n, row in enumerate(rows, 1):
        key = row.get(cfg.get("id"), str(n))
        empty = [k for k, v in row.items() if not v]
        if empty:
            books["missing"].append([n, key, empty])
        stamp = key if cfg.get("id") else tuple(row.items())
        if stamp in seen:
            books["duplicates"].append([n, key, seen[stamp]])
        seen.setdefault(stamp, n)
        group = level(row.get(factor, ""))
        classes.add(group)
        if not key or (factor and (not group or (planned and group not in planned))):
            books["unmatched"].append([n, key, group, "编号或组别不匹配"])
        fields = list(cfg.get("predictors", [])) + [cfg["measure"]]
        if cfg["route"] != "fisher":
            for col in fields:
                if not row.get(col):
                    continue
                try:
                    x = float(row[col])
                    if not math.isfinite(x):
                        raise ValueError
                    piles[group, col].append((n, key, x))
                except ValueError:
                    books["unmatched"].append([n, key, col, "非有限或非数值"])
    for tag in sorted(planned-classes):
        books["unmatched"].append([None, None, tag, "预定组缺失"])
    for (group, col), series in piles.items():
        if len(series) < 4:
            continue
        a, _, b = statistics.quantiles([v for _, _, v in series], method="inclusive")
        for n, key, x in series:
            if x < a-1.5*(b-a) or x > b+1.5*(b-a):
                books["outliers"].append([n, key, col, x, group])
    return books


def summarize(used, order, cfg):
    groups = {g: [y for _, x, y in used if x[0] == g] for g in order} if order else {"全部": [y for _, _, y in used]}
    if cfg["route"] == "fisher":
        return {k: {"n": len(v), "events": v.count(level(cfg["event"]))} for k, v in groups.items()}
    return {k: dict(n=len(v), mean=statistics.fmean(v), median=statistics.median(v),
                    sd=statistics.stdev(v) if len(v) > 1 else None) for k, v in groups.items()}


def narrative(cfg, sample, table, result, caveat=""):
    def show(x):
        return "不可估" if x is None else f"{x:.7g}"
    def ci(values):
        return "[" + ", ".join(show(x) for x in values) + "]"
    def safe(x):
        return str(x).replace("|", r"\|").replace("\n", " ").replace("\r", " ")
    unit, route = safe(cfg["unit"]), cfg["route"]
    body = [f"# {safe(cfg['measure'])}（{unit}）", "",
            f"纳入 {sample['n']} 个观测，因缺测排除 {len(sample['omitted'])} 个。"]
    if route == "fisher":
        body.extend(["", "|组别|总数|事件数|事件率|", "|---|---:|---:|---:|"])
        for g, r in table.items():
            body.append(f"|{safe(g)}|{r['n']}|{r['events']}|{r['events']/r['n']:.2%}|")
        if "fisher_p" in result:
            body.extend(["", f"双侧 Fisher 检验 p={show(result['fisher_p'])}。组序为首组对次组。",
                         f"比值比 {show(result['OR'])}，95% 区间 {ci(result['or95_log'])}。"
                         f"风险差 {show(result['RD'])}，95% 区间 {ci(result['rd95_score'])}。"])
            if result["ci_offset"]:
                body.append("列联表含零格，只有比值比区间对所有格加 0.5。")
    else:
        body.extend(["", "|组别|样本量|均值|样本标准差|中位数|", "|---|---:|---:|---:|---:|"])
        for g, r in table.items():
            body.append(f"|{safe(g)}|{r['n']}|{show(r['mean'])}|{show(r['sd'])}|{show(r['median'])}|")
    body.append("")
    if "full" in result:
        full = result["full"]
        if route == "ols":
            body.append(f"线性回归 R²={show(full['r2'])}，按 HC3 计算标准误。")
            for k, b, interval, p in zip(["截距", *sample["columns"]], full["beta"], full["beta95"], full["p"]):
                body.append(f"- {safe(k)} 的系数为 {show(b)}，95% 区间 {ci(interval)}，p={show(p)}。")
            body.append(f"Cook 距离超过 4/n 的观测共 {len(result['high_cook'])} 个。")
        else:
            body.append(f"事先指定 {route}，主检验为 {result['primary']}。{result['decision']}")
            body.append("下列均值差按前组减后组计算，p 值按各轨组对分别进行 Holm 校正。")
            for row in full["contrasts"]:
                name = " 与 ".join(map(safe, row["order"]))
                body.append(f"- {name}的均值差为 {show(row['gap'])} {unit}，95% 区间 {ci(row['gap95'])}。"
                            f"Hedges g={show(row['hedges_g'])}，近似 95% 区间 {ci(row['g95_normal'])}。"
                            f"Welch 校正 p={show(row['welch']['holm'])}，秩检验校正 p={show(row['rank']['holm'])}。")
            body.append(f"组内四分位距围栏外有 {len(result['beyond_iqr'])} 个观测，主分析仍保留。")
        if "undefined" in result["refit"]:
            body.append("敏感性分析不可估。" + result["refit"]["undefined"])
        elif "contrasts" in result["refit"]:
            for row in result["refit"]["contrasts"]:
                body.append(f"- 敏感性重算 {' 与 '.join(map(safe, row['order']))}，均值差 {show(row['gap'])} {unit}。")
        elif "beta" in result["refit"]:
            body.append("剔除后按相同顺序重拟合，系数为 " + "、".join(map(show, result["refit"]["beta"])) + "。")
    if caveat:
        body.append("仅报告描述结果。" + caveat)
    body.append("以上比较依赖观测独立性。未检出差异不能证明等效，观察关联不能确定因果。")
    return "\n".join(body) + "\n"


def cohort(rows, inventory, cfg):
    mode, target = cfg["route"], cfg["measure"]
    if mode not in ("welch", "rank", "diagnose", "fisher", "ols", "describe") or not cfg["unit"].strip():
        raise ValueError("请预定推断方法和单位")
    if mode == "ols":
        xs = cfg["predictors"]
        if not isinstance(xs, list) or not xs or len(set(xs)) != len(xs):
            raise ValueError("需要互异自变量")
    elif mode == "describe":
        xs = [cfg["factor"]] if cfg.get("factor") else []
    else:
        candidates = [k for k, p in inventory.items() if p["integer_factor"] and k not in (target, cfg.get("id"))]
        if "factor" not in cfg and len(candidates) != 1:
            raise ValueError("请按字典指定唯一分组列 factor")
        xs = [cfg["factor"] if "factor" in cfg else candidates[0]]
    if target in xs or cfg.get("id") in xs:
        raise ValueError("变量角色冲突")
    used, dropped, seen = [], [], set()
    for pos, row in enumerate(rows, 1):
        label = row[cfg["id"]] if cfg.get("id") else str(pos)
        if not label or label in seen:
            raise ValueError("独立观测键缺失或重复")
        seen.add(label)
        if any(not row[c] for c in xs + [target]):
            dropped.append(label)
            continue
        factors = list(map(float, (row[c] for c in xs))) if mode == "ols" else [level(row[c]) for c in xs]
        y = level(row[target]) if mode == "fisher" else float(row[target])
        if any(isinstance(v, float) and not math.isfinite(v) for v in [*factors, y]):
            raise ValueError("非有限读数不能推断")
        used.append((label, factors, y))
    if not used:
        raise ValueError("无可用观测")
    levels = []
    if mode != "ols" and xs:
        actual = {v[0] for _, v, _ in used}
        levels = list(map(level, cfg.get("sequence", sorted(actual))))
        if set(levels) != actual or len(levels) != len(actual) or (mode != "describe" and len(levels) < 2):
            raise ValueError("组序与有效组别不符")
    return used, dict(columns=xs, sequence=levels, omitted=dropped, n=len(used))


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
        diagnostics["selected"] = "welch" if normal and equal else "rank"
    else:
        diagnostics["selected"] = preset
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
        pairs.append(dict(order=[a, b], gap=delta, gap95=[delta-half, delta+half], hedges_g=g,
                          g95_normal=[g-width, g+width], welch=dict(t=t, df=dof, p=2*st.t.sf(abs(t), dof)),
                          rank=dict(U=float(r.statistic), p=float(r.pvalue), superiority=float(r.statistic)/(m*n))))
    for key in ("welch", "rank"):
        holm_family(pairs, key)
    if len(groups) > 2:
        k = len(groups)
        w = np.array([p["n"]/p["sd"]**2 for p in design.values()])
        mu = np.array([p["mean"] for p in design.values()])
        correction = sum((1-w[i]/sum(w))**2/(len(v)-1) for i, v in enumerate(groups.values()))/(k*k-1)
        f = np.sum(w*(mu-np.average(mu, weights=w))**2)/(k-1)/(1+2*(k-2)*correction)
        df2 = 1/(3*correction)
        diagnostics.update(welch_F=[f, k-1, df2, st.f.sf(f, k-1, df2)],
                           kruskal=list(map(float, st.kruskal(*groups.values()))))
    return dict(descriptive=design, diagnostics=diagnostics, contrasts=pairs)


def dual_path(used, levels, preset):
    groups = {g: [y for _, z, y in used if z[0] == g] for g in levels}
    full = means_and_ranks(groups, preset)
    selected = full["diagnostics"]["selected"]
    why = ("已预设在各组 Shapiro 和 Levene 的 p 均不低于 0.05 时使用 Welch，否则报告秩检验。"
           if preset == "diagnose" else "主方法按研究目标预先锁定，诊断用于说明局限。")
    limits = {}
    for tag, v in groups.items():
        q1, q3 = np.percentile(v, [25, 75])
        limits[tag] = (q1-1.5*(q3-q1), q3+1.5*(q3-q1))
    flags = [i for i, z, v in used if not limits[z[0]][0] <= v <= limits[z[0]][1]]
    alternate = {g: [y for i, z, y in used if z[0] == g and i not in flags] for g in levels}
    try:
        stress = means_and_ranks(alternate, selected) if flags else {"same_cohort": True}
    except ValueError as exc:
        stress = {"undefined": str(exc)}
    return dict(full=full, beyond_iqr=flags, refit=stress, primary=selected, decision=why)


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


@publish_guard
def execute(design, source, dest):
    global np, st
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
        cfg = decode(design)
        strict, fields, paired, targets = products(case,source,cfg,dest)
        for path in targets.values():
            (dest/path).parent.mkdir(parents=True,exist_ok=True)
        rows, log = scan(source, cfg)
        result.update(raw_audit=log, design_sha=fingerprint(design), route=cfg["route"], unit=cfg["unit"])
        result["ledgers"] = {}
        for book, entries in raw_ledgers(rows, cfg).items():
            name = targets[book]
            (dest/name).write_bytes((json.dumps(entries, ensure_ascii=False, allow_nan=False, indent=2)+"\n").encode())
            result["ledgers"][book] = name
        checkpoint(dest, result)
        used, sample = cohort(rows, log["inventory"], cfg)
        route = cfg["route"]
        table = summarize(used, sample["sequence"], cfg)
        result.update(cohort=sample, grouping=table, report=targets["report"])
        caution = ""
        try:
            if route not in ("fisher","describe") and any(r["sd"] in (0, None) for r in table.values()):
                raise ValueError("零方差或组内样本不足，无法可靠估计标准化效应和区间。")
            if route != "describe":
                np, st = libraries()
            if route == "describe":
                outcome = {"descriptive_only": True}
            elif route == "fisher":
                outcome = event_table(used, sample["sequence"], level(cfg["event"]))
            elif route == "ols":
                outcome = regression(used)
            else:
                outcome = dual_path(used, sample["sequence"], route)
        except (ValueError, RuntimeError, ImportError) as exc:
            caution = str(exc)
            outcome = {"undefined": caution}
        result["estimates"] = outcome
        report = dest/targets["report"]
        if paired:
            sheet = stat_sheet(used,sample,table,outcome,cfg,fields)
            result["stats"] = targets["stats"]
            (dest/result["stats"]).write_bytes((json.dumps(sheet,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode())
            for k in keys & set(sheet):
                if result.get(k) is None:
                    result[k] = sheet[k]
        if strict:
            report.write_bytes("".join(f"{k} = {json.dumps(v,allow_nan=False)}\n" for k,v in sheet.items()).encode())
            check_report_trace(report,dest/result["stats"])
        else:
            report.write_bytes(narrative(cfg, sample, table, outcome, caution).encode())
        for key, field in cfg.get("bind", {}).items():
            if key in keys and result[key] is None:
                result[key] = locate(result, field)
        checkpoint(dest, result)
        reconcile(design, source, dest)
        present = {"result.json", result["report"], *result["ledgers"].values()}
        if paired:
            present.add(result["stats"])
        missing = ([caution] if caution else []) + [k for k in keys-{"all_present", "delivery_audit"} if result.get(k) is None]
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
    if auto_requested():
        sys.exit(auto_run(execute,"hypothesis.json",infer_plan))
    sys.exit(run_cli(execute, **vars(switches())))
