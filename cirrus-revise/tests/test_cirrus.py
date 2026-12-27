import sys; sys.dont_write_bytecode = True
import io, json, os, shutil, subprocess, unittest
from pathlib import Path
from xml.etree import ElementTree as X

S = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0, str(S))
from contextlib import ExitStack
from flight_io import air_space
from slide_suture import (NS, normalize, operate, zip_bytes, packets, replace_text_preserve_runs,
                          strip_autofit, sync_chart_and_workbook)
from part_witness import address, locate, relfile, sequence, verify_untouched_slides_sha256, words
try:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.oxml import parse_xml
    from pptx.util import Inches
except ImportError:
    Presentation = None


def xml(text):
    name, rest = text.split(" ", 1)
    return (name+" "+" ".join(f'xmlns:{k}="{u}"' for k, u in NS.items())+" "+rest).encode()


def links(*pairs):
    return xml('<pr:Relationships >' + "".join(f'<pr:Relationship Id="{k}" Target="{v}" Type="{NS["r"]}/{kind}"/>'
               for k, v, kind in pairs) + '</pr:Relationships>')


def fixture():
    wb = {"xl/workbook.xml":xml('<x:workbook ><x:sheets><x:sheet name="Ozone obs" r:id="z"/></x:sheets></x:workbook>'),
          "xl/_rels/workbook.xml.rels":links(("z", "worksheets/h.xml", "worksheet")),
          "xl/worksheets/h.xml":xml('<x:worksheet ><x:c r="B3"><x:v>8</x:v></x:c></x:worksheet>')}
    placeholder = '<p:sp><p:nvSpPr><p:cNvPr id="9"/><p:nvPr><p:ph idx="0"/></p:nvPr></p:nvSpPr></p:sp>'
    content = """<p:sp><p:nvSpPr><p:cNvPr id="2"/></p:nvSpPr><p:txBody><a:p>
    <a:r><a:rPr b="1"/><a:t>PM</a:t></a:r>
    <a:r><a:rPr><a:solidFill><a:srgbClr val="009988"/></a:solidFill></a:rPr><a:t>2.5 8</a:t></a:r>
    <a:fld type="slidenum"><a:t>1</a:t></a:fld></a:p></p:txBody></p:sp>
    <p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="4"/></p:nvGraphicFramePr><a:tbl>
    <a:tr><a:tc><a:p><a:r><a:t>8</a:t></a:r></a:p></a:tc></a:tr></a:tbl></p:graphicFrame>
    <p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="5"/></p:nvGraphicFramePr>
    <c:chart r:id="q"/></p:graphicFrame>"""
    return {"ppt/presentation.xml":xml('<p:presentation ><p:sldIdLst><p:sldId r:id="v"/><p:sldId r:id="u"/></p:sldIdLst></p:presentation>'),
            "ppt/_rels/presentation.xml.rels":links(("u","slides/slide1.xml","slide"), ("v","slides/slide9.xml","slide")),
            "[Content_Types].xml":xml("<ct:Types ></ct:Types>"),
            "ppt/slideLayouts/slideLayout3.xml":xml("<p:sldLayout ><p:cSld><p:spTree>"+placeholder+"</p:spTree></p:cSld></p:sldLayout>"),
            "ppt/slides/slide9.xml":xml("<p:sld ><p:cSld><p:spTree>"+content+placeholder+"</p:spTree></p:cSld></p:sld>"),
            "ppt/slides/slide1.xml":xml("<p:sld >\n   <p:cSld/></p:sld>"),
            "ppt/slides/_rels/slide9.xml.rels":links(("q","../charts/chart3.xml","chart")),
            "ppt/charts/chart3.xml":xml("""<c:chartSpace ><c:ser><c:val><c:numRef>
            <c:f>'Ozone obs'!$B$2:$B$3</c:f><c:numCache><c:pt idx="1"><c:v>8</c:v></c:pt></c:numCache>
            </c:numRef></c:val></c:ser><c:externalData r:id="e"/></c:chartSpace>"""),
            "ppt/charts/_rels/chart3.xml.rels":links(("e","../embeddings/flux.xlsx","package")),
            "ppt/embeddings/flux.xlsx":zip_bytes(wb)}


def real_deck():
    deck = Presentation()
    slides = [deck.slides.add_slide(deck.slide_layouts[6]) for _ in range(3)]
    front = slides[0]
    shape = front.shapes.add_textbox(Inches(.5), Inches(.4), Inches(8), Inches(.6))
    para = shape.text_frame.paragraphs[0]
    a = para.add_run()
    a.text, a.font.bold = "PM", True
    a.hyperlink.address = "https://example.org/weather"
    b = para.add_run()
    b.font.color.rgb = RGBColor.from_string("009988")
    b.text = "2.5 8"
    para._p.append(parse_xml(f'<a:fld xmlns:a="{NS["a"]}" id="{{5F8F439A-2734-41D8-99CB-77B2229FABCB}}" '
                             'type="slidenum"><a:t>1</a:t></a:fld>'))
    tab = front.shapes.add_table(1, 1, Inches(.5), Inches(1.5), Inches(1.5), Inches(.5))
    tab.table.cell(0, 0).text = "8"
    series = CategoryChartData()
    series.categories = ["East", "West"]
    series.add_series("Ozone flux", (2, 8))
    front.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(2.5), Inches(1.5),
                           Inches(6), Inches(4), series)
    other = slides[1].shapes.add_textbox(Inches(1), Inches(1), Inches(7), Inches(1))
    other.text = "Station 012 · 298 K"
    other.click_action.target_slide = front
    slides[2].shapes.add_textbox(Inches(1), Inches(1), Inches(7), Inches(1)).text = "Prior ozone survey"
    slides[2].notes_slide.notes_text_frame.text = "West site"
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


