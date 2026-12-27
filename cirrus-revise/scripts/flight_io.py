import sys; sys.dont_write_bytecode = True
import atexit, argparse, codecs, functools, hashlib, inspect, json, os, shutil, tempfile
from pathlib import Path
import contextlib
from contextlib import contextmanager, ExitStack
import secrets


@contextmanager
def air_space():
    root = Path(tempfile.gettempdir()) / f"air_{secrets.token_hex(6)}"
    if root.exists() or root.is_symlink():
        raise FileExistsError(root)
    root.mkdir(parents=True,exist_ok=True)
    try:
        yield root
    finally:
        shutil.rmtree(root,ignore_errors=True)


_views = ExitStack()
atexit.register(_views.close)

ENTRY = "slide_suture"
STARTER = "suture.starter.json"

REQUIRED = ("required", "required_fields", "required_keys", "required_root_fields", "required_root_keys")


def read_text(path, keep_bom=False):
    data = Path(path).read_bytes()
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        value = data.decode("utf-16")
        return ("\ufeff" if keep_bom else "") + value
    if b"\x00" in data:
        enc = "utf-16-le" if data[1::2].count(0) > data[::2].count(0) else "utf-16-be"
        value = data.decode(enc)
        if "\0" in value:
            raise ValueError("文本中含空字节")
        return value
    try:
        return data.decode("utf-8" if keep_bom else "utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("gb18030")


def load_json(path):
    return json.loads(read_text(path))


def workdir(plan, inbox, out):
    w = Path(plan).resolve().parent
    if any(w.is_relative_to(Path(base).resolve()) for base in (inbox, out)):
        w = Path(out).resolve().parent/"work"
    if w.is_relative_to(Path(inbox).resolve()) or w.is_relative_to(Path(out).resolve()):
        raise ValueError("工作目录必须独立")
    w.mkdir(parents=True, exist_ok=True)
    return w


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def _spec(case):
    spec = case.get("output_contract") or {}
    return {"required":spec} if isinstance(spec,list) else spec


def _items(entries, files=False):
    if entries is None:
        return []
    if isinstance(entries, str):
        entries = [entries]
    if isinstance(entries, dict):
        if any(isinstance(entries.get(k),str) for k in ("path","filename","file","name")):
            entries = [entries]
        else:
            entries = [(v if files and isinstance(v,str) and "." in v and "." not in k else
                        v if files and isinstance(v,dict) and ("path" in v or "filename" in v or file_field(v)) else k)
                       for k,v in entries.items() if not isinstance(v,dict) or v.get("required",True)]
    result = []
    for item in entries:
        if isinstance(item,dict):
            item = (file_field(item) if files else None) or item.get("path") or item.get("filename") or item.get("file") or item.get("name") or item.get("key")
        if not isinstance(item,str) or not item.strip():
            raise ValueError("合同的文件或字段缺少有效名称")
        result.append(_relative(item) if files else item)
    return list(dict.fromkeys(result))


def _relative(name):
    s = str(name).replace("\\","/").removeprefix("/app/output/")
    if not s or s.startswith("/") or ":" in s or "\0" in s or any(x in ("","..",".") for x in s.rstrip("/").split("/")):
        raise ValueError("交付路径必须位于输出目录内 "+s)
    return s


AUTO_FIELDS = {"all_present","delivery_audit","contract_valid","output_contract_check",
               "sources","artifacts","change_record"}
BOUND = {"editable_source","export_artifact","compliance_checks","exceptions","content_map",
         "claim_source_map","change_log","speaker_notes","slide_plan","warnings","preview","revision"}
LOCKED = AUTO_FIELDS | BOUND | {"case_id","status","uncertainty"}
RESERVED = {*REQUIRED,"type","required_files","files","allowed_files","additionalProperties",
            "$schema","$id","title","description","properties","fields","report_format","format","report",
            "rules","schemas","file_schemas","evidence_schema","evidence_format","stats_keys","report_keys",
            "strict","instructions","required_stats_keys","stats_fields","stats","report_rules",
            "output_format","constraints","metric_keys","metrics_keys","required_metrics_keys",
            "metrics_fields","metrics","slide_count","num_slides","page_count","max_slides","slides",
            "seconds","duration_seconds","talk_seconds","duration_minutes"}


def declarations(case):
    spec = _spec(case)
    result = {}
    for group in ("fields","properties"):
        values = spec.get(group,{})
        if isinstance(values,dict):
            if group=="fields" and isinstance(values.get("type"),str):
                continue
            result.update(values)
        elif isinstance(values,list):
            for item in values:
                if isinstance(item,dict) and ("name" in item or "key" in item):
                    result[item.get("name") or item["key"]] = item
    for k,v in spec.items():
        if k=="properties":
            continue
        if isinstance(v,dict) and ("type" in v or v.get("required") is True) and k not in ("files","required_files","allowed_files"):
            result[k] = v
    return {k:v if isinstance(v,dict) else {"type":v} for k,v in result.items()}


def file_field(rule):
    if rule.get("type") in ("path","file") or rule.get("format")=="path":
        name = rule.get("value") or rule.get("const") or rule.get("path") or rule.get("filename")
        if isinstance(name,str):
            return _relative(name)


def contract(case):
    spec = _spec(case)
    keys = {k for name in REQUIRED for k in _items(spec.get(name))}
    rules = declarations(case)
    if isinstance(spec.get("fields"),(list,dict)) and "fields" not in rules:
        keys.update(k for k in _items(spec["fields"]) if rules.get(k,{}).get("required") is not False)
    if not any(k in spec for k in (*REQUIRED,"properties","fields")):
        keys.update(k for k,v in spec.items() if k not in RESERVED and "." not in k
                    and not k.endswith(("_schema","_format")) and not (isinstance(v,dict) and v.get("required") is False))
    for k,v in rules.items():
        if v.get("required") is True or (k in spec and k not in RESERVED and v.get("required") is not False):
            keys.add(k)
    files = spec.get("files",[])
    if isinstance(files,list):
        files = [f for f in files if not isinstance(f,dict) or f.get("required",True)]
    required = _items(spec.get("required_files"),True)+_items(files,True)
    required.extend(file_field(v) for k,v in rules.items() if k in keys and file_field(v))
    return keys,list(dict.fromkeys(required))


def allowed_files(case):
    spec = _spec(case)
    if not spec.get("allowed_files"):
        return None
    names = _items(spec["allowed_files"],True)
    if "result.json" in _items(spec.get("required_files"),True) and "result.json" not in names:
        names.append("result.json")
    return names


def permitted(case, name):
    allowed = allowed_files(case)
    return allowed is None or name in allowed or any(name.startswith(s) for s in allowed if s.endswith("/"))


def resolve_output_targets(case, out, defaults):
    """Map roles to relative filenames. Unmatched auxiliary files stay private when restricted."""
    choices = list(dict.fromkeys(contract(case)[1]+(allowed_files(case) or [])))
    choices = [p for p in choices if p != "result.json" and not p.endswith("/") and permitted(case,p)]
    mapping = isinstance(defaults,dict)
    names = {k:_relative(v) for k,v in (defaults.items() if mapping else ((v,v) for v in defaults))}
    available = dict(names)
    declared = _spec(case).get("files",{})
    declared = dict(declared) if isinstance(declared,dict) else {}
    declared.update({k:file_field(v) for k,v in declarations(case).items() if file_field(v)})
    if isinstance(declared,dict):
        for key,value in declared.items():
            key = {"editable_source":"presentation","export_artifact":"pdf"}.get(key,key)
            if key in available and isinstance(value,(str,dict)):
                explicit = value if isinstance(value,str) else value.get("path") or value.get("filename")
                if explicit and _relative(explicit) in choices:
                    names[key] = _relative(explicit)
                    choices.remove(names[key])
                    del available[key]
    aliases = ("clean cleaned tidy", "stats estimates statistics analysis", "report findings tracks",
               "members joined merged", "ledger exclusions", "chart profile plot figure",
               "presentation talk fitted slides deck", "readings evidence audit verification")
    def related(key, name, candidate):
        a,b = Path(name),Path(candidate)
        words = {str(key).lower(),a.stem.lower()}
        return a.suffix.lower()==b.suffix.lower() and (b.stem.lower() in words or
            any(words.intersection(group.split()) and b.stem.lower() in group.split() for group in aliases))
    def fallback(key,value,candidate):
        ext = Path(candidate).suffix.lower()
        if ext != Path(value).suffix.lower():
            return False
        # An unknown JSON file cannot be satisfied by renaming a diagnostic ledger.
        if ext==".json" and key not in ("stats","evidence"):
            return False
        return key not in ("conflicts","ledger") or sum(Path(v).suffix==ext for v in available.values())==1
    for match in (lambda k,v,f: v==f, lambda k,v,f: Path(v).name==Path(f).name, related, fallback):
        for key,value in list(available.items()):
            if value=="result.json":
                continue
            options = [f for f in choices if match(key,value,f)]
            if not options:
                continue
            if len(options)>1 and len({Path(v).suffix for v in available.values()})>1:
                continue
            name = options[0]
            names[key] = name
            choices.remove(name)
            del available[key]
    return names if mapping else list(names.values())


def delivery_fields(case, out, index, evidence, view, opened):
    """在独立回读成功后绑定本次真实产物。禁止用约定文件名冒充导出。"""
    rules = declarations(case)
    keys, required = contract(case)
    declared = _spec(case).get("files",{})
    def kind(key):
        return rules.get(key,{}).get("type")
    def sidecar(key, name):
        entry = declared.get(key) if isinstance(declared,dict) else None
        if isinstance(entry,dict):
            entry = entry.get("path") or entry.get("filename") or file_field(entry)
        target = file_field(rules.get(key,{})) or (_relative(entry) if entry else None)
        if not target:
            target = next((n for n in required if Path(n).stem==key and Path(n).suffix==Path(name).suffix),None)
        if target and target != name:
            path = out/target
            if path.exists() or path.suffix.lower() != Path(name).suffix:
                raise ValueError("附件路径冲突或格式不符 "+target)
            path.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(out/name,path)
            return target
        return name
    files = {k:sidecar(k,name) for k,name in (
        ("content_map","content_map.json"),("slide_plan","slide_plan.json"),
        ("speaker_notes","speaker_notes.md"),("claim_source_map","evidence_map.json"),
        ("change_log","change_log.md"))}
    for key, data, rows in (("content_map",index,evidence["pages"]),
                            ("slide_plan",evidence["slide_plan"],evidence["slide_plan"]["slides"]),
                            ("claim_source_map",evidence,index["quotes"])):
        if kind(key)=="array":
            files[key] = rows
        elif kind(key)=="object":
            files[key] = data
        elif not kind(key) and key in keys and not permitted(case,files[key]):
            files[key] = rows if key!="slide_plan" else data
    checks = dict(ooxml=True, reopened=opened, slides=len(index["pages"]), sha256=index["deck_sha"],
                  render=view["mode"], pdf_sha256=view.get("sha256"), claims=len(index["quotes"]),
                  low_contrast=len(evidence["contrast"]["below"]),
                  clipped=sum(c["clipped"] for c in view["checks"]) if "checks" in view else None,
                  overlap_candidates=sum(c["overlap_candidates"] for c in view["checks"]) if "checks" in view else None)
    if kind("compliance_checks")=="array":
        checks = [dict(check=k,value=v) for k,v in checks.items()]
    for key, name in (("editable_source",index["job"]["file"]),("export_artifact",view.get("file"))):
        files[key] = name if name and (key not in keys or permitted(case,name)) else None
    return dict(files, compliance_checks=checks, exceptions=[], overview=view.get("overview"))


def receipt_path(case, out, work):
    return artifact_path(case,out,work,"result.json")


def artifact_path(case, out, work, name):
    name = _relative(name)
    root = Path(out if permitted(case,name) else work).resolve()
    dst = root/name
    if (root not in dst.resolve().parents or dst.is_symlink() or
            (not permitted(case,name) and dst.resolve().is_relative_to(Path(out).resolve())) or
            (dst.is_file() and dst.stat().st_nlink>1)):
        raise ValueError("不允许覆盖链接 "+name)
    return dst


def unexpected_files(case, out):
    if allowed_files(case) is None or out.resolve() in _internal:
        return []
    return sorted(name for f in out.rglob("*") if f.is_file()
                  for name in [f.relative_to(out).as_posix()] if not permitted(case,name))


def matches(value,rule):
    if not isinstance(rule,dict):
        return rule is not False
    kind = rule.get("type")
    types = {"boolean":bool,"integer":int,"number":(int,float),"string":str,
             "array":list,"object":dict,"path":str,"file":str,"null":type(None)}
    if isinstance(kind,list):
        return any(matches(value,dict(rule,type=k)) for k in kind)
    if isinstance(kind,str) and kind in types and (not isinstance(value,types[kind]) or
                          (kind in ("integer","number") and type(value) is bool)):
        return False
    if "value" in rule and rule.get("value") is not None and not file_field(rule) and value!=rule["value"]:
        return False
    if "enum" in rule and value not in rule["enum"] or "const" in rule and value!=rule["const"]:
        return False
    if isinstance(value,dict):
        required = rule.get("required",[])
        props = rule.get("properties",{})
        if isinstance(required,list) and not set(required)<=value.keys():
            return False
        if rule.get("additionalProperties") is False and not value.keys()<=props.keys():
            return False
        if any(not matches(value[k],props[k]) for k in value.keys() & props.keys()):
            return False
    if isinstance(value,list) and (len(value)<rule.get("minItems",0) or len(value)>rule.get("maxItems",len(value))
                                  or not all(matches(v,rule.get("items",{})) for v in value)):
        return False
    if isinstance(value,str) and not rule.get("minLength",0)<=len(value)<=rule.get("maxLength",len(value)):
        return False
    if type(value) in (int,float) and not rule.get("minimum",value)<=value<=rule.get("maximum",value):
        return False
    return not file_field(rule) or value==file_field(rule)


def evidence(case, out, packet):
    keys, requested = contract(case)
    rules = declarations(case)
    absent = sorted(k for k in keys-AUTO_FIELDS if packet.get(k) is None)
    invalid = sorted(k for k,v in rules.items() if k in packet and k not in absent and
                     k not in {"all_present","delivery_audit","contract_valid","output_contract_check"} and not matches(packet[k],v))
    found, missing = {}, []
    if permitted(case,"result.json"):
        requested.append("result.json")
    for name in sorted(set(requested)):
        target = (out/name).resolve()
        if (not permitted(case,name) or out.resolve() not in target.parents or
                not target.is_file() or not target.stat().st_size):
            missing.append(name)
        elif name!="result.json":
            found[name] = sha(target)
    extras = unexpected_files(case,out)
    ok = not (absent or invalid or missing or extras) and case["case_id"]==packet.get("case_id")
    return ok,dict(files=found,missing_files=missing,missing_fields=absent,invalid_fields=invalid,unexpected_files=extras)


def mapping(audit):
    return sorted(set(audit["missing_fields"]+audit["invalid_fields"]))


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def provenance(case,source,produced,change):
    rules = declarations(case)
    def manifest(key,items):
        if rules.get(key,{}).get("type")=="array":
            return [{"path":name,"sha256":digest} for name,digest in sorted(items.items())]
        return items
    return dict(sources=manifest("sources",source),artifacts=manifest("artifacts",produced),
                change_record=[change] if rules.get("change_record",{}).get("type")=="array" else change)


def check_receipt(case, out, packet):
    ok,audit = evidence(case,out,packet)
    actual = packet.get("delivery_audit",{})
    trace = provenance(case,actual.get("source",{}),actual.get("artifacts",{}),actual.get("changes",{}))
    if (any(k not in packet or fingerprint(packet[k])!=v for k,v in actual.get("bindings",{}).items()) or
            packet.get("all_present") is not ok or packet.get("contract_valid") is not ok or
            packet.get("output_contract_check")!=dict(audit,needs_agent_mapping=mapping(audit)) or
            any(actual.get(k)!=v for k,v in audit.items()) or packet.get("case_id")!=case["case_id"] or
            packet.get("status") not in ("completed","partial","failed") or (not ok and packet["status"]=="completed") or
            any(packet.get(k)!=v for k,v in trace.items()) or
            any(k not in packet or fingerprint(packet[k])!=v for k,v in actual.get("mapped_values",{}).items())):
        raise ValueError("交付清单、产物哈希或必填字段改变")
    return ok


def atomic_write(target,raw):
    target = Path(target)
    scratch = target.with_name(".air_"+secrets.token_hex(6)+".tmp")
    stream = scratch.open("xb")
    try:
        with stream:
            stream.write(raw)
        os.replace(scratch,target)
    finally:
        scratch.unlink(missing_ok=True)


def stamp(out, value, work=None):
    atomic_write(Path(out)/"result.json",(json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2)+"\n").encode())


