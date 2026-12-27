import sys; sys.dont_write_bytecode = True
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"scripts"), str(ROOT/"tests")]
import flight_io
import subprocess
import copy, json, re
import claim_stage as stage
import talk_lens as audit
from test_talk import repack


def rejected(reason, action, *args):
    try:
        action(*args)
    except ValueError as exc:
        if reason not in str(exc):
            raise
        return
    raise AssertionError("未拦截：" + reason)


def slide(quote, **changes):
    data = dict(point="The sites differ in their response", leaf=1, cite="Methods", quote=quote,
                role="result", speech="Consider the sampling window before comparing these readings.")
    data.update(changes)
    return data


def check(row, pages=None, warnings=None):
    plan = dict(paper="paper.txt", slides=[copy.deepcopy(row)], seconds=40, comment="reviewed")
    audit.check_outline(plan, pages if pages is not None else [row["quote"]], "OFFLINE-806", warnings)
    return plan


def blocked(row, pages=None, reason=""):
    rejected(reason, check, row, pages)


def vector_paper(path):
    engine = audit.pdf_engine()
    with engine.open() as doc:
        p = doc.new_page(width=380,height=300)
        p.insert_text((25,30),"Measured anomalies were lower in the east.")
        p.draw_rect((36,54,320,202),color=(0,.2,.4),width=2)
        p.draw_line((36,152),(320,102),color=(0,.65,.7),width=3)
        p.insert_text((36,224),"Fig. 1 Regional anomalies.")
        doc.save(path)


def measured_comparison():
    q = ("Compared with the baseline of 72.0% (Smith et al., 2021; Li et al., 2022), "
         "our method reached 91.4%.")
    check(slide(q,point="The new method reaches 91.4%",facts=["Baseline 72.0%"],cite="Abstract",
                speech={"signal":"In 2024 examine Fig. 1 and Table 2 on Slide 3. Spend 30 s on Group 2 C.",
                        "questions":"Allow 45 s for Panel 1 A and 3 groups. 讲解 30 秒。"}))
    with flight_io.air_space() as inp:
        (inp/"article.md").write_bytes(q.encode())
        result, = stage.infer_plan(dict(case_id="OFFLINE-806"),"",inp)["slides"]
        assert result["quote"]==q and result["role"]=="result" and "91.4%" in result["point"]
    check(slide("与前人基线（72.0%）相比，本方法达到 91.4%。",point="本方法达到 91.4%"))
    old = "Smith et al., 2021 and Li et al., 2022 reported an error of 2.3%."
    check(slide(old,role="prior",credit=["Smith et al. (2021)","Li et al. (2022)"]))
    blocked(slide(old),reason="基线")


def separate_limits():
    q = "Solvent-assisted extraction significantly improved recovery to 91.4%, but scale-up above 50 mL was not tested."
    check(slide(q,point="Recovery significantly improved to 91.4%",air_limit="超过 50 mL 的放大尚未测试"))
    check(slide("回收率显著提高至 91.4%，超过 50 mL 的放大尚未测试。",point="回收率显著提高至 91.4%"))


def false_sources():
    q = "West recorded 7 ppb."
    for patch in (dict(quote="West recorded 9 ppb."),dict(leaf=2),dict(quote=""),dict(cite="")):
        row = slide(q)
        row.update(patch)
        blocked(row,[q,"The other physical page."],reason="引文")
    row = slide(q)
    del row["quote"]
    blocked(row,[q],reason="引文")


def unit_changes():
    for original,wrong in (("45 min","45 h"),("3 t/ha","3 kg/ha"),("23 ppb","23 ppm"),
                           ("25 °C","25 K"),("−4 mg/L","4 mg/L"),("4 mg/L","5 mg/L"),
                           ("250 mV","250 V"),("1.4 mA/cm²","1.4 mA"),("1 µL","1 mL")):
        q = "The instrument recorded " + original + "."
        check(slide(q,facts=[original]))
        blocked(slide(q,facts=[wrong]),reason="数值或单位")


def swapped_groups():
    for left,right in (("新方法","传统热解"),("Solvent-assisted","Conventional pyrolysis"),
                       ("East","West"),("Irrigated","Rainfed"),("F07","PV-007")):
        q = f"{left} 91.4%, {right} 72.0%."
        check(slide(q,facts=[left+" 91.4%",right+" 72.0%"]))
        incorrect = left+" 72.0%"
        for patch in (dict(point=incorrect),dict(facts=[incorrect]),dict(kpi=incorrect),
                      dict(speech="Read the comparison carefully. "+incorrect),
                      dict(bars=dict(levels=[left,right],values=["72.0","91.4"],unit="%")),
                      dict(grid=[["处理","回收率"],[left,"72.0%"],[right,"91.4%"]])):
            blocked(slide(q,**patch))


