"""End-to-end checks for review records, graceful projection and contract boundaries."""
import sys
import json
import subprocess
import unittest
from argparse import Namespace
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from flight_io import air_space, load_json
import claim_stage as stage
import talk_lens as lens


@unittest.skipUnless(stage.Presentation, "requires python-pptx")
class Delivery(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = stack.enter_context(air_space())
        self.src, self.work, self.out = root/"src", root/"work", root/"out"
        self.job = root/"talk.json"
        self.src.mkdir()
        self.quote = "Rainfall was 21 mm at Station A and 15 mm at Station B."
        (self.src/"paper.txt").write_bytes(self.quote.encode())
        self.case = dict(case_id="R-990", constraints={"language":"en"})
        self.row = dict(leaf=1, role="result", cite="Methods", quote=self.quote,
                        point="Rainfall varied across locations", speech={"signal":"Identify each station before comparing rainfall."})
        self.plan = dict(paper="paper.txt", seconds=3, author_comment="Not a public assertion",
                         slides=[self.row, dict(self.row,point="Station A recorded 21 mm",cite="Table 7 (p. 2)")])

    def build(self, code=0, wire=True):
        (self.src/"case.json").write_bytes(json.dumps(self.case).encode())
        self.job.write_bytes(json.dumps(self.plan).encode())
        actual = stage.deliver(self.job,self.src,self.work,self.out,wire)
        packet = load_json(self.out/"result.json")
        self.assertEqual(actual,code,packet.get("uncertainty"))
        return packet

    def test_advisory_pacing_limitations_and_locators(self):
        packet = self.build()
        self.assertEqual([x["clock"] for x in packet["pacing_audit"]],[2,1])
        self.assertTrue(packet["pacing_audit"][1]["over_budget"])
        self.assertTrue(packet["storyline_audit"]["needs_review"])
        repairs = packet["repair_plan"]
        self.assertTrue(all({"page","category","severity","detail","suggested_action"}<=set(x) for x in repairs))
        self.assertTrue({"pacing","storyline","evidence","wireframe"} <= {x["category"] for x in repairs})
        self.assertTrue(any("Table 7" in x["detail"] and x["page"]==2 for x in repairs))
        self.assertFalse(any("Methods" in x["detail"] for x in repairs))
        self.row["air_limit"] = "仅限本次观测条件"
        self.assertEqual(self.build()["storyline_audit"]["limitation_pages"],[1])
        self.out = self.out.parent/"invalid"
        self.plan["slides"][1]["point"] = "Station A recorded 15 mm"
        fault, = [r for r in self.build(2)["repair_plan"] if r["severity"]=="error"]
        self.assertEqual((fault["page"],fault["category"]),(2,"evidence"))

    def test_wireframes_are_labelled_and_hashed(self):
        from PIL import Image
        with patch.object(lens.shutil,"which",return_value=None):
            packet = self.build(wire=False)
        self.assertEqual(packet["view"],"wire")
        self.assertFalse((self.out/"proof.pdf").exists())
        for i in (1,2):
            name = f"previews/slide-{i:03d}.png"
            self.assertIn(name,packet["artifacts"])
            self.assertIn("WIREFRAME ONLY",(self.work/f"wire-{i}.svg").read_text("utf8"))
            self.assertEqual((self.work/name).read_bytes(),(self.out/name).read_bytes())
            with Image.open(self.out/name) as image:
                self.assertIn(f"WIREFRAME ONLY   /   SLIDE {i:03d}",image.info["Description"])
                self.assertGreater(image.width,1000)
                self.assertGreater(len(image.crop((0,0,500,50)).getcolors(65536)),2)

    def test_windows_export_timeout_and_mandatory_pdf(self):
        self.case["output_contract"] = dict(required_files=["talk.pptx","proof.pdf"])
        with patch.object(lens.shutil,"which",side_effect=lambda name: name if name=="soffice.com" else None), \
                patch.object(lens,"pdf_engine",return_value=object()), \
                patch.object(lens.subprocess,"run",side_effect=subprocess.TimeoutExpired("soffice.com",90)) as export:
            packet = self.build(2,False)
        self.assertEqual(export.call_args.args[0][0],"soffice.com")
        self.assertEqual(packet["status"],"partial")
        self.assertIn("proof.pdf",packet["output_contract_check"]["missing_files"])
        self.assertTrue((self.out/"previews/slide-002.png").is_file())
        self.assertIn("超时",str(packet["warnings"]))
        self.assertTrue(any(r["severity"]=="error" and r["category"]=="contract" for r in packet["repair_plan"]))

    def test_only_severe_geometry_blocks_completion(self):
        for issue in ("第1页 thesis 文本框溢出或缺字","第2页投影文字交叠"):
            self.assertFalse(lens.serious(issue))
        with patch.object(lens,"projection",return_value=("pdf",["第2页投影文字交叠"])):
            soft = self.build(wire=False)
        self.assertEqual(soft["status"],"completed")
        self.assertIn("typography",{r["category"] for r in soft["repair_plan"]})
        # Use an independent destination so rollback does not mask this fresh failure.
        self.out = self.out.parent/"other"
        for issue in ("PDF 页数有异","第2页无有效图文","第1页投影越界"):
            with self.subTest(issue=issue), patch.object(lens,"projection",return_value=("pdf",[issue])):
                packet = self.build(2,False)
                self.assertEqual(packet["status"],"partial")
                self.assertIn(issue,packet["uncertainty"])
                self.assertIn("error",{r["severity"] for r in packet["repair_plan"]})

    def test_actual_pdf_blank_and_image_only_pages(self):
        engine = lens.pdf_engine()
        if not engine:
            self.skipTest("requires PyMuPDF")
        self.build()
        def export(argv,**kwargs):
            directory = Path(argv[argv.index("--outdir")+1])
            with engine.open() as pdf:
                pdf.new_page()
                page = pdf.new_page()
                page.draw_rect((50,50,140,160),fill=(0,.4,.8))
                pdf.save(directory/"talk.pdf")
        with patch.object(lens.shutil,"which",return_value="soffice"),patch.object(lens.subprocess,"run",side_effect=export):
            mode,issues = lens.projection(self.out/"talk.pptx",stage.Presentation(self.out/"talk.pptx"),self.work)
        self.assertEqual(mode,"pdf")
        self.assertEqual([i for i in issues if lens.serious(i)],["第1页无有效图文"])

    def test_readback_recalculates_across_physical_pages(self):
        other = "The historical reading was 12 mm."
        (self.src/"paper.txt").write_bytes((self.quote+"\f"+other).encode())
        self.row.update(point="Rainfall exceeded the reference by 9 mm",drift_math=[dict(
            readings=dict(current="21.0",older=dict(value="12",unit="mm",leaf=2,quote=other)),
            rule="current-older",answer="9.0",unit="mm")])
        packet = self.build()
        proof = packet["recalculation"][0]["calculations"][0]
        self.assertEqual(proof["operands"]["older"]["leaf"],2)
        self.assertEqual(proof,load_json(self.out/"evidence_map.json")[0]["recalculation"][0])
        proof["recomputed"] = "99.0"
        (self.out/"result.json").write_bytes(json.dumps(packet).encode())
        with self.assertRaisesRegex(ValueError,"复算记录漂移"):
            lens.revisit(Namespace(inp=self.src,out=self.out,work=self.work,job=self.job,wire=True))

    def test_validated_side_image_and_source_integrity(self):
        from PIL import Image
        folder = self.src/"figures"
        folder.mkdir()
        img = folder/"reading.jpg"
        Image.new("RGB",(144,90),"#177083").save(img)
        self.row.update(crop="figures/reading.jpg")
        packet = self.build()
        self.assertIn("figures/reading.jpg",packet["sources"])
        Image.new("RGB",(144,90),"#a77711").save(img)
        with self.assertRaisesRegex(ValueError,"原图和裁图区域不符"):
            lens.disk_review(self.plan,self.src,self.out)
        with self.assertRaisesRegex(ValueError,"超出指定目录"):
            lens.crop_png(self.src/"paper.txt",dict(self.row,crop="../specimen.jpg"),self.src)

