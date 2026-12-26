import sys; sys.dont_write_bytecode = True
import secrets, shutil, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"scripts"), str(ROOT/"tests")]
import flight_io
import subprocess
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree as ET
import slide_suture as edit
import part_witness as audit
from test_cirrus import real_deck, Presentation


def rejected(reason, action, *args):
    try:
        action(*args)
    except ValueError as exc:
        if reason not in str(exc):
            raise
        return
    raise AssertionError("未拦截：" + reason)


def injections(area):
    if Presentation is None:
        raise RuntimeError("原生演示稿故障探针需要 python-pptx")
    paths = SimpleNamespace(inbox=area/"input",out=area/"output",job=area/"suture.json")
    paths.inbox.mkdir()
    paths.out.mkdir()
    source = paths.inbox/"station.pptx"
    source.write_bytes(real_deck())
    original = audit.packets(source)
    first, second, _ = audit.sequence(original)
    shape = audit.locate(ET.fromstring(original[first]), {"shape":2})
    rejected("未唯一命中静态文字", edit.replace_text_preserve_runs, shape, "81", "9")
    yield "把相邻页码域拼入颗粒物读数"

    rejected("内部超链接", edit.operate, dict(original), {"route":"revise","delete":[1]})
    yield "保留页仍引用已删除的站点总览"

    changed = dict(original)
    changed[second] = changed[second].replace(b"298 K", b"289 K")
    rejected("未授权的第 2 页", audit.verify_untouched_slides_sha256, original, changed, [1])
    yield "未授权页温度被改动"

    case = {"case_id":"CLEAR-SKY"}
    spec = {"basis":source.name, "edits":[{"page":1,"shape":4,"series":1,"point":2,"value":-7}]}
    job = edit.resolved_job(spec,case,paths.out)
    with patch.object(audit.shutil,"which",return_value=None):
        edit.bundle(job,paths,case)
    audit.proof(job,paths,case)
    target = paths.out/job["file"]
    built = audit.packets(target)
    book, = [name for name in built if name.endswith(".xlsx")]
    built[book] = original[book]
    target.write_bytes(edit.zip_bytes(built))
    rejected("图表与工作簿不符", audit.proof, job, paths, case)
    yield "臭氧通量图表已更新但工作簿仍是旧值"

def cli(script,*args,code=0):
    path = Path(flight_io.__file__).parent/script
    result = subprocess.run([sys.executable,"-B",path,*args],capture_output=True,timeout=60)
    if result.returncode!=code:
        raise AssertionError((script,result.returncode,result.stderr.decode("utf-8","replace")))


def probe_discovery():
    with flight_io.air_space() as root:
        src,work,out = root/"empty",root/"work",root/"output"
        src.mkdir()
        work.mkdir()
        approved = work/"suture.json"
        approved.write_bytes(b'{"review":"keep"}')
        for missing in (True,False):
            if not missing:
                (src/"case.json").write_bytes(b'{"case_id":"missing-observations"}')
            before = flight_io.sources(src)
            cli(flight_io.ENTRY+".py","digest","--input",src,"--work",work,"--output",out)
            if (out.exists() or before!=flight_io.sources(src) or not (work/"digest.md").stat().st_size
                    or (work/"suture.starter.json").read_bytes()!=(work/"plan.starter.json").read_bytes()
                    or approved.read_bytes()!=b'{"review":"keep"}'
                    or not isinstance(flight_io.load_json(work/"plan.starter.json"),dict)):
                raise AssertionError("盘点触碰交付区、改写原件或精修稿，或两份草稿不一致")


def probe_contract():
    with flight_io.air_space() as root:
        src,work,out = root/"input",root/"work",root/"output"
        src.mkdir()
        work.mkdir()
        plan,values = work/"plan.json",work/"contract_values.json"
        plan.write_bytes(b"{}")
        contract = {"allowed_files":[],"required":["station_count","evidence_table","fields","report","artifacts"],
                    "properties":{"station_count":{"type":"integer","minimum":1},
                    "fields":{"type":"object","required":["pm"],"properties":{"pm":{"type":"string"}}},
                    "artifacts":{"type":"array","items":{"type":"object","required":["path","sha256"]}},
                    "report":{"type":"path","value":"report.md"}} ,
                    "evidence_table":{"type":"path","required":True,"value":"observations.csv"}}
        case = {"case_id":"PM-07","output_contract":contract}
        import json
        (src/"case.json").write_bytes(json.dumps(case).encode())
        (src/"readings.csv").write_bytes(b"site,pm\nA,0\nB,16\nA,12\n")

        @flight_io.publish_guard
        def build(job,inbox,dest):
            (dest/"observations.csv").write_bytes((inbox/"readings.csv").read_bytes())
            (dest/"report.md").write_bytes(b"PM2.5 | ug/m3")
            if not (out/"observations.csv").exists():
                (dest/"obsolete.csv").write_bytes(b"old")
            flight_io.stamp(dest,dict(case_id=case["case_id"],status="completed",fields={"pm":"ug/m3"},uncertainty=[]))
            return 0

        if build(plan,src,out)!=2:
            raise AssertionError("漏填实测站数时仍然签收")
        initial = flight_io.verify_delivery(case,src,out,work)
        if initial["contract_valid"] or initial["output_contract_check"]["needs_agent_mapping"]!=["station_count"]:
            raise AssertionError("未准确定位待补字段")
        args = ["--input",src,"--work",work,"--output",out,"--finalize-values",values]
        values.write_bytes(b'{"station_count":true}')
        cli("flight_io.py",*args,code=2)
        sites = sorted({line.split(",")[0] for line in (src/"readings.csv").read_text("utf-8").splitlines()[1:]})
        extra = {"station_count":len(sites),"sites":sites,"unit":"ug/m3","qc":{"zero":0},"reviewed":True}
        values.write_bytes(json.dumps(extra).encode())
        cli(flight_io.ENTRY+".py",*args)
        first = (out/"result.json").read_bytes()
        cli("flight_io.py",*args)
        if (out/"result.json").read_bytes()!=first or build(plan,src,out)!=0:
            raise AssertionError("同目录复跑未保留已核定的补值")
        packet = flight_io.verify_delivery(case,src,out,work)
        if ((out/"obsolete.csv").exists() or packet.get("report")!="report.md" or
                packet.get("fields")!={"pm":"ug/m3"} or not isinstance(packet["artifacts"],list) or
                not packet["contract_valid"] or packet["status"]!="completed" or
                packet["output_contract_check"]["needs_agent_mapping"] or
                any(packet.get(k)!=v for k,v in extra.items())):
            raise AssertionError("合法零值、布尔值或嵌套对象丢失")
        (out/"observations.csv").write_bytes(b"site,pm\nA,99\n")
        cli("flight_io.py",*args,code=2)


def main():
    area = Path(tempfile.gettempdir()) / f"air_{secrets.token_hex(6)}"
    area.mkdir(parents=True, exist_ok=True)
    try:
        passed = list(injections(area))
        for probe in (probe_discovery, probe_contract):
            if probe() is False:
                raise AssertionError(probe.__name__)
            passed.append(probe.__name__)
        if len(set(passed)) != 6:
            raise AssertionError(passed)
        print(f"FAULT PROBES: {len(passed)}/6 passed")
    finally:
        shutil.rmtree(area, ignore_errors=True)


if __name__ == "__main__":
    main()