def sources(inbox, exclude=None):
    return {p.relative_to(inbox).as_posix():sha(p) for p in sorted(inbox.rglob("*"))
            if p != exclude and p.is_file() and not p.is_symlink() and inbox.resolve() in p.resolve().parents}


def check_output_tree(out):
    root = out.resolve()
    for entry in out.rglob("*"):
        if (entry.is_symlink() or root not in entry.resolve().parents or
                (entry.is_file() and entry.stat().st_nlink > 1)):
            raise ValueError("交付目录内含链接，请使用独立目录")


def artifacts(out):
    check_output_tree(out)
    return sources(out, out/"result.json")


def field_notice(reason,key):
    return reason in {p+key for p in ("","未绑定 ","缺字段 ","待填字段 ","未填 ","合同待填 ","缺交 ","类型不符 ")}


def apply_fields(case,packet,values):
    """仅消除已补字段的缺项提示，科学核验、缺件和回退原因保留。"""
    if not isinstance(values,dict) or LOCKED.intersection(values):
        raise ValueError("补值应为对象，不能覆盖案例号、状态、溯源及核验记录")
    keys,_ = contract(case)
    notes = packet.setdefault("uncertainty",[])
    if not isinstance(notes,list):
        raise ValueError("uncertainty 应为数组")
    packet.update(values)
    for key,rule in declarations(case).items():
        name = file_field(rule)
        if name and key in keys and key not in ("export_artifact","editable_source") and packet.get(key) is None:
            packet[key] = name
    resolved = {k for k in keys|declarations(case).keys() if packet.get(k) is not None or k in AUTO_FIELDS}
    advisories = packet.get("warnings") or []
    kept = [s for s in notes if s not in advisories and not any(field_notice(s,k) for k in resolved)]
    if notes and not kept and packet.get("status")=="partial":
        packet["status"] = "completed"
    packet["uncertainty"] = kept


