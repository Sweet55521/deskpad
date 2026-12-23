import sys; sys.dont_write_bytecode = True
import argparse, csv, hashlib, io, json, math, re, sqlite3, statistics
from collections import defaultdict
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET
if __package__:
    from .flight_io import (allowed_files, auto_requested, auto_run, contract, load_json, publish_guard, read_text,
                            resolve_output_targets, run_cli, workdir)
else:
    from flight_io import (allowed_files, auto_requested, auto_run, contract, load_json, publish_guard, read_text,
                           resolve_output_targets, run_cli, workdir)


REPORT_RULE = '最高优先级：case.json["output_contract"] 的报告格式高于一切默认叙述模板。严格模式只交逐行 key = value。'


def arguments():
    p = argparse.ArgumentParser(description=REPORT_RULE+" --auto 可直接读取原件，或指定 --input、--work、--output。")
    p.add_argument("recipe", type=Path, help="工作区 JSON 配置")
    p.add_argument("inbox", nargs="?", type=Path, default=Path("/input"))
    p.add_argument("out", nargs="?", type=Path, default=Path("/app/output"))
    return p.parse_args()


def report_policy(case, inbox):
    spec = case.get("output_contract", {})
    spec = spec if isinstance(spec, dict) else {}
    task = read_text(inbox/"task.md") if (inbox/"task.md").is_file() else ""
    pattern = r"(?i)(?:key|键名?|字段名?)[>\x60\]\s]*(?:=|＝)[<\x60\[\s]*(?:value|数?值|数字)|key[_ -]?value|逐行键值"
    declared = json.dumps(spec, ensure_ascii=False)
    strict = bool(re.search(pattern, declared) or
                  (not re.search(r"(?i)narrative|自由叙述|自然语言报告",str(spec.get("report_format","")))
                   and re.search(pattern, task)))
    fields = []
    def collect(node, scope=""):
        if isinstance(node, list):
            for item in node:
                collect(item,scope)
        elif isinstance(node,dict):
            scope = Path(str(node.get("path") or node.get("filename") or node.get("name") or scope)).stem
            for key,value in node.items():
                if key in ("report_keys","stats_keys","metric_keys","metrics_keys","required_stats_keys",
                           "required_metrics_keys","stats_fields","metrics_fields") or (
                           scope in ("report","stats","metrics") and key in
                           ("required","keys","required_keys","fields","required_fields")):
                    if isinstance(value,str):
                        value = re.split(r"[,，、\s]+",value.strip())
                    if isinstance(value,(list,dict)):
                        for field in value:
                            name = field if isinstance(field,str) else field["name"]
                            if name not in fields:
                                fields.append(name)
                else:
                    collect(value,Path(key).stem if Path(key).stem in ("report","stats","metrics") else scope)
    collect(spec)
    if strict and not fields:
        listed = re.search(r"(?i)(?:stats\.json|metrics\.json|report\.md|指标)[^\n。]{0,24}?"
                           r"(?:键名?|字段|keys?|fields?)\s*(?:为|是|包括)?\s*[:：]?\s*"
                           r"([\x60\w.-]+(?:\s*[,，、]\s*[\x60\w.-]+)+)",task)
        if listed:
            fields = [s.strip("\x60") for s in re.split(r"\s*[,，、]\s*",listed[1])]
    return strict,fields


def output_names(case, out, strict=False):
    defaults = {"members":"members.csv", "ledger":"ledger.csv", "exclusions":"exclusions.json",
                "report":"report.md" if strict else "tracks.md", "figure":"tracks.svg"}
    requested = contract(case)[1] + (allowed_files(case) or [])
    metric_files = [s for s in requested if Path(s).name in ("stats.json","metrics.json")]
    if strict or metric_files:
        defaults["stats"] = metric_files[0] if metric_files else "stats.json"
    files = resolve_output_targets(case, out, defaults)
    if len(set(files.values())) != len(files):
        raise ValueError("产物名有歧义，请分别指定样本表和逐行台账的文件名")
    for name in files.values():
        (out/name).parent.mkdir(parents=True, exist_ok=True)
    return files


