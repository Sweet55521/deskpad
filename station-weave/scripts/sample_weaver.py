import sys; sys.dont_write_bytecode = True
import ast, operator, bisect, os
import argparse, csv, hashlib, io, json, math, re, sqlite3, statistics
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET
if __package__:
    from . import sounding_line as sky, flight_io as fio
    from .flight_io import (allowed_files, auto_requested, auto_run, contract, load_json, publish_guard, read_text,
                            resolve_output_targets, run_cli, workdir, write_reproduction)
else:
    import sounding_line as sky, flight_io as fio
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
                "report":"report.md", "figure":"tracks.svg", "cleaned":"cleaned.csv"}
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
        files["png"] = Path(files["figure"]).with_suffix(".png").as_posix()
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


SQL_FUNCTIONS = frozenset("""
abs avg count sum total min max round coalesce ifnull nullif iif printf group_concat instr
substr substring trim ltrim rtrim lower upper length typeof date datetime time strftime julianday
row_number rank dense_rank lag lead first_value last_value replace like glob
""".split())


def sqlite_authorizer(action, arg1, arg2, database, trigger):
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").casefold() in SQL_FUNCTIONS:
        return sqlite3.SQLITE_OK
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA and arg1.lower() in ("table_info","table_xinfo"):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def readonly_db(path):
    path = Path(path).resolve()
    if Path(str(path)+"-wal").exists():
        raise ValueError("请提供已合并 WAL 的 SQLite 冻结快照")
    db = sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        if any(re.match(r"\s*CREATE\s+VIRTUAL\b", sql or "", re.I)
               for sql, in db.execute("SELECT sql FROM sqlite_master WHERE type='table'")):
            raise ValueError("不接受含虚拟表的 SQLite 快照")
        db.set_authorizer(sqlite_authorizer)
        return db
    except Exception:
        db.close()
        raise


def source_tables(inbox):
    for file in sorted(inbox.rglob("*")):
        if not file.is_file() or file.is_symlink() or inbox.resolve() not in file.resolve().parents:
            continue
        suffix = file.suffix.casefold()
        if suffix in (".csv",".tsv"):
            with io.StringIO(read_text(file),newline="") as stream:
                matrix = csv.reader(stream,delimiter="\t" if suffix==".tsv" else ",",strict=True)
                yield file,None,next(matrix,[]),list(matrix)
        elif suffix in (".db",".sqlite",".sqlite3",".db3"):
            with closing(readonly_db(file)) as db:
                for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
                    if not name.startswith("sqlite_"):
                        q = db.execute('SELECT * FROM "' + name.replace('"','""') + '"')
                        yield file,name,[d[0] for d in q.description],list(q)


def number(raw):
    try:
        x = float(raw)
        return x if math.isfinite(x) else None
    except (ValueError,TypeError,OverflowError):
        return None


def column_info(series,plan):
    valid = [str(x).strip() for x in series if not sky.is_missing(x,plan)]
    padded = any(re.fullmatch(r"0\d+",v) for v in valid)
    numeric = valid and all(number(x) is not None for x in valid)
    kind = ("空列" if not valid else "文本" if padded or not numeric else
            "整数" if all(float(v).is_integer() for v in valid) else "数值")
    return kind,len(series)-len(valid),len(set(valid)),padded