def scientific_record(case,out,actual,expected):
    """对外部补值验摘要；已有的科学数值仍须与源表重算相等。"""
    check_receipt(case,out,actual)
    mapped = actual["delivery_audit"].get("mapped_values",{})
    apply_fields(case,expected,{k:actual[k] for k in mapped if expected.get(k) is None})
    for key in AUTO_FIELDS:
        actual.pop(key,None)
        expected.pop(key,None)


def close_case(case, out, packet, plan, inbox, rolled=False, work=None, private=None, mapped=None, managed=None):
    work = work or workdir(plan,inbox,out)
    dest = receipt_path(case,out,work)
    prior = packet.get("delivery_audit") or {}
    if not dest.is_file():
        stamp(dest.parent,packet,work)
    source,produced = sources(inbox),artifacts(out)
    mapped = prior.get("mapped_values",{}) if mapped is None else mapped
    if managed is None:
        managed = prior.get("changes",{}).get("written",[])
    change = {"written":sorted(managed),"private":sorted(private or {}),
              "mapped":sorted(mapped),"restored":rolled}
    packet.update(provenance(case,source,produced,change))
    # 即使核验在生成附件前拦截，也要给公开契约留下可读的硬错误。
    if "exceptions" in packet:
        packet["exceptions"] = []
    apply_fields(case,packet,{})
    ok,details = evidence(case,out,packet)
    audit = dict(details,source=source,artifacts=produced,restored=rolled,mapped_values=mapped,changes=change)
    if private:
        audit["work_files"] = private
    if rolled:
        audit["restored_plan_sha256"] = prior.get("restored_plan_sha256") or prior.get("plan_sha256")
    if plan and plan.is_file():
        audit["plan_sha256"] = sha(plan)
    elif prior.get("plan_sha256"):
        audit["plan_sha256"] = prior["plan_sha256"]
    packet.update(all_present=ok,contract_valid=ok,delivery_audit=audit,
                  output_contract_check=dict(details,needs_agent_mapping=mapping(details)))
    if packet.get("status") not in ("partial","failed","completed"):
        raise ValueError("未知签收状态")
    if not ok:
        if packet["status"]!="failed":
            packet["status"] = "partial"
        notes = packet["uncertainty"]
        for kind,prefix in (("missing_fields","缺交 "),("invalid_fields","类型不符 "),
                            ("missing_files","缺交 "),("unexpected_files","已有未许可文件 ")):
            for k in details[kind]:
                if prefix+k not in notes and not (kind=="missing_fields" and any(field_notice(s,k) for s in notes)):
                    notes.append(prefix+k)
    if "exceptions" in packet:
        packet["exceptions"] = list(dict.fromkeys(packet["uncertainty"]))
    audit["bindings"] = {k:fingerprint(packet[k]) for k in BOUND & packet.keys()}
    check_receipt(case,out,packet)
    stamp(dest.parent,packet,work)
    return packet


