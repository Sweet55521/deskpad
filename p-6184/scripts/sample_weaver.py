import sys; sys.dont_write_bytecode = True
import argparse, csv, hashlib, io, json, math, re, sqlite3, statistics
from collections import defaultdict
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET
if __package__:
    from . import sounding_line as sky
    from .flight_io import (allowed_files, auto_requested, auto_run, contract, load_json, publish_guard, read_text,
                            resolve_output_targets, run_cli, workdir, write_reproduction)
else:
    import sounding_line as sky
    from flight_io import (allowed_files, auto_requested, auto_run, contract, load_json, publish_guard, read_text,
                           resolve_output_targets, run_cli, workdir, write_reproduction)


key_columns, composite_key = sky.key_columns, sky.composite_key

REPORT_RULE = '默认生成带队列、主分析和敏感性比较的科研报告。明确要求纯键值行且禁止额外数字时使用 key = value。'
QUALITY = ("missing.csv","invalid_numeric.csv","duplicates.csv","outliers.csv")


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
    pattern = r"(?:key|键名?|字段名?)[>\x60\]\s]*(?:=|＝)[<\x60\[\s]*(?:value|数?值|数字)|key[_ -]?value|逐行键值"
    declared = json.dumps(spec, ensure_ascii=False)
    prose = r"narrative|自由叙述|自然语言报告|科研报告"
    ban = (r"(?:禁止|严禁|不允许|不得|不能|杜绝|不含|无)(?:出现|附加|引入|添加|输出|包含)?"
           r"[^，。\n]{0,18}(?:数字|数值|其他内容|额外内容|其余内容)|"
           r"(?:no|forbid\w*|without|must not)[^.\n]{0,35}(?:numbers?|digits?|other content)|"
           r"(?:只允许|仅允许|仅限|只写|仅写|只输出|仅输出|only|exclusively)[^。.\n]{0,22}(?:key|键值)|"
           r"(?:forbid_extra_numbers|no_extra_numbers|no_untraced_numbers)\"?\s*:\s*true")
    def strict_request(text):
        return bool(re.search(pattern,text,re.I) and re.search(ban,text,re.I))
    strict = (not re.search(prose, str(spec.get("report_format","")),re.I)
              and (strict_request(declared) or strict_request(task)
                   or (re.search(pattern,declared,re.I) and re.search(ban,task,re.I))))
    strict = bool(strict)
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


def output_names(case, out, strict=False, raster=None):
    defaults = {"members":"members.csv", "ledger":"ledger.csv", "exclusions":"exclusions.json",
                "report":"report.md", "figure":"tracks.svg"}
    requested = contract(case)[1] + (allowed_files(case) or [])
    metric_files = [s for s in requested if Path(s).name in ("stats.json","metrics.json")]
    defaults["stats"] = metric_files[0] if metric_files else "stats.json"
    defaults.update({n:n for n in QUALITY})
    if raster is None:
        raster = sky.can_rasterize()
    if raster:
        defaults["png"] = "tracks.png"
    files = resolve_output_targets(case, out, defaults)
    if files.get("png")=="tracks.png" and not any(n.endswith(".png") for n in requested):
        files["png"] = str(Path(files["figure"]).with_suffix(".png"))
    files["reflight"] = "reflight_stations.py"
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


def report_values(case, plan, keys, results, evidence, removed, full, screened, flights=()):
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
    for i,block in enumerate(flights):
        values[f"soundings.{i}.profile_n"] = block["profile_n"]
        for name,value in block["wind_estimate"].items():
            if type(value) in (int,float):
                values[f"soundings.{i}.wind_estimate.{name}"] = value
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


def sqlite_authorizer(action, arg1, arg2, database, trigger):
    """Only raw reads and read-only schema inspection are needed."""
    if action in (sqlite3.SQLITE_SELECT,sqlite3.SQLITE_READ):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA and arg1.lower() in ("table_info","table_xinfo"):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def readonly_db(path):
    path = Path(path).resolve()
    if Path(str(path)+"-wal").exists():
        raise ValueError("请提供已合并 WAL 的 SQLite 冻结快照")
    db = sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)
    db.execute("PRAGMA query_only=ON")
    db.set_authorizer(sqlite_authorizer)
    return db


