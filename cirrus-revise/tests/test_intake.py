import io, json, subprocess, sys, tempfile, unittest
from pathlib import Path

S = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0, str(S))
from flight_io import load_json, sources
from source_intake import compose_hint, extract, inventory, target_seconds


class Intake(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=S.parent/"tests")
        self.addCleanup(tmp.cleanup)
        self.inbox, self.work, self.out = (Path(tmp.name)/s for s in ("input", "work", "output"))
        self.inbox.mkdir()
        self.work.mkdir()
        self.options = ["--input", str(self.inbox), "--work", str(self.work), "--output", str(self.out)]

    def cli(self, command, *more):
        proc = subprocess.run([sys.executable, "-B", S/"slide_suture.py", command, *self.options, *more], capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(self.out.exists())

    def test_paper_digest_and_cumulative_extraction(self):
        import pymupdf as pdf
        from PIL import Image
        raw = io.BytesIO()
        Image.new("RGB", (90, 30), "teal").save(raw, "PNG")
        with pdf.open() as doc:
            p = doc.new_page(width=300, height=200)
            p.insert_text((30, 25), "1 Results")
            p.insert_image((60, 50, 240, 110), stream=raw.getvalue())
            doc.new_page(width=300, height=200).draw_rect((10, 12, 70, 55), fill=(0, .3, .4))
            doc.set_toc([[1, "Results", 1], [1, "Plots", 2]])
            doc.save(self.inbox/"paper.pdf")
        before = sources(self.inbox)
        self.cli("digest")
        job = load_json(self.work/"suture.starter.json")
        self.assertEqual(job["route"], "compose")
        self.assertNotIn("basis", job)
        paper = load_json(self.work/"material_index.json")["paper.pdf"]
        self.assertEqual((paper["page_count"], paper["toc"][1]), (2, [1, "Plots", 2]))
        self.assertIn("Results", paper["pages"][0]["summary"])
        bitmap, = paper["pages"][0]["images"]
        self.assertEqual((bitmap["width"], bitmap["height"], bitmap["aspect_ratio"]), (90, 30, 3))
        self.assertIn("xref", (self.work/"digest.md").read_text("utf-8"))
        self.cli("extract")
        self.cli("extract", "--pdf", "paper.pdf", "--page", "2", "--rect", "0", "0", "90", "60", "--dpi", "240")
        images = load_json(self.work/"figures/manifest.json")["figures"]
        self.assertEqual([i["kind"] for i in images], ["pdf", "crop"])
        for item, expected in zip(images, [(90, 30), (300, 200)]):
            with Image.open(self.work/item["path"]) as im:
                self.assertEqual(im.size, expected)
        self.assertEqual(before, sources(self.inbox))
        for page, side in [("0", "5"), ("3", "5"), ("2", "500")]:
            with self.assertRaises(ValueError):
                extract([*self.options, "--pdf", "paper.pdf", "--page", page, "--rect", "0", "0", side, "60"])
        with self.assertRaises(ValueError):
            extract([*self.options, "--work", str(self.inbox/"nested")])
        with self.assertRaises(ValueError):
            extract([*self.options, "--work", str(self.out)])

    def test_workorder_template_layouts_media(self):
        from PIL import Image
        from pptx import Presentation
        from pptx.util import Inches
        Image.new("RGB", (63, 21), "blue").save(self.inbox/"fig.jpg")
        deck = Presentation()
        deck.save(self.inbox/"campus.pptx")
        pg = deck.slides.add_slide(deck.slide_layouts[6])
        pg.shapes.add_picture(str(self.inbox/"fig.jpg"), Inches(1), Inches(1))
        deck.save(self.inbox/"draft.pptx")
        (self.inbox/"case.json").write_bytes(b'{"case_id":"deck"}')
        (self.inbox/"task.md").write_bytes("将原稿按指定模板重构。".encode())
        (self.inbox/"artifacts").mkdir()
        order = dict(target_template="campus.pptx", starting_deck="draft.pptx", audience="研究生",
                     limits=dict(duration_minutes=2.5, slide_count=5))
        key = "artifacts/slide-workorder.json"
        (self.inbox/key).write_bytes(json.dumps(order).encode())
        self.cli("digest")
        job = load_json(self.work/"suture.starter.json")
        self.assertEqual((job["route"], job["basis"], job["reference_deck"]), ("compose", "campus.pptx", "draft.pptx"))
        self.assertEqual(job["target_seconds"], 150)
        self.assertIsNone(compose_hint({}, "无需使用模板", self.inbox, ["campus.pptx", "draft.pptx"]))
        data = load_json(self.work/"material_index.json")
        self.assertEqual(data[key]["workorder"], order)
        self.assertEqual(data["fig.jpg"]["aspect_ratio"], 3)
        self.assertEqual([x["layout"] for x in data["campus.pptx"]["layouts"]], list(range(1, len(deck.slide_layouts)+1)))
        self.assertIn(dict(idx=0, type="ctrTitle"), data["campus.pptx"]["layouts"][0]["placeholders"])
        part, = data["draft.pptx"]["media"]
        self.cli("extract")
        item, = load_json(self.work/"figures/manifest.json")["figures"]
        self.assertEqual(item["part"], part)
        self.assertEqual((self.work/item["path"]).read_bytes(), (self.inbox/"fig.jpg").read_bytes())

    def test_tabular_headers_and_units(self):
        from openpyxl import Workbook
        (self.inbox/"obs.csv").write_bytes("站点,温度（℃）,降水量/mm\nA,28,35".encode())
        (self.inbox/"obs.tsv").write_bytes(b"site\twind\nunit\tm/s\nA\t3")
        (self.inbox/"obs.json").write_bytes(b'{"columns":[{"name":"pressure","unit":"Pa"}],"data":[[95000]]}')
        book = Workbook()
        book.active.append(["site", "Yield [%]"])
        book.create_sheet("Time").append(["Time (s)"])
        book.save(self.inbox/"obs.xlsx")
        inventory(self.inbox, self.work)
        info = load_json(self.work/"material_index.json")
        self.assertEqual(info["obs.csv"]["units"], {"温度（℃）": "℃", "降水量/mm": "mm"})
        self.assertEqual(info["obs.tsv"]["units"], {"wind": "m/s"})
        self.assertEqual(info["obs.json"]["units"], {"pressure": "Pa"})
        self.assertEqual(info["obs.xlsx"]["sheets"]["Time"]["units"], {"Time (s)": "s"})
        self.assertEqual(info["obs.xlsx"]["sheets"]["Sheet"]["headers"], ["site", "Yield [%]"])
        self.assertIsNone(target_seconds(self.inbox))
