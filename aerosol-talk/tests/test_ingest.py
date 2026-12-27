import sys
sys.dont_write_bytecode = True

import json
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import plume_index as plume
from flight_io import sources

try:
    import pymupdf as pdf
except ImportError:
    pdf = None


class MaterialIndex(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.input = Path(scratch.name) / "input"
        self.work = Path(scratch.name) / "work"
        self.input.mkdir()
        self.work.mkdir()

    def test_brief_is_advisory_and_per_slide_is_not_total(self):
        task = "Based on template.pptx, ~45 seconds per slide"
        self.assertEqual(plume.brief_constraints(task), {"seconds_per_slide": 45})
        task = "面向博士生，建议用英文汇报，6 页，每页约 30 秒，总计 3 分钟，输出名为 test.pptx。"
        hints = plume.brief_constraints(task)
        self.assertEqual(hints, dict(audience="博士生", language="en", slide_count=6,
                                     seconds_per_slide=30, seconds=180, output_name="test.pptx"))
        self.assertEqual(plume.detect_language("请用中文演讲", ["The abstract."]), "zh")
        self.assertEqual(plume.detect_language("", ["We measured the flux."]), "en")
        self.assertEqual(plume.detect_language("template.pptx", ["原文仅含汉字。"]), "zh")
        draft = dict(seconds=45, slides=[{}])
        plume.prepare_case(draft, ["A sample."], {"output_contract": {"language": "zh"}})
        self.assertEqual(draft["slides"][0]["language"], "zh")
        draft = dict(seconds=45, slides=[{}])
        plume.prepare_case(draft, ["A sample."], {"task": "请用中文汇报"})
        self.assertEqual(draft["language"], "zh")

    def test_partial_speech_density_and_only_missing_clocks(self):
        plan = dict(seconds=32, slides=[dict(clock=11), {}, {}])
        plume.prepare_plan(plan, ["An English manuscript."])
        self.assertEqual([r["clock"] for r in plan["slides"]], [11, 11, 10])
        row = plan["slides"][1]
        row.update(role="result", point="Observed difference", speech={"signal": "Check attribution."},
                   facts=["a" * 70] * 4, crop="auto")
        self.assertEqual(plume.notes(row), "Key finding · Check attribution.")
        warnings = []
        plume.complementary(row, warnings, 2)
        self.assertIn("260", warnings[0])
        row.pop("crop")
        plume.complementary(row, warnings, 2)
        self.assertEqual(len(warnings), 1)
        row["speech"] = {}
        with self.assertRaises(ValueError):
            plume.notes(row)
        with self.assertRaises(ValueError):
            plume.prepare_plan(dict(seconds=2, slides=[dict(clock=2), {}]), ["Text."])

    def test_auxiliary_data_and_corrupt_files_do_not_modify_input(self):
        paper = self.input / "main.txt"
        paper.write_text("Data were collected at the observatory.", encoding="utf-8")
        (self.input / "counts.csv").write_text('panel,"a,b"\nA,7\n', encoding="utf-8")
        (self.input / "trace.tsv").write_text("site\tresponse\nwest\t12.40\n", encoding="utf-8")
        (self.input / "measure.json").write_text('{"dose": 2.50}', encoding="utf-8")
        (self.input / "broken.json").write_bytes(b"{")
        (self.input / "corrupt.pdf").write_bytes(b"invalid PDF")
        (self.input / "bad.png").write_bytes(b"not an image")
        (self.input / "task.md").write_text("Use English slides", encoding="utf-8")
        before = sources(self.input)
        index, lines = plume.digest_index(self.input, self.work, {}, "", {})
        self.assertEqual(index["brief_constraints"]["language"], "en")
        self.assertEqual(before, sources(self.input))
        self.assertEqual(index, json.loads((self.work / "column_air.json").read_bytes()))
        self.assertEqual(index["paper"], "main.txt")
        docs = {a["paper"]: a for a in index["attachments"]}
        self.assertEqual(docs["counts.csv"]["pages"][0]["columns"], ["panel", "a,b"])
        self.assertEqual(docs["trace.tsv"]["pages"][0]["data_rows"], 1)
        self.assertIn("2.50", docs["measure.json"]["pages"][0]["body"])
        for filename in ("broken.json", "corrupt.pdf", "bad.png"):
            self.assertTrue(any(filename in warning for warning in index["warnings"]))
        self.assertIn("brief_constraints", "\n".join(lines))
        self.assertNotIn(self.input.parent.name, str(index["warnings"]))
        relocated = self.work / "relocated"
        relocated.mkdir()
        for path in self.input.iterdir():
            (relocated / path.name).write_bytes(path.read_bytes())
        self.assertEqual(plume.inventory(relocated, {"paper": "main.txt"}), index)

    @unittest.skipUnless(pdf, "PyMuPDF required")
    def test_two_column_order_rotated_vectors_and_raster_caption(self):
        source = self.input / "figure.pdf"
        with pdf.open() as doc:
            page = doc.new_page(width=520, height=480)
            for y in (30, 55):
                page.insert_text((270, y), f"Right line {y}")
                page.insert_text((20, y), f"Left line {y}")
            page.draw_rect((25, 120, 215, 235), color=(0, 0, 1))
            page.draw_line((25, 190), (215, 160), width=2)
            page.insert_text((25, 251), "Figure 1. Trend and range")
            image = page.get_pixmap(clip=pdf.Rect(25, 120, 215, 235)).tobytes("png")
            page.insert_image((270, 120, 460, 235), stream=image)
            page.insert_text((270, 251), "Fig. 2 Observed values")
            page.set_rotation(90)
            doc.save(source)
        index, details = plume.digest_index(self.input, self.work, {}, "", {})
        first = index["pages"][0]
        self.assertLess(first["body"].index("Left line 55"), first["body"].index("Right line 30"))
        candidates = {r["type"]: r for r in first["figure_candidates"]}
        self.assertIn("Figure 1.", candidates["vector"]["caption"])
        self.assertIn("Fig. 2", candidates["raster"]["caption"])
        self.assertIn("figure_candidates", "\n".join(details))
        self.assertEqual([first["body"]], plume.page_text(source))
        with pdf.open(source) as doc:
            page = doc[0]
            bbox = plume.figure_box(page, {"cite": "Fig. 1 (p. 1)"}, pdf)
            normalized = [v / size for v, size in zip(bbox, (480, 520, 480, 520))]
            self.assertEqual(candidates["vector"]["crop"], normalized)
            self.assertTrue(all(0 <= v <= 1 for v in normalized))

    @unittest.skipUnless(pdf, "PyMuPDF required")
    def test_disjoint_bars_share_caption_and_keep_neighbor_separate(self):
        from talk_lens import crop_png
        source = self.input / "bars.pdf"
        with pdf.open() as doc:
            page = doc.new_page(width=520, height=350)
            for x, top in ((40, 70), (90, 140), (140, 120), (190, 95)):
                page.draw_rect((x, top, x + 24, 220), fill=(.05,.45,.7))
            page.insert_text((37, 239), "Fig. 1. Response")
            page.draw_rect((264, 60, 470, 220), color=(.3,.2,.8))
            page.insert_text((264, 239), "Figure 2. Adjacent panel")
            doc.save(source)
        candidates = plume.source_index(source)["pages"][0]["figure_candidates"]
        self.assertEqual(len(candidates), 2)
        box = next(c["crop"] for c in candidates if c["caption"].startswith("Fig. 1"))
        self.assertLess(box[0] * 520, 40)
        self.assertGreater(box[2] * 520, 214)
        self.assertLess(box[2] * 520, 264)
        row = {"leaf": 1, "cite": "Figure 1", "crop": "auto"}
        auto = pdf.Pixmap(crop_png(source, row))
        manual = pdf.Pixmap(crop_png(source, dict(row, crop=box)))
        self.assertEqual((auto.xres, auto.yres), (300, 300))
        self.assertEqual(auto.samples, manual.samples)

    @unittest.skipUnless(pdf, "PyMuPDF required")
    def test_mixed_pdf_collection_preserves_physical_page_numbers(self):
        import claim_stage
        with pdf.open() as doc:
            p = doc.new_page()
            p.draw_rect((60, 80, 200, 150), fill=(.1,.3,.8))
            doc.save(self.input / "scan.pdf")
            doc.save(self.input / "private.pdf", encryption=pdf.PDF_ENCRYPT_AES_256,
                     user_pw="test", owner_pw="owner")
            p = doc.new_page()
            p.insert_text((35, 55), "The measured value increased by 12% during the observation.")
            doc.save(self.input / "sample.pdf")
        (self.input / "damaged.pdf").write_bytes(b"unreadable")
        (self.input / "template.pptx").write_bytes(b"bad template")
        plan = claim_stage.infer_plan({"case_id": "sample-case"}, "template.pptx", self.input)
        self.assertEqual(plan["paper"], "sample.pdf")
        self.assertNotIn("skin", plan)
        self.assertEqual(plan["slides"][0]["leaf"], 2)
        index, _ = plume.digest_index(self.input, self.work, {}, "", {})
        self.assertEqual(index["paper"], "sample.pdf")
        self.assertEqual([p["leaf"] for p in index["pages"]], [1, 2])
        self.assertFalse(index["pages"][0]["body"])
        self.assertIn("12%", index["pages"][1]["body"])
        self.assertIn("sample.pdf · 第 1 页无文本层", str(index["warnings"]))
        self.assertIn("template.pptx · 模板或起始稿损坏", str(index["warnings"]))

    @unittest.skipUnless(pdf, "PyMuPDF required")
    def test_scanned_encrypted_and_standalone_images(self):
        with pdf.open() as doc:
            p = doc.new_page(width=220, height=160)
            p.draw_rect((25, 20, 135, 110), color=(0, .3, .4), fill=(.8, .9, .7))
            pix = p.get_pixmap()
            pix.save(self.input / "panel.png")
            doc.save(self.input / "scan.pdf")
            doc.save(self.input / "locked.pdf", encryption=pdf.PDF_ENCRYPT_AES_256,
                     user_pw="test", owner_pw="owner")
        (self.input / "paper.md").write_bytes(b"A measured effect.")
        index = plume.inventory(self.input, {"paper": "paper.md"})
        self.assertIn("无文本层", str(index["warnings"]))
        self.assertIn("加密 PDF", str(index["warnings"]))
        image = next(x for x in index["attachments"] if x["paper"] == "panel.png")
        self.assertEqual(image["image"]["width"], 220)
        self.assertEqual(image["pages"][0]["figure_candidates"][0]["crop"], "panel.png")
        self.assertEqual(pdf.Pixmap(plume.image_png(self.input / "panel.png")).samples, pix.samples)
        from PIL import Image
        from talk_lens import crop_png
        with Image.open(self.input / "panel.png") as png:
            png.save(self.input / "panel.jpg", format="JPEG")
        png_bytes = crop_png(self.input / "paper.md", {"crop": "panel.jpg"}, self.input)
        self.assertEqual(pdf.Pixmap(png_bytes).width, 220)
        with self.assertRaisesRegex(ValueError, "超出"):
            crop_png(self.input / "paper.md", {"crop": "../other.png"}, self.input)


if __name__ == "__main__":
    unittest.main()