def profile(inbox,case):
    lines = ["","## 全源字段画像",""]
    count = 0
    try:
        for file,table,head,rows in source_tables(inbox):
            count += 1
            name = file.relative_to(inbox).as_posix()+(" / "+table if table else "")
            lines.extend(["",f"### {name}", f"原始行数 {len(rows)}，完全重复行数 {len(rows)-len(set(map(tuple,rows)))}。"])
            if not head or len(set(head))!=len(head) or any(len(r)!=len(head) for r in rows):
                lines.append("表头为空、重名或列数不一致，请核实原件。")
                continue
            lines += ["|列名|推断类型|缺失数|唯一非空数|前导零文本|候选单位|","|---|---|---:|---:|---|---|"]
            candidates = []
            units = {str(r[j]) for j,c in enumerate(head) if c.lower() in ("unit","units","单位","量纲")
                     for r in rows if r[j]}
            for i,col in enumerate(head):
                kind,missing,distinct,padded = column_info([r[i] for r in rows],case)
                if distinct and distinct==len(rows):
                    candidates.append(col)
                u = re.findall(r"(?:[uµμnm]?g/m[³3]|nmol/m[²2]/s|ppb|ppm|°C|℃|mg/L|mmHg|%|\[[^]]+\]|\([^)]+\))",col,re.I)
                unit = "、".join(u or (sorted(units) if kind in ("整数","数值") else [])) or "待核"
                lines.append(f"|{col.replace('|','&#124;')}|{kind}|{missing}|{distinct}|{'是，保留文本' if padded else '否'}|{unit}|")
            lines += ["候选主键（单列）"+"、".join(candidates or ["无"])+
                      "。核实歧义、复合键、单位和质控方向，列值唯一不代表业务键。"]
    except (ValueError,sqlite3.Error,OSError,csv.Error) as exc:
        lines.append("读取受阻，请核实原件。"+str(exc))
    if not count:
        lines.append("未发现可读数据表。请提供带表头的 CSV、TSV 或只读 SQLite 普通表。")
    lines += ["","## 两步运行","核对原表后将草案保存为 weave.json。","~~~sh",
              'python -B scripts/sample_weaver.py digest --input INPUT --work WORK',
              'python -B scripts/sample_weaver.py build WORK/weave.json INPUT OUTPUT',"~~~"]
    return lines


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
        plan = {k:case[k] for k in ("metric","unit","missing","bounds","bind","soundings","cleaning_steps","derive","reconcile_checks","sql_checks","mirrors","report_template") if k in case}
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
    sources = list(source_tables(inbox))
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
        if not body or not header:
            continue
        if key is None or selected==[]:
            key = []
        if by_time and isinstance(key,str) and norm(key) in ("siteid","site","station","stationid","站点","站号","站点编号"):
            visit = single(header,time_fields)
            if visit:
                key = [key,visit]
        item = dict(file=file.relative_to(inbox).as_posix(), key=key)
        columns = key_columns(item)
        if table is not None:
            item["table"] = table
        group = single(header, ("group","g","zone","class","type","groupid","category","siteclass","stationtype","分组","类别","组别","站点类型","区域"))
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
        if not candidates and not explicit and (not key or len(sources)==1):
            numeric = [col for col in fields if column_info([r[header.index(col)] for r in body],case)[0] in ("整数","数值")]
            if numeric:
                candidates = [single(numeric,("outcome","y","response","score","结果")) or numeric[0]]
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
        raise ValueError("未找到有数据的测量列，请提供真实表头和观测行并核实 read。")
    if any(not layer["key"] for layer in layers):
        # An unkeyed file cannot be silently joined to any other source.
        preferred = sorted((item for item in layers if "read" in item),
                           key=lambda item: ("table" in item, not bool(item["key"])))
        if not preferred[0]["key"]:
            layers = preferred[:1]
        else:
            layers = [item for item in layers if item["key"]]
        labels = [item["read"] for item in layers if "read" in item]
    if len({norm(k) for k in labels}) > 1:
        raise ValueError("多个读数列无法确认镜像关系，请在 layers 中指定主表和镜像")
    prefer_db = bool(re.search(r"(?:以|主源为|use)\s*(?:sqlite|数据库)",task,re.I))
    layers.sort(key=lambda v: ("read" not in v, ("table" in v) != prefer_db))
    plan = dict(layers=layers,metric=case.get("metric") or layers[0]["read"],
                unit=measurement_unit(layers[0]["read"],units))
    sky.layers_for(plan)
    for field in ("soundings","cleaning_steps","derive","sql_checks","reconcile_checks","mirrors","report_template"):
        if field in case:
            plan[field] = case[field]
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