class Cirrus(unittest.TestCase):
    def setUp(self):
        scratch = ExitStack()
        self.addCleanup(scratch.close)
        root = scratch.enter_context(air_space())
        self.inbox, self.out, self.job = root/"in", root/"out", root/"job.json"
        self.inbox.mkdir()
        (self.inbox/"case.json").write_text(json.dumps(dict(case_id="atm-39", output_contract={"required":["path"]})))
        self.original = real_deck() if Presentation else zip_bytes(fixture())
        (self.inbox/"air.pptx").write_bytes(self.original)
        self.ops = [dict(shape=2, seek="PM2.5 8", put="颗粒物 7"), dict(shape=3, cell=[1,1], seek="8", put="7"),
                    dict(shape=4, series=1, point=2, value=-7)]
        self.plan = dict(route="revise", basis="air.pptx", leaves=[dict(at=1, patches=self.ops)], bind={"path":"presentation"})

    def call(self, success=True, program="slide_suture.py", office=False, minimal=False):
        self.job.write_bytes(json.dumps(self.plan, ensure_ascii=False).encode("utf-16"))
        env = os.environ.copy()
        if not office:
            env["PATH"] = ""
        cmd = [sys.executable, "-B"] + (["-S"] if minimal else [])
        r = subprocess.run([*cmd, S/program, self.job, self.inbox, self.out], capture_output=True, env=env)
        self.assertEqual(r.returncode == 0, success, r.stderr)
        self.assertEqual((self.inbox/"air.pptx").read_bytes(), self.original)
        return json.loads((self.out/"result.json").read_bytes())

    def test_roundtrip(self):
        if not Presentation:
            self.assertEqual(self.call(False)["status"], "partial")
            return
        has_office = shutil.which("soffice") or shutil.which("libreoffice")
        if has_office:
            self.plan["pdf"] = "summary.pdf"
            contract = dict(required=["path", "all_present"], required_files=["summary.pdf", "talk.pptx"])
            (self.inbox/"case.json").write_bytes(json.dumps(dict(case_id="atm-39", output_contract=contract)).encode("utf-16"))
        report = self.call(office=True)
        self.assertEqual(report["status"], "completed")
        if has_office:
            self.assertIn(report["preview"]["mode"], ("PDF", "PDF+pixels"))
            self.assertTrue((self.out/"summary.pdf").read_bytes().startswith(b"%PDF-"))
            if report["preview"]["mode"] == "PDF+pixels":
                self.assertEqual(len(report["preview"]["checks"]), 3)
                self.assertEqual(len(list((self.out/"previews").glob("slide-*.png"))),3)
        self.assertTrue(report["all_present"])
        self.call(program="part_witness.py")
        parts = packets(self.out/"talk.pptx")
        a, b, c = sequence(parts)
        original = packets(io.BytesIO(self.original))
        self.assertEqual(parts[b], original[b])
        self.assertEqual(parts[c], original[c])
        self.assertEqual(parts[relfile(a)], original[relfile(a)])
        slide = X.fromstring(parts[a])
        self.assertEqual(words(slide), "颗粒物 717")
        self.assertEqual(slide.find(".//a:rPr", NS).get("b"), "1")
        self.assertIsNotNone(slide.find(".//a:ea", NS))
        self.assertIsNotNone(slide.find(".//a:hlinkClick", NS))
        self.assertIsNone(slide.find(".//a:spAutoFit", NS))
        self.assertEqual(slide.find(".//a:srgbClr", NS).get("val"), "009988")
        self.assertIsNone(slide.find(".//p:ph", NS))
        self.assertEqual(slide.find(".//a:fld/a:t", NS).text, "1")
        _, plot, cache, _, _, _, _, value = address(parts, a, locate(slide, self.ops[2]), self.ops[2])
        self.assertEqual((cache.text, value.text), ("-7", "-7"))
        self.assertEqual(plot.find(".//c:invertIfNegative", NS).get("val"), "0")
        opened = Presentation(self.out/"talk.pptx")
        self.assertEqual(opened.slides[0].shapes[1].table.cell(0, 0).text, "7")
        self.assertEqual(opened.slides[0].shapes[2].chart.series[0].values, (2.0, -7.0))
        self.assertEqual(opened.slides[0].shapes[0].text_frame.paragraphs[0].runs[0].hyperlink.address,
                         "https://example.org/weather")

    def test_native_page_table_chart_and_reproduction(self):
        if not Presentation:
            return self.assertIsNone(Presentation)
        self.plan.update(route="compose",leaves=[dict(at=1,layout=6,slots=[dict(idx=0,words="臭氧通量")],
            add_chart=dict(categories=["东站","西站"],series=[dict(name="变化量",values=[0,-2.5])]),
            add_table=dict(headers=["站点","变化量"],rows=[["东站",0],["西站",-2.5]]),
            notes="站点观测\n请核对单位")])
        result = self.call()
        self.assertEqual(result["status"],"completed")
        self.call(program="part_witness.py")
        page = Presentation(self.out/"talk.pptx").slides[0]
        self.assertEqual(page.shapes[1].chart.series[0].values,(0.0,-2.5))
        self.assertEqual(page.shapes[2].table.cell(2,1).text,"-2.5")
        self.assertEqual(page.notes_slide.notes_text_frame.text,"站点观测\n请核对单位")
        data = packets(self.out/"talk.pptx")
        self.assertEqual(len([k for k in data if k.endswith(".xlsx")]),1)
        xml = X.fromstring(data[sequence(data)[0]])
        lines = xml.findall(".//a:tcPr/*/a:solidFill",NS)
        self.assertEqual(len(lines),6)
        evidence = json.loads((self.out/"evidence_map.json").read_bytes())
        self.assertEqual(evidence["sha256"],result["revision"])
        self.assertEqual(evidence["contrast"]["threshold"],4.5)
        self.assertFalse(evidence["contrast"]["below"])
        replay = self.inbox.parent/"replay"
        command = [sys.executable,"-B",self.out/"reproduce.py","--skill-dir",S.parent,"--input",self.inbox,
                   "--work",self.inbox.parent/"scratch","--output",replay]
        run = subprocess.run(command,env=dict(os.environ,PATH=""),capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertEqual(Presentation(replay/"talk.pptx").slides[0].shapes[1].chart.series[0].values,(0.0,-2.5))

    def test_native_insert_revise_contrast_and_inventory(self):
        if not Presentation:
            return self.assertIsNone(Presentation)
        from part_witness import contrast_ratio
        self.assertEqual(contrast_ratio("FFFFFF","000000"),21)
        self.assertLess(contrast_ratio("777777","FFFFFF"),4.5)
        self.plan = dict(basis="air.pptx",bind={"path":"presentation"},edits=[
            dict(page=2,op="add_chart",categories=["A","B"],series={"气温":[18,19]}),
            dict(page=2,op="add_table",rows=[["站","温度"],["A",18]]),dict(page=2,notes="站点对照")])
        packet = self.call()
        self.assertEqual(packet["status"],"completed")
        self.assertIn("低于 4.5",str(packet["warnings"]))
        self.call(program="part_witness.py")
        original = packets(self.inbox/"air.pptx")
        result = packets(self.out/"talk.pptx")
        self.assertEqual(set(verify_untouched_slides_sha256(original,result,[2])),{"1","3"})
        self.assertEqual(len([k for k in result if k.endswith(".xlsx")]),2)
        work = self.inbox.parent/"inspect"
        run = subprocess.run([sys.executable,"-B",S/"slide_suture.py","inspect","--input",self.inbox,
                              "--work",work,"--output",self.out],capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        info = json.loads((work/"shape_index.json").read_bytes())["air.pptx"]
        self.assertEqual(len(info),3)
        text,tab,chart = info[0]["shapes"]
        self.assertIn("PM2.5",text["text"])
        self.assertEqual(tab["cells"][0],{"cell":[1,1],"text":"8"})
        self.assertEqual((tab["table"],chart["chart_no"],chart["xlsx_no"]),(1,1,1))
        self.assertEqual(chart["series_info"][0]["points"][1],dict(point=2,value="8"))
        self.assertIn("xlsx_no=1",(work/"digest.md").read_text("utf-8"))
        (self.out/"evidence_map.json").write_bytes(b"{}")
        self.call(False,program="part_witness.py")

    def test_formula_cell_never_replaced(self):
        for body in (b"<x:f>SUM(B1:B2)</x:f><x:v>8</x:v>",b"<x:v>=1+7</x:v>"):
            pkg = fixture()
            book = "ppt/embeddings/flux.xlsx"
            cells = packets(io.BytesIO(pkg[book]))
            sheet = "xl/worksheets/h.xml"
            cells[sheet] = cells[sheet].replace(b"<x:v>8</x:v>",body)
            pkg[book] = zip_bytes(cells)
            before = pkg.copy()
            with self.assertRaisesRegex(ValueError,"公式"):
                sync_chart_and_workbook(pkg,1,5,1,2,-7)
            self.assertEqual(pkg,before)

    def test_optional_renderer_timeout_warns(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from part_witness import preview
        self.job.write_bytes(b"{}")
        self.out.mkdir()
        for override,seconds in ((None,90),("30",30)):
            with self.subTest(limit=override),patch.dict(os.environ),patch("part_witness.shutil.which",return_value="soffice"),patch(
                    "part_witness.subprocess.run",side_effect=subprocess.TimeoutExpired("soffice",seconds)) as run:
                os.environ.pop("SOFFICE_TIMEOUT",None)
                if override:
                    os.environ["SOFFICE_TIMEOUT"] = override
                info = preview(self.inbox/"air.pptx",SimpleNamespace(job=self.job,inbox=self.inbox,out=self.out),{})
                self.assertEqual(run.call_args.kwargs["timeout"],seconds)
                self.assertEqual(info["mode"],"xml-only")
                self.assertIn("无法导出",info["reason"])

    def test_layout(self):
        self.plan.update(route="compose", leaves=[dict(at=1, layout=1, slots=[dict(idx=0, words="臭氧通量")])])
        if not Presentation:
            self.assertEqual(self.call(False)["status"], "partial")
            return
        self.assertEqual(self.call()["preview"]["mode"], "xml-only")
        data = packets(self.out/"talk.pptx")
        single, = sequence(data)
        self.assertEqual(words(X.fromstring(data[single])), "臭氧通量")

    def test_field_is_immutable(self):
        self.ops[0]["seek"] = "81"
        report = self.call(False)
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["case_id"], "atm-39")
        self.assertIn("path", report)

    def test_cover(self):
        for forbidden in ("atm-39", "case_id"):
            self.ops[0]["put"] = forbidden
            self.assertEqual(self.call(False)["status"], "partial")

    def test_field_before_equal_number(self):
        parts = fixture()
        name = "ppt/slides/slide9.xml"
        parts[name] = parts[name].replace(b"</a:fld>", b"</a:fld><a:r><a:t> 1 nmol</a:t></a:r>")
        self.ops[0].update(seek="1", put="2")
        self.ops[1]["shape"], self.ops[2]["shape"] = 4, 5
        operate(parts, self.plan)
        self.assertIn("1 2 nmol", words(X.fromstring(parts[name])))
        self.assertIsNone(X.fromstring(parts[name]).find(".//p:ph", NS))

    def test_incomplete_micro_package_refused(self):
        self.original = zip_bytes(fixture())
        (self.inbox/"air.pptx").write_bytes(self.original)
        data = self.call(False, minimal=True)
        self.assertIn("OOXML", data["uncertainty"][0])
        self.assertFalse((self.out/"talk.pptx").exists())

    def test_direct_xml_operations_and_flat_hints(self):
        pkg = fixture()
        part = sequence(pkg)[0]
        page = X.fromstring(pkg[part])
        obj = locate(page, {"shape":2})
        replace_text_preserve_runs(obj,"PM2.5 8","颗粒物 10")
        self.assertEqual(words(obj),"颗粒物 101")
        body = X.SubElement(obj, "{%s}bodyPr"%NS["a"])
        X.SubElement(body,"{%s}normAutofit"%NS["a"])
        self.assertEqual(strip_autofit(obj),1)
        self.assertEqual(strip_autofit(obj),0)
        sync_chart_and_workbook(pkg,1,5,1,2,-11)
        a = address(pkg,part,locate(page,{"shape":5}),dict(series=1,point=2))
        self.assertEqual((a[2].text,a[-1].text),("-11","-11"))
        self.assertEqual(set(verify_untouched_slides_sha256(fixture(),pkg,[1])),{"2"})
        with self.assertRaisesRegex(ValueError,"put.*例如"):
            normalize(dict(basis="air.pptx",page=1,shape=2,seek="PM2.5 8"))
        with self.assertRaisesRegex(ValueError,"point.*例如"):
            normalize(dict(basis="air.pptx",page=1,shape=5,series=1,value=-7))

    def test_auto_default_plan_refinement_and_saved_verification(self):
        if not Presentation:
            return self.assertIsNone(Presentation)
        work = self.inbox.parent/"work"
        opts = ["--input",self.inbox,"--work",work,"--output",self.out]
        def run(*args):
            proc = subprocess.run([sys.executable,"-B","-S",S/"slide_suture.py",*args],
                                  env=dict(os.environ,PATH=""),capture_output=True)
            self.assertEqual(proc.returncode,0,proc.stderr)
        (self.inbox/"task.md").write_bytes("请核实站点资料和图表。".encode())
        run("--auto",*opts)
        result = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual(result["status"],"completed")
        self.assertEqual(result["outcome"],"unchanged_verified")
        self.assertIn("未检出",str(result["warnings"]))
        self.assertEqual((self.out/result["presentation"]).read_bytes(),self.original)
        run("inspect",*opts)
        generated = json.loads((work/"suture.json").read_bytes())
        self.assertEqual(generated,json.loads((work/"plan.starter.json").read_bytes()))
        self.assertEqual((generated["basis"],generated["route"],generated["file"]),("air.pptx","revise","talk.pptx"))
        generated["edits"] = [dict(page=2,shape=2,old="298 K",new="299 K")]
        (work/"suture.json").write_bytes(json.dumps(generated).encode())
        run("edit",work/"suture.json",self.inbox,self.out)
        run("verify",work/"suture.json",self.inbox,self.out)
        result = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual(result["outcome"],"revised")
        self.assertNotIn("未检出",str(result["warnings"]))
        self.assertIn("299 K",Presentation(self.out/"talk.pptx").slides[1].shapes[0].text)

    def test_digest_refine_build_and_independent_witness(self):
        if not Presentation:
            return self.assertIsNone(Presentation)
        work = self.inbox.parent/"work"
        def run(script,*args):
            proc = subprocess.run([sys.executable,"-B","-S",S/script,*args],cwd=self.inbox.parent,
                                  capture_output=True,env=dict(os.environ,PATH=""))
            self.assertEqual(proc.returncode,0,proc.stderr)
        (self.inbox/"task.md").write_bytes("按订正记录把第二页气温更新至 299 K。".encode())
        run("slide_suture.py","digest","--input",self.inbox,"--work",work)
        starter,plan = work/"suture.starter.json",work/"suture.json"
        self.assertFalse(self.out.exists() or plan.exists() or (work/"result.json").exists())
        self.assertTrue((work/"shape_index.json").is_file())
        self.assertEqual(starter.read_bytes(),(work/"plan.starter.json").read_bytes())
        shutil.copyfile(starter,plan)
        spec = json.loads(plan.read_bytes())
        spec["edits"] = [dict(page=2,shape=2,old="298 K",new="299 K")]
        plan.write_bytes(json.dumps(spec).encode())
        run("slide_suture.py","build",plan,self.inbox,self.out)
        run("part_witness.py",plan,self.inbox,self.out)
        packet = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual((packet["status"],packet["outcome"]),("completed","revised"))
        self.assertIn("299 K",Presentation(self.out/packet["presentation"]).slides[1].shapes[0].text)
        self.assertEqual((self.inbox/"air.pptx").read_bytes(),self.original)

    def test_quote_match_text_and_wrong_numbers(self):
        from part_witness import audit_quotes,source_excerpt
        from slide_suture import infer_plan
        (self.inbox/"weather.txt").write_bytes(b"Summertime aero-\nsol loading was -2.5 ug per m3.\n")
        op = dict(source="weather.txt",quote="aerosol loading was -2.5 ug per m3.",value=-2.5)
        job = dict(leaves=[dict(at=1,patches=[op])])
        self.assertEqual(audit_quotes(job,self.inbox)[0]["match"],"line_wrap")
        for wording in ("aero‑sol","aero­sol","aero\nsol","aero-\nsol"):
            self.assertEqual(source_excerpt(wording+" −2.5 µg","aerosol -2.5 μg"),"line_wrap")
            self.assertIsNone(source_excerpt(wording+" −2.5 µg","aerosol 2.5 μg"))
        for query in ("2.5","2","2.4","0.5"):
            self.assertIsNone(source_excerpt("-2.5",query))
        for changed in (dict(value=2.5),dict(quote="aerosol loading was -2.4 ug per m3."),dict(source=None)):
            with self.assertRaises(ValueError):
                audit_quotes(dict(quotes=[dict(op,**changed)]),self.inbox)
        if Presentation:
            inferred = infer_plan({},"第 2 页将“Sta-\ntion 012 · 298 K”改为“Station 012 · 299 K”。",self.inbox)
            self.assertEqual(inferred["leaves"][0]["patches"][0]["seek"],"Station 012 · 298 K")
            self.assertIn("断词",str(inferred["planning_warnings"]))
            with self.assertRaises(ValueError):
                infer_plan({},"第 2 页将‘98 K’改为‘99 K’。",self.inbox)

    def test_compose_quote_pdf_line_wrap_and_recheck(self):
        if not Presentation:
            return self.assertIsNone(Presentation)
        try:
            import pymupdf
        except ImportError:
            source = "observation.txt"
            (self.inbox/source).write_bytes(b"Observed aero-\nsol flux 298 K.")
        else:
            source = "observation.pdf"
            with pymupdf.open() as pdf:
                page = pdf.new_page()
                page.insert_text((60,60),"Observed aero-\nsol flux 298 K.")
                pdf.save(self.inbox/source)
        slot = dict(idx=0,words="气溶胶 298 K",source=source,source_page=1,quote="Observed aerosol flux 298 K.")
        self.plan.update(route="compose",leaves=[dict(at=1,layout=1,slots=[slot])])
        packet = self.call()
        self.assertEqual(packet["status"],"completed")
        self.assertIn("断行或断词",str(packet["warnings"]))
        evidence = json.loads((self.out/"evidence_map.json").read_bytes())
        self.assertEqual(evidence["quotes"][0]["source_page"],1)
        self.call(program="part_witness.py")
        slot["words"] = "气溶胶 299 K"
        packet = self.call(False)
        self.assertIn("缺少指定引文依据",str(packet["uncertainty"]))

    def test_auto_restricted_artifacts_and_saved_validation(self):
        if not Presentation:
            self.assertEqual(self.call(False)["status"],"partial")
            return
        work = self.inbox.parent/"work"
        contract = {"files":["final.pptx"], "allowed_files":["final.pptx"], "required":["path","all_present"]}
        (self.inbox/"case.json").write_bytes(json.dumps(dict(case_id="air-auto",output_contract=contract)).encode())
        (self.inbox/"task.md").write_bytes("第 1 页将‘PM2.5 8’改为‘PM2.5 9’。".encode("utf-16"))
        env = dict(os.environ,PATH="")
        cmd = [sys.executable,"-B","-S",S/"slide_suture.py","--auto","--input",self.inbox,"--work",work,"--output",self.out]
        run = subprocess.run(cmd,capture_output=True,env=env)
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertEqual({p.name for p in self.out.iterdir()},{"final.pptx"})
        self.assertTrue((work/"versions").is_dir())
        self.assertTrue((work/"change_log.md").is_file())
        result = json.loads((work/"result.json").read_bytes())
        self.assertEqual(result["path"],"final.pptx")
        self.assertTrue(result["all_present"])
        opened = Presentation(self.out/"final.pptx")
        self.assertTrue(opened.slides[0].shapes[0].text.startswith("PM2.5 9"))
        checked = subprocess.run([sys.executable,"-B","-S",S/"part_witness.py",work/"suture.json",
                                  self.inbox,self.out],capture_output=True,env=env)
        self.assertEqual(checked.returncode,0,checked.stderr)

    def test_single_step_cli(self):
        if not Presentation:
            self.assertEqual(self.call(False)["status"],"partial")
            return
        def run(cmd,*args):
            proc = subprocess.run([sys.executable,"-B","-S",S/cmd,*map(str,args)],capture_output=True)
            self.assertEqual(proc.returncode,0,proc.stderr)
            return proc.stdout
        src = self.inbox/"air.pptx"
        text, chart, final = [self.inbox.parent/(name+".pptx") for name in ("text","chart","final")]
        self.assertIn(b'"id": 2',run("part_witness.py","inspect",src))
        run("slide_suture.py","replace",src,text,1,2,"PM2.5 8","PM2.5 10")
        run("slide_suture.py","chart",text,chart,1,4,1,2,-10)
        run("slide_suture.py","strip-autofit",chart,final,1)
        hashes = run("part_witness.py","verify",src,final,"--changed",1)
        self.assertEqual(set(json.loads(hashes)),{"2","3"})
        self.assertEqual(Presentation(final).slides[0].shapes[2].chart.series[0].values,(2,-10))

    def test_drop_reorder_protect_links(self):
        if not Presentation:
            self.assertEqual(self.call(False)["status"], "partial")
            return
        self.plan["order"] = [2, 1]
        data = self.call(minimal=True)
        self.assertEqual(data["page_map"], {"1":2, "2":1, "3":None})
        self.assertEqual(data["preview"]["mode"], "xml-only")
        self.call(program="part_witness.py", minimal=True)
        parts = packets(self.out/"talk.pptx")
        old = packets(io.BytesIO(self.original))
        self.assertEqual(sequence(parts), sequence(old)[1::-1])
        self.assertNotIn(sequence(old)[2], parts)
        self.assertFalse(any(s.startswith("ppt/notesSlides/") for s in parts))
        self.assertEqual(parts[sequence(parts)[0]], old[sequence(old)[1]])
        opened = Presentation(self.out/"talk.pptx")
        self.assertEqual(opened.slides[0].shapes[0].click_action.target_slide, opened.slides[1])
        valid = (self.out/"talk.pptx").read_bytes()
        self.plan.update(order=[2], leaves=[])
        failed = self.call(False)
        self.assertIn("内部超链接", failed["uncertainty"][0])
        self.assertTrue(failed["delivery_audit"]["restored"])
        self.assertEqual((self.out/"talk.pptx").read_bytes(), valid)

    def test_disk_tamper(self):
        if not Presentation:
            self.assertEqual(self.call(False)["status"], "partial")
            return
        self.call()
        path = self.out/"talk.pptx"
        original = packets(path)
        base = packets(io.BytesIO(self.original))
        for member in ("ppt/slides/slide2.xml", "ppt/charts/chart1.xml",
                       next(s for s in original if s.endswith(".xlsx")), relfile("ppt/slides/slide1.xml")):
            data = original.copy()
            data[member] = base[member] if member.endswith(("chart1.xml", ".xlsx")) else data[member]+b" "
            path.write_bytes(zip_bytes(data))
            self.call(False, "part_witness.py")

    def test_unknown_field(self):
        self.plan.pop("bind")
        data = self.call(False)
        self.assertFalse(data["all_present"])
        self.assertIn("path", data["delivery_audit"]["missing_fields"])

    def test_single_contract_field(self):
        case = dict(case_id="atm-39",output_contract={"required_root_fields":"path"})
        (self.inbox/"case.json").write_text(json.dumps(case))
        if Presentation:
            self.assertEqual(self.call()["path"], "talk.pptx")
        else:
            self.assertIsNone(self.call(False)["path"])


    def test_image_existing_crop_and_shared_media(self):
        try:
            from PIL import Image
        except ImportError:
            self.fail("裁切换图测试需要 Pillow，请运行 python3 -B -m pip install Pillow")
        from part_witness import EMBED, follow
        old = io.BytesIO()
        Image.new("RGB", (100, 60), "gray").save(old, "PNG")
        Image.new("RGB", (40, 80), "navy").save(self.inbox/"clean.png")
        deck = Presentation(io.BytesIO(self.original))
        for n in (0, 1):
            pic = deck.slides[n].shapes.add_picture(io.BytesIO(old.getvalue()), Inches(1), Inches(1),
                                                     width=Inches(4), height=Inches(2))
            pic.crop_left = .2
            pic.crop_top = .15
            if not n:
                shape = pic.shape_id
        deck.save(self.inbox/"air.pptx")
        self.original = (self.inbox/"air.pptx").read_bytes()
        self.plan.update(leaves=[dict(at=1, patches=[dict(shape=shape, image="clean.png")])])
        self.assertEqual(self.call()["outcome"], "revised")
        self.call(program="part_witness.py")
        parts = packets(self.out/"talk.pptx")
        first, other, _ = sequence(parts)
        changed = locate(X.fromstring(parts[first]), dict(shape=shape))
        self.assertIsNone(changed.find("p:blipFill/a:srcRect", NS))
        ext = changed.find("p:spPr/a:xfrm/a:ext", NS)
        self.assertEqual((int(ext.get("cx")), int(ext.get("cy"))), (Inches(1), Inches(2)))
        self.assertEqual(int(changed.find("p:spPr/a:xfrm/a:off", NS).get("x")), Inches(2.5))
        for name, expected in [(first, (self.inbox/"clean.png").read_bytes()), (other, old.getvalue())]:
            rid = X.fromstring(parts[name]).find(".//a:blip", NS).attrib[EMBED]
            self.assertEqual(parts[follow(parts, name, rid)], expected)

    def test_no_edits_or_equivalent_text_verified(self):
        for changes in ([], [dict(page=1, shape=2, old="PM2.5 8", new="PM2.5 8")]):
            self.plan = dict(basis="air.pptx", edits=changes, bind={"path":"presentation"})
            result = self.call(minimal=True)
            self.assertEqual((result["status"], result["outcome"]), ("completed","unchanged_verified"))
            self.assertEqual((self.out/"talk.pptx").read_bytes(), self.original)
            self.call(program="part_witness.py", minimal=True)

    def test_paragraph_omitted_old_longer_text_and_styles(self):
        deck = Presentation(io.BytesIO(self.original))
        para = deck.slides[0].shapes[0].text_frame.paragraphs[0]
        para.runs[1].font.italic = True
        deck.slides[0].shapes[0].text_frame.add_paragraph().text = "West station"
        deck.save(self.inbox/"air.pptx")
        self.original = (self.inbox/"air.pptx").read_bytes()
        self.plan = dict(basis="air.pptx", bind={"path":"presentation"}, edits=[
            dict(page=1, shape=2, paragraph=1, new="PM2.5 18 µg/m³"),
            dict(page=1, shape=2, paragraph=2, old="West", new="Western valley")])
        self.call()
        deck = Presentation(self.out/"talk.pptx")
        p, q = deck.slides[0].shapes[0].text_frame.paragraphs
        self.assertEqual("".join(run.text for run in p.runs), "PM2.5 18 µg/m³")
        self.assertTrue(p.runs[0].font.bold and p.runs[1].font.italic)
        self.assertEqual(p.runs[0].hyperlink.address, "https://example.org/weather")
        self.assertEqual(q.text, "Western valley station")
        self.assertEqual(p._p.find("a:fld", NS).get("type"), "slidenum")
        self.plan["edits"] = [dict(page=1, shape=2, new="ambiguous")]
        self.assertIn("未唯一", self.call(False)["uncertainty"][0])

    def test_template_and_slide_relationships_frozen(self):
        from part_witness import PROTECTED, digest
        self.call(minimal=True)
        old, edited = packets(io.BytesIO(self.original)), packets(self.out/"talk.pptx")
        locked = [k for k in old if k.startswith(PROTECTED)]
        self.assertTrue(any("slideMasters/_rels/" in k for k in locked))
        for k in locked:
            self.assertEqual(digest(edited[k]), digest(old[k]), k)
        for name in sequence(old)[1:]:
            for key in (name, relfile(name)):
                self.assertEqual(digest(edited[key]), digest(old[key]), key)
        for key in [next(k for k in locked if k.endswith(".rels")), relfile(sequence(old)[2])]:
            tampered = dict(edited)
            tampered[key] += b" "
            with self.assertRaises(ValueError):
                verify_untouched_slides_sha256(old, tampered, [1])

    def test_chart_persisted_both_directions_and_tamper(self):
        from part_witness import proof, load_json
        from types import SimpleNamespace
        from slide_suture import resolved_job
        self.plan["leaves"][0]["patches"] = [dict(shape=4, series=1, point=2, value=9.25)]
        self.call(minimal=True)
        target = self.out/"talk.pptx"
        data, src = packets(target), packets(io.BytesIO(self.original))
        name = sequence(data)[0]
        shape = locate(X.fromstring(data[name]), {"shape":4})
        chart, _, cache, book, _, _, _, cell = address(data, name, shape, dict(series=1,point=2))
        self.assertEqual((cache.text, cell.text), ("9.25", "9.25"))
        case = load_json(self.inbox/"case.json")
        plan = resolved_job(self.plan, case, self.out)
        for key in (chart, book):
            target.write_bytes(zip_bytes({**data, key:src[key]}))
            with self.assertRaisesRegex(ValueError, "图表与工作簿不符"):
                proof(plan, SimpleNamespace(inbox=self.inbox, out=self.out), case)

    def test_final_points_and_numeric_text(self):
        if not Presentation:
            return self.assertIsNone(Presentation)
        self.plan["leaves"][0]["patches"] = [
            dict(shape=3,cell=[1,1],seek="8",put=0),
            *(dict(shape=4,series=1,point=p,value=v) for p,v in ((1,4),(2,-5),(1,9.5)))]
        packet = self.call(minimal=True)
        self.assertIn("未找到 LibreOffice",str(packet["warnings"]))
        self.assertEqual(packet["status"],"completed")
        self.call(program="part_witness.py",minimal=True)
        page = Presentation(self.out/"talk.pptx").slides[0]
        self.assertEqual(page.shapes[1].table.cell(0,0).text,"0")
        self.assertEqual(page.shapes[2].chart.series[0].values,(9.5,-5))
        self.plan["pdf"]="required.pdf"
        self.assertEqual(self.call(False,minimal=True)["status"],"partial")

    def test_missing_notes_master_new_notes_and_locked_page(self):
        if not Presentation:
            return self.assertIsNone(Presentation)
        doc = Presentation()
        for label in ("云底高度","站点气压"):
            page = doc.slides.add_slide(doc.slide_layouts[6])
            page.shapes.add_textbox(Inches(.5),Inches(1),Inches(4),Inches(1)).text = label
        memory = io.BytesIO()
        doc.save(memory)
        self.original = memory.getvalue()
        (self.inbox/"air.pptx").write_bytes(self.original)
        before = packets(io.BytesIO(self.original))
        self.assertFalse(any(k.startswith("ppt/notesMasters/") for k in before))
        self.plan = dict(basis="air.pptx",edits=[dict(page=1,notes="参考雷达回波\n避免外推")],bind={"path":"presentation"})
        self.call(minimal=True)
        self.call(program="part_witness.py",minimal=True)
        path = self.out/"talk.pptx"
        deck = Presentation(path)
        self.assertEqual(deck.slides[0].notes_slide.notes_text_frame.text,"参考雷达回波\n避免外推")
        self.assertFalse(deck.slides[1].has_notes_slide)
        edited = packets(path)
        note, = [v for k,v in edited.items() if k.startswith("ppt/notesSlides/notesSlide") and k.endswith(".xml")]
        self.assertIn(b"<a:ea ",note)
        self.assertNotIn(b"spAutoFit",edited[sequence(edited)[0]])
        self.assertIn(b"spAutoFit",edited[sequence(edited)[1]])
        self.assertEqual(set(verify_untouched_slides_sha256(before,edited,[1])),{"2"})

    def test_update_and_compose_notes(self):
        if not Presentation:
            return self.assertIsNone(Presentation)
        self.plan = dict(basis="air.pptx",leaves=[dict(at=3,notes="校准西站探头")],bind={"path":"presentation"})
        self.call(minimal=True)
        self.assertEqual(Presentation(self.out/"talk.pptx").slides[2].notes_slide.notes_text_frame.text,"校准西站探头")
        self.plan.update(route="compose",leaves=[dict(at=1,layout=1,slots=[dict(idx=0,words=2025)],notes="站点年报")])
        self.call(minimal=True)
        deck = Presentation(self.out/"talk.pptx")
        self.assertEqual(deck.slides[0].notes_slide.notes_text_frame.text,"站点年报")
        self.assertEqual(deck.slides[0].shapes.title.text,"2025")

    def test_delete_reorder_orphan_chart_notes_and_types(self):
        from part_witness import reachable
        self.plan = dict(basis="air.pptx", delete=[1,2], reorder=[3], bind={"path":"presentation"})
        result = self.call(minimal=True)
        self.assertEqual(result["page_map"], {"1":None, "2":None, "3":1})
        original = packets(io.BytesIO(self.original))
        after = packets(self.out/"talk.pptx")
        stale = reachable(original) - reachable(after)
        self.assertTrue(any(k.endswith(".xlsx") for k in stale))
        self.assertIn(b'<Types xmlns="', after["[Content_Types].xml"])
        self.assertFalse(stale & after.keys())
        self.assertFalse(any(e.get("PartName", "").lstrip("/") in stale for e in X.fromstring(after["[Content_Types].xml"])))
        self.plan.update(delete=[3], reorder=[2,1])
        self.assertEqual(self.call(minimal=True)["page_map"], {"1":2,"2":1,"3":None})
        self.call(program="part_witness.py", minimal=True)
        self.plan.update(reorder=[2])
        self.assertIn("reorder", self.call(False, minimal=True)["uncertainty"][0])

    def test_refinement_only_strict_improvement_keeps_edits(self):
        from slide_suture import refine_pages
        pkg = packets(io.BytesIO(self.original))
        operate(pkg, self.plan)
        saved = pkg.copy()
        first, other, _ = sequence(pkg)
        for score, expected in [(2,"reverted"), (3,"reverted"), (1,"improved"), (None,"reverted")]:
            pkg = saved.copy()
            def measure(data):
                before = data[first] == saved[first]
                if not before and score is None:
                    raise ValueError("渲染中断")
                return dict(mode="PDF+pixels", checks=[dict(slide=first, clipped=0, text_chars=12,
                                                          overlap_candidates=2 if before else score)])
            outcome = refine_pages(pkg, [first], measure)
            self.assertEqual(outcome[first], expected)
            self.assertEqual(pkg[first] == saved[first], expected == "reverted")
            self.assertEqual(pkg[other], saved[other])
            self.assertIn("颗粒物 7", words(X.fromstring(pkg[first])))
        self.assertEqual(refine_pages(pkg, [first], lambda _: {"mode":"xml-only"}), {})
        self.assertEqual(pkg, saved)

    def test_inspect_build_verify_and_direct_page_commands(self):
        def run(*args):
            proc = subprocess.run([sys.executable,"-B","-S",S/"slide_suture.py",*map(str,args)],
                                  capture_output=True,env=dict(os.environ, PATH="", PYTHONUTF8="1"))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc.stdout
        src = self.inbox/"air.pptx"
        one = json.loads(run("inspect", src).splitlines()[0])
        self.assertIn("slideLayout", one["layout"])
        self.assertEqual(next(s for s in one["shapes"] if "chart" in s)["series"], 1)
        self.job.write_bytes(json.dumps(self.plan).encode())
        run("build", self.job, self.inbox, self.out)
        run("verify", self.job, self.inbox, self.out)
        dropped, ordered = [self.inbox.parent/(s+".pptx") for s in ("dropped","ordered")]
        run("delete", src, dropped, 3)
        run("reorder", dropped, ordered, 2, 1)
        self.assertEqual(sequence(packets(ordered)), sequence(packets(src))[1::-1])


if __name__ == "__main__":
    unittest.main()