def check_report_trace(report_path, stats_json_path):
    """Check all numeric keys once, with no prose, rounding, annotation or table cells."""
    def unique(items):
        if len(dict(items)) != len(items):
            raise ValueError("指标 JSON 含重复键")
        return dict(items)
    stats = json.loads(read_text(stats_json_path),parse_int=Decimal,parse_float=Decimal,object_pairs_hook=unique)
    if not isinstance(stats,dict) or not stats:
        raise ValueError("需提供非空数值指标对象")
    seen = set()
    for i,line in enumerate(read_text(report_path).splitlines(),1):
        key,sep,value = line.partition(" = ")
        if (not sep or not key or key.strip()!=key or key in seen or key not in stats
                or not isinstance(stats[key],Decimal) or not stats[key].is_finite()
                or not re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?",value)
                or Decimal(value)!=stats[key]):
            raise ValueError(f"报告第 {i} 行不符合 key = value 或含未溯源数字")
        seen.add(key)
    if seen!=set(stats):
        raise ValueError("报告缺少指标键")
    return True


def report_values(case, plan, keys, results, evidence, removed, full, screened):
    values = {"n_total":evidence[0]["count"],"n_rejected":len(removed["rejected"]),
              "n_outliers":sum(len(item["outside"]) for item in results)}
    for prefix,summary in (("",full),("screened_",screened)):
        for key,value in summary.items():
            values[prefix+key] = value
        values[prefix+"mean"] = summary.get("avg")
    values.update(n_valid=full["n"],n_joined=full["n"],n_kept=full["n"])
    for i,row in enumerate(results):
        for mode in ("full","screened"):
            for name,value in row[mode].items():
                values[f"comparisons.{i}.{mode}.{name}"] = value
    for name,path in plan.get("bind",{}).items():
        if path in values:
            values[name] = values[path]
    if not keys:
        keys = sorted(contract(case)[0] & values.keys())
    if not keys:
        keys = [k for k in ("n","mean","sd","screened_n","screened_mean","screened_sd")
                if values.get(k) is not None]
    missing = [k for k in keys if values.get(k) is None or not k or k.strip()!=k or "\n" in k or "\r" in k]
    if missing:
        raise ValueError("指标缺少可复算来源或不可估计 "+", ".join(missing))
    return {k:values[k] for k in keys}