infer_plan.profile = profile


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
            key = composite_key(row,columns) if columns else f"row:{n}"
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
    if "table" in spec or "sql" in spec:
        sql = spec.get("sql") if "sql" in spec else 'SELECT * FROM "' + spec["table"].replace('"', '""') + '"'
        if not isinstance(sql,str) or not re.match(r"^\s*(SELECT|WITH)\b", sql, re.I):
            raise ValueError("SQLite 仅接受 SELECT / WITH 只读查询")
        with closing(readonly_db(src)) as db:
            rows = db.execute(sql)
            head, data = [d[0] for d in rows.description], list(rows)
    else:
        with io.StringIO(read_text(src), newline="") as f:
            rows = csv.reader(f, delimiter="\t" if src.suffix.lower() == ".tsv" else ",", strict=True)
            head, data = next(rows, []), list(rows)
    columns = key_columns(spec)
    if not columns and not spec.get("read") and not spec.get("_scan"):
        raise ValueError("无主键的观测层必须指定 read")
    need = set(columns) | {spec[k] for k in ("read","group") if k in spec} | set(spec.get("qc", {}))
    if not set(columns).issubset(head):
        raise ValueError(f"{src.name} 缺少主键列 "+", ".join(k for k in columns if k not in head))
    if not head or not all(head) or not need.issubset(head) or len(set(head)) != len(head) or any(len(r) != len(head) for r in data):
        raise ValueError(f"{src.name} 列缺失、重名或错位")
    if before != digest(src):
        raise ValueError("源文件变化")
    return [dict(zip(head, ("" if x is None else str(x).strip() for x in r))) for r in data], {
        "file": spec["file"], "sql": sql, "count": len(data), "key_columns":columns, "columns":head, "sha256": before}


class Observations(dict):
    """Legacy primary measurements plus the aligned rows for question-specific denominators."""
    def __init__(self,columns):
        super().__init__()
        self.wide = {}
        self.columns = columns
        self.numbers = {}
        self.ledger = []


def layout(stamps):
    fields, mappings = [], []
    for i,stamp in enumerate(stamps,1):
        names = {}
        for col in stamp["columns"]:
            name = col if col not in fields else f"layer{i}.{col}"
            if name in fields:
                raise ValueError("联表列名冲突 "+name)
            names[col] = name
            fields.append(name)
        mappings.append(names)
    return fields,mappings


def safe_expression(row,expr):
    """Interpret a bounded expression grammar. No attribute access, indexing or arbitrary calls."""
    ops = {ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv,
           ast.Mod:operator.mod,ast.Pow:operator.pow,ast.Eq:operator.eq,ast.NotEq:operator.ne,
           ast.Gt:operator.gt,ast.GtE:operator.ge,ast.Lt:operator.lt,ast.LtE:operator.le,
           ast.In:lambda a,b:a in b,ast.NotIn:lambda a,b:a not in b}
    funcs = {"abs":abs,"round":round,"sqrt":math.sqrt,"log":math.log,"log10":math.log10,
             "min":min,"max":max,"is_missing":lambda x:x is None,"not_missing":lambda x:x is not None}
    def cell(name):
        if name not in row:
            raise ValueError("未知字段 "+str(name))
        raw = row[name]
        return None if raw=="" else number(raw) if number(raw) is not None else raw
    def visit(t):
        if isinstance(t,ast.Name):
            return cell(t.id)
        if isinstance(t,ast.Constant) and type(t.value) in (float,int,str,bool,type(None)):
            return t.value
        if isinstance(t,(ast.List,ast.Tuple)):
            return [visit(i) for i in t.elts]
        if isinstance(t,ast.BoolOp):
            return (all if isinstance(t.op,ast.And) else any)(visit(i) for i in t.values)
        if isinstance(t,ast.UnaryOp):
            v = visit(t.operand)
            if isinstance(t.op,ast.Not):
                return not v
            if isinstance(t.op,(ast.USub,ast.UAdd)):
                return None if v is None else float(v)*(-1 if isinstance(t.op,ast.USub) else 1)
        if isinstance(t,ast.Compare):
            left = visit(t.left)
            for op,right in zip(t.ops,t.comparators):
                value = visit(right)
                if type(op) not in ops:
                    raise ValueError("不支持的比较")
                if left is None or value is None:
                    if type(op) not in (ast.Eq,ast.NotEq):
                        return False
                if not ops[type(op)](left,value):
                    return False
                left = value
            return True
        if isinstance(t,ast.BinOp) and type(t.op) in ops:
            a,b = visit(t.left),visit(t.right)
            if a is None or b is None:
                return None
            if isinstance(t.op,ast.Pow) and abs(float(b))>32:
                raise ValueError("指数超过限制")
            return ops[type(t.op)](float(a),float(b))
        if isinstance(t,ast.Call) and isinstance(t.func,ast.Name) and not t.keywords:
            name = t.func.id
            args = [visit(i) for i in t.args]
            if name=="col" and len(args)==1:
                return cell(args[0])
            if name in funcs:
                if None in args and name not in ("is_missing","not_missing"):
                    return None
                return funcs[name](*args)
        raise ValueError("表达式仅允许列名、算术、比较及白名单函数")
    if not isinstance(expr,str) or len(expr)>1024:
        raise ValueError("表达式须为长度不超过 1024 的字符串")
    return visit(ast.parse(expr,mode="eval").body)