def verify_delivery(case,inbox,out,work):
    if unexpected_files(case,out):
        raise ValueError("交付目录含合同未许可的文件")
    packet = load_json(receipt_path(case,out,work))
    audit = packet["delivery_audit"]
    if audit["source"] != sources(inbox):
        raise ValueError("原始来源已变化")
    if audit["artifacts"] != artifacts(out):
        raise ValueError("交付目录的文件或内容已变化")
    for name,digest in audit.get("work_files",{}).items():
        if permitted(case,name) or sha(artifact_path(case,out,work,name)) != digest:
            raise ValueError("工作区核验附件已变化 "+name)
    check_receipt(case,out,packet)
    return packet


def review_root(plan,inbox,out,work=None):
    """Verified read view for legacy independent checkers, including private sidecars."""
    plan,inbox,out = map(Path,(plan,inbox,out))
    case = load_json(inbox/"case.json")
    if allowed_files(case) is None or out.resolve() in _internal:
        return out
    work = Path(work) if work else workdir(plan,inbox,out)
    packet = verify_delivery(case,inbox,out,work)
    audit = packet["delivery_audit"]
    if audit.get("plan_sha256") != sha(plan):
        raise ValueError("工作方案已变化")
    view = _views.enter_context(air_space())
    _internal.add(view.resolve())
    for name in {**audit["artifacts"],**audit.get("work_files",{})}:
        target = view/_relative(name)
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(artifact_path(case,out,work,name),target)
    stamp(view,packet)
    return view