def changed_conclusions():
    for quote,claim in (("超过 50 mL 的放大尚未测试。","超过 50 mL 的放大已完成验证"),
                        ("The long-term stability was not evaluated.","Long-term stability was confirmed"),
                        ("The growth difference was not significant.","Growth increased significantly"),
                        ("单器件效率为 19%。","器件平均效率为 19%"),
                        ("单站点浓度为 2 ppb。","站点平均浓度为 2 ppb"),
                        ("A single plot yielded 4 t/ha.","The plot average was 4 t/ha")):
        check(slide(quote,point=quote.rstrip(".。")))
        blocked(slide(quote,point=claim),reason="限定")


def legal_calculations():
    a,b = "Recovery reached 91.4%.","Baseline recovery was 72.0%."
    operands = dict(current="91.4",base=dict(value="72.0",unit="%",leaf=2,quote=b,aggregation="mean"))
    for rule,answer,unit in (("abs(base-current)","19.4","个百分点"),
                             ("current-base","19.4","percentage points"),
                             ("round((current/base-1)*100, 2)","26.94","%")):
        item = dict(rule=rule,answer=answer,unit=unit,readings=operands)
        plan = check(slide(a,point=f"Recovery improved by {answer} {unit}",drift_math=[item]),[a,b])
        evidence, = plan["slides"][0]["recalculation"]
        assert Decimal(evidence["recomputed"]) == Decimal(answer)
        assert evidence["operands"]["base"]["leaf"] == 2 and evidence["operands"]["base"]["quote"] == b


def bad_calculations():
    q = "East 50% and West 80%."
    base = dict(rule="w-e",readings=dict(e=50,w=80),answer=30,unit="个百分点")
    check(slide(q,drift_math=[base]))
    for change in (dict(answer=31),dict(readings=dict(e=45,w=80),answer=35),
                   dict(readings=dict(e=dict(value=50,aggregation="mean"),w=dict(value=80,aggregation="single"))),
                   dict(rule="__import__('os')"),dict(rule="w**e")):
        blocked(slide(q,drift_math=[dict(base,**change)]))
    ratio = dict(base,rule="w/e",answer="1.60",unit="fold")
    for claim in ("Recovery doubled","回收率翻倍","Recovery rose to twice the baseline"):
        blocked(slide(q,point=claim,drift_math=[ratio]),reason="翻倍")


def build_for_review(root,plan,body,task=""):
    inp,out,work = root/"input",root/"output",root/"work"
    inp.mkdir(exist_ok=True)
    (inp/"case.json").write_bytes(b'{"case_id":"OFFLINE-806"}')
    (inp/"paper.txt").write_bytes(body.encode())
    (inp/"task.md").write_bytes(task.encode())
    job = root/"talk.json"
    job.write_bytes(json.dumps(plan).encode())
    result = stage.deliver(job,inp,work,out,True)
    packet = flight_io.load_json(out/"result.json")
    assert result == 0 and packet["status"]=="completed", packet["uncertainty"]
    prs = audit.disk_review(plan,inp,out)
    return prs,packet


def disk_tampering():
    with flight_io.air_space() as root:
        pdf = root/"vector.pdf"
        vector_paper(pdf)
        candidate, = stage.plume.source_index(pdf)["pages"][0]["figure_candidates"]
        auto = audit.crop_png(pdf,dict(leaf=1,cite="Fig. 1",crop="auto"))
        assert auto == audit.crop_png(pdf,dict(leaf=1,crop=candidate["crop"]))
        image = audit.pdf_engine().Pixmap(auto)
        assert (image.xres,image.yres)==(300,300) and not image.is_unicolor
        q = "Winter: East -3 ppb, West 7 ppb. Summer: East 4 ppb, West 9 ppb."
        bars = dict(levels=["East","West"],unit="ppb",type="bar",
                    series=[dict(name="Winter",values=["-3.0","7.0"]),dict(name="Summer",values=[4,9])])
        second = "East -3 ppb and West 7 ppb."
        plan = dict(paper="paper.txt",seconds=81,slides=[slide(q,bars=bars),slide(second,
            point="The western site has a positive anomaly",grid=[["Site","Flux"],["East","-3 ppb"],["West","7 ppb"]])])
        build_for_review(root,plan,q+"\n"+second)
        inp,out = root/"input",root/"output"
        deck = out/"talk.pptx"
        pristine = deck.read_bytes()
        def corrupt_cell(k,v):
            return re.sub(rb'(<c r="C3"[^>]*><v>)9(?:\.0)?</v>',rb'\g<1>99</v>',v) if k.endswith("sheet1.xml") else v
        for reason,change in (
            ("autoZero",lambda k,v:v.replace(b'val="autoZero"',b'val="max"',1) if k.endswith("chart1.xml") else v),
            ("工作簿",lambda k,v:repack(v,corrupt_cell) if k.endswith(".xlsx") else v),
            ("原生表格漂移",lambda k,v:v.replace(b"7 ppb",b"9 ppb") if k.endswith("slide2.xml") else v),
            ("三线边框漂移",lambda k,v:re.sub(rb"<a:lnT[^>]*>.*?</a:lnT>",b"",v,count=1,flags=re.S)
             if k.endswith("slide2.xml") else v)):
            deck.write_bytes(repack(pristine,change))
            rejected(reason,audit.disk_review,plan,inp,out)