def matches_where(row,where):
    if isinstance(where,str):
        return bool(safe_expression(row,where))
    if isinstance(where,list):
        return all(matches_where(row,item) for item in where)
    if not isinstance(where,dict):
        raise ValueError("where 需指定条件")
    if "column" not in where and "field" not in where:
        return all(matches_where(row,dict(column=k,**v) if isinstance(v,dict) else
                                 dict(column=k,op="in" if isinstance(v,list) else "==",value=v))
                   for k,v in where.items())
    raw = row[where.get("column",where.get("field"))]
    op = str(where.get("op","==")).lower()
    v = where.get("value",where.get("values"))
    if op in ("missing","is_missing","is_null","not_missing","not_null","notna"):
        return (raw=="") == (op in ("missing","is_missing","is_null"))
    if op in ("in","not_in","not in"):
        return (raw in map(str,v)) == (op=="in")
    ops = {"==":operator.eq,"=":operator.eq,"eq":operator.eq,"!=":operator.ne,"ne":operator.ne,
           ">":operator.gt,"gt":operator.gt,"<":operator.lt,"lt":operator.lt,
           ">=":operator.ge,"ge":operator.ge,"gte":operator.ge,"<=":operator.le,"le":operator.le,"lte":operator.le}
    if op not in ops:
        raise ValueError("未知筛选条件 "+op)
    if op not in ("==","=","eq","!=","ne") or type(v) in (float,int):
        return number(raw) is not None and number(v) is not None and ops[op](float(raw),float(v))
    return ops[op](raw,str(v))


def distribution(rows):
    result = {}
    if rows:
        for col in next(iter(rows.values())):
            values = [row[col] for row in rows.values()]
            nums = [v for x in values if (v:=number(x)) is not None]
            result[col] = dict(missing=values.count(""),n=len(nums),
                               mean=statistics.fmean(nums) if nums else None,
                               min=min(nums,default=None),max=max(nums,default=None))
    return result


def operations(plan):
    derive = plan.get("derive",{})
    if isinstance(derive,dict):
        derive = [dict(name=k,expr=v) for k,v in derive.items()]
    for d in derive:
        yield "derive",d
    for step in plan.get("cleaning_steps",[]):
        op = step.get("op") or step.get("action") or step.get("type") or step.get("method")
        if op not in ("filter","deduplicate","impute","winsorize","bin","derive"):
            raise ValueError("未知清洗步骤 "+str(op))
        yield op,step