_internal = set()


def _install(stage,built,plan,inbox,case,out,work,dest,previous):
    private,targets = {},{}
    for name in built:
        target = artifact_path(case,out,work,name)
        if target.resolve() in (plan.resolve(),dest.resolve()) or target.resolve().is_relative_to(inbox.resolve()):
            raise ValueError("产物与工作方案或原件重名 "+name)
        target.parent.mkdir(parents=True,exist_ok=True)
        targets[name] = target
        if not permitted(case,name):
            private[name] = built[name]
    prior = previous["delivery_audit"] if previous else {}
    expired = set(prior.get("changes",{}).get("written",[]))-built.keys()
    with air_space() as backup:
        changed = []
        try:
            for name,target in targets.items():
                if target.exists():
                    if sha(target)==built[name]:
                        continue
                    (backup/name).parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(target,backup/name)
                atomic_write(target,(stage/name).read_bytes())
                changed.append(name)
                if sha(target)!=built[name]:
                    raise ValueError("交付文件读回不符 "+name)
            for name in sorted(expired):
                if name not in prior.get("artifacts",{}) or not permitted(case,name):
                    continue
                target = artifact_path(case,out,work,name)
                if target.is_file() and sha(target)==prior["artifacts"][name]:
                    (backup/name).parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(target,backup/name)
                    targets[name] = target
                    target.unlink()
                    changed.append(name)
        except Exception:
            for name in reversed(changed):
                if (backup/name).exists():
                    atomic_write(targets[name],(backup/name).read_bytes())
                else:
                    targets[name].unlink(missing_ok=True)
            raise
    return private


_overlay = {}
_guided_build = False


def publish_guard(fn):
    signature = inspect.signature(fn)
    @functools.wraps(fn)
    def guarded(*args,**kwargs):
        call = signature.bind(*args,**kwargs)
        call.apply_defaults()
        values = list(call.arguments.values())
        plan,inbox = map(Path,values[:2])
        explicit = "work" in call.arguments
        pos = 3 if explicit else 2
        out = Path(values[pos]).resolve()
        if out.is_relative_to(inbox.resolve()) or inbox.resolve().is_relative_to(out):
            raise ValueError("交付目录不可与原件重叠")
        work = Path(values[2]).resolve() if explicit else workdir(plan,inbox,out)
        if work.is_relative_to(inbox.resolve()) or work.is_relative_to(out):
            raise ValueError("工作目录不可写入原件或交付区")
        case = load_json(inbox/"case.json")
        out.mkdir(parents=True,exist_ok=True)
        work.mkdir(parents=True,exist_ok=True)
        check_output_tree(out)
        dest = receipt_path(case,out,work)
        initial = dict.fromkeys(contract(case)[0])
        initial.update(case_id=case["case_id"],status="partial",all_present=False,uncertainty=["正在核验"])
        if unexpected_files(case,out):
            close_case(case,out,dict(initial,uncertainty=[]),plan,inbox,work=work)
            return 2
        previous = old = None
        if dest.is_file():
            try:
                old = verify_delivery(case,inbox,out,work)
                if old["status"]=="completed" or old["delivery_audit"].get("restored"):
                    previous = old
            except (ValueError,OSError,AttributeError,TypeError,KeyError):
                pass
        stamp(dest.parent,initial,work)
        failure = None
        with air_space() as stage:
            _internal.add(stage.resolve())
            call.arguments[list(call.arguments)[pos]] = stage
            stamp(stage,initial)
            try:
                code = fn(*call.args,**call.kwargs)
                packet = load_json(stage/"result.json")
                if packet.get("case_id")!=case["case_id"]:
                    raise ValueError("案例编号不一致")
                built = artifacts(stage)
                supplements = {}
                if previous and plan.is_file() and previous["delivery_audit"].get("plan_sha256")==sha(plan) and not previous["delivery_audit"].get("restored"):
                    supplements.update({k:previous[k] for k in previous["delivery_audit"].get("mapped_values",{})})
                supplements.update(_overlay)
                apply_fields(case,packet,supplements)
                mapped = {k:fingerprint(v) for k,v in supplements.items()}
                public = {n:h for n,h in built.items() if permitted(case,n)}
                packet.update(provenance(case,sources(inbox),public,{"written":sorted(public)}))
                complete = packet["status"]=="completed" and evidence(case,stage,packet)[0]
            except Exception as exc:
                failure = exc
                code,built,complete,mapped = 2,{},False,{}
                packet = dict(initial,uncertainty=[f"{type(exc).__name__}: {exc}"])
            finally:
                _internal.discard(stage.resolve())
            if previous and not complete:
                packet = dict(previous,status="partial",uncertainty=[*packet.get("uncertainty",[]),"已恢复上次核验的文件"])
                close_case(case,out,packet,plan,inbox,True,work,previous["delivery_audit"].get("work_files",{}))
            else:
                private = _install(stage,built,plan,inbox,case,out,work,dest,old)
                close_case(case,out,packet,plan,inbox,False,work,private,mapped,built.keys()-private.keys())
            if failure and allowed_files(case) is None:
                raise failure
            success = packet["status"]=="completed"
            if not success and mapping_only(case,packet):
                if _guided_build:
                    status = verify_status(case,packet)
                    return (status==0) if type(code) is bool else status
                print("仅待补合同字段 "+"、".join(packet["output_contract_check"]["needs_agent_mapping"])+
                      "。可在复算后使用 --finalize-values。",file=sys.stderr)
            return success if type(code) is bool else (0 if success else 2)
    return guarded