def infer_plan(case, task, inbox):
    """从实际表头、动词和单位选择唯一主测量及同键表，歧义时请给对应字段。"""
    def measurement_unit(label,units):
        if len(units)>1:
            raise ValueError("单位不统一，先按字典换算再分析")
        if case.get("unit") or units:
            return case.get("unit") or next(iter(units))
        pattern = r"(?:[uµμnm]?g/m[³3]|nmol/m[²2]/s|ppb|ppm|°C|℃|\bK\b|%)"
        for text in (label,task):
            found = set(re.findall(pattern,re.sub(r"\d\s*%","",text)))
            if found:
                return found.pop() if len(found)==1 else "单位未注明"
        return "单位未注明"
    if isinstance(case.get("layers"), list):
        plan = {k:case[k] for k in ("metric","unit","missing","bounds","bind","soundings") if k in case}
        layers = sky.layers_for(case)
        if not layers or not layers[0].get("read"):
            raise ValueError("请指定主表及 read 测量列")
        units = set()
        for spec in layers:
            if spec.get("read"):
                rows,_ = read_layer(inbox,spec)
                unit_col = next((k for k in (rows[0] if rows else {}) if k.lower() in ("unit","units","单位","量纲")),None)
                if unit_col:
                    units.update(r[unit_col] for r in rows if r[unit_col])
        plan.setdefault("metric",layers[0]["read"])
        return dict(plan,layers=layers,unit=measurement_unit(layers[0]["read"],units))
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
            with closing(readonly_db(file)) as db:
                tables = db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
                for name, in tables:
                    if name.startswith("sqlite_"):
                        continue
                    q = db.execute('SELECT * FROM "' + name.replace('"','""') + '"')
                    sources.append((file, name, [d[0] for d in q.description], list(q)))
    layers, labels, units = [], [], set()
    selected = key_columns(case) if "key" in case or "composite_key" in case else None
    time_fields = ("visitdate","visitdatetime","datetime","timestamp","date","time","采样时间","日期","观测时次","时次")
    by_time = not selected and any(
        single(header,time_fields) and (re.search("时次|逐日|每日|时间|访视|日期|visit_date|timestamp",task,re.I)
        or (single(header,("visitdate","visitdatetime","timestamp","观测时次")) is not None))
        for _,_,header,_ in sources)
    for file, table, header, body in sources:
        if selected:
            if not set(selected).issubset(header):
                continue
            key = selected[0] if len(selected)==1 else selected
        else:
            key = single(header, ("observationid","sampleid","recordid","样本编号","样本id","id",
                                  "siteid","stationid","站点编号","站号","site","station","站点"))
        if key is None or not body:
            continue
        if by_time and norm(key) in ("siteid","site","station","stationid","站点","站号","站点编号"):
            visit = single(header,time_fields)
            if visit:
                key = [key,visit]
        item = dict(file=file.relative_to(inbox).as_posix(), key=key)
        columns = key_columns(item)
        if table is not None:
            item["table"] = table
        group = single(header, ("group","zone","class","type","groupid","category","siteclass","stationtype","分组","类别","组别","站点类型","区域"))
        if group and group not in columns:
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
        fields = [x for x in header if x not in (*columns,group,flag,unit_col)]
        candidates = [x for x in fields if re.match(r"^(?:pm25|pm10|pm|ozone|o3|flux|concentration|temperature|temp|reading|value|measurement|浓度|读数|测量|臭氧|气温|温度)", norm(x))]
        explicit = case.get("measure") or next((c for c in fields if norm(c)==norm(case.get("metric",""))),None)
        requested = [x for x in fields if x == explicit or (len(norm(x)) >= 2 and norm(x) in norm(task))]
        if explicit and explicit not in fields:
            if not group and not flag:
                continue
            candidates = []
        elif explicit in fields:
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
    prefer_db = bool(re.search(r"(?:以|主源为|use)\s*(?:sqlite|数据库)",task,re.I))
    layers.sort(key=lambda v: ("read" not in v, ("table" in v) != prefer_db))
    plan = dict(layers=layers,metric=case.get("metric") or layers[0]["read"],
                unit=measurement_unit(layers[0]["read"],units))
    sky.layers_for(plan)
    if "soundings" in case:
        plan["soundings"] = case["soundings"]
    if "bounds" in case:
        plan["bounds"] = case["bounds"]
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
    channels = [sky.companion(plan,spec) for _,code,spec in sky.flight_plan(plan) if code in sky.PAIRED | sky.CONTINUOUS]
    for spec in [*plan["layers"],*channels]:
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
    for i, spec in enumerate(sky.layers_for(plan), 1):
        columns = key_columns(spec)
        rows, _ = read_layer(inbox, spec)
        first = {}
        for n, row in enumerate(rows, 1):
            key = composite_key(row,columns)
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
        with closing(readonly_db(src)) as db:
            rows = db.execute(sql)
            head, data = [d[0] for d in rows.description], list(rows)
    else:
        with io.StringIO(read_text(src), newline="") as f:
            rows = csv.reader(f, delimiter="\t" if src.suffix.lower() == ".tsv" else ",", strict=True)
            head, data = next(rows, []), list(rows)
    columns = key_columns(spec)
    need = set(columns) | {spec[k] for k in ("read","group") if k in spec} | set(spec.get("qc", {}))
    if not set(columns).issubset(head):
        raise ValueError(f"{src.name} 缺少主键列 "+", ".join(k for k in columns if k not in head))
    if not need.issubset(head) or len(set(head)) != len(head) or any(len(r) != len(head) for r in data):
        raise ValueError(f"{src.name} 列缺失、重名或错位")
    if before != digest(src):
        raise ValueError("源文件变化")
    return [dict(zip(head, ("" if x is None else str(x).strip() for x in r))) for r in data], {
        "file": spec["file"], "sql": sql, "count": len(data), "key_columns":columns, "sha256": before}


