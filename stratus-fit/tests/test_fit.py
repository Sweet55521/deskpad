import sys; sys.dont_write_bytecode = True
import hashlib, io, json, os, re, subprocess, unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from contextlib import ExitStack
from flight_io import air_space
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
        scratch = ExitStack()
        self.addCleanup(scratch.close)
        self.root = scratch.enter_context(air_space())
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

    def fit(self, valid=True):
        with patch.object(fb.shutil, "which", return_value=None):
            code = lc.execute(self.plan, self.inp, self.work, self.out)
        report = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual(code, 0 if valid else 2,report.get("uncertainty"))
        self.assertEqual(report["status"], "completed" if valid else "partial")
        if valid:
            self.assertIn("未检查渲染",str(report["warnings"]))
        self.assertTrue(self.done.exists(), report)
        return report

    def test_2d_offsets_do_not_shrink_or_move_disjoint_content(self):
        objects = [[(10,12,450,300)],[(830,10,150,80)],[(840,20,110,50)],[(20,480,960,60)]]
        zones = [(900,0,100,50),(0,550,150,50)]
        scale,x,y,delta = lc.distribute(objects,zones,1000,600,1000,600,(0,50,1000,500))
        self.assertEqual((scale,x,y),(1,0,0))
        self.assertEqual(delta[0],(0,0))
        self.assertEqual(delta[3],(0,0))
        self.assertNotEqual(delta[1],(0,0))
        self.assertEqual(delta[1],delta[2])
        for items,(dx,dy) in zip(objects,delta):
            for a,b,w,h in items:
                self.assertFalse(any(fb.crosses((a+dx,b+dy,w,h),zone) for zone in zones))

    def test_placeholder_partial_inheritance_ghost_and_field(self):
        if not Presentation:
            self.assertIsNone(lc.Presentation)
            return
        self.make()
        src = Presentation()
        page = src.slides.add_slide(src.slide_layouts[1])
        title = page.shapes.title
        title.text = "Station 007"
        width,height = title.width,title.height
        title.left = Inches(.7)
        title.top = Inches(.9)
        for ext in title._element.xpath("./p:spPr/a:xfrm/a:ext"):
            ext.getparent().remove(ext)
        self.assertEqual(fb.bounds(title),(Inches(.7),Inches(.9),width,height))
        ghost = page.placeholders[1]
        ghost.text = "单击此处添加正文"
        self.assertTrue(fb.vacant(ghost))
        num = page.shapes.add_textbox(Inches(8),Inches(6),Inches(1),Inches(.6))
        num._element.xpath("./p:nvSpPr/p:nvPr")[0].append(
            parse_xml(f'<p:ph {nsdecls("p")} type="sldNum" idx="12"/>'))
        num._element.xpath("./p:txBody/a:p")[0].append(parse_xml(
            f'<a:fld {nsdecls("a")} id="{{23BA6C19-0177-11EF-BF53-00155D561234}}" type="slidenum"><a:t>1</a:t></a:fld>'))
        src.save(self.old)
        report = self.fit()
        migrated = Presentation(self.done).slides[0]
        self.assertNotIn("单击",fb.words(migrated))
        self.assertEqual(report["surfaces"][0]["removed_empty"],1)
        self.assertTrue(migrated._element.xpath(".//a:fld[@type='slidenum']"))
        self.assertEqual(migrated.shapes.title.width,width)

    def test_group_world_coordinates_and_cell_level_contrast(self):
        if not Presentation:
            self.assertIsNone(lc.Presentation)
            return
        self.make()
        src = Presentation()
        page = src.slides.add_slide(src.slide_layouts[6])
        group = page.shapes.add_group_shape()
        for i,color in enumerate(("FFFFFF","111111")):
            item = group.shapes.add_shape(MSO_SHAPE.RECTANGLE,Inches(2*i),Inches(.5),Inches(2),Inches(1.6))
            item.fill.solid()
            item.fill.fore_color.rgb = RGBColor.from_string(color)
        group.left,group.top,group.width = Inches(2),Inches(2),Inches(6)
        table = page.shapes.add_table(1,2,Inches(2.1),Inches(2.1),Inches(5.8),Inches(.8)).table
        for c in table.iter_cells():
            c.fill.background()
            c.text = "PM 12"
        src.save(self.old)
        self.fit()
        slide = Presentation(self.done).slides[0]
        table = next(o.table for o in slide.shapes if o.has_table)
        self.assertEqual([str(c.text_frame.paragraphs[0].runs[0].font.color.rgb) for c in table.iter_cells()],
                         ["000000","FFFFFF"])
        self.assertEqual(fb.inspect_file(self.skin,self.done,"MIST-321",self.old),[])

    def test_clean_fonts_and_bounded_render_trials_restore_bytes(self):
        if not Presentation:
            self.assertIsNone(lc.Presentation)
            return
        self.make()
        src = Presentation(self.old)
        src.slide_width = Inches(40/3)
        title = src.slides[0].shapes.title
        title.text_frame.paragraphs[0].runs[0].font.size = lc.Pt(26)
        src.save(self.old)
        with patch.object(fb,"physical",return_value=[]) as render:
            self.assertEqual(lc.execute(self.plan,self.inp,self.work,self.out),0)
            render.assert_called_once()
        baseline = self.done.read_bytes()
        self.assertEqual(Presentation(self.done).slides[0].shapes.title.text_frame.paragraphs[0].runs[0].font.size,lc.Pt(26))
        issue = [f"第1页 {title.name} 溢框或文字未渲染"]
        for candidate in (issue,issue+["第1页 PDF 文本越界"],ValueError("试渲染中断")):
            with patch.object(fb,"physical",side_effect=[candidate]*4) as render:
                faults,reason = lc.refine(self.done,self.work,self.skin,self.old,"MIST-321",issue)
                self.assertEqual(render.call_count,4 if candidate==issue else 1)
                self.assertEqual(self.done.read_bytes(),baseline)
                self.assertIn("原字节",reason)
                self.assertEqual(faults[0],issue[0])
        with patch.object(fb,"physical",return_value=[]) as render:
            faults,reason = lc.refine(self.done,self.work,self.skin,self.old,"MIST-321",issue)
            render.assert_called_once()
        self.assertFalse(faults)
        self.assertIn("第 1 步",reason)
        self.assertNotEqual(self.done.read_bytes(),baseline)
        self.assertAlmostEqual(Presentation(self.done).slides[0].shapes.title.text_frame.paragraphs[0].runs[0].font.size.pt,25,2)
        self.assertEqual(fb.sealed(self.done),fb.sealed(self.skin))

    def test_evidence_bundle_and_allowlist_diversion(self):
        if not Presentation:
            self.assertIsNone(lc.Presentation)
            return
        self.make()
        with patch.object(fb,"physical",return_value=[]):
            self.assertEqual(lc.execute(self.plan,self.inp,self.work,self.out),0)
        expected = {"fitted.pptx","stratus_profile.json","windward_review.md","cloud_layers.csv","reproduce.py","evidence_map.json","speaker_notes.md","result.json"}
        self.assertEqual({f.name for f in self.out.iterdir()},expected)
        audit = json.loads((self.out/"stratus_profile.json").read_bytes())
        self.assertEqual(audit["template_parts"],fb.sealed(self.skin))
        self.assertEqual(audit["deck_sha256"],hashlib.sha256(self.done.read_bytes()).hexdigest())
        self.assertGreaterEqual(audit["pages"][0]["min_contrast"],4.5)
        report = (self.out/"windward_review.md").read_text("utf-8")
        self.assertIn("|页码|",report)
        self.assertNotRegex(report,r"[\[\{]['""]")
        self.case.write_text(json.dumps({"case_id":"MIST-321","output_contract":{
            "allowed_files":["final.pptx"],"required_files":["final.pptx"]}}))
        restricted = self.root/"public"
        with patch.object(fb,"physical",return_value=[]):
            self.assertEqual(lc.execute(self.plan,self.inp,self.work,restricted),0)
        self.assertEqual([p.name for p in restricted.iterdir()],["final.pptx"])
        self.assertTrue(all((self.work/f).is_file() for f in expected-{"fitted.pptx"}))

    def sounding(self):
        import sounding_atlas as atlas
        self.make()
        engine = atlas.pdf_engine()
        article = self.inp/"returns.pdf"
        text = "Fig. 1 Ozone was 23.70 ppb at West and 17.40 ppb at East. Air moved east."
        with engine.open() as doc:
            page = doc.new_page(width=640,height=570)
            page.insert_text((20,40),text,fontsize=12)
            page.draw_line((50,250),(320,120),width=3,color=(.1,.5,.7))
            page.draw_rect((60,210,140,230),fill=(0,.3,.4))
            doc.save(article)
        self.assertEqual(atlas.pages(article),[text])
        def row(kind,headline,cells,**extra):
            return dict(airframe=kind,heading=headline,thermals=cells,pressure_level=1,core_sample=text,**extra)
        spec = dict(canvas=self.skin.name,sounding=article.name,radiosonde=[
            row("cloudbase","Ozone at two stations",["Air movement"]),
            row("isopleth","West ozone",["23.70 ppb"],wind_note="The East station had 17.40 ppb."),
            row("front_pair","West was higher",["West 23.70 ppb","East 17.40 ppb"]),
            row("front_triad","Locations and direction",["West","East","Eastward"]),
            row("jet_stream","Transport path",["West","East"]),
            row("radar_echo","Fig. 1",["Air moved east."],beam_window=[30,100,350,290]),
            row("soundings","Ozone comparison",[],isobars=[["Site","Ozone"],["West","23.70 ppb"],
                    ["East","17.40 ppb"]],sea_level=2,ridge=1)])
        self.plan.write_text(json.dumps(spec))
        return spec

    def test_paper_sounding_all_native_surfaces_crop_and_notes(self):
        if not Presentation:
            return self.assertIsNone(lc.Presentation)
        import sounding_atlas as atlas
        spec = self.sounding()
        with patch.object(fb,"physical",return_value=[]):
            rc = lc.execute(self.plan,self.inp,self.work,self.out)
        receipt = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual(rc,0,receipt["uncertainty"])
        actual = Presentation(self.done)
        self.assertEqual(len(actual.slides),7)
        self.assertEqual(fb.sealed(self.done),fb.sealed(self.skin))
        self.assertFalse(fb.forbidden(self.done))
        self.assertIn("17.40 ppb",actual.slides[1].notes_slide.notes_text_frame.text)
        self.assertEqual(len(actual.slides[3].shapes),4)
        self.assertEqual(len(actual.slides[4].shapes),4)
        page = actual.slides[5]
        self.assertIn("ice_tray",[s.name for s in page.shapes])
        pic = next(s for s in page.shapes if s._element.tag.endswith("}pic"))
        self.assertAlmostEqual(pic.image.dpi[0],300,delta=1)
        self.assertLess(abs(pic.width/pic.height/fb.aspect(pic)-1),.02)
        table = next(s.table for s in actual.slides[6].shapes if s.has_table)
        self.assertNotEqual(table.cell(1,0).fill.fore_color.rgb,table.cell(2,0).fill.fore_color.rgb)
        self.assertTrue(table.cell(0,0)._tc.xpath("./a:tcPr/a:lnB/a:solidFill"))
        self.assertEqual(atlas.compare(spec,self.inp,self.done),receipt["sounding_trace"])
        actual.slides[1].notes_slide.notes_text_frame.text = "Now 21.45 ppb"
        actual.save(self.done)
        with self.assertRaisesRegex(ValueError,"实际文字"):
            atlas.compare(spec,self.inp,self.done)

    def test_unbound_paper_numbers_units_figure_and_duplicate_card(self):
        if not Presentation:
            return self.assertIsNone(lc.Presentation)
        import sounding_atlas as atlas
        spec = self.sounding()
        row = spec["radiosonde"][1]
        text = [row["core_sample"]]
        for change in ({"wind_note":"23.70 ppm"},{"heading":"Fig. 2"},{"thermals":["23.71 ppb"]},
                       {"thermals":[row["heading"]]},{"core_sample":"West and East"}):
            with self.assertRaises(ValueError):
                atlas.validate(dict(row,**change),text,2)

    def test_ice_core_locks_media_and_chart_and_crosswind_targets_slot(self):
        if not Presentation:
            return self.assertIsNone(lc.Presentation)
        import sounding_atlas as atlas
        self.make()
        src = Presentation(self.old)
        levels = CategoryChartData()
        levels.categories = ["A","B"]
        levels.add_series("Return",[1,3])
        src.slides[0].shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED,Inches(1),Inches(4.5),Inches(3),Inches(2),levels)
        page = src.slides.add_slide(src.slide_layouts[1])
        page.shapes.title.text = "Station 012"
        src.save(self.old)
        spec = dict(canvas=self.skin.name,prior=self.old.name,cloud_log=[
            dict(pressure_level=1,advection="ice_core"),
            dict(pressure_level=2,advection="crosswind",
                 wind_slots=[dict(sonde_idx=0,core_sample="Station 012",airmass="Station 012 at sunset")])])
        self.plan.write_text(json.dumps(spec))
        self.assertIn("图表对比不足",str(self.fit(False)["uncertainty"]))
        profile = atlas.compare(spec,self.inp,self.done)
        self.assertTrue(profile[0]["chart_bytes"])
        self.assertEqual(profile[0]["chart_bytes"],profile[0]["before_charts"])
        self.assertEqual(profile[0]["radar_bytes"],profile[0]["before_media"])
        self.assertIn("Station 012 at sunset",profile[1]["air_text"])
        rewrite(self.done,self.done,lambda n,v:v+b"\n" if n.startswith("ppt/charts/chart") and n.endswith(".xml") else v)
        with self.assertRaisesRegex(ValueError,"图表字节"):
            atlas.compare(spec,self.inp,self.done)

    def test_projection_count_and_missing_visible_phrase(self):
        import sounding_atlas as atlas
        with atlas.pdf_engine().open() as doc:
            page = doc.new_page()
            page.insert_text((60,60),"Station 007")
            doc.save(self.root/"once.pdf")
        pdf = self.root/"once.pdf"
        self.assertFalse(fb.visible_text(pdf,[dict(air_text=["Station 007"])]))
        self.assertIn("渲染页数",str(fb.visible_text(pdf,[])))
        self.assertIn("可见文本缺失",str(fb.visible_text(pdf,[dict(air_text=["Station 009"])])))
        notes = ["第1页 PDF 字块交叠或压到装饰","第1页 Title 溢框或文字未渲染"]
        warnings = []
        self.assertFalse(fb.projection_faults(notes,pdf,[dict(air_text=["Station 007"])],warnings))
        self.assertEqual(warnings,notes)
        self.assertIn("可见文本缺失",str(fb.projection_faults(notes,pdf,[dict(air_text=["Station 009"])],[])))
        for defect in ("第1页 PDF 空白","第1页 PDF 文本越界"):
            self.assertIn(defect,fb.projection_faults(notes+[defect],pdf,[dict(air_text=["Station 007"])],[]))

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
        self.plan.write_bytes(json.dumps(dict(canvas=self.skin.name,prior=self.old.name,strict_autofit=True)).encode())
        self.assertIn("Autofit",str(self.fit(False)))
        self.assertEqual(fb.sealed(self.skin),fb.sealed(self.done))

    def test_roles_potx_and_explicit_priority(self):
        if not Presentation:
            return self.assertIsNone(lc.Presentation)
        self.make()
        self.old = self.old.rename(self.inp/"draft.pptx")
        self.skin = self.skin.rename(self.inp/"wind-theme.pptx")
        case = {"case_id":"MIST-321"}
        self.assertEqual(lc.infer_plan(case,"",self.inp)["canvas"],self.skin.name)
        template = self.inp/"meeting.potx"
        rewrite(self.skin,template,lambda n,b:b.replace(b"presentationml.presentation.main+xml",
                b"presentationml.template.main+xml") if n=="[Content_Types].xml" else b)
        job = lc.infer_plan(dict(case,template=self.skin.name),"",self.inp)
        self.assertEqual(job["canvas"],self.skin.name)
        self.skin.unlink()
        job = lc.infer_plan(case,"",self.inp)
        self.assertEqual((job["canvas"],job["prior"]),(template.name,self.old.name))
        self.plan.write_bytes(json.dumps(job).encode())
        self.fit()
        self.assertEqual(fb.sealed(template),fb.sealed(self.done))

    def test_title_geometry_and_wrapped_height(self):
        if not Presentation:
            return self.assertIsNone(lc.Presentation)
        self.make()
        title = "城市边界层臭氧和气溶胶垂直廓线对夏季海陆风环流的响应"*4
        self.plan.write_bytes(json.dumps(dict(canvas=self.skin.name,sheets=[
            {"heading":"站点概况"},{"heading":title,"text":"深圳湾"},{"heading":"","text":"沿岸观测"}])).encode())
        self.fit()
        deck = Presentation(self.done)
        short,long,empty = list(deck.slides)
        self.assertEqual(short.shapes.title.text_frame.paragraphs[0].runs[0].font.size.pt,28)
        frame = long.shapes.title.text_frame
        self.assertTrue(frame.word_wrap)
        self.assertEqual(frame.vertical_anchor,lc.MSO_ANCHOR.MIDDLE)
        self.assertTrue(14<=frame.paragraphs[0].runs[0].font.size.pt<28)
        self.assertIsNone(empty.shapes.title)
        for page in deck.slides:
            for obj in page.placeholders:
                self.assertTrue(obj._element.xpath("./p:spPr/a:xfrm/a:off"))
                self.assertTrue(obj._element.xpath("./p:spPr/a:xfrm/a:ext"))

    def test_pdf_and_previews_ignore_stale_projection(self):
        if not Presentation:
            return self.assertIsNone(lc.Presentation)
        import sounding_atlas as atlas
        self.make()
        self.plan.write_bytes(json.dumps(dict(canvas=self.skin.name,sheets=[{"heading":"Ozone"}])).encode())
        def render(deck,folder):
            with atlas.pdf_engine().open() as doc:
                doc.new_page().insert_text((100,100),"Ozone")
                doc.save(folder/"projection.pdf")
            return []
        with patch.object(fb,"physical",side_effect=render):
            self.assertEqual(lc.execute(self.plan,self.inp,self.work,self.out),0)
        self.assertTrue((self.out/"proof.pdf").read_bytes().startswith(b"%PDF"))
        self.assertTrue((self.out/"previews/slide-001.png").read_bytes().startswith(b"\x89PNG"))
        self.case.write_bytes(json.dumps({"case_id":"MIST-321","output_contract":{
            "required_files":["report.pdf"]}}).encode())
        with patch.object(fb.shutil,"which",return_value=None):
            self.assertEqual(lc.execute(self.plan,self.inp,self.work,self.out),2)
        self.assertFalse((self.out/"report.pdf").exists())

    def test_native_negative_chart_and_standard_attachments(self):
        if not Presentation:
            return self.assertIsNone(lc.Presentation)
        self.make()
        import sounding_atlas as atlas
        chart = {"categories":["East","West"],"values":[-3,7],"unit":"ppb"}
        spec = dict(canvas=self.skin.name,sheets=[
            dict(heading="Ozone anomaly",text="East versus West",add_chart=chart,speech="Check the wind sector.")])
        self.plan.write_bytes(json.dumps(spec).encode())
        result = self.fit()
        slide = Presentation(self.done).slides[0]
        native = next(s.chart for s in slide.shapes if s.has_chart)
        self.assertEqual(native.category_axis.tick_label_position,atlas.XL_TICK_LABEL_POSITION.LOW)
        self.assertEqual(list(native.series[0].values),[-3,7])
        self.assertTrue(all(not fb.vacant(s) for s in slide.shapes))
        for ph in slide.placeholders:
            self.assertTrue(ph._element.xpath("./p:spPr/a:xfrm/a:off"))
            self.assertTrue(ph._element.xpath("./p:spPr/a:xfrm/a:ext"))
        self.assertEqual((self.out/"speaker_notes.md").read_text("utf-8"),atlas.speaker_book(result["sounding_trace"]))
        evidence = json.loads((self.out/"evidence_map.json").read_bytes())
        self.assertEqual(evidence,result["sounding_trace"])
        self.assertEqual(evidence[0]["sonde_bytes"],[atlas.digest(native.part.chart_workbook.xlsx_part.blob)])
        self.assertTrue((self.out/"reproduce.py").is_file())
        rewrite(self.done,self.done,lambda n,b:b.replace(b'<c:tickLblPos val="low"',b'<c:tickLblPos val="high"')
                if n.endswith("chart1.xml") else b)
        with self.assertRaisesRegex(ValueError,"负柱"):
            atlas.compare(spec,self.inp,self.done)

    def test_chart_evidence_cannot_swap_sites_or_workbook(self):
        if not Presentation:
            return self.assertIsNone(lc.Presentation)
        import sounding_atlas as atlas
        self.make()
        chart = dict(levels=["East","West"],values=[-3,7],unit="ppb")
        quote = "East -3 ppb and West 7 ppb"
        row = dict(pressure_level=1,core_sample=quote,heading="Ozone anomalies",airframe="chart",chart=chart)
        atlas.validate(row,[quote],1)
        with self.assertRaisesRegex(ValueError,"分组"):
            atlas.validate(dict(row,chart=dict(chart,values=[7,-3])),[quote],1)
        spec = dict(canvas=self.skin.name,sheets=[dict(heading="Station layers",chart=chart)])
        self.plan.write_bytes(json.dumps(spec).encode())
        self.fit()
        def damage(name,data):
            if name.endswith(".xlsx"):
                target = self.work/"bad.xlsx"
                target.write_bytes(data)
                rewrite(target,target,lambda n,v:v.replace(b"<v>7</v>",b"<v>8</v>") if n.endswith("sheet1.xml") else v)
                return target.read_bytes()
            return data
        rewrite(self.done,self.done,damage)
        with self.assertRaisesRegex(ValueError,"工作簿"):
            atlas.compare(spec,self.inp,self.done)

    def test_optional_projection_timeout_is_advisory(self):
        if not Presentation:
            return self.assertIsNone(lc.Presentation)
        self.make()
        advisory = "第1页 PDF 字块交叠或压到装饰"
        with patch.object(fb,"physical",return_value=[advisory]):
            self.assertEqual(lc.execute(self.plan,self.inp,self.work,self.out),0)
            state = json.loads((self.out/"result.json").read_bytes())
            self.assertEqual(state["status"],"completed")
            self.assertIn(advisory,state["warnings"])
        for override,seconds in ((None,90),("30",30)):
            with self.subTest(limit=override),patch.dict(os.environ),patch.object(fb.shutil,"which",return_value="soffice"),patch.object(
                    fb.subprocess,"run",side_effect=subprocess.TimeoutExpired("soffice",seconds)) as export:
                os.environ.pop("SOFFICE_TIMEOUT",None)
                if override:
                    os.environ["SOFFICE_TIMEOUT"] = override
                self.assertEqual(lc.execute(self.plan,self.inp,self.work,self.out),0)
                self.assertEqual(export.call_args.kwargs["timeout"],seconds)
                state = json.loads((self.out/"result.json").read_bytes())
                self.assertEqual(state["status"],"completed")
                self.assertIn("未检查渲染",str(state["warnings"]))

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
        self.plan.write_text(json.dumps({"canvas":variant.name,"prior":self.old.name,"strict_autofit":True}))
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

    def test_default_master_autofit_is_preserved_but_content_is_clean(self):
        if not Presentation:
            return self.assertIsNone(lc.Presentation)
        self.make()
        Presentation().save(self.skin)
        for extra in ({},{"slides":[]}):
            self.plan.write_bytes(json.dumps(dict(canvas=self.skin.name,prior=self.old.name,**extra)).encode())
            result = self.fit()
            self.assertIn("Autofit",str(result["warnings"]))
            self.assertEqual(fb.sealed(self.skin),fb.sealed(self.done))
            self.assertFalse([p for p in fb.forbidden(self.done) if p.startswith("ppt/slides/")])
        rewrite(self.done,self.done,lambda n,b:b.replace(b"<a:bodyPr/>",b"<a:bodyPr><a:spAutoFit/></a:bodyPr>",1)
                if n=="ppt/slides/slide1.xml" else b)
        self.assertTrue(any("Autofit ppt/slides/" in issue for issue in fb.inspect_file(self.skin,self.done,"MIST-321")))

    def test_auto_migrates_all_pages_without_slide_plan(self):
        if not Presentation:
            return self.assertIsNone(lc.Presentation)
        self.make()
        src = Presentation()
        cover = src.slides.add_slide(src.slide_layouts[6])
        title = cover.shapes.add_textbox(Inches(1),Inches(1),Inches(7),Inches(1))
        title.text = "Winter ozone"
        page = src.slides.add_slide(src.slide_layouts[1])
        page.shapes.title.text = "Measured departures"
        table = page.shapes.add_table(2,1,Inches(1),Inches(2),Inches(2),Inches(2)).table
        table.cell(0,0).text = "Site"
        table.cell(1,0).text = "Station 007"
        chart_data = CategoryChartData()
        chart_data.categories = ["East","West"]
        chart_data.add_series("ppb",[-3,7])
        chart = page.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED,Inches(4),Inches(2),Inches(5),Inches(3),chart_data).chart
        book = chart.part.chart_workbook.xlsx_part.blob
        page.notes_slide.notes_text_frame.text = "Read the east wind first."
        src.save(self.old)
        for value in (None,[]):
            with self.subTest(slides=value):
                case = dict(case_id="MIST-321",canvas=self.skin.name,prior=self.old.name)
                if value is not None:
                    case["slides"] = value
                self.case.write_bytes(json.dumps(case).encode())
                args = ["--input",self.inp,"--work",self.work,"--output",self.out]
                env = dict(os.environ,PATH="")
                for mode in ("digest","--auto"):
                    run = subprocess.run([sys.executable,"-B",lc.__file__,mode,*args],capture_output=True,env=env)
                    self.assertEqual(run.returncode,0,run.stderr)
                draft = json.loads((self.work/"plan.starter.json").read_bytes())
                self.assertEqual(draft["migration"],"all_pages")
                self.assertEqual(draft["slide_count"],2)
                self.assertIn("workbooks",draft["retain"])
                prs = Presentation(self.done)
                self.assertEqual([s.slide_layout._element.get("type") for s in prs.slides],["title","obj"])
                self.assertEqual(prs.slides[1].notes_slide.notes_text_frame.text,"Read the east wind first.")
                self.assertTrue(all(not fb.vacant(s) for slide in prs.slides for s in slide.shapes))
                grid = next(s.table for s in prs.slides[1].shapes if s.has_table)
                self.assertEqual(grid.cell(1,0).text,"Station 007")
                actual = next(s.chart for s in prs.slides[1].shapes if s.has_chart)
                self.assertEqual(actual.part.chart_workbook.xlsx_part.blob,book)
                self.assertEqual(list(actual.series[0].values),[-3,7])
                self.assertEqual(str(actual.value_axis.tick_labels.font.color.rgb),"FFFFFF")
                self.assertEqual(fb.sealed(self.skin),fb.sealed(self.done))

    def test_digest_refine_build_and_recheck_saved_plan(self):
        if not Presentation:
            return self.assertIsNone(lc.Presentation)
        self.make()
        case = dict(case_id="MIST-321",canvas=self.skin.name,prior=self.old.name)
        self.case.write_bytes(json.dumps(case).encode())
        (self.inp/"task.md").write_bytes("标题中把站号放在 PM2.5 之后，其余图文保留。".encode())
        def run(script,*args,code=0):
            proc = subprocess.run([sys.executable,"-B",script,*args],cwd=self.root,capture_output=True,
                                  env=dict(os.environ,PATH=""))
            self.assertEqual(proc.returncode,code,proc.stderr)
            return proc.stderr.decode("utf-8")
        args = ["--input",self.inp,"--work",self.work]
        run(lc.__file__,"digest",*args)
        starter,plan = self.work/"fit.starter.json",self.work/"fit.json"
        self.assertFalse(self.out.exists() or plan.exists() or (self.work/"result.json").exists())
        self.assertEqual(starter.read_bytes(),(self.work/"plan.starter.json").read_bytes())
        plan.write_bytes(starter.read_bytes())
        spec = json.loads(plan.read_bytes())
        spec["cloud_log"] = [dict(pressure_level=1,advection="crosswind",wind_slots=[
            dict(sonde_idx=0,core_sample="Station 007  PM2.5",airmass="PM2.5 at Station 007")])]
        plan.write_bytes(json.dumps(spec).encode())
        run(lc.__file__,"build",plan,self.inp,self.work,self.out)
        verify = [fb.__file__,"--sonde-return",*args,"--output",self.out]
        run(*verify)
        self.assertEqual(Presentation(self.done).slides[0].shapes.title.text,"PM2.5 at Station 007")
        self.assertEqual(json.loads((self.out/"result.json").read_bytes())["status"],"completed")
        plan.write_bytes(starter.read_bytes())
        self.assertIn("换版方案与签收时不符",run(*verify,code=2))

    def test_pdf_starter_handles_layout_hyphens_but_not_different_claims(self):
        if not Presentation:
            return self.assertIsNone(lc.Presentation)
        import sounding_atlas as atlas
        self.make()
        self.old.unlink()
        paper = self.inp/"paper.pdf"
        with atlas.pdf_engine().open() as doc:
            page = doc.new_page()
            page.insert_text((30,40),"Tropospher-\nic ozone was -3 ppb in winter.")
            doc.save(paper)
        case = dict(case_id="MIST-321",canvas=self.skin.name,sounding=paper.name)
        spec = lc.infer_plan(case,"",self.inp)
        row = spec["radiosonde"][0]
        self.assertIn("Tropospheric",row["core_sample"])
        self.plan.write_bytes(json.dumps(spec).encode())
        report = self.fit()
        self.assertIn("连字符",str(report["warnings"]))
        self.assertEqual(report["status"],"completed")
        self.assertIn("Tropospheric",fb.words(Presentation(self.done).slides[0]))
        for wrong in ("","Tropospheric ozone was 3 ppb in winter.","Tropospheric ozone was -3 ppm in winter.",
                      "Tropospheric ozone was -3 ppb in summer."):
            with self.assertRaisesRegex(ValueError,"连续原文"):
                atlas.validate(dict(row,core_sample=wrong),atlas.pages(paper),1)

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