def cleaning_rule(op,step,rows,fields):
    """Resolve each operation against the current distribution, never the original denominator."""
    col = step.get("column",step.get("field",step.get("source")))
    target = step.get("as") or step.get("new_column") or step.get("output") or step.get("name") or step.get("target")
    if op=="derive":
        return target or col,step.get("expr",step.get("expression",step.get("formula")))
    if op=="filter":
        where = step.get("where",step.get("condition",step.get("expr")))
        if where is None and col:
            where = dict(column=col,op=step.get("operator",step.get("predicate","==")),value=step.get("value"))
        return None,where
    if op=="deduplicate":
        subset = step.get("subset",step.get("columns",step.get("by",step.get("keys",fields))))
        subset = [subset] if isinstance(subset,str) else list(subset)
        if not subset or not set(subset)<=set(fields) or step.get("keep","first") not in ("first","last"):
            raise ValueError("去重列或 keep 无效")
        return None,subset
    if col not in fields:
        raise ValueError("未知清洗列 "+str(col))
    xs = sorted(v for r in rows.values() if (v:=number(r[col])) is not None)
    if op=="impute":
        strategy = step.get("strategy",step.get("method","constant" if "value" in step else "median"))
        if strategy=="constant":
            value = step["value"]
        elif strategy=="mode":
            value = statistics.mode(r[col] for r in rows.values() if r[col]!="")
        elif strategy in ("mean","median"):
            value = (statistics.fmean if strategy=="mean" else statistics.median)(xs)
        else:
            raise ValueError("未知填补策略 "+str(strategy))
        return "imputed_"+col,(col,str(value))
    if op=="winsorize":
        def quantile(p):
            if not 0<=p<=1 or not xs:
                raise ValueError("分位数须在 [0,1] 且有数值")
            pos = p*(len(xs)-1)
            a,b = math.floor(pos),math.ceil(pos)
            return xs[a]+(xs[b]-xs[a])*(pos-a)
        lo,hi = step.get("quantiles",step.get("limits",[step.get("lower_q",step.get("lower",.05)),
                                                       step.get("upper_q",step.get("upper",.95))]))
        if "bounds" in step:
            lo,hi = step["bounds"]
        elif 0<=lo<=hi<=1:
            lo,hi = quantile(lo),quantile(hi)
        if lo>hi:
            raise ValueError("缩尾界限逆序")
        return target or col,(col,lo,hi)
    edges = list(map(float,step.get("edges",step.get("bins",step.get("breaks",step.get("thresholds",[]))))))
    labels = step.get("labels")
    if not edges or not all(math.isfinite(x) for x in edges) or sorted(set(edges))!=edges:
        raise ValueError("分箱界点须严格递增")
    if labels and len(labels)==len(edges)-1:
        edges = edges[1:-1]
    if labels and len(labels)!=len(edges)+1:
        raise ValueError("分箱标签数与界点不符")
    return target or col+"_bin",(col,edges,labels)


def derived_value(row,expr):
    value = safe_expression(row,expr)
    if value is None:
        return ""
    if type(value) not in (int,float,str,bool) or (type(value)==float and not math.isfinite(value)):
        raise ValueError("派生列要求有限标量")
    return str(value)


def clean_rows(plan,obs,losses):
    rows = obs.wide
    for op,step in operations(plan):
        target,rule = cleaning_rule(op,step,rows,obs.columns)
        if target:
            if target in obs.columns and not (op=="winsorize" and target==rule[0]):
                raise ValueError("清洗列重名 "+target)
            if target not in obs.columns:
                obs.columns.append(target)
        before = distribution(rows)
        changed,seen,start = [],set(),len(rows)
        order = list(rows)
        if op=="deduplicate" and step.get("keep")=="last":
            order.reverse()
        for key in order:
            row = rows[key]
            if op in ("filter","deduplicate"):
                if op=="filter":
                    keep = matches_where(row,rule)
                else:
                    token = tuple(row[k] for k in rule)
                    keep = token not in seen
                    seen.add(token)
                if keep:
                    continue
                del rows[key]
                losses[key].add("cleaning:"+op)
            elif op=="impute":
                col,value = rule
                row[target] = "0" if row[col] else "1"
                if row[col]:
                    continue
                row[col] = value
            elif op=="winsorize":
                col,lo,hi = rule
                x = number(row[col])
                row[target] = row[col]
                if x is None or lo<=x<=hi:
                    continue
                row[target] = str(max(lo,min(hi,x)))
            elif op=="bin":
                col,edges,labels = rule
                x = number(row[col])
                row[target] = ""
                if x is None:
                    continue
                j = bisect.bisect_right(edges,x)
                row[target] = str(labels[j] if labels else j)
            else:
                row[target] = derived_value(row,rule)
            changed.append(obs.numbers[key])
        obs.ledger.append(dict(step=op,before_n=start,after_n=len(rows),affected_rows=sorted(changed),
                               before=before,after=distribution(rows),parameters=step))


def primary_number(raw,plan):
    if sky.is_missing(raw,plan) or number(raw) is None:
        return None
    x = Decimal(raw)
    lo,hi = plan.get("bounds",["-Infinity","Infinity"])
    return x if Decimal(str(lo))<=x<=Decimal(str(hi)) else None