def assemble(inbox, plan):
    layers = sky.layers_for(plan)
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
    losses,repeated = defaultdict(set),defaultdict(set)
    for no, spec in enumerate(layers, 1):
        if not all(isinstance(values, list) and all(isinstance(v, str) for v in values)
                   for values in spec.get("qc", {}).values()):
            raise ValueError("QC 合格值须为字符串数组")
        rows, stamp = read_layer(inbox, spec)
        columns = key_columns(spec)
        stamp["keys"] = len({key for row in rows if (key:=composite_key(row,columns))})
        evidence.append(stamp)
        for seq, row in enumerate(rows, 1):
            key = composite_key(row,columns)
            failed = [col for col, ok in spec.get("qc", {}).items() if row[col] not in ok]
            if not key:
                blank.append([no, seq, failed])
                continue
            for col in failed:
                losses[key].add(f"qc:{no}:{col}")
            if no in catalog[key]:
                repeated[key].add(no)
            if catalog[key].setdefault(no, row) != row:
                losses[key].add(f"duplicate:{no}")
    kept = {}
    for key, bundle in sorted(catalog.items()):
        if len(repeated.get(key,()))>1 and any(r.startswith("duplicate:") for r in losses.get(key,())):
            losses[key].add("many_to_many")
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


def station_census(trace, evidence, kept):
    """Compare physical row multiplicities with one-observation-per-key membership."""
    counts = [defaultdict(int) for _ in evidence]
    sampled = []
    for layer, _, key, reasons in trace:
        if key:
            counts[layer-1][key] += 1
        if "sample" in reasons:
            sampled.append(key)
    if sorted(sampled)!=sorted(kept) or any(len(c)!=s["keys"] for c,s in zip(counts,evidence)):
        raise ValueError("联表样本量膨胀或成员与来源键数不一致")
    common = set.intersection(*(set(c) for c in counts))
    if not set(kept)<=common:
        raise ValueError("样本含未匹配键")
    multiplicity = {k:[c[k] for c in counts] for k in sorted(common)}
    raw = sum(math.prod(v) for v in multiplicity.values())
    return dict(primary_rows=evidence[0]["count"], primary_keys=len(counts[0]), matched_keys=len(common),
                raw_join_rows=raw, excess_rows=raw-len(common),
                many_to_many=[k for k,v in multiplicity.items() if sum(n>1 for n in v)>1],
                eligible_keys=len(kept), unique_members=True)