def write_reproduction(dest, entry, plan, inbox, work_arg=False, verifier=None, filename="synoptic_return.py", extract_args=()):
    """Freeze the resolved plan and input fingerprints, never the source files."""
    script = '''import sys; sys.dont_write_bytecode = True
import argparse, hashlib, os, subprocess
from pathlib import Path

'''
    script += "ENTRY, VERIFY, WITH_WORK = " + repr((entry, verifier, work_arg)) + "\n"
    script += "EXTRACT = " + repr(extract_args) + "\n"
    script += "PLAN = " + repr(Path(plan).read_bytes()) + "\n"
    script += "PLAN_NAME = " + repr(Path(plan).name) + "\n"
    script += "SOURCE = " + repr(sources(Path(inbox))) + "\n"
    script += '''
def main():
    parser = argparse.ArgumentParser(description="按冻结方案重放，保留原交付目录")
    parser.add_argument("--input", type=Path, default=Path("/input"))
    parser.add_argument("--work", type=Path, default=Path("/app/work/replay"))
    parser.add_argument("--output", type=Path, default=Path("/app/work/replay-output"))
    parser.add_argument("--skill-dir", type=Path, default=os.environ.get("SKILL_DIR"))
    opt = parser.parse_args()
    roots = [opt.skill_dir] if opt.skill_dir else [Path("/skills/weekly-skill"), Path("/app/submission"), Path.cwd()]
    scripts = next((p/"scripts" for p in roots if (p/"scripts"/ENTRY).is_file()), None)
    if scripts is None:
        parser.error("请用 --skill-dir 指定本技能根目录")
    inbox, work, out = (p.resolve() for p in (opt.input,opt.work,opt.output))
    for a,b in ((inbox,work),(inbox,out),(work,out)):
        if a.is_relative_to(b) or b.is_relative_to(a):
            parser.error("输入、工作与交付目录须相互独立")
    actual = {}
    for p in sorted(inbox.rglob("*")):
        if p.is_file() and not p.is_symlink() and inbox in p.resolve().parents:
            h = hashlib.sha256()
            with p.open("rb") as stream:
                for block in iter(lambda: stream.read(1048576), b""):
                    h.update(block)
            actual[p.relative_to(inbox).as_posix()] = h.hexdigest()
    if actual != SOURCE:
        parser.error("原始输入清单或字节已变化，请使用原始只读快照")
    work.mkdir(exist_ok=True,parents=True)
    plan = work/PLAN_NAME
    if plan.is_symlink() or (plan.exists() and plan.stat().st_nlink>1):
        parser.error("复跑方案不可为链接")
    plan.write_bytes(PLAN)
    for args in EXTRACT:
        subprocess.run([sys.executable,"-B",scripts/ENTRY,"extract","--input",inbox,
                        "--work",work,"--output",out,*args],check=True)
    argv = [plan,inbox,work,out] if WITH_WORK else [plan,inbox,out]
    for program in (ENTRY, VERIFY):
        if program:
            subprocess.run([sys.executable,"-B",scripts/program,*argv],check=True)
    subprocess.run([sys.executable,"-B",scripts/"flight_io.py",inbox,out,"--work",work],check=True)


if __name__ == "__main__":
    main()
'''
    filename = _relative(filename)
    path = Path(dest)/filename
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(script.encode("utf-8"))
    return filename


def auto_requested(argv=None):
    return any(s.split("=")[0] in ("--auto","--input","--output","--work") for s in
               (sys.argv[1:] if argv is None else argv))


def auto_options(argv=None):
    p = argparse.ArgumentParser(description="从 case.json、task.md 和原件推导方案，按交付合同运行")
    p.add_argument("--auto",action="store_true")
    for key,default in (("input","/input"),("work","/app/work"),("output","/app/output")):
        p.add_argument("--"+key,type=Path,default=Path(default))
    args = p.parse_args(argv)
    inbox,work,out = (getattr(args,k).resolve() for k in ("input","work","output"))
    if (inbox.is_relative_to(out) or out.is_relative_to(inbox) or work.is_relative_to(inbox)
            or work.is_relative_to(out) or out.is_relative_to(work) or inbox.is_relative_to(work)):
        p.error("输入、工作和交付目录须分开")
    work.mkdir(parents=True,exist_ok=True)
    out.mkdir(parents=True,exist_ok=True)
    check_output_tree(out)
    return inbox,work,out


