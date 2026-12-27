import sys; sys.dont_write_bytecode = True
import copy, hashlib, io, json, os, re, struct, subprocess, unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from contextlib import ExitStack
from flight_io import air_space
import claim_stage as stage
import talk_lens as lens

DATA = "Fig. 1 Ozone flux at East -3 and West 7 nmol/m2/s under clear skies."
MAP = "Fig. 2 Schematic of the lidar signal path."
OLD = "Table 3 Chen et al. baseline RMSE 4 ppb."


def repack(blob, transform):
    buf = io.BytesIO()
    with ZipFile(io.BytesIO(blob)) as src, ZipFile(buf,"w") as dest:
        for key in src.namelist():
            dest.writestr(key,transform(key,src.read(key)))
    return buf.getvalue()


class AerosolTalk(unittest.TestCase):
    def setUp(self):
        scratch = ExitStack()
        self.addCleanup(scratch.close)
        root = scratch.enter_context(air_space())
        self.inp,self.out,self.work = root/"input",root/"out",root/"work"
        self.inp.mkdir()
        self.case = self.inp/"case.json"
        self.case.write_text(json.dumps({"case_id":"AER-948","output_contract":{"required":["product","evidence"]}}))
        (self.inp/"task.md").write_text("Explain the ozone flux contrast and existing lidar work.")
        self.job = root/"talk.json"
        self.paper = self.inp/"air.md"
        self.paper.write_text("\n".join([DATA,MAP,OLD]))
        self.plan = {"paper":"air.md","seconds":90,"slides":[
            {"point":"Ozone flux changes sign across sites","facts":["East -3","West 7"],"leaf":1,"quote":DATA,
             "role":"result","cite":"Fig. 1","speech":"Read the sign relative to the vertical convention.","clock":40,
             "bars":{"levels":["East","West"],"values":[-3,7],"unit":"nmol/m2/s"}},
            {"point":"Lidar signal path","role":"diagram","cite":"Fig. 2","quote":MAP,"leaf":1,
             "speech":"The arrows explain the optical path only.","clock":20},
            {"point":"Prior retrieval uncertainty","role":"prior","quote":OLD,"cite":"Table 3","leaf":1,
             "credit":"Chen et al.","facts":["RMSE 4 ppb"],"speech":"Avoid comparing unlike station types.","clock":30}]}
        self.rows = self.plan["slides"]

    def produce(self,expected=0):
        if not stage.Presentation:
            expected = 2
        self.job.write_text(json.dumps(self.plan))
        with patch.object(lens.shutil,"which",return_value=None):
            code = stage.deliver(self.job,self.inp,self.work,self.out)
        status = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual(status["case_id"],"AER-948")
        self.assertEqual(code,expected,status["uncertainty"])
        self.assertEqual(status["status"],"partial" if expected else "completed")
        if not expected:
            self.assertTrue(status["warnings"])
            self.assertTrue(status["contract_valid"])
        self.assertIn("evidence",status)
        return status

    def test_decline_unsourced_numbers_and_swapped_units(self):
        self.rows[0]["bars"]["values"] = [7,-3]
        with self.assertRaisesRegex(ValueError,"分组与柱值"):
            lens.check_outline(self.plan,[self.paper.read_text()],"AER-948")
        self.rows[0]["bars"]["values"] = [-3,7]
        for phrase in ("RMSE 4 ppm","RMSE 5 ppb","RMSE -4 ppb"):
            self.rows[2]["facts"] = [phrase]
            with self.assertRaisesRegex(ValueError,"数值或单位"):
                lens.check_outline(self.plan,[self.paper.read_text()],"AER-948")

    def test_narrative_guards(self):
        for row, delta in [(0,{"point":"AER-948"}),(1,{"role":"result"}),(2,{"credit":""}),
                           (1,{"facts":["Lidar"]*6}),(0,{"speech":self.rows[0]["point"]}),
                           (0,{"clock":41}),(2,{"role":"result"}),(0,{"point":"East rises. West falls."})]:
            with self.subTest(delta=delta):
                bad = copy.deepcopy(self.plan)
                bad["slides"][row].update(delta)
                with self.assertRaises(ValueError):
                    lens.check_outline(bad,[self.paper.read_text()],"AER-948")

    def test_partial_before_missing_paper(self):
        self.paper.unlink()
        self.assertIsNone(self.produce(2)["product"])
        self.assertFalse((self.out/"talk.pptx").is_file())

    def test_contract_alias_and_checkpoint(self):
        contract = {"required_root_keys":[{"name":"slides_file"}],"required_root_fields":["evidence"],
                    "required_keys":"seconds","required_fields":["product"]}
        self.case.write_text(json.dumps({"case_id":"AER-948","output_contract":contract}))
        self.plan["bind"] = {"slides_file":"product"}
        r = self.produce()
        self.assertIn("slides_file",r)
        self.assertIn("seconds",r)
        if stage.Presentation:
            self.assertEqual(r["slides_file"],"talk.pptx")

    def test_readback_notes_and_wire(self):
        state = self.produce()
        if not stage.Presentation:
            self.assertIn("python-pptx",str(state))
            return
        self.assertEqual(state.get("view"),"wire",state)
        self.assertEqual(len(list(self.work.glob("wire-*.svg"))),3)
        self.assertFalse((self.work/"proof.pdf").exists())
        deck = lens.disk_review(self.plan,self.inp,self.out)
        self.assertIn("[Schematic]",deck.slides[1].shapes.title.text)
        with ZipFile(self.out/"talk.pptx") as archive:
            self.assertIn(b'<c:invertIfNegative val="0"', archive.read("ppt/charts/chart1.xml"))
            self.assertTrue(any(k.endswith(".xlsx") for k in archive.namelist()))
        deck.slides[1].notes_slide.notes_text_frame.text = "PM2.5"
        deck.save(self.out/"talk.pptx")
        with self.assertRaisesRegex(ValueError,"备注漂移"):
            lens.disk_review(self.plan,self.inp,self.out)

    def test_reject_changed_negative_switch(self):
        state = self.produce()
        if not stage.Presentation:
            self.assertIn("python-pptx",str(state))
            return
        deck = lens.disk_review(self.plan,self.inp,self.out)
        chart = next(s.chart for s in deck.slides[0].shapes if s.has_chart)
        self.assertEqual(chart._element.xpath(".//c:catAx/c:tickLblPos/@val"),["low"])
        chart.series[0].invert_if_negative = True
        deck.save(self.out/"talk.pptx")
        with self.assertRaisesRegex(ValueError,"反色"):
            lens.disk_review(self.plan,self.inp,self.out)

    def test_pdf_crop_is_300_dpi(self):
        engine = lens.pdf_engine()
        self.plan["paper"] = "air.pdf"
        pdf = self.inp/self.plan["paper"]
        if not engine:
            with self.assertRaisesRegex(ValueError,"PyMuPDF"):
                lens.crop_png(pdf,self.rows[1])
            return
        with engine.open() as d:
            p = d.new_page(width=360,height=360)
            for i, line in enumerate((DATA,MAP,OLD)):
                p.insert_text((10,24+18*i),line,fontsize=8)
            p.draw_line((90,100),(260,260),color=(0,0,1),width=3)
            d.save(pdf)
        self.rows[1]["crop"] = [.25,.25,.75,.75]
        img = lens.crop_png(pdf,self.rows[1])
        self.assertEqual(struct.unpack(">II",img[16:24]),(750,750))
        self.assertEqual(round(struct.unpack(">I",img.split(b"pHYs")[1][:4])[0]*.0254),300)
        state = self.produce()
        if stage.Presentation:
            self.assertEqual(state.get("view"),"wire",state)
            deck = lens.disk_review(self.plan,self.inp,self.out)
            self.assertTrue(any(s._element.tag.endswith("}pic") for s in deck.slides[1].shapes))

    def test_auto_crop_pixel_edges_and_ambiguity(self):
        engine = lens.pdf_engine()
        row = dict(self.rows[1], crop="auto")
        pdf = self.inp/"lidar.pdf"
        if not engine:
            with self.assertRaisesRegex(ValueError, "PyMuPDF"):
                lens.crop_png(pdf, row)
            return
        with engine.open() as diagram:
            p = diagram.new_page(width=240, height=120)
            p.insert_text((12,60), "Lidar emitter")
            p.draw_line((85,56),(230,56), color=(0,.4,.65), width=2)
            image = p.get_pixmap(dpi=300).tobytes("png")
        with engine.open() as doc:
            p = doc.new_page(width=360, height=360)
            p.insert_image((60,100,300,220), stream=image)
            doc.save(pdf)
        crop = engine.Pixmap(lens.crop_png(pdf, row))
        with engine.open(pdf) as doc:
            p = doc[0]
            box = engine.Rect(p.get_image_info()[0]["bbox"])
            edges = (box * engine.Matrix(300/72,300/72)).irect
            full = p.get_pixmap(dpi=300)
            self.assertEqual((crop.width,crop.height), (edges.width,edges.height))
            self.assertEqual((crop.xres,crop.yres), (300,300))
            raw = full.samples
            expected = b"".join(raw[y*full.stride+edges.x0*full.n:y*full.stride+edges.x1*full.n]
                                for y in range(edges.y0,edges.y1))
            self.assertEqual(crop.samples,expected)
            p.insert_image((60,240,180,300), stream=image)
            extra = self.inp/"two-panels.pdf"
            doc.save(extra)
        with self.assertRaisesRegex(ValueError, "不唯一"):
            lens.crop_png(extra, row)

    def test_rotated_pdf_selects_caption_column(self):
        e = lens.pdf_engine()
        if e is None:
            self.assertIsNone(lens.pdf_engine())
            return
        with e.open() as doc:
            p = doc.new_page(width=120,height=80)
            p.draw_rect((20,20,80,60),color=(0,0,1),fill=(0,0,1))
            img = p.get_pixmap().tobytes("png")
        for rotation in (0,90,180,270):
            with self.subTest(degrees=rotation), e.open() as doc:
                p = doc.new_page(width=420,height=280)
                p.insert_image((20,20,140,100),stream=img)
                p.insert_image((210,20,390,140),stream=img)
                p.insert_text((20,116),"Fig. 1 PM stations")
                p.insert_text((210,156),"Fig. 2 Lidar path")
                p.set_rotation(rotation)
                path = self.inp/f"lidar-{rotation}.pdf"
                doc.save(path)
                got = e.Pixmap(lens.crop_png(path,dict(self.rows[1],crop="auto")))
                shown = e.Rect(210,20,390,140)*p.rotation_matrix
                view = [x/(p.rect.width if i%2==0 else p.rect.height) for i,x in enumerate(shown)]
                manual = e.Pixmap(lens.crop_png(path,dict(self.rows[1],crop=view)))
                p.set_rotation(0)
                expected = p.get_pixmap(clip=e.Rect(210,20,390,140),dpi=300)
                self.assertEqual(manual.samples,expected.samples)
                self.assertEqual((got.xres,got.yres),(300,300))
                self.assertEqual((got.width,got.height),(expected.width,expected.height))
                self.assertEqual(got.samples,expected.samples)

    def test_audit_workbook_separately_from_chart(self):
        state = self.produce()
        if not stage.Presentation:
            self.assertIn("python-pptx",str(state))
            return
        deck = self.out/"talk.pptx"
        def change(k,v):
            return v.replace(b"<v>-3</v>",b"<v>33</v>") if k.endswith("sheet1.xml") else v
        deck.write_bytes(repack(deck.read_bytes(),lambda k,v:repack(v,change) if k.endswith(".xlsx") else v))
        with self.assertRaisesRegex(ValueError,"工作簿"):
            lens.disk_review(self.plan,self.inp,self.out)

    def test_template_relationship_bytes_after_authoring(self):
        skin = self.inp/"night.pptx"
        master = "ppt/slideMasters/_rels/slideMaster1.xml.rels"
        theme = "ppt/theme/_rels/theme1.xml.rels"
        blank = b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>\n'
        if not stage.Presentation:
            with ZipFile(skin,"w") as z:
                z.writestr(master,blank)
            self.assertEqual(lens.locks(skin)[master],hashlib.sha256(blank).hexdigest())
            return
        self.plan["skin"] = skin.name
        stage.Presentation().save(skin)
        skin.write_bytes(repack(skin.read_bytes(),lambda k,v:
            re.sub(rb"<a:(?:normAutofit|spAutoFit)[^>]*/>",b"<a:noAutofit/>",v) if k.endswith(".xml")
            else v+b"\n  " if k.endswith(".xml.rels") else v))
        with ZipFile(skin,"a") as z:
            z.writestr(theme,blank)
        status = self.produce()
        self.assertEqual(status.get("view"),"wire",status)
        deck = self.out/"talk.pptx"
        with ZipFile(skin) as before, ZipFile(deck) as after:
            expected = {k:hashlib.sha256(before.read(k)).hexdigest() for k in before.namelist()
                        if k.startswith(lens.LOCKED) and k.endswith(".xml.rels")}
            self.assertIn(master,expected)
            self.assertIn(theme,expected)
            self.assertEqual({k:hashlib.sha256(after.read(k)).hexdigest() for k in expected},expected)
        self.assertEqual(lens.locks(deck)[master],expected[master])
        deck.write_bytes(repack(deck.read_bytes(),lambda k,v:v+b" " if k==master else v))
        with self.assertRaisesRegex(ValueError,"字节已变化"):
            lens.envelope(deck,skin)

    def test_native_table_and_byte_preservation(self):
        if not stage.Presentation:
            with self.assertRaisesRegex(RuntimeError,"python-pptx"):
                self.out.mkdir()
                stage.assemble(self.plan,self.inp,self.out)
            return
        self.plan["skin"] = "night.pptx"
        skin = self.inp/"night.pptx"
        stage.Presentation().save(skin)
        skin.write_bytes(repack(skin.read_bytes(),lambda k,v:
            re.sub(rb"<a:(?:normAutofit|spAutoFit)[^>]*/>",b"<a:noAutofit/>",v)+b"  " if k.endswith(".xml") else v))
        self.rows[2]["grid"] = [["Metric","Error"],["RMSE","4 ppb"]]
        state = self.produce()
        self.assertEqual(state.get("view"),"wire",state)
        deck = self.out/"talk.pptx"
        self.assertEqual(lens.locks(skin),lens.locks(deck))
        doc = lens.disk_review(self.plan,self.inp,self.out)
        table = next(x.table for x in doc.slides[2].shapes if x.has_table)
        self.assertEqual(table.cell(1,1).text,"4 ppb")
        deck.write_bytes(repack(deck.read_bytes(),lambda k,v:v.replace(b"4 ppb",b"9 ppb")
                               if k.endswith("slide3.xml") and b"<a:tbl>" in v else v))
        with self.assertRaisesRegex(ValueError,"漂移"):
            lens.disk_review(self.plan,self.inp,self.out)

    def test_readback_audits_collision(self):
        e = lens.pdf_engine()
        if not e:
            self.assertIsNone(e)
            return
        with e.open() as doc:
            p = doc.new_page()
            p.insert_text((50,60),"Lidar scattering")
            p.insert_text((50,61),"Ozone mixing ratio")
            self.assertIn("交叠",str(lens.paper_geometry(p,e)))

    def test_utf16_evidence_and_missing_dependencies(self):
        self.case.write_text(json.dumps({"case_id":"AER-948","output_contract":{"required_root_keys":
            ["all_present","product","evidence"],"required_files":[{"path":"talk.pptx"}]}}),encoding="utf-16")
        self.paper.write_text(self.paper.read_text()+"\n边界层",encoding="utf-16")
        with patch.object(stage,"Presentation",None):
            report = self.produce()
        self.assertFalse(report["all_present"])
        self.assertEqual(len(report["evidence"]),3)
        self.assertTrue((self.out/"briefing.md").is_file())

    def test_rollback_reinstates_last_success(self):
        if not stage.Presentation:
            self.assertIn("python-pptx",str(self.produce()))
            return
        self.case.write_text(json.dumps({"case_id":"AER-948","output_contract":{"required":["all_present","product"],
            "required_files":["talk.pptx","briefing.md"]}}))
        self.job.write_text(json.dumps(self.plan),encoding="utf-16")
        with patch.object(lens,"projection",return_value=("pdf",[])):
            self.assertEqual(stage.deliver(self.job,self.inp,self.work,self.out),0)
        self.rows[0]["point"] = "Compare ozone directions"
        self.job.write_text(json.dumps(self.plan))
        with patch.object(lens,"projection",return_value=("pdf",["文字交叠"])):
            self.assertEqual(stage.deliver(self.job,self.inp,self.work,self.out),0)
        saved = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual(saved["status"],"completed")
        self.assertIn("文字交叠",saved["warnings"])
        self.assertFalse(saved["delivery_audit"]["restored"])
        # 仅版式提醒不应丢失本次修订。下一次篡改观测值才须恢复本版。
        before = (self.out/"talk.pptx").read_bytes()
        self.assertEqual(stage.Presentation(self.out/"talk.pptx").slides[0].shapes.title.text,self.rows[0]["point"])
        self.rows[0]["bars"]["values"][0] = -300
        self.job.write_text(json.dumps(self.plan))
        self.assertEqual(stage.deliver(self.job,self.inp,self.work,self.out),2)
        self.assertEqual(before,(self.out/"talk.pptx").read_bytes())
        report = json.loads((self.out/"result.json").read_bytes())
        self.assertTrue(report["delivery_audit"]["restored"])
        self.assertIn("分组与柱值不符",str(report["uncertainty"]))

    def test_default_skin_lock_survives_auto_and_rejects_changed_content(self):
        if not stage.Presentation:
            return self.assertIsNone(stage.Presentation)
        skin = self.inp/"skin.pptx"
        stage.Presentation().save(skin)
        self.plan["skin"] = skin.name
        result = self.produce()
        self.assertIn("Autofit",str(result["warnings"]))
        deck = self.out/result["product"]
        self.assertEqual(lens.locks(deck),lens.locks(skin))
        deck.write_bytes(repack(deck.read_bytes(),lambda n,b:b.replace(b"<a:noAutofit/>",b"<a:spAutoFit/>",1)
                                if n=="ppt/slides/slide1.xml" else b))
        with self.assertRaisesRegex(ValueError,"Autofit"):
            lens.envelope(deck,skin)

    def test_pdf_wrapped_quote_and_negative_sign(self):
        engine = lens.pdf_engine()
        if not engine or not stage.Presentation:
            return self.assertTrue(not engine or stage.Presentation is None)
        self.paper = self.inp/"returns.pdf"
        with engine.open() as doc:
            page = doc.new_page()
            page.insert_text((30,40),"Fig. 1 Tropospher-\nic ozone was -3 ppb during\nwinter sampling.")
            doc.save(self.paper)
        quote = "Fig. 1 Tropospheric ozone was -3 ppb during winter sampling."
        self.plan.update(paper=self.paper.name,seconds=40,slides=[dict(point="Winter ozone anomaly",facts=["-3 ppb"],
            leaf=1,cite="Fig. 1",role="result",quote=quote,clock=40,speech="Focus on the negative sign.")])
        report = self.produce()
        self.assertIn("连字符",str(report["warnings"]))
        self.assertEqual(len(stage.Presentation(self.out/"talk.pptx").slides),1)
        for wrong in ("",quote.replace("-3","3"),quote.replace("ppb","ppm"),quote.replace("winter","summer")):
            self.plan["slides"][0]["quote"] = wrong
            with self.assertRaisesRegex(ValueError,"引文"):
                lens.check_outline(self.plan,lens.page_text(self.paper),"AER-948")

    def test_digest_builds_complete_pdf_starter(self):
        engine = lens.pdf_engine()
        if not engine or not stage.Presentation:
            return self.assertTrue(not engine or stage.Presentation is None)
        self.paper.unlink()
        paper = self.inp/"paper.pdf"
        with engine.open() as doc:
            page = doc.new_page()
            page.insert_text((30,40),"Tropospher-\nic ozone rose by 3 ppb during winter.\nAerosol loading varied with wind direction.")
            doc.save(paper)
        case = dict(case_id="AER-948",slides=[],output_contract={"max_slides":8,"required_files":["presentation.pptx"]})
        self.case.write_bytes(json.dumps(case).encode())
        run = subprocess.run([sys.executable,"-B",stage.__file__,"digest","--input",self.inp,"--work",self.work,
                              "--output",self.out],capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        job = self.work/"plan.starter.json"
        draft = json.loads(job.read_bytes())
        self.assertEqual(len(draft["slides"]),2)
        self.assertEqual(draft["product"],"presentation.pptx")
        self.assertIn("Tropospheric",draft["slides"][0]["quote"])
        self.assertFalse(self.out.exists())
        with patch.object(lens.shutil,"which",return_value=None):
            self.assertEqual(stage.deliver(job,self.inp,self.work,self.out),0)
        packet = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual(packet["status"],"completed")
        self.assertIn("连字符",str(packet["warnings"]))

    def test_extract_auto_plan_from_paper_and_task(self):
        self.paper.write_text("Urban aerosol increased by 12 ppb during winter.\n"
                              "Haze frequency fell by 15% at the coastal station.",encoding="utf-16")
        case = {"case_id":"AER-948","output_contract":{"required_files":["presentation.pptx","result.json"]}}
        plan = stage.infer_plan(case,"Make 2 slides for a 3 minute talk.",self.inp)
        self.assertEqual((plan["seconds"],len(plan["slides"])),(180,2))
        self.assertEqual(plan["product"],"presentation.pptx")
        self.assertEqual(sum(s["clock"] for s in plan["slides"]),180)
        for s in plan["slides"]:
            self.assertIn(s["quote"],self.paper.read_text(encoding="utf-16"))
        # Free text suggests a target. Only a structured exact count can require missing evidence.
        suggested = stage.infer_plan(case,"Make 8 slides in 90 seconds",self.inp)
        self.assertEqual(len(suggested["slides"]),2)
        with self.assertRaisesRegex(ValueError,"独立证据"):
            stage.infer_plan(dict(case,slide_count=8),"Make 8 slides in 90 seconds",self.inp)
        self.paper.unlink()
        with self.assertRaisesRegex(ValueError,"论文原件"):
            stage.infer_plan(case,"Use the supplied paper.",self.inp)

    def test_auto_plan_nested_slide_and_time_limits(self):
        for top,contract,limits,expected in (
            ({},{"max_slides":2,"duration_minutes":2},{"slide_count":3,"seconds":90},(2,120)),
            ({},{"page_count":2},{"talk_seconds":95},(2,95)),
            ({"slides":True},{"num_slides":"3"},{"slides":2,"duration_seconds":100},(2,100)),
            ({"slide_count":2,"seconds":85},{"slide_count":3,"seconds":90},{"slide_count":1,"seconds":60},(2,85)),
            ({},{"num_slides":2,"talk_seconds":110},None,(2,110)),
        ):
            with self.subTest(top=top,contract=contract,limits=limits):
                case = dict(top,case_id="AER-948",output_contract=contract,constraints=limits)
                plan = stage.infer_plan(case,"Make 3 slides for 4 minutes.",self.inp)
                self.assertEqual((len(plan["slides"]),plan["seconds"]),expected)
                self.assertEqual(sum(row["clock"] for row in plan["slides"]),expected[1])

    def test_auto_cli_publishes_only_deck(self):
        case = {"case_id":"AER-948","output_contract":{"required_fields":["deck_path"],
                "allowed_files":["presentation.pptx"],"required_files":["presentation.pptx"]}}
        self.case.write_text(json.dumps(case),encoding="utf-16")
        (self.inp/"task.md").write_text("Use the paper to make 3 slides for 90 seconds.",encoding="utf-16")
        run = subprocess.run([sys.executable,"-B","-X","utf8",stage.__file__,"--auto","--input",self.inp,
                              "--work",self.work,"--output",self.out],capture_output=True,env=dict(os.environ,PATH=""))
        self.assertIn(run.returncode,(0,2),run.stderr)
        status = json.loads((self.work/"result.json").read_bytes())
        if not stage.Presentation:
            self.assertIn("python-pptx",str(status))
            return
        self.assertEqual(status["deck_path"],"presentation.pptx",status)
        self.assertEqual({p.name for p in self.out.iterdir()},{"presentation.pptx"})
        self.assertEqual(sum(r["clock"] for r in status["evidence"]),90)
        self.assertEqual(len(status["evidence"]),3)
        self.assertTrue((self.work/"talk.json").is_file())

    def test_target_filename_and_allowlist(self):
        case = {"case_id":"AER-948","output_contract":{"required_fields":["product","evidence"],
                "allowed_files":["result.json","presentation.pptx"],"required_files":["presentation.pptx","result.json"]}}
        self.case.write_text(json.dumps(case))
        state = self.produce()
        if not stage.Presentation:
            self.assertIn("python-pptx",str(state))
            return
        self.assertEqual(state["product"],"presentation.pptx")
        self.assertEqual({f.name for f in self.out.iterdir()},{"presentation.pptx","result.json"})
        self.assertTrue(state["all_present"])
        merged = lens.review_root(self.job,self.inp,self.out,self.work)
        self.assertEqual(len(lens.disk_review(self.plan,self.inp,merged).slides),3)

    def test_science_coverage_scans_real_notes_and_native_table(self):
        if not stage.Presentation:
            self.assertTrue(callable(stage.audit_science_coverage))
            return
        deck = self.work/"stations.pptx"
        self.work.mkdir()
        doc = stage.Presentation()
        page = doc.slides.add_slide(doc.slide_layouts[1])
        page.shapes.title.text = "Aerosol optical depth"
        table = page.shapes.add_table(1,2,10000,10000,5200000,1200000).table
        table.cell(0,0).text="O₃"
        table.cell(0,1).text="23 ppb"
        page.notes_slide.notes_text_frame.text="Only during winter"
        doc.save(deck)
        self.paper.write_text("Aerosol optical depth\nO₃ 23 ppb\nOnly during winter\n"
                              "Elevated PM2.5 under 298 K\n3 ppb\n",encoding="utf-8")
        report = stage.audit_science_coverage(deck,[self.paper])
        entries = {x["text"]:x["matches"] for x in report["items"]}
        self.assertEqual(entries["Only during winter"][0]["area"],"notes")
        self.assertEqual(entries["23 ppb"][0]["area"],"table")
        self.assertEqual(entries["Aerosol optical depth"][0]["area"],"body")
        for term in ("PM2.5","298 K","3 ppb"):
            self.assertIn(term,report["missing"])
        script = Path(lens.__file__)
        run = subprocess.run([sys.executable,"-B","-X","utf8",str(script),"audit_science_coverage",
                              str(deck),str(self.paper)],capture_output=True)
        self.assertEqual(run.returncode,2,run.stderr)
        self.assertEqual(json.loads(run.stdout),report)

    def test_plume_index_and_caption_navigation(self):
        self.paper.write_bytes((DATA+"\f"+MAP+"\n"+OLD).encode())
        cmd = [sys.executable,"-B",stage.__file__,"transect","--input",self.inp,"--work",self.work]
        proc = subprocess.run(cmd,capture_output=True)
        self.assertEqual(proc.returncode,0,proc.stderr)
        index = json.loads((self.work/"column_air.json").read_bytes())
        self.assertEqual(index["pages"][1]["captions"],[MAP,OLD])
        self.assertEqual(index["sha256"],hashlib.sha256(self.paper.read_bytes()).hexdigest())
        self.paper.write_bytes(b" \n\f ")
        self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,2)
        self.assertFalse(self.out.exists())

    def test_derivation_safe_operands_and_mixed_units(self):
        row = self.rows[0]
        row["point"] = "The difference is 10 nmol/m2/s"
        item = {"rule":"west-east","readings":{"east":-3,"west":7},"answer":10,"unit":"nmol/m2/s"}
        row.update(drift_math=[item],confidence_band="derived",air_limit="under clear skies")
        lens.check_outline(self.plan,[self.paper.read_text()],"AER-948")
        for patch_item in ({"rule":"__import__('os')"},{"rule":"west**east"},{"answer":11},
                            {"readings":{"east":-4,"west":7}},{"unit":"ppm"}):
            row["drift_math"] = [dict(item,**patch_item)]
            with self.assertRaises(ValueError):
                lens.check_outline(self.plan,[self.paper.read_text()],"AER-948")
        with self.assertRaisesRegex(ValueError,"单位"):
            stage.plume.formula(item,"-3 ppm and 7 nmol/m2/s",[("-3","ppm"),("7","nmol/m2/s")])
        self.assertEqual(stage.plume.formula(dict(rule="west/east",readings={"west":8,"east":4},answer=2),
                         "8 ppb and 4 ppb",[("8","ppb"),("4","ppb")]),("2",""))

    def test_action_title_notes_copy_and_limit(self):
        allowed = copy.deepcopy(self.plan)
        allowed["slides"][0].update(air_limit="仅限晴空观测",facts=["Long field observation "*3]*4,
                                    speech={"launch":"Start by locating the field sites."})
        warnings = []
        lens.check_outline(allowed,[self.paper.read_text()],"AER-948",warnings)
        self.assertTrue(any("密" in w or "260" in w for w in warnings))
        for delta in (dict(point="Results"),dict(air_limit="升温 5 °C"),dict(speech=self.rows[0]["point"]+"."),
                      dict(facts=[""]*4),dict(speech={}),dict(speech={"launch":" "})):
            bad = copy.deepcopy(self.plan)
            bad["slides"][0].update(delta)
            with self.assertRaises(ValueError):
                lens.check_outline(bad,[self.paper.read_text()],"AER-948")

    def test_required_pdf_is_not_a_soft_warning(self):
        self.case.write_text(json.dumps({"case_id":"AER-948","output_contract":{
            "required_fields":["product","evidence"],"required_files":["proof.pdf"]}}))
        self.work.mkdir(exist_ok=True)
        (self.work/"proof.pdf").write_bytes(b"stale")
        result = self.produce(2)
        self.assertFalse(result["contract_valid"])
        self.assertFalse((self.out/"proof.pdf").exists())

    def test_optional_renderer_and_published_pages(self):
        if not stage.Presentation:
            self.assertIn("python-pptx",str(self.produce()))
            return
        with patch.object(lens,"pdf_engine",return_value=None):
            self.assertEqual(self.produce()["view"],"wire")
        engine = lens.pdf_engine()
        if not engine:
            self.assertIsNone(engine)
            return
        def projected(deck,prs,work,wire):
            with engine.open() as doc:
                for n in range(len(prs.slides)):
                    doc.new_page().insert_text((10,25),"PM2.5 station "+str(n))
                doc.save(work/"proof.pdf")
            return "pdf",[]
        with patch.object(lens,"projection",side_effect=projected):
            self.assertEqual(stage.deliver(self.job,self.inp,self.work,self.out),0)
        self.assertEqual((self.out/"proof.pdf").read_bytes(),(self.work/"proof.pdf").read_bytes())
        previews = sorted((self.out/"previews").glob("*.png"))
        self.assertEqual(len(previews),3)
        self.assertTrue(all(p.read_bytes().startswith(b"\x89PNG") for p in previews))

    def test_font_trial_rolls_back_exactly(self):
        self.produce()
        if not stage.Presentation:
            self.assertFalse((self.out/"talk.pptx").exists())
            return
        deck = self.out/"talk.pptx"
        before = deck.read_bytes()
        prs = lens.disk_review(self.plan,self.inp,self.out)
        issues = ["第1页 thesis 文本框溢出或缺字"]
        with patch.object(lens,"projection",return_value=("pdf",issues)) as retry:
            result,msg = stage.refit_overflow(deck,prs,self.plan,self.inp,self.out,self.work,issues)
        retry.assert_called_once()
        self.assertIn("回退",msg)
        self.assertEqual(result,issues)
        self.assertEqual(deck.read_bytes(),before)

    def test_negative_axis_drift_and_structured_notes(self):
        self.rows[0]["speech"] = dict(launch="Start at the monitoring site.",signal="The direction depends on convention.",
                                     horizon="Check the weather window.",questions="How representative was the sampling?")
        state = self.produce()
        if not stage.Presentation:
            self.assertIn("python-pptx",str(state))
            return
        deck = self.out/"talk.pptx"
        notes = lens.disk_review(self.plan,self.inp,self.out).slides[0].notes_slide.notes_text_frame.text
        self.assertNotIn("问答预案",notes)
        self.assertIn("How representative was the sampling?",notes)
        self.assertIn("## Slide 1",(self.out/"speaker_notes.md").read_text("utf-8"))
        self.assertIn("The direction depends",(self.out/"briefing.md").read_text("utf-8"))
        self.assertEqual(len(json.loads((self.out/"plume_links.json").read_bytes())),3)
        deck.write_bytes(repack(deck.read_bytes(),lambda k,v:v.replace(b'val="autoZero"',b'val="max"',1)
                                if k.endswith("chart1.xml") else v))
        with self.assertRaisesRegex(ValueError,"autoZero"):
            lens.disk_review(self.plan,self.inp,self.out)

    def test_seed_profile_potx_and_adaptation(self):
        if not stage.Presentation:
            self.assertIn("python-pptx",str(self.produce()))
            return
        seed = stage.Presentation()
        for n in ("First launch","Second launch"):
            slide = seed.slides.add_slide(seed.slide_layouts[0])
            slide.shapes.title.text = n
        src = self.inp/"starter.pptx"
        seed.save(src)
        template = self.inp/"sky.potx"
        def convert(k,v):
            if k=="[Content_Types].xml":
                return v.replace(b"presentationml.presentation.main+xml",b"presentationml.template.main+xml")
            return re.sub(rb"<a:(?:normAutofit|spAutoFit)[^>]*/>",b"<a:noAutofit/>",v) if k.endswith(".xml") else v
        template.write_bytes(repack(src.read_bytes(),convert))
        self.plan.update(seed_deck=src.name,skin=template.name,face="Test Missing Typeface")
        self.rows[0]["seed_leaf"] = 2
        state = self.produce()
        self.assertEqual(state.get("view"),"wire",state)
        profile = json.loads((self.out/"sky_frame.json").read_bytes())
        self.assertEqual(profile["seed_sha256"],hashlib.sha256(src.read_bytes()).hexdigest())
        self.assertIn("Second launch",(self.out/"flight_changes.csv").read_text("utf-8"))
        self.assertEqual(lens.locks(template),lens.locks(self.out/"talk.pptx"))
        self.assertIn("Test Missing Typeface",profile["fonts"])

    def test_two_figures_and_top_figure_remain_native(self):
        e = lens.pdf_engine()
        if not e or not stage.Presentation:
            self.assertTrue(callable(lens.crop_png))
            return
        path = self.inp/"dual.pdf"
        with e.open() as pdf:
            page = pdf.new_page(width=500,height=400)
            page.insert_text((15,20),DATA)
            page.insert_text((15,40),MAP)
            page.insert_text((15,60),OLD)
            page.draw_rect((40,130,160,230),fill=(0,0,.9))
            page.draw_rect((320,130,450,260),fill=(.2,.5,.7))
            pdf.save(path)
        self.plan["paper"] = path.name
        self.rows[1].update(flow_shape="twin_sounding",crop=[.05,.25,.45,.75],peer_crop=[.55,.25,.95,.75])
        self.rows[2].update(flow_shape="cloudbank",crop=[.05,.25,.95,.75])
        data = self.produce()
        self.assertEqual(data.get("view"),"wire",data)
        deck = lens.disk_review(self.plan,self.inp,self.out)
        self.assertEqual([sum(o._element.tag==lens.qn("p:pic") for o in s.shapes) for s in deck.slides],[0,2,1])

    def test_kpi_strip_left_facts_and_right_native_evidence(self):
        row = self.rows[0]
        row.update(kpi=["East -3","West 7 nmol/m2/s"],facts=["Opposite signs","Clear skies"],
                   speech=dict(launch="Locate the sampling sites.",signal="Read the vertical flux convention.",
                               horizon="The sample excludes cloud cover.",questions="Could wind direction matter?"))
        table = dict(row,point="The west site has positive flux",flow_shape="peak_reading",
                     peak_text="West 7 nmol/m2/s",grid=[["Site","Flux"],["East","-3"],["West","7"]])
        del table["bars"], table["kpi"]
        self.plan.update(slides=[row,table],seconds=80)
        engine = lens.pdf_engine()
        if engine:
            self.plan.update(paper="evidence.pdf",seconds=120)
            with engine.open() as doc:
                page = doc.new_page(width=360,height=360)
                page.insert_text((10,24),DATA,fontsize=8)
                page.draw_line((90,100),(260,260),color=(0,0,1),width=3)
                doc.save(self.inp/self.plan["paper"])
            cropped = dict(row,kpi="East -3",point="East records negative exchange",crop=[.25,.25,.75,.75])
            del cropped["bars"]
            self.plan["slides"].append(cropped)
        state = self.produce()
        if not stage.Presentation:
            return self.assertIn("python-pptx",str(state))
        deck = lens.disk_review(self.plan,self.inp,self.out)
        self.assertFalse(state["contrast"]["failures"])
        self.assertEqual(lens.projection(self.out/"talk.pptx",deck,self.work,True),("wire",[]))
        for slide in deck.slides:
            cells = {s.name:s for s in slide.shapes if s.has_text_frame}
            evidence, = [s for s in slide.shapes if not s.has_text_frame]
            left = cells["observations"]
            self.assertLess(left.left+left.width,evidence.left)
            self.assertEqual(len(left._element.xpath(".//a:buChar")),2)
            self.assertEqual(len(slide.notes_slide.notes_text_frame.paragraphs),4)
            for name,metric in cells.items():
                if name.startswith("metric"):
                    self.assertLess(cells["thesis"].top+cells["thesis"].height,metric.top)
                    self.assertLess(metric.top+metric.height,min(left.top,evidence.top))
        self.assertTrue(any(s.has_chart for s in deck.slides[0].shapes))
        tbl = next(s.table for s in deck.slides[1].shapes if s.has_table)
        for j in range(2):
            for i,sides in enumerate(({"lnT","lnB"},set(),{"lnB"})):
                tc = tbl.cell(i,j)._tc
                self.assertEqual({n.tag.split("}")[-1] for n in tc.xpath("./a:tcPr/*[a:solidFill]")},sides)
        if engine:
            picture = next(s for s in deck.slides[2].shapes if s._element.tag==lens.qn("p:pic"))
            self.assertEqual(picture.image.dpi,(300,300))
            self.assertEqual(picture.image.size,(750,750))
        self.assertEqual(json.loads((self.out/"evidence_map.json").read_bytes())[0]["kpi"],row["kpi"])
        next(s for s in deck.slides[0].shapes if s.name=="metric2").text_frame.text = "West 70 nmol/m2/s"
        deck.save(self.out/"talk.pptx")
        with self.assertRaisesRegex(ValueError,"漂移"):
            lens.disk_review(self.plan,self.inp,self.out)

    def test_composite_still_checks_numbers_and_single_right_slot(self):
        for extra in (dict(kpi="West 70 nmol/m2/s"),dict(kpi="West 7 ppb"),dict(kpi="East 7"),
                      dict(kpi="East -3",grid=[["Site","Flux"],["East","-3"]]),
                      dict(kpi=["", "West 7"]),dict(kpi="East -3",peak_text="West 7")):
            plan = copy.deepcopy(self.plan)
            plan["slides"][0].update(extra)
            with self.subTest(extra=extra),self.assertRaises(ValueError):
                lens.check_outline(plan,[self.paper.read_text()],"AER-948")

    def test_peak_card_and_evidence_tamper(self):
        self.rows[0].pop("bars")
        self.rows[0].update(flow_shape="peak_reading",peak_text="7 nmol/m2/s")
        self.produce()
        if not stage.Presentation:
            self.assertTrue((self.out/"briefing.md").is_file())
            return
        link = self.out/"plume_links.json"
        data = json.loads(link.read_bytes())
        data[0]["leaf"] = 2
        link.write_bytes(json.dumps(data).encode())
        from argparse import Namespace
        args = Namespace(job=self.job,inp=self.inp,out=self.out,work=self.work,wire=True)
        with self.assertRaisesRegex(ValueError,"逐页科学证据"):
            lens.revisit(args)

    def test_speaker_notes_evidence_and_wcag_roundtrip(self):
        state = self.produce()
        if not stage.Presentation:
            return self.assertIn("python-pptx",str(state))
        deck = stage.Presentation(self.out/state["product"])
        notes = (self.out/"speaker_notes.md").read_text("utf-8")
        self.assertEqual(notes,lens.speaker_book(deck))
        for slide in deck.slides:
            body = slide.notes_slide.notes_text_frame
            self.assertEqual(len(body.paragraphs),4)
            self.assertIn(body.text,notes)
        evidence = json.loads((self.out/"evidence_map.json").read_bytes())
        self.assertEqual(evidence[0]["quote"],DATA)
        self.assertEqual(evidence[0]["sha256"],hashlib.sha256(self.paper.read_bytes()).hexdigest())
        self.assertIn("chart",[s["kind"] for s in evidence[0]["shapes"]])
        self.assertTrue((self.out/"reproduce.py").is_file())
        self.assertGreaterEqual(state["contrast"]["min_ratio"],4.5)
        self.assertGreater(state["contrast"]["checked"],len(deck.slides))
        slide = deck.slides[0]
        slide.shapes.title.text_frame.paragraphs[0].runs[0].font.color.rgb = stage.RGBColor.from_string(lens.canvas(slide)[0])
        result = lens.contrast_audit(deck)
        self.assertEqual(result["min_ratio"],1)
        self.assertIn("对比度",str(result["failures"]))
        (self.out/"speaker_notes.md").write_bytes(b"not the delivered notes")
        with self.assertRaisesRegex(ValueError,"四段讲稿"):
            lens.disk_review(self.plan,self.inp,self.out)

    def test_table_contrast_and_timeout_warning(self):
        self.rows[2]["grid"] = [["Method","Error"],["RMSE","4 ppb"]]
        self.produce()
        if not stage.Presentation:
            return self.assertIsNone(stage.Presentation)
        prs = stage.Presentation(self.out/"talk.pptx")
        cell = next(s.table.cell(0,0) for s in prs.slides[2].shapes if s.has_table)
        cell.text_frame.paragraphs[0].runs[0].font.color.rgb = cell.fill.fore_color.rgb
        self.assertIn("对比度",str(lens.contrast_audit(prs)["failures"]))
        with patch.dict(os.environ,SOFFICE_TIMEOUT="30"),patch.object(lens.shutil,"which",side_effect=lambda cmd: "libreoffice" if cmd=="libreoffice" else None), \
                patch.object(lens,"pdf_engine",return_value=object()), \
                patch.object(lens.subprocess,"run",side_effect=subprocess.TimeoutExpired("soffice",30)) as export:
            self.assertEqual(stage.deliver(self.job,self.inp,self.work,self.out),0)
            self.assertEqual(export.call_args.kwargs["timeout"],30)
            self.assertEqual(export.call_args.args[0][0],"libreoffice")
            del os.environ["SOFFICE_TIMEOUT"]
            lens.projection(self.out/"talk.pptx",prs,self.work)
            self.assertEqual(export.call_args.kwargs["timeout"],90)
        state = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual(state["status"],"completed")
        self.assertTrue(state["warnings"])
        self.assertFalse((self.out/"proof.pdf").exists())

    def test_polish_function_copy_and_cli(self):
        if not stage.Presentation:
            self.assertTrue(callable(stage.polish_and_audit_deck))
            return
        self.produce()
        original = self.out/"talk.pptx"
        skin = self.inp/"skin.pptx"
        skin.write_bytes(original.read_bytes())
        def inject(k,v):
            if k.endswith("slide1.xml"):
                return v.replace(b"<a:noAutofit/>",b'<a:normAutofit fontScale="90000"/>',1).replace(
                    b"<a:noAutofit/>",b'<a:spAutoFit/>',1)
            return v
        original.write_bytes(repack(original.read_bytes(),inject))
        before = original.read_bytes()
        with patch.object(lens.shutil,"which",return_value=None):
            report = lens.polish_and_audit_deck(original,skin,self.work)
        self.assertEqual(report["removed"],2,report)
        self.assertFalse(report["remaining"])
        self.assertEqual(report["template_sha256"],report["deck_sha256"])
        self.assertEqual(before,original.read_bytes())
        lens.envelope(Path(report["path"]),skin)
        bad = stage.Presentation(original)
        bad.slides[0].shapes.title.left = -20000
        bad.slide_width += 80000
        bad.save(original)
        original.write_bytes(repack(original.read_bytes(),lambda k,v:v+b" " if k.endswith("theme1.xml") else v))
        run = subprocess.run([sys.executable,"-B","-X","utf8",stage.__file__,"polish_and_audit_deck",
                              original,skin,self.work],capture_output=True,env=dict(os.environ,PATH=""))
        self.assertEqual(run.returncode,2,run.stderr)
        bad_report = json.loads(run.stdout)
        self.assertTrue(bad_report["drift"] and bad_report["overflow"])
        self.assertIn("画幅",str(bad_report))


if __name__ == "__main__":
    unittest.main()