def quality_tables(inbox,plan,stats,flow):
    """分别记录原表缺测、非法数值、重复与物理或统计异常，不改变分析成员。"""
    tables = {n:[["layer","row","id","field","raw","reason","disposition"]] for n in QUALITY}
    empty,bad,repeat,outside = tables.values()
    flags = {key for group in stats for key in group["outside"]}
    disposition = {(layer,i):"|".join(reasons) for layer,i,_,reasons in flow}
    codes = {str(s).strip() for s in plan.get("missing",[])}
    sentinels = set()
    for token in codes:
        try:
            if Decimal(token).is_finite():
                sentinels.add(Decimal(token))
        except InvalidOperation:
            pass
    for layer,spec in enumerate(sky.layers_for(plan),1):
        columns = key_columns(spec)
        records,_ = read_layer(inbox,spec)
        seen = {}
        for i,row in enumerate(records,1):
            key = composite_key(row,columns)
            path = disposition[layer,i]
            def note(table,column,reason):
                table.append([layer,i,key,column,row[column],reason,path])
            for column in columns+([spec["group"]] if "group" in spec else []):
                if not row[column]:
                    note(empty,column,"空白")
            if key and key in seen:
                field = columns[0] if len(columns)==1 else json.dumps(columns,ensure_ascii=False,separators=(",",":"))
                repeat.append([layer,i,key,field,key,"完全重复" if seen[key]==row else "同键冲突",path])
            if key:
                seen.setdefault(key,row)
            if "read" not in spec:
                continue
            col = spec["read"]
            value = row[col]
            if not value or value in codes or value.upper() in {"ND","NA","<LOD","<LOQ"}:
                note(empty,col,"空白或缺测代码")
                continue
            try:
                v = Decimal(value)
                if not v.is_finite() or not math.isfinite(float(v)):
                    raise ValueError
            except (InvalidOperation,ValueError,OverflowError):
                note(bad,col,"非有限值或非法数字")
                continue
            if v in sentinels:
                note(empty,col,"数值哨兵")
            elif "bounds" in plan and not Decimal(str(plan["bounds"][0]))<=v<=Decimal(str(plan["bounds"][1])):
                note(outside,col,"物理越界")
            elif layer==1 and key in flags and path=="sample":
                note(outside,col,"组内 Tukey 围栏")
    for name,rows in tables.items():
        buf = io.StringIO(newline="")
        csv.writer(buf,lineterminator="\n").writerows(rows)
        yield name,buf.getvalue().encode()


def checked_report(text):
    if re.search(r"\{\{[^{}\n]*\}\}|\$\{[^}\n]+\}|\{[a-zA-Z_][\w.:-]*\}|<<[^<>\n]+>>",text):
        raise ValueError("报告含未解析占位符，请核对指标与来源")
    return text


def exclusion_book(rejected, trace, names):
    # Preserve the compact schema of legacy tracks.md workflows.
    if names["report"]=="tracks.md":
        return rejected
    records = [dict(layer=i,row=n,id=k,reasons=reasons) for i,n,k,reasons in trace
               if reasons not in (["sample"],["linked"])]
    return dict(rejected, rows=records)