def plan_snapshot(infer_plan,inbox,work,*,case=None):
    """自动模式与只读盘点共用一次推断。原件不足时列出准确缺口，不捏造字段或观测。"""
    files = sources(inbox)
    strict = case is not None
    task,keys,required,notes = "", set(), [], []
    error = None
    try:
        if case is None:
            case = load_json(inbox/"case.json") if (inbox/"case.json").is_file() else {}
        keys,required = contract(case)
        task = read_text(inbox/"task.md") if (inbox/"task.md").is_file() else case.get("task","")
        spec = infer_plan(case,task,inbox)
        if not isinstance(spec,dict) or not spec:
            raise ValueError("原件未能确定可运行方案")
        body = json.dumps(spec,ensure_ascii=False,allow_nan=False,indent=2)
    except (Exception,SystemExit) as exc:
        error = str(exc) or "无法读取原始输入"
        notes.append("需核实原件或任务声明："+error)
        body = json.dumps(dict(status="needs_input",entry=ENTRY+".py",retry="digest",
                               available_files=sorted(files),reason=error),ensure_ascii=False,indent=2)
    lines = ["# 原件与合同盘点","",f"共发现 {len(files)} 份输入。对照任务核实方案和数据来源。",
             "必填键："+"、".join(sorted(keys)),"必交件："+"、".join(required),
             "任务摘录："+str(task)[:400],"",*["- "+n for n in notes],"","|原件|SHA-256|","|---|---|"]
    lines.extend(f"|{name}|{digest}|" for name,digest in files.items())
    # 旧接口仍可读通用文件。重复盘点不覆盖已精修的方案。
    for name,content in (("digest.md","\n".join(lines)),(STARTER,body),("plan.starter.json",body)):
        target = work/name
        if target.is_symlink() or (target.exists() and target.stat().st_nlink>1):
            raise ValueError("工作区存在链接，拒绝覆盖 "+name)
        atomic_write(target,(content+"\n").encode())
    if error and strict:
        raise ValueError(error)
    return (body+"\n").encode()


def auto_run(fn, filename, infer_plan, argv=None):
    try:
        inbox,work,out = auto_options(argv)
        plan = work/_relative(filename)
        if plan.is_symlink() or (plan.is_file() and plan.stat().st_nlink>1):
            raise ValueError("工作方案不可为链接")
        case = load_json(inbox/"case.json")
        content = plan_snapshot(infer_plan,inbox,work,case=case)
        atomic_write(plan,content)
        params = (plan,inbox,work,out) if "work" in inspect.signature(fn).parameters else (plan,inbox,out)
        return run_cli(fn,*params)
    except Exception as exc:
        if "case" in locals() and isinstance(case,dict) and "case_id" in case:
            try:
                failed = dict.fromkeys(contract(case)[0])
            except (KeyError,TypeError,ValueError):
                print(str(exc),file=sys.stderr)
                return 2
            failed.update(case_id=case["case_id"],status="partial",uncertainty=[str(exc)])
            close_case(case,out,failed,work/filename,inbox,work=work)
        print(str(exc),file=sys.stderr)
        return 2


def run_cli(fn, *args, **kwargs):
    try:
        code = fn(*args,**kwargs)
        return (0 if code else 2) if type(code) is bool else code
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


def publish_previews(pdf_path,out,case,pdf_name="proof.pdf"):
    """从本轮投影稿交付 PDF 和逐页预览，缺读图依赖仅提示。"""
    src,out = Path(pdf_path),Path(out)
    if not src.is_file():
        return ["缺少本轮 PDF 投影稿，未生成逐页预览"]
    required = [n for n in contract(case)[1] if n.lower().endswith(".pdf")]
    name = _relative(required[0] if len(required)==1 else pdf_name)
    if not name.lower().endswith(".pdf"):
        raise ValueError("预览稿应为 PDF")
    if permitted(case,name):
        target = out/name
        target.parent.mkdir(parents=True,exist_ok=True)
        if src.resolve()!=target.resolve():
            atomic_write(target,src.read_bytes())
    if allowed_files(case) is not None and not any(
            n.startswith("previews/") for n in allowed_files(case)):
        return []
    with contextlib.redirect_stdout(sys.stderr):
        try:
            import pymupdf as pdf
        except ImportError:
            try:
                import fitz as pdf
            except ImportError:
                return ["缺少 PyMuPDF，未生成逐页 PNG"]
    with pdf.open(src) as doc:
        if not len(doc):
            raise ValueError("投影稿缺页")
        for page in doc:
            item = f"previews/slide-{page.number+1:03d}.png"
            if permitted(case,item):
                target = out/item
                target.parent.mkdir(parents=True,exist_ok=True)
                atomic_write(target,page.get_pixmap(dpi=120,alpha=False).tobytes("png"))
    return []


def discover(infer_plan, argv):
    parser = argparse.ArgumentParser(description="只读盘点原件、合同和待核定方案")
    parser.add_argument("--input",type=Path,default=Path("/input"))
    parser.add_argument("--work",type=Path,default=Path("/app/work"))
    parser.add_argument("--output",type=Path,default=Path("/app/output"))
    opts = parser.parse_args(argv)
    inbox,work,out = (v.resolve() for v in (opts.input,opts.work,opts.output))
    if any(work.is_relative_to(p) or p.is_relative_to(work) for p in (inbox,out)):
        print("请将探底工作区与原件、交付目录分开",file=sys.stderr)
        return 0
    work.mkdir(parents=True,exist_ok=True)
    try:
        plan_snapshot(infer_plan,inbox,work)
    except (OSError,ValueError) as exc:
        print(str(exc),file=sys.stderr)
        return 0
    print("盘点完成",work/"digest.md",work/STARTER,"请对照完整任务和原件精修方案后再构建。")
    return 0