def infer_plan(case, task, inbox):
    """从实际表头、动词和单位选择唯一主测量及同键表，歧义时请给对应字段。"""
    if isinstance(case.get("layers"), list):
        return {k:case[k] for k in ("layers","metric","unit","missing","bounds","bind") if k in case}
    def norm(value):
        return re.sub(r"[\W_]+", "", value.casefold())
    def single(names, tags):
        return next((col for tag in tags for col in names if norm(col) == tag), None)
    sources = []
    for file in sorted(inbox.rglob("*")):
        if not file.is_file() or file.is_symlink():
            continue
        suffix = file.suffix.casefold()
        if suffix in (".csv", ".tsv"):
            with io.StringIO(read_text(file), newline="") as stream:
                matrix = list(csv.reader(stream, delimiter="\t" if suffix == ".tsv" else ","))
            if matrix:
                sources.append((file, None, matrix[0], matrix[1:]))
        elif suffix in (".db", ".sqlite", ".sqlite3"):
            if Path(str(file)+"-wal").exists():
                raise ValueError("请先提供已合并 WAL 的数据库快照")
            with closing(sqlite3.connect(file.resolve().as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
                db.execute("PRAGMA query_only=ON")
                tables = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
                for name, in tables:
                    q = db.execute('SELECT * FROM "' + name.replace('"','""') + '"')
                    sources.append((file, name, [d[0] for d in q.description], list(q)))
    layers, labels, units = [], [], set()
    for file, table, header, body in sources:
        key = case.get("key") if case.get("key") in header else single(header, (
            "observationid","sampleid","recordid","样本编号","样本id","id","siteid","stationid","站点编号","站号","site","station","站点"))
        if key is None or not body:
            continue
        item = dict(file=file.relative_to(inbox).as_posix(), key=key)
        if table is not None:
            item["table"] = table
        group = single(header, ("group","zone","class","type","groupid","category","siteclass","stationtype","分组","类别","组别","站点类型","区域"))
        if group and key != group:
            item["group"] = group
        flag = single(header, ("qc","qcflag","qcstatus","qcpass","quality","qualityflag","flag","valid",
                               "checked","质控","质控标记","质量标记","审核"))
        if flag:
            flags = {str(r[header.index(flag)]).strip() for r in body if len(r)==len(header)}
            accepted = [v for v in sorted(flags) if v.casefold() in ("pass","passed","ok","a","true","yes","y","good","合格","通过","有效")]
            match = re.search(rf"(?:{re.escape(flag)}|qc|质控|质量标记|flag)\s*(?:==?|为|取)\s*(?:['\"`])?(\w+)",
                              task,re.I)
            if match and match[1] in flags:
                accepted = [match[1]]
            elif not accepted:
                match = re.search(rf"(?:{re.escape(flag)}|qc|质控|质量标记|flag)\s*(?:==?|为|取)\s*([01])",task,re.I)
                if not match:
                    raise ValueError(f"请明确 {flag} 合格值，例如 QC=1")
                accepted = [match[1]]
            item["qc"] = {flag:accepted}
        unit_col = single(header, ("unit","units","单位","量纲"))
        fields = [x for x in header if x not in (key,group,flag,unit_col)]
        candidates = [x for x in fields if re.match(r"^(?:pm25|pm10|pm|ozone|o3|flux|concentration|temperature|temp|reading|value|measurement|浓度|读数|测量|臭氧|气温|温度)", norm(x))]
        explicit = case.get("measure") or case.get("metric")
        requested = [x for x in fields if x == explicit or (len(norm(x)) >= 2 and norm(x) in norm(task))]
        if explicit and explicit not in fields and not group and not flag:
            continue
        if explicit in fields:
            candidates = [explicit]
        elif len(set(requested) & set(candidates)) == 1:
            candidates = list(set(requested) & set(candidates))
        elif len(requested) == 1 and not candidates:
            candidates = requested
        if len(candidates) > 1:
            raise ValueError(f"{file.name} 有多个指标，请在 case.measure 指明一列，例如 {candidates[0]}")
        if candidates:
            item["read"] = candidates[0]
            labels.append(candidates[0])
            if unit_col:
                units.update(str(r[header.index(unit_col)]).strip() for r in body if len(r)==len(header) and r[header.index(unit_col)])
        if item.get("read") or group or flag:
            layers.append(item)
    if not labels:
        raise ValueError("未找到主测量及观测键，例如表头 site,PM2.5,QC")
    if len({norm(k) for k in labels}) > 1:
        raise ValueError("多个读数列无法确认镜像关系，请在 layers 中指定主表和镜像")
    if len(units)>1:
        raise ValueError("单位不统一，先按字典换算再分析")
    prefer_db = bool(re.search(r"(?:以|主源为|use)\s*(?:sqlite|数据库)",task,re.I))
    layers.sort(key=lambda v: ("read" not in v, ("table" in v) != prefer_db))
    unit = re.search(r"(?:[uµμnm]?g/m[³3]|nmol/m[²2]/s|ppb|ppm|°C|℃|\bK\b|%)",task+" "+labels[0],re.I)
    plan = dict(layers=layers, metric=labels[0], unit=case.get("unit") or next(iter(units),None) or
                (unit[0] if unit else "单位未注明"))
    if "missing" in case:
        plan["missing"] = case["missing"]
    elif "-999" in task:
        plan["missing"] = ["-999"]
    bind = dict(case.get("bind",{}))
    for field in contract(case)[0]:
        if field in ("joined", "joined_csv", "joined_path", "members"):
            bind.setdefault(field, "readings")
        elif field in ("ledger_csv", "ledger_path"):
            bind.setdefault(field, "ledger")
    if bind:
        plan["bind"] = bind
    return plan


def load(path):
    return load_json(path)


def save(path, data):
    temp = path.with_suffix(".part")
    temp.write_bytes((json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode())
    temp.replace(path)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def stamp_run(recipe, inbox, out, plan):
    work = workdir(recipe, inbox, out)
    data = [digest(recipe), digest(inbox / "case.json")]
    if (inbox/"task.md").is_file():
        data.append(digest(inbox/"task.md"))
    for spec in plan["layers"]:
        src = (inbox / spec["file"]).resolve()
        if inbox.resolve() not in src.parents:
            raise ValueError("数据必须位于输入目录")
        data.append(digest(src))
    identity = hashlib.sha256("".join(data).encode()).hexdigest()
    return work / ("weave-" + identity), data


def milestone(folder, no, previous, content, check=False):
    record = dict(stage=no, previous=previous, evidence=content)
    raw = (json.dumps(record, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")) + "\n").encode()
    path = folder / f"{no:02}.json"
    if not check:
        folder.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as output:
                output.write(raw)
        except FileExistsError:
            pass
    if not path.is_file() or path.read_bytes() != raw:
        raise ValueError(f"阶段 {no} 的不可变记录缺失或变化")
    return hashlib.sha256(raw).hexdigest()


def row_ledger(inbox, plan, kept, rejected):
    trace, mirrors, original = [], [], {}
    for i, spec in enumerate(plan["layers"], 1):
        rows, _ = read_layer(inbox, spec)
        first = {}
        for n, row in enumerate(rows, 1):
            key = row[spec["key"]]
            if not key:
                reasons = ["keyless", *[f"qc:{i}:{k}" for k, allowed in spec.get("qc", {}).items()
                                         if row[k] not in allowed]]
            else:
                reasons = list(rejected.get(key, []))
                if key in first and first[key] == row:
                    reasons.append("repeat")
                first.setdefault(key, row)
            trace.append([i, n, key, reasons or (["sample"] if i == 1 and key in kept else ["linked"])])
        if i == 1:
            original = first
        elif "read" in spec:
            left, right = set(original), set(first)
            changed = []
            for key in sorted(left & right):
                a, b = original[key][plan["layers"][0]["read"]], first[key][spec["read"]]
                try:
                    equal = a == b or Decimal(a) == Decimal(b)
                except InvalidOperation:
                    equal = False
                if not equal:
                    changed.append(key)
            mirrors.append(dict(layer=i, absent=sorted(left-right), extra=sorted(right-left),
                                different=changed))
    return trace, mirrors


def envelope(case, recipe, payload, out, warnings):
    keys, requested = contract(case)
    keys = keys - {"all_present", "delivery_audit"}
    packet = dict.fromkeys(keys)
    packet.update(payload, case_id=case["case_id"], status="partial", uncertainty=list(warnings))
    for key, path in recipe.get("bind", {}).items():
        if key in keys and key not in payload and key not in {"case_id", "status", "uncertainty"}:
            item = payload
            try:
                for part in path.split("."):
                    item = item[int(part)] if isinstance(item, list) else item[part]
            except (LookupError, TypeError, ValueError):
                item = None
            packet[key] = item
    packet["uncertainty"].extend("缺字段 " + k for k in sorted(keys) if packet[k] is None)
    for name in requested:
        name = name.removeprefix("/app/output/")
        f = (out / name).resolve()
        if name != "result.json" and (out.resolve() not in f.parents or not f.is_file() or not f.stat().st_size):
            packet["uncertainty"].append("缺文件 " + name)
    if not packet["uncertainty"]:
        packet["status"] = "completed"
    return packet


def read_layer(inbox, spec):
    src = (inbox / spec["file"]).resolve()
    if inbox.resolve() not in src.parents:
        raise ValueError("数据必须位于输入目录")
    before, sql = digest(src), None
    if "table" in spec:
        sql = 'SELECT * FROM "' + spec["table"].replace('"', '""') + '"'
        if Path(str(src) + "-wal").exists():
            raise ValueError("先提供已完成 WAL 检查点的数据库快照")
        with closing(sqlite3.connect(src.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            rows = db.execute(sql)
            head, data = [d[0] for d in rows.description], list(rows)
    else:
        with io.StringIO(read_text(src), newline="") as f:
            rows = csv.reader(f, delimiter="\t" if src.suffix.lower() == ".tsv" else ",", strict=True)
            head, data = next(rows, []), list(rows)
    need = {spec[k] for k in ("key", "read", "group") if k in spec} | set(spec.get("qc", {}))
    if not need.issubset(head) or len(set(head)) != len(head) or any(len(r) != len(head) for r in data):
        raise ValueError(f"{src.name} 列缺失、重名或错位")
    if before != digest(src):
        raise ValueError("源文件变化")
    return [dict(zip(head, ("" if x is None else str(x).strip() for x in r))) for r in data], {
        "file": spec["file"], "sql": sql, "count": len(data), "sha256": before}


def assemble(inbox, plan):
    layers = plan["layers"]
    if not layers or "read" not in layers[0] or not plan["unit"] or not plan["metric"]:
        raise ValueError("首表必须给出测量列，另需指标、单位")
    missing = {str(code).strip() for code in plan.get("missing", [])}
    numeric_missing = set()
    for code in missing:
        try:
            marker = Decimal(code)
        except InvalidOperation:
            continue
        if marker.is_finite():
            numeric_missing.add(marker)
    evidence, catalog, blank = [], defaultdict(dict), []
    losses = defaultdict(set)
    for no, spec in enumerate(layers, 1):
        if not all(isinstance(values, list) and all(isinstance(v, str) for v in values)
                   for values in spec.get("qc", {}).values()):
            raise ValueError("QC 合格值须为字符串数组")
        rows, stamp = read_layer(inbox, spec)
        stamp["keys"] = len({row[spec["key"]] for row in rows if row[spec["key"]]})
        evidence.append(stamp)
        for seq, row in enumerate(rows, 1):
            key = row[spec["key"]]
            failed = [col for col, ok in spec.get("qc", {}).items() if row[col] not in ok]
            if not key:
                blank.append([no, seq, failed])
                continue
            for col in failed:
                losses[key].add(f"qc:{no}:{col}")
            if catalog[key].setdefault(no, row) != row:
                losses[key].add(f"duplicate:{no}")
    kept = {}
    for key, bundle in sorted(catalog.items()):
        numbers, groups = set(), set()
        for no, spec in enumerate(layers, 1):
            if no not in bundle:
                losses[key].add(f"absent:{no}")
                continue
            row = bundle[no]
            if "group" in spec:
                groups.add(row[spec["group"]])
            if "read" in spec:
                raw = row[spec["read"]]
                try:
                    x = Decimal(raw)
                    if not x.is_finite() or not math.isfinite(float(x)) or raw in missing or x in numeric_missing:
                        raise ValueError
                    if "bounds" in plan and not Decimal(str(plan["bounds"][0])) <= x <= Decimal(str(plan["bounds"][1])):
                        raise ValueError
                    numbers.add(x)
                except (InvalidOperation, ValueError):
                    losses[key].add(f"invalid:{no}")
        if len(numbers) > 1:
            losses[key].add("mirror")
        if "" in groups or len(groups) > 1:
            losses[key].add("stratum")
        if key not in losses:
            kept[key] = (next(iter(groups), "全部"), numbers.pop())
    return kept, {"rejected": {k: sorted(v) for k, v in losses.items()}, "keyless": blank}, evidence


def describe(values):
    def rounded(x):
        return float(format(float(x), ".10g"))
    return {"n": len(values), "avg": rounded(statistics.mean(values)),
            "sd": rounded(statistics.stdev(values)) if len(values) > 1 else None}


def estimate(kept):
    strata = defaultdict(dict)
    for key, (group, x) in kept.items():
        strata[group][key] = x
    result = []
    for group, records in sorted(strata.items()):
        values = list(records.values())
        flags = []
        if len(values) >= 4:
            lo, _, hi = statistics.quantiles(values, n=4, method="inclusive")
            pad = Decimal("1.5") * (hi - lo)
            flags = [k for k, v in records.items() if not lo - pad <= v <= hi + pad]
        flagged = set(flags)
        result.append({"stratum": group, "full": describe(values), "outside": flags,
                       "screened": describe([v for k, v in records.items() if k not in flagged])})
    return result


def publish(out, plan, results, files, strict_values=None):
    title = f'{plan["metric"]} ({plan["unit"]})'
    entries = [(r["stratum"], label, r[mode]) for r in results
               for mode, label in (("full", "主分析"), ("screened", "敏感性"))]
    template = "{group} · {analysis}   N={n}   均值={avg}   SD={spread}"
    labels = [template.format(group=g, analysis=track, n=s["n"], avg=s["avg"],
                              spread="—" if s["sd"] is None else s["sd"]) for g, track, s in entries]
    report = out/files["report"]
    if strict_values is not None:
        report.write_bytes("".join(f"{k} = {json.dumps(v,allow_nan=False)}\n" for k,v in strict_values.items()).encode())
        check_report_trace(report,out/files["stats"])
    else:
        lines = ["# " + title, "组内 1.5×IQR 筛查，仅敏感性轨剔除。SD 为样本标准差。", *labels]
        report.write_bytes(("\n\n".join(lines) + "\n").encode())
    limit = max([abs(e[2]["avg"]) for e in entries] + [0]) or 1
    width = max(880, 380 + max(len(s) for s in labels + [title]) * 16)
    height = 95 + 34 * len(labels)
    svg = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", width=str(width), height=str(height),
                     viewBox=f"0 0 {width} {height}", **{"font-size": "16"})
    ET.SubElement(svg, "text", x="12", y="24").text = title
    ET.SubElement(svg, "text", x="12", y="50").text = f"组均值，横向范围 ±{limit}，中线为零"
    ET.SubElement(svg, "path", d=f"M160 60v{34*len(labels)+12}", stroke="#888")
    for i, (_, _, s) in enumerate(entries):
        y = 80 + 34 * i
        ET.SubElement(svg, "circle", cx=f"{160+140*(s['avg']/limit):.4f}", cy=str(y),
                      r="6", fill=("#0072B2", "#D55E00")[i % 2])
        ET.SubElement(svg, "text", x="325", y=str(y+5)).text = labels[i]
    ET.ElementTree(svg).write(out / files["figure"], encoding="utf-8")


@publish_guard
def weave(recipe, inbox, out):
    if out.resolve().is_relative_to(inbox.resolve()):
        raise ValueError("禁止向输入目录写入")
    out.mkdir(parents=True, exist_ok=True)
    case, target = load(inbox / "case.json"), out / "result.json"
    save(target, envelope(case, {}, {}, out, ["尚未完成数据联接与复算"]))
    try:
        plan = load(recipe)
        strict, keys = report_policy(case,inbox)
        names = output_names(case, out, strict)
        folder, inputs = stamp_run(recipe, inbox, out, plan)
        seal = milestone(folder, 1, None, inputs)
        kept, removed, evidence = assemble(inbox, plan)
        seal = milestone(folder, 2, seal, evidence)
        trace, mirrors = row_ledger(inbox, plan, kept, removed["rejected"])
        membership = [[k, g, str(x)] for k, (g, x) in kept.items()]
        seal = milestone(folder, 3, seal, [membership, removed, trace, mirrors])
        save(out / names["exclusions"], removed)
        results = estimate(kept)
        seal = milestone(folder, 4, seal, results)
        with (out / names["members"]).open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["id", "stratum", "reading"])
            w.writerows((k, g, x) for k, (g, x) in kept.items())
        with (out / names["ledger"]).open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["layer", "row", "id", "disposition"])
            w.writerows((i, n, k, "|".join(why)) for i, n, k, why in trace)
        values = {}
        if "stats" in names:
            outside = {k for item in results for k in item["outside"]}
            def overall(skip):
                xs = [v for k,(_,v) in kept.items() if k not in skip]
                return describe(xs) if xs else {"n":0}
            values = report_values(case,plan,keys,results,evidence,removed,overall(set()),overall(outside))
            save(out/names["stats"],values)
        publish(out, plan, results, names, values if strict else None)
        if __package__:
            from .ledger_echo import check_render, reconcile
        else:
            from ledger_echo import check_render, reconcile
        rendering = check_render(out / names["figure"], results)
        outputs = {n: digest(out / n) for n in names.values()}
        seal = milestone(folder, 5, seal, outputs)
        payload = dict(comparisons=results, lineage=evidence, protocol=digest(recipe), metric=plan["metric"],
                       unit=plan["unit"], report=names["report"], figure=names["figure"], ledger=names["ledger"],
                       exclusions=names["exclusions"], readings=names["members"], row_flow=trace,
                       mirrors=mirrors, run_seal=seal, rendering=rendering)
        if values:
            payload.update(stats=names["stats"],metrics=values)
            payload.update({k:values[k] for k in contract(case)[0] & values.keys() if k not in payload})
        warnings = [] if results else ["没有有效观测"]
        if any(m["different"] for m in mirrors):
            warnings.append("镜像读数冲突，已隔离")
        if any(m["absent"] or m["extra"] for m in mirrors):
            warnings.append("镜像键集不一致，未匹配项已隔离")
        packet = envelope(case, plan, payload, out, warnings)
        save(target, dict(packet, status="partial", uncertainty=packet["uncertainty"] + ["等待复算"]))
        reconcile(recipe, inbox, out, pending=True)
        save(target, packet)
        return packet["status"] == "completed"
    except Exception as exc:
        save(target, envelope(case, {}, {}, out, [str(exc)]))
        raise


if __name__ == "__main__":
    if auto_requested():
        sys.exit(auto_run(weave, "weave.json", infer_plan))
    sys.exit(run_cli(weave, **vars(arguments())))
