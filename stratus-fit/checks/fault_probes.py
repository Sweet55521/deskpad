import sys; sys.dont_write_bytecode = True
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"scripts"), str(ROOT/"tests")]
import flight_io
import subprocess
import io, re
from test_fit import Presentation, Image, Inches, RGBColor, rewrite
from test_projection import stripe, banner, rollback
import sounding_atlas as atlas
import frame_bailiff as audit


def rejected(reason, action, *args):
    try:
        action(*args)
    except ValueError as exc:
        if reason not in str(exc):
            raise
        return
    raise AssertionError("未拦截：" + reason)


def injections(area):
    excerpt = "Fig. 1 Ozone at the rural station was 23.70 ppb."
    row = dict(pressure_level=1, core_sample=excerpt, airframe="isopleth",
               heading="郊区站晴空臭氧", thermals=["23.70 ppb"])
    atlas.validate(row, [excerpt], 1)
    rejected("未支持数字、单位或图号", atlas.validate, dict(row,thermals=["23.70 ppm"]), [excerpt], 1)
    yield "将体积混合比单位扩大千倍"

    if Presentation is None:
        raise RuntimeError("几何探针需要 python-pptx 和 Pillow")
    clean, candidate = area/"source.pptx", area/"candidate.pptx"
    deck = Presentation()
    page = deck.slides.add_slide(deck.slide_layouts[6])
    box = page.shapes.add_textbox(Inches(1), Inches(1), Inches(6), Inches(1))
    run = box.text_frame.paragraphs[0].add_run()
    run.text = "Ozone 23.70 ppb"
    run.font.color.rgb = RGBColor.from_string("000000")
    photo = io.BytesIO()
    Image.new("RGB",(160,80),"navy").save(photo, format="PNG")
    page.shapes.add_picture(photo, Inches(1), Inches(3), Inches(2), Inches(1))
    deck.save(clean)
    rewrite(clean,clean,lambda n,b: re.sub(rb"<a:(normAutofit|spAutoFit)[^>]*/>", b"<a:noAutofit/>", b)
            if n.endswith(".xml") else b)
    faults = audit.inspect_file(clean, clean, "AIR-SCOPE", clean)
    if faults:
        raise AssertionError(faults)
    def detect(reason):
        issues = audit.inspect_file(clean, candidate, "AIR-SCOPE", clean)
        if not any(reason in s for s in issues):
            raise AssertionError("未拦截：" + reason)
    rewrite(clean,candidate,lambda n,b: b+b" " if "slideMasters/_rels/" in n else b)
    detect("字节变化")
    yield "仅母版关系文件尾部发生变化"

    altered = Presentation(clean)
    altered.slides[0].shapes[-1].height = Inches(2)
    altered.save(candidate)
    detect("图片变形")
    yield "将探测图从二比一拉成方图"

    rewrite(clean,candidate,lambda n,b: b.replace(b"23.70", b"23.71") if n.endswith("/slide1.xml") else b)
    detect("数字缺失")
    rejected("原文或讲稿漂移", atlas.compare, {"prior":clean.name}, area, candidate)
    yield "保留页臭氧读数末位被改"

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
        approved = work/"fit.json"
        approved.write_bytes(b'{"review":"keep"}')
        for missing in (True,False):
            if not missing:
                (src/"case.json").write_bytes(b'{"case_id":"missing-observations"}')
            before = flight_io.sources(src)
            cli(flight_io.ENTRY+".py","digest","--input",src,"--work",work,"--output",out)
            if (out.exists() or before!=flight_io.sources(src) or not (work/"digest.md").stat().st_size
                    or (work/"fit.starter.json").read_bytes()!=(work/"plan.starter.json").read_bytes()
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


def pixel_injections(area):
    sample = stripe()
    row = sample.pages[0]
    if (row["low_contrast_cells"]!=1 or row["low_contrast_spans"]!=1 or
            row["defects"][0]["cell"]!=[1,0] or row["render_min_contrast"]>=4.5):
        raise AssertionError("未定位浅底白字表元")
    yield "浅色条纹上的白字"

    detached,overlap = banner(False),banner(True)
    if (detached or not detached.inherited or overlap.inherited or not overlap
            or not overlap.pages[0]["low_contrast_spans"]):
        raise AssertionError("未区分装饰零相交与局部相交")
    yield "冻结装饰擦入编辑框"

    if rollback(area)["pixel_drift"]!=[2]:
        raise AssertionError("未阻断未动页像素退化")
    yield "试调第一页时第二页像素发生变化"


def main():
    with flight_io.air_space() as area:
        passed = list(injections(area))
        for probe in (probe_discovery, probe_contract):
            if probe() is False:
                raise AssertionError(probe.__name__)
            passed.append(probe.__name__)
        passed.extend(pixel_injections(area))
        if len(set(passed)) != 9:
            raise AssertionError(passed)
        print(f"FAULT PROBES: {len(passed)}/9 passed")


if __name__ == "__main__":
    main()