def research_report(plan, results, audit, evidence, mirrors, removed, flights=()):
    """Populate one Markdown template from the verified summaries, with scalar fields only."""
    def clean(value):
        return str(value).replace("|",r"\|").replace("\n"," ").replace("\r"," ")
    layer_rows = ["|来源|观测键（按序）|原始行数|非空唯一键|", "|---|---|---:|---:|"]
    for src,spec in zip(evidence,plan["layers"]):
        origin = src["file"]+(" / "+spec["table"] if "table" in spec else "")
        fields = "、".join(clean(k) for k in src["key_columns"])
        layer_rows.append(f'|{clean(origin)}|{fields}|{src["count"]}|{src["keys"]}|')
    strata = ["|分组|分析口径|样本量|均值|样本标准差|", "|---|---|---:|---:|---:|"]
    notes = []
    for result in results:
        label = clean(result["stratum"])
        full,screened = result["full"],result["screened"]
        for mode,item in (("主分析",full),("敏感性",screened)):
            spread = "不可估" if item["sd"] is None else item["sd"]
            strata.append(f'|{label}|{mode}|{item["n"]}|{item["avg"]}|{spread}|')
        if result["outside"]:
            delta = float(format(screened["avg"]-full["avg"],".10g"))
            notes.append(f'{label}组标记 {len(result["outside"])} 个观测，筛查后均值变化 {delta:+g} {clean(plan["unit"])}。')
    if results and not notes:
        notes.append("两种口径的成员相同，均值未因本次筛查发生变化。")
    if not results:
        notes.append("没有满足全部条件的观测，无法估计组均值。")
    checks = [f'第 {m["layer"]} 层相对主表缺少 {len(m["absent"])} 个键，另有 {len(m["extra"])} 个键，'
              f'共有键中 {len(m["different"])} 个读数不同。' for m in mirrors]
    answer = sky.findings(flights,clean(plan["unit"]))
    if not answer:
        answer = ("主分析纳入 {eligible_keys} 个观测键。".format(**audit) +
                  ("各组均值为 "+"、".join(f'{clean(r["stratum"])} {r["full"]["avg"]}' for r in results)
                   +" "+clean(plan["unit"])+"。" if results else "没有可供比较的合格观测。"))
    return """# {metric} 联表分析（{unit}）

{answer}

## 来源与队列流程

{layers}

|处理阶段|计数|
|---|---:|
|主表原始行|{primary_rows}|
|主表非空唯一键|{primary_keys}|
|各层均出现的键|{matched_keys}|
|通过读数、分组和质控检查的键|{eligible_keys}|
|敏感性分析保留的键|{screened_n}|

按原始行直接内联会产生 {raw_join_rows} 行。其中 {many} 个键存在多对多匹配，按键归并避免了 {excess_rows} 行重复计数。
各层共有 {keyless} 行缺少观测键，键并集内有 {excluded} 个键被隔离。排除原因可重叠，不能逐项相加。

{checks}

## 主分析与敏感性分析

均值和样本标准差均以 {unit} 计。主分析保留全部合格读数，敏感性分析仅剔除落在组内四分位围栏之外的观测。

{groups}

{notes}

## 方法与局限性

组内至少四个观测时，按包含端点的四分位数计算 1.5 倍四分位距围栏。单例组无法估计样本标准差。
未匹配与质控排除可能改变组间构成。表内分组均值描述全部有效键。推断仅使用对应的实际纳入键，不能据此证明因果。
""".format(answer=answer,metric=clean(plan["metric"]),unit=clean(plan["unit"]),layers="\n".join(layer_rows),
           groups="\n".join(strata),notes="\n".join(notes),checks="\n".join(checks) or "本次未声明读数镜像。",
           screened_n=sum(r["screened"]["n"] for r in results),many=len(audit["many_to_many"]),
           keyless=len(removed["keyless"]),excluded=len(removed["rejected"]),**audit)


def publish(out, plan, results, files, strict_values=None, narrative=None):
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
        report.write_bytes(checked_report(narrative or "\n\n".join(["# "+title,*labels])+"\n").encode())
    limit = max([abs(e[2]["avg"]) for e in entries] + [0]) or 1
    width = max(880, 380 + max(len(s) for s in labels + [title]) * 16)
    height = 95 + 34 * len(labels)
    svg = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", width=str(width), height=str(height),
                     viewBox=f"0 0 {width} {height}", **{"font-size": "16"})
    ET.SubElement(svg, "text", x="12", y="24").text = title
    ET.SubElement(svg, "text", x="12", y="50").text = f"总体口径，分组均值，横向范围 ±{limit}，中线为零"
    ET.SubElement(svg, "path", d=f"M160 60v{34*len(labels)+12}", stroke="#888")
    for i, (_, _, s) in enumerate(entries):
        y = 80 + 34 * i
        ET.SubElement(svg, "circle", cx=f"{160+140*(s['avg']/limit):.4f}", cy=str(y),
                      r="6", fill=("#0072B2", "#D55E00")[i % 2])
        ET.SubElement(svg, "text", x="325", y=str(y+5)).text = labels[i]
    ET.ElementTree(svg).write(out / files.get("domain_figure",files["figure"]), encoding="utf-8")