def template_and_language():
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches
    with flight_io.air_space() as root:
        inp = root/"input"
        inp.mkdir()
        tpl = stage.Presentation()
        design = tpl.slides.add_slide(tpl.slide_layouts[6])
        header = design.shapes.add_shape(MSO_SHAPE.RECTANGLE,0,0,tpl.slide_width,Inches(1.3))
        tpl.slide_master.shapes._spTree.append(copy.deepcopy(header._element))
        skin = inp/"template.pptx"
        tpl.save(skin)
        q = "East measured 3 ppb and West measured 7 ppb under clear skies."
        for lang in ("en","zh"):
            plan = dict(paper="paper.txt",skin=skin.name,seconds=50,slides=[slide(q,
                    grid=[["站点","浓度"],["东站","3 ppb"],["西站","7 ppb"]])])
            deck,report = build_for_review(root,plan,q,"Present in English." if lang=="en" else "用中文汇报。")
            assert plan["language"]==lang and report["contrast"]["min_ratio"]>=4.5
            assert audit.locks(skin)==audit.locks(root/"output/talk.pptx")
            assert all(s.top>header.height for s in deck.slides[0].shapes)
            assert any("跨语言" in w for w in report["warnings"])
            notes = (root/"output/speaker_notes.md").read_text("utf8")
            assert ("## Slide 1" if lang=="en" else "## 第 1 页") in notes
            assert ("Opening" if lang=="en" else "开场衔接") in notes
        plan = dict(paper="paper.txt",seconds=40,slides=[slide(q,role="cover")])
        deck,report = build_for_review(root,plan,q)
        assert audit.canvas(deck.slides[0])[0]=="10202E" and report["contrast"]["min_ratio"] > 10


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
        approved = work/"talk.json"
        approved.write_bytes(b'{"review":"keep"}')
        for missing in (True,False):
            if not missing:
                (src/"case.json").write_bytes(b'{"case_id":"missing-observations"}')
            before = flight_io.sources(src)
            cli(flight_io.ENTRY+".py","digest","--input",src,"--work",work,"--output",out)
            if (out.exists() or before!=flight_io.sources(src) or not (work/"digest.md").stat().st_size
                    or (work/"talk.starter.json").read_bytes()!=(work/"plan.starter.json").read_bytes()
                    or approved.read_bytes()!=b'{"review":"keep"}'
                    or not isinstance(flight_io.load_json(work/"plan.starter.json"),dict)):
                raise AssertionError("盘点触碰交付区、改写原件或精修稿，或两份草稿不一致")


        vector_paper(src/"paper.pdf")
        (src/"task.md").write_bytes(b"Based on template.pptx, ~45 seconds per slide")
        before = flight_io.sources(src)
        cli("claim_stage.py","digest","--input",src,"--work",work,"--output",out)
        index = flight_io.load_json(work/"column_air.json")
        found, = index["pages"][0]["figure_candidates"]
        assert found["type"]=="vector" and found["caption"].startswith("Fig. 1") and len(found["crop"])==4
        assert index["brief_constraints"]["seconds_per_slide"]==45 and "seconds" not in index["brief_constraints"]
        assert "figure_candidates" in (work/"digest.md").read_text("utf8")
        assert not out.exists() and before==flight_io.sources(src)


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
        if initial["status"]!="partial" or initial["contract_valid"] or initial["output_contract_check"]["needs_agent_mapping"]!=["station_count"]:
            raise AssertionError("未准确定位待补字段")
        args = ["--input",src,"--work",work,"--output",out,"--finalize-values",values]
        before = (out/"result.json").read_bytes()
        values.write_bytes(b'{"station_count":true}')
        cli("flight_io.py",*args,code=2)
        assert (out/"result.json").read_bytes()==before, "非法补值改变了原签收记录"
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
    if not __debug__:
        raise RuntimeError("对抗探针需要启用 Python 断言")
    probes = (probe_discovery, measured_comparison, separate_limits, false_sources, unit_changes,
              swapped_groups, changed_conclusions, legal_calculations, bad_calculations,
              disk_tampering, template_and_language, probe_contract)
    assert len(set(probes)) == 12
    for probe in probes:
        probe()
    print(f"FAULT PROBES: {len(probes)}/12 passed")


if __name__ == "__main__":
    main()
