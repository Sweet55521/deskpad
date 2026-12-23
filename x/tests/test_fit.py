import sys; sys.dont_write_bytecode = True
import hashlib, io, json, os, re, subprocess, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import layout_compass as lc
import frame_bailiff as fb
try:
    from pptx import Presentation
    from pptx.util import Inches
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.oxml import parse_xml
    from pptx.oxml.ns import nsdecls
    from PIL import Image
except ImportError:
    Presentation = None


def rewrite(source, target, mapper):
    with ZipFile(io.BytesIO(source.read_bytes())) as z, ZipFile(target, "w", ZIP_DEFLATED) as out:
        for n in z.namelist():
            out.writestr(n, mapper(n, z.read(n)))


class WeatherFit(unittest.TestCase):
    def setUp(self):
        store = tempfile.TemporaryDirectory()
        self.addCleanup(store.cleanup)
        self.root = Path(store.name)
        self.inp = self.root/"input"
        self.inp.mkdir()
        self.work, self.out = self.root/"work", self.root/"out"
        self.skin = self.inp/"night.pptx"
        self.old = self.inp/"stations.pptx"
        self.case = self.inp/"case.json"
        self.case.write_text(json.dumps({"case_id":"MIST-321", "output_contract":{"required":["product","surfaces"]}}))
        (self.inp/"task.md").write_bytes("迁移旧稿，保留站号。".encode())
        self.plan = self.root/"fit.json"
        self.plan.write_text(json.dumps({"canvas":self.skin.name, "prior":self.old.name}))
        self.done = self.out/"fitted.pptx"

    def make(self):
        d = Presentation()
        page = d.slides.add_slide(d.slide_layouts[1])
        bar = page.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, d.slide_width, Inches(.6))
        d.slide_master.shapes._spTree.append(bar._element)
        bg = d.slide_master._element.xpath("./p:cSld/p:bg")[0]
        bg.getparent().replace(bg, parse_xml(f'<p:bg {nsdecls("a","p")}><p:bgPr><a:solidFill><a:srgbClr val="101C2D"/></a:solidFill></p:bgPr></p:bg>'))
        d.save(self.skin)
        rewrite(self.skin, self.skin, lambda n,b: re.sub(rb'<a:(normAutofit|spAutoFit)[^>]*/>', b'<a:noAutofit/>',b)
                if n.endswith(".xml") else b)
        p = Presentation()
        page = p.slides.add_slide(p.slide_layouts[1])
        page.shapes.title.text = "Station 007  PM2.5"
        tb = page.shapes.add_table(1,1,Inches(1),Inches(3),Inches(3),Inches(1)).table
        c = tb.cell(0,0)
        c.fill.background()
        c.text = "23.70 ug/m3"
        pic = io.BytesIO()
        Image.new("RGB",(160,80),"green").save(pic,format="PNG")
        page.shapes.add_picture(pic, Inches(6), Inches(3), Inches(2), Inches(2))
        page.notes_slide.notes_text_frame.text = "Ozone 298 K"
        p.save(self.old)

    def fit(self):
        with patch.object(fb.shutil, "which", return_value=None):
            code = lc.execute(self.plan, self.inp, self.work, self.out)
        report = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual(code, 2)
        self.assertEqual(report["status"], "partial")
        self.assertTrue(self.done.exists(), report)
        return report

    def test_checkpoint_on_missing_deck(self):
        self.assertEqual(lc.execute(self.plan,self.inp,self.work,self.out),2)
        state = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual(state["case_id"],"MIST-321")
        self.assertIn("product",state)
        self.assertIn("surfaces",state)
        self.assertTrue(state["uncertainty"])

    def test_original_contract_names(self):
        contract = {"required_root_fields":[{"name":"deck_path"}], "required_keys":"station_map",
                    "required_root_keys":["product"], "required_fields":["surfaces"]}
        self.case.write_text(json.dumps({"case_id":"MIST-321","output_contract":contract}))
        self.plan.write_text(json.dumps({"canvas":self.skin.name, "prior":self.old.name,
                                       "bind":{"deck_path":"product","station_map":"surfaces"}}))
        if Presentation:
            self.make()
            r = self.fit()
            self.assertEqual(r["deck_path"],"fitted.pptx")
            self.assertEqual(r["station_map"],r["surfaces"])
        else:
            self.assertEqual(lc.execute(self.plan,self.inp,self.work,self.out),2)
            r = json.loads((self.out/"result.json").read_bytes())
            self.assertIn("deck_path",r)
            self.assertIn("station_map",r)

    def test_threshold_and_input_guard(self):
        self.assertGreater(fb.ratio("FFFFFF", "001532"), 4.5)
        self.assertLess(fb.ratio("444444", "333333"), 4.5)
        with self.assertRaises(ValueError):
            lc.resolve_in(self.inp,"../sink.pptx")

    def test_transfer_and_dark_table(self):
        if not Presentation:
            self.assertIsNone(lc.Presentation)
            return
        self.make()
        old = Presentation(self.old)
        ozone = old.slides.add_slide(old.slide_layouts[1])
        ozone.shapes.title.text = "Ozone flux"
        data = CategoryChartData()
        data.categories = ["007", "013"]
        data.add_series("O3", [-4.2, 6.7])
        chart = ozone.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(2),
                                       Inches(5), Inches(3), data).chart
        chart.value_axis.has_title = True
        chart.value_axis.axis_title.text_frame.text = "nmol/m2/s"
        old.save(self.old)
        report = self.fit()
        self.assertEqual(fb.inspect_file(self.skin,self.done,"MIST-321",self.old),[])
        self.assertEqual(fb.sealed(self.skin),fb.sealed(self.done))
        self.assertEqual(fb.forbidden(self.done),[])
        self.assertIn("未检查渲染",str(report))
        page = Presentation(self.done).slides[0]
        self.assertEqual(len(page.shapes),3)
        for s in page.shapes:
            self.assertGreater(s.top, Inches(.6))
            if s.has_table:
                self.assertEqual(str(s.table.cell(0,0).text_frame.paragraphs[0].runs[0].font.color.rgb),"FFFFFF")
            if s._element.tag.endswith("}pic"):
                self.assertAlmostEqual(s.width/s.height, 2, places=4)
        self.assertIn("298",fb.words(page.notes_slide))
        slide = Presentation(self.done).slides[1]
        migrated = next(s.chart for s in slide.shapes if s.has_chart)
        self.assertEqual(list(migrated.series[0].values),[-4.2,6.7])
        self.assertEqual(str(migrated.value_axis.tick_labels.font.color.rgb),"FFFFFF")
        rewrite(self.done,self.done,lambda k,v:v+b" " if k.endswith(".xlsx") else v)
        self.assertIn("内嵌工作簿",str(fb.inspect_file(self.skin,self.done,"MIST-321",self.old)))

    def test_template_relationship_bytes_after_migration(self):
        master = "ppt/slideMasters/_rels/slideMaster1.xml.rels"
        theme = "ppt/theme/_rels/theme1.xml.rels"
        blank = b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>\n'
        if not Presentation:
            with ZipFile(self.skin,"w") as z:
                z.writestr(master,blank)
            self.assertEqual(fb.sealed(self.skin)[master],hashlib.sha256(blank).hexdigest())
            return
        self.make()
        rewrite(self.skin,self.skin,lambda n,b:b+b"\n  " if n.endswith(".xml.rels") else b)
        with ZipFile(self.skin,"a") as z:
            z.writestr(theme,blank)
        self.fit()
        with ZipFile(self.skin) as before, ZipFile(self.done) as after:
            expected = {n:hashlib.sha256(before.read(n)).hexdigest() for n in before.namelist()
                        if n.startswith(fb.LOCK) and n.endswith(".xml.rels")}
            self.assertIn(master,expected)
            self.assertIn(theme,expected)
            self.assertEqual({n:hashlib.sha256(after.read(n)).hexdigest() for n in expected},expected)
        self.assertEqual(fb.sealed(self.done)[master],expected[master])
        rewrite(self.done,self.done,lambda n,b:b+b" " if n==master else b)
        self.assertIn("字节变化",str(fb.inspect_file(self.skin,self.done,"MIST-321",self.old)))

    def test_detect_changes_even_if_xml_is_valid(self):
        if not Presentation:
            self.assertIsNone(lc.Presentation)
            return
        self.make()
        self.fit()
        def alter(n,b):
            if n == "ppt/slides/slide1.xml":
                return b.replace(b"23.70", b"23.71").replace(b"Station",b"MIST-321").replace(b"FFFFFF",b"101C2D")
            return b+b" " if n == "ppt/theme/theme1.xml" else b
        rewrite(self.done,self.done,alter)
        faults = str(fb.inspect_file(self.skin,self.done,"MIST-321",self.old))
        for term in ("字节变化", "数字缺失", "泄漏", "对比不足"):
            self.assertIn(term,faults)

    def test_locked_autofit_is_a_conflict(self):
        if not Presentation:
            self.assertIsNone(lc.Presentation)
            return
        self.make()
        rewrite(self.skin,self.skin,lambda n,b: b.replace(b"noAutofit",b"normAutofit") if "slideMasters/" in n else b)
        self.assertIn("Autofit",str(self.fit()))
        self.assertEqual(fb.sealed(self.skin),fb.sealed(self.done))

    def test_new_deck_uses_template(self):
        if not Presentation:
            self.assertIsNone(lc.Presentation)
            return
        self.make()
        self.plan.write_text(json.dumps({"canvas":self.skin.name,"sheets":[{"heading":"气溶胶厚度", "text":"AOD 0.24"}]}))
        report = self.fit()
        self.assertEqual(fb.inspect_file(self.skin,self.done,"MIST-321"),[], report)
        self.assertIn("AOD 0.24",fb.words(Presentation(self.done).slides[0]))
        with ZipFile(self.done) as z:
            self.assertIn(b"<a:ea ",z.read("ppt/slides/slide1.xml"))

    def test_placements_keep_outside_corner_free(self):
        safe = (0,125,1600,775)
        scale,x,y = lc.placement(1600,900,1600,900,[(30,30,900,500)],[(1400,0,200,125)],safe)
        self.assertEqual((scale,x,y),(1,0,0))
        for old,new in [((1200,900),(1600,900)),((1600,900),(1200,900))]:
            ratio,dx,dy = lc.placement(*old,*new,[(0,0,*old)],[],(0,0,*new))
            self.assertAlmostEqual(ratio,min(new[0]/old[0],new[1]/old[1]))
            self.assertAlmostEqual(2*dx+ratio*old[0],new[0])
            self.assertAlmostEqual(2*dy+ratio*old[1],new[1])

    def test_light_card_over_night_master(self):
        if not Presentation:
            self.assertGreater(fb.ratio("000000","FFFFFF"),4.5)
            return
        self.make()
        src = Presentation(self.old)
        page = src.slides[0]
        card = page.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(.9), Inches(2.8), Inches(3.2), Inches(1.4))
        card.fill.solid()
        card.fill.fore_color.rgb = RGBColor.from_string("FFFFFF")
        table = next(o for o in page.shapes if o.has_table)
        page.shapes._spTree.append(table._element)
        src.save(self.old)
        report = self.fit()
        self.assertIn("未检查渲染",str(report))
        page = Presentation(self.done).slides[0]
        table = next(o.table for o in page.shapes if o.has_table)
        self.assertEqual(str(table.cell(0,0).text_frame.paragraphs[0].runs[0].font.color.rgb),"000000")
        self.assertEqual(fb.inspect_file(self.skin,self.done,"MIST-321",self.old),[])

    def test_utf16_and_stdlib_archive_report(self):
        if Presentation:
            self.make()
        else:
            for path in (self.skin,self.old):
                with ZipFile(path,"w") as z:
                    z.writestr("ppt/presentation.xml",'<presentation><sldSz cx="1600" cy="900"/></presentation>')
                    z.writestr("ppt/slides/slide1.xml","<sld><p><t>Station 007</t></p></sld>")
        self.case.write_text(json.dumps({"case_id":"MIST-321","output_contract":{"required_root_fields":
            ["all_present","product","surfaces"],"required_files":[{"path":"fitted.pptx"}]}}),encoding="utf-16")
        self.plan.write_text(self.plan.read_text(),encoding="utf-16")
        with patch.object(lc,"Presentation",None):
            self.assertEqual(lc.execute(self.plan,self.inp,self.work,self.out),2)
        report = json.loads((self.out/"result.json").read_bytes())
        self.assertIn("007",report["surfaces"][0]["values"])
        self.assertFalse(report["all_present"])
        self.assertEqual((self.work/"original.pptx").read_bytes(),self.old.read_bytes())
        self.assertFalse(self.done.exists())

    def test_changed_template_rolls_back_bytes(self):
        if not Presentation:
            self.assertIsNone(lc.Presentation)
            return
        self.make()
        variant = self.inp/"night-conflict.pptx"
        rewrite(self.skin,variant,lambda n,b:b.replace(b"noAutofit",b"normAutofit") if "slideMasters/" in n else b)
        self.case.write_text(json.dumps({"case_id":"MIST-321","output_contract":{"required":["all_present","product"],
            "required_files":["fitted.pptx"]}}),encoding="utf-16")
        with patch.object(fb,"physical",return_value=[]):
            self.assertEqual(lc.execute(self.plan,self.inp,self.work,self.out),0)
        original = self.done.read_bytes()
        self.plan.write_text(json.dumps({"canvas":variant.name,"prior":self.old.name}))
        self.assertEqual(lc.execute(self.plan,self.inp,self.work,self.out),2)
        self.assertEqual(self.done.read_bytes(),original)
        report = json.loads((self.out/"result.json").read_bytes())
        self.assertTrue(report["delivery_audit"]["restored"])

    def test_preserve_ratio_across_actual_canvas_change(self):
        if not Presentation:
            self.assertIsNone(lc.Presentation)
            return
        self.make()
        for wide in (True,False):
            with self.subTest(wide=wide):
                doc = Presentation(self.skin)
                doc.slide_width = Inches(40/3 if wide else 10)
                doc.save(self.skin)
                src = Presentation(self.old)
                src.slide_width = Inches(10 if wide else 40/3)
                src.save(self.old)
                result = self.fit()
                self.assertIn("未检查渲染",str(result))
                deck = Presentation(self.done)
                self.assertEqual(deck.slide_width, doc.slide_width)
                table = next(o for o in deck.slides[0].shapes if o.has_table)
                self.assertAlmostEqual(table.width/table.height,3,places=4)
                self.assertEqual(fb.inspect_file(self.skin,self.done,"MIST-321",self.old),[])

    def test_auto_role_decision_and_missing_sources(self):
        case = {"case_id":"MIST-321","output_contract":{"required_files":["presentation.pptx"]}}
        with self.assertRaisesRegex(ValueError,"PPTX"):
            lc.infer_plan(case,"迁移至新模板",self.inp)
        if not Presentation:
            return
        self.make()
        with self.assertRaisesRegex(ValueError,"无法区分"):
            lc.infer_plan(case,"按目标视觉风格迁移",self.inp)
        job = lc.infer_plan(case,"模板为 night.pptx，原稿为 stations.pptx。",self.inp)
        self.assertEqual((job["canvas"],job["prior"]),(self.skin.name,self.old.name))
        self.assertEqual(job["product"],"presentation.pptx")
        self.skin.unlink()
        with self.assertRaisesRegex(ValueError,"缺少目标模板"):
            lc.infer_plan(case,"请迁移至指定模板",self.inp)

    def test_plan_obeys_contract_instead_of_previous_product_name(self):
        if not Presentation:
            self.assertIsNone(lc.Presentation)
            return
        self.make()
        case = {"case_id":"MIST-321","output_contract":{"required_fields":["product","surfaces"],
                "required_files":["presentation.pptx"],"allowed_files":["result.json","presentation.pptx"]}}
        self.case.write_text(json.dumps(case))
        spec = json.loads(self.plan.read_bytes())
        spec["product"]="draft.pptx"
        self.plan.write_text(json.dumps(spec))
        with patch.object(fb,"physical",return_value=[]):
            self.assertEqual(lc.execute(self.plan,self.inp,self.work,self.out),0)
        report = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual(report["product"],"presentation.pptx")
        self.assertTrue(report["all_present"])
        self.assertEqual({k.name for k in self.out.iterdir()},{"presentation.pptx","result.json"})
        run = subprocess.run([sys.executable,"-B",fb.__file__,self.skin,self.out,self.case,self.old],capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)

    def test_auto_cli_discovers_nested_input(self):
        if not Presentation:
            self.assertIsNone(lc.Presentation)
            return
        self.make()
        inner = self.inp/"decks"
        inner.mkdir()
        self.skin.rename(inner/"target-template.pptx")
        self.old.rename(inner/"starting-deck.pptx")
        case = {"case_id":"MIST-321","output_contract":{"required_fields":["deck_path"],
                "required_files":["presentation.pptx"],"allowed_files":["result.json","presentation.pptx"]}}
        self.case.write_text(json.dumps(case),encoding="utf-16")
        run = subprocess.run([sys.executable,"-B","-X","utf8",lc.__file__,"--auto","--input",self.inp,
                              "--work",self.work,"--output",self.out],capture_output=True,env=dict(os.environ,PATH=""))
        self.assertIn(run.returncode,(0,2),run.stderr)
        self.assertTrue((self.out/"result.json").is_file(),run.stderr)
        report = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual(report.get("deck_path"),"presentation.pptx",report)
        self.assertTrue((self.out/"presentation.pptx").is_file())
        self.assertFalse((self.out/"fitted.pptx").exists())
        self.assertEqual(fb.inspect_file(inner/"target-template.pptx",self.out/"presentation.pptx",
                                         case["case_id"],inner/"starting-deck.pptx"),[])


if __name__ == "__main__":
    unittest.main()