def disposition(payload):
    """可复算的隔离与几何检查只作提醒，保留必需估计缺失和镜像读数冲突。"""
    warnings = []
    hard = [] if payload["comparisons"] else ["没有有效观测"]
    hard.extend(sky.wind_warnings(payload.get("soundings",[])))
    if any(m["different"] for m in payload["mirrors"]):
        hard.append("镜像读数冲突，已隔离")
    if any(m["absent"] or m["extra"] for m in payload["mirrors"]):
        warnings.append("镜像键集不一致，未匹配项已隔离")
    if payload["station_census"]["many_to_many"]:
        warnings.append("多对多匹配已按观测键消重，冲突键隔离，详见排除账本")
    if payload["rendering"].startswith("geometry-only"):
        warnings.append(payload["rendering"])
    payload["warnings"] = warnings
    return hard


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
        sky.flight_names(plan,names)
        folder, inputs = stamp_run(recipe, inbox, out, plan)
        seal = milestone(folder, 1, None, inputs)
        kept, removed, evidence = assemble(inbox, plan)
        seal = milestone(folder, 2, seal, evidence)
        trace, mirrors = row_ledger(inbox, plan, kept, removed["rejected"])
        membership = [[k, g, str(x)] for k, (g, x) in kept.items()]
        seal = milestone(folder, 3, seal, [membership, removed, trace, mirrors])
        audit = station_census(trace,evidence,kept)
        save(out / names["exclusions"], exclusion_book(removed,trace,names))
        results = estimate(kept)
        for name,raw in quality_tables(inbox,plan,results,trace):
            (out/names[name]).write_bytes(raw)
        seal = milestone(folder, 4, seal, results)
        with (out / names["members"]).open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["id", "stratum", "reading"])
            w.writerows((k, g, x) for k, (g, x) in kept.items())
        with (out / names["ledger"]).open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["layer", "row", "id", "disposition"])
            w.writerows((i, n, k, "|".join(why)) for i, n, k, why in trace)
        flights = sky.run_soundings(inbox,out,plan,kept,removed,names,read_layer,save)
        values = {}
        if "stats" in names:
            outside = {k for item in results for k in item["outside"]}
            def overall(skip):
                xs = [v for k,(_,v) in kept.items() if k not in skip]
                return describe(xs) if xs else {"n":0}
            values = report_values(case,plan,keys,results,evidence,removed,overall(set()),overall(outside),flights)
            save(out/names["stats"],values)
        publish(out, plan, results, names, values if strict else None,
                None if strict else research_report(plan,results,audit,evidence,mirrors,removed,flights))
        for svg,png in sky.plot_pairs(names):
            sky.write_png(out/svg,out/png,digest(out/svg))
        write_reproduction(out, "sample_weaver.py", recipe, inbox, verifier="ledger_echo.py",filename=names["reflight"])
        if __package__:
            from .ledger_echo import check_render, reconcile
        else:
            from ledger_echo import check_render, reconcile
        rendering = check_render(out / names.get("domain_figure",names["figure"]), results)
        outputs = {n: digest(out / n) for n in names.values()}
        seal = milestone(folder, 5, seal, outputs)
        payload = dict(comparisons=results, lineage=evidence, protocol=digest(recipe), metric=plan["metric"],
                       unit=plan["unit"], report=names["report"], figure=names["figure"], ledger=names["ledger"],
                       exclusions=names["exclusions"], readings=names["members"], row_flow=trace,
                       mirrors=mirrors, station_census=audit, reflight=names["reflight"], run_seal=seal, rendering=rendering)
        if "png" in names:
            payload["png"] = names["png"]
        if flights:
            payload.update(soundings=flights,sounding_archive=names["sounding_archive"],
                           domain_figure=names["domain_figure"],station_passage=names["station_passage"])
        if values:
            payload.update(stats=names["stats"],metrics=values)
            payload.update({k:values[k] for k in contract(case)[0] & values.keys() if k not in payload})
        packet = envelope(case, plan, payload, out, disposition(payload))
        save(target, dict(packet, status="partial", uncertainty=packet["uncertainty"] + ["等待复算"]))
        reconcile(recipe, inbox, out, pending=True)
        save(target, packet)
        return packet["status"] == "completed"
    except Exception as exc:
        save(target, envelope(case, {}, {}, out, [str(exc)]))
        raise


if __name__ == "__main__":
    if __package__:
        from .flight_io import entry_tools
    else:
        from flight_io import entry_tools
    entry_tools(infer_plan)
    if auto_requested():
        sys.exit(auto_run(weave, "weave.json", infer_plan))
    sys.exit(run_cli(weave, **vars(arguments())))
