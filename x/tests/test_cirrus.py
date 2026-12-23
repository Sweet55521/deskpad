import sys; sys.dont_write_bytecode = True
import io, json, os, shutil, subprocess, tempfile, unittest
from pathlib import Path
from xml.etree import ElementTree as X

S = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0, str(S))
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
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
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


if __name__ == "__main__":
    unittest.main()