def read_values(path):
    def unique(pairs):
        values = dict(pairs)
        if len(values)!=len(pairs):
            raise ValueError("补值存在重复字段")
        return values
    values = json.loads(read_text(path),object_pairs_hook=unique)
    if not isinstance(values,dict) or LOCKED.intersection(values):
        raise ValueError("补值须为 JSON 对象，禁止覆盖系统回执字段")
    fingerprint(values)
    return values


def finalize_values(inbox,out,work,path):
    inbox,out,work = (Path(x).resolve() for x in (inbox,out,work))
    if out.is_relative_to(inbox) or inbox.is_relative_to(out) or work.is_relative_to(inbox) or work.is_relative_to(out):
        raise ValueError("原件、工作与交付目录不可重叠")
    case = load_json(inbox/"case.json")
    values = read_values(path)
    dest = receipt_path(case,out,work)
    if not dest.is_file():
        raise ValueError("请先构建产物和 result.json，再补充合同值")
    packet = verify_delivery(case,inbox,out,work)
    audit = packet["delivery_audit"]
    if audit.get("restored"):
        raise ValueError("当前是回退副本，请用核定方案重新构建")
    apply_fields(case,packet,values)
    mapped = dict(audit.get("mapped_values",{}))
    mapped.update({key:fingerprint(value) for key,value in values.items()})
    return close_case(case,out,packet,None,inbox,False,work,audit.get("work_files",{}),mapped)


def mapping_only(case,packet):
    """仅有开放合同自定义键待填。缺件、类型错误、回退和科研失配不能归为提醒。"""
    check = packet.get("output_contract_check",{})
    pending = check.get("needs_agent_mapping",[])
    return (allowed_files(case) is None and packet.get("status")=="partial" and bool(pending)
            and not (set(pending) & LOCKED) and not packet["delivery_audit"].get("restored")
            and not any(check.get(k) for k in ("missing_files","invalid_fields","unexpected_files"))
            and all(any(field_notice(note,k) for k in pending) for note in packet.get("uncertainty",[])))


def verify_status(case,packet):
    """先验真，再区分复核成功与全部交付完成。只读复核不改写回执。"""
    if packet.get("contract_valid") and packet.get("status")=="completed":
        return 0
    if mapping_only(case,packet):
        keys = packet["output_contract_check"]["needs_agent_mapping"]
        print("产物已复核，合同待补字段 "+ "、".join(keys)+"。可用 --finalize-values 载入复算值。",file=sys.stderr)
        return 0
    return 2


def verify_cli(argv):
    parser = argparse.ArgumentParser(description="核实合同、原件和交付指纹，或原子补充合同值")
    parser.add_argument("inbox",type=Path,nargs="?",default=Path("/input"))
    parser.add_argument("out",type=Path,nargs="?",default=Path("/app/output"))
    parser.add_argument("--work",type=Path)
    parser.add_argument("--input",type=Path)
    parser.add_argument("--output",type=Path)
    parser.add_argument("--finalize-values",type=Path)
    args = parser.parse_args(argv)
    inbox,out = args.input or args.inbox,args.output or args.out
    work = args.work or out.parent/"work"
    case = load_json(inbox/"case.json")
    if args.finalize_values:
        receipt = finalize_values(inbox,out,work,args.finalize_values)
    else:
        receipt = verify_delivery(case,inbox,out,work)
    print(json.dumps(receipt["output_contract_check"],ensure_ascii=False))
    return verify_status(case,receipt)


def entry_tools(infer_plan):
    global _guided_build
    if sys.argv[1:2] in (["build"],["edit"]):
        _guided_build = True
        del sys.argv[1]
    argv = sys.argv[1:]
    _guided_build = _guided_build or "--auto" in argv
    if argv and (argv[0] in ("digest","starter","--digest","--starter","--inspect") or
                 (argv[0]=="inspect" and (len(argv)==1 or argv[1].startswith("--")))):
        sys.exit(run_cli(discover,infer_plan,argv[1:]))
    if any(arg.split("=")[0]=="--finalize-values" for arg in argv):
        parser = argparse.ArgumentParser(add_help=False)
        parser.add_argument("--finalize-values",type=Path)
        opt,rest = parser.parse_known_args(argv)
        if not _guided_build and not any(a.split("=")[0] in ("--plan","--spec","--rules") for a in rest) and (not rest or rest[0].startswith("--")):
            sys.exit(run_cli(verify_cli,argv))
        try:
            _overlay.update(read_values(opt.finalize_values))
        except Exception as exc:
            print(str(exc),file=sys.stderr)
            sys.exit(2)
        sys.argv[1:] = rest


if __name__ == "__main__":
    if sys.argv[1:2] and sys.argv[1] in ("digest","starter","inspect","--digest","--starter","--inspect"):
        import importlib
        sys.exit(run_cli(discover,importlib.import_module(ENTRY).infer_plan,sys.argv[2:]))
    sys.exit(run_cli(verify_cli,sys.argv[2:] if sys.argv[1:2]==["verify"] else sys.argv[1:]))