def assemble(inbox, plan):
    layers = sky.layers_for(plan)
    if not layers or "read" not in layers[0] or not plan["unit"] or not plan["metric"]:
        raise ValueError("首表必须给出测量列，另需指标、单位")
    evidence, catalog, blank = [], defaultdict(dict), []
    losses,repeated = defaultdict(set),defaultdict(set)
    positions,primary = {},[]
    for no,spec in enumerate(layers,1):
        if not all(isinstance(values,list) and all(isinstance(v,str) for v in values)
                   for values in spec.get("qc",{}).values()):
            raise ValueError("QC 合格值须为字符串数组")
        rows,stamp = read_layer(inbox,spec)
        columns = key_columns(spec)
        unique = set()
        evidence.append(stamp)
        for seq,row in enumerate(rows,1):
            key = composite_key(row,columns) if columns else f"row:{seq}"
            if no==1:
                primary.append(row)
                positions.setdefault(key,seq)
            failed = [col for col,ok in spec.get("qc",{}).items() if row[col] not in ok]
            if not key:
                blank.append([no,seq,failed])
                continue
            unique.add(key)
            for col in failed:
                losses[key].add(f"qc:{no}:{col}")
            if no in catalog[key]:
                repeated[key].add(no)
            if catalog[key].setdefault(no,row)!=row:
                losses[key].add(f"duplicate:{no}")
        stamp["keys"] = len(unique)
    fields,mapping = layout(evidence)
    kept = Observations(fields)
    kept.numbers = positions
    for key,bundle in catalog.items():
        if len(repeated.get(key,()))>1 and any(r.startswith("duplicate:") for r in losses.get(key,())):
            losses[key].add("many_to_many")
        nums,groups,row = set(),set(),{}
        for no,spec in enumerate(layers,1):
            if no not in bundle:
                losses[key].add(f"absent:{no}")
                continue
            layer = bundle[no]
            for col,value in layer.items():
                row[mapping[no-1][col]] = "" if col not in key_columns(spec) and sky.is_missing(value,plan) else value
            if "group" in spec:
                groups.add(row[mapping[no-1][spec["group"]]])
            if "read" in spec:
                value = primary_number(layer[spec["read"]],plan)
                if value is None:
                    losses[key].add(f"invalid:{no}")
                    row[mapping[no-1][spec["read"]]] = ""
                else:
                    nums.add(value)
        if len(nums)>1:
            losses[key].add("mirror")
        if "" in groups or len(groups)>1:
            losses[key].add("stratum")
        if not any(not r.startswith(("invalid:","stratum")) for r in losses.get(key,())):
            kept.wide[key] = row
    if len(layers)>1 or len(primary)!=len(kept.wide):
        kept.ledger.append(dict(step="join_qc",before_n=len(primary),after_n=len(kept.wide),
                                affected_rows=sorted(set(range(1,len(primary)+1))-{positions[k] for k in kept.wide}),
                                before=distribution(dict(enumerate(primary))),after=distribution(kept.wide)))
    clean_rows(plan,kept,losses)
    order = sorted(kept.wide) if key_columns(layers[0]) else kept.wide
    for key in order:
        row = kept.wide[key]
        x = primary_number(row[layers[0]["read"]],plan)
        if x is not None:
            if key in losses:
                losses[key].discard("invalid:1")
        else:
            losses[key].add("invalid:1")
        groups = [row[mapping[i][spec["group"]]] for i,spec in enumerate(layers) if "group" in spec]
        if not losses.get(key):
            kept[key] = (groups[0] if groups else "全部",x)
    removed = {"rejected":{k:sorted(v) for k,v in losses.items() if v},"keyless":blank}
    if kept.ledger:
        removed["cleaning_ledger"] = kept.ledger
    return kept,removed,evidence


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
            key = composite_key(row,columns) if columns else f"row:{i}"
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
            if sky.is_missing(value,plan):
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
    if re.search(r"[{}]|\$\{[^}\n]+\}|\{[a-zA-Z_][\w.:-]*\}|<<[^<>\n]+>>",text):
        raise ValueError("报告含未解析占位符，请核对指标与来源")
    return text


def exclusion_book(rejected, trace, names):
    # Preserve the compact schema of legacy tracks.md workflows.
    if names["report"]=="tracks.md" and not any(s["step"]!="join_qc" for s in rejected.get("cleaning_ledger",[])):
        return {k:v for k,v in rejected.items() if k!="cleaning_ledger"}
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
