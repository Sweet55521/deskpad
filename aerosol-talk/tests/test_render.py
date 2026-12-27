import sys
import copy
import io
import unittest
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import claim_stage as stage
import chart_review
import talk_lens as lens
from flight_io import air_space


class ChartAndLayout(unittest.TestCase):
    def test_series_shape_and_numeric_strings(self):
        source = dict(levels=["East", "West"], unit="ppb", values=["−2.300", "4.10"])
        self.assertEqual([str(v) for v in chart_review.series_data(source)[0][1]], ["-2.300", "4.10"])
        group = dict(name="Control", values=[1, 2])
        for extra in (dict(series=[group, group]), dict(type="scatter"), dict(values=[True, 1]),
                      dict(values=["NaN", 2]), dict(values=[1]), dict(levels=["East", "East"])):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                chart_review.series_data(dict(source, **extra))
        for groups in ([group], [group, group], [dict(group, name=str(i)) for i in range(5)]):
            with self.assertRaises(ValueError):
                chart_review.series_data(dict(levels=source["levels"], unit="ppb", series=groups))

    @unittest.skipUnless(stage.Presentation, "python-pptx unavailable")
    def test_all_native_chart_types_and_series(self):
        for kind in ("column", "bar", "line"):
            for count in (1, 2, 4):
                with self.subTest(kind=kind, count=count):
                    bars = dict(type=kind, levels=["East", "West"], unit="ppb")
                    if count == 1:
                        bars.update(values=["-1.00", "4.60"])
                    else:
                        bars.update(series=[dict(name="Set "+str(i), values=[i, "-3.20"]) for i in range(count)])
                    prs = stage.Presentation()
                    s = prs.slides.add_slide(prs.slide_layouts[6])
                    stage.native_chart(s, (0, 0, prs.slide_width, prs.slide_height), bars, stage.tint(s))
                    out = io.BytesIO()
                    prs.save(out)
                    chart = stage.Presentation(out).slides[0].shapes[0].chart
                    chart_review.review_chart(chart, bars)
                    self.assertIn("-3.20" if count > 1 else "4.60", chart._element.xml)
                    self.assertEqual(chart._element.xpath(".//c:catAx/c:tickLblPos/@val"), ["low"])
                    grouping = chart._element.xpath(".//c:grouping")[0]
                    previous = grouping.get("val")
                    grouping.set("val", "percentStacked")
                    with self.assertRaisesRegex(ValueError, "结构"):
                        chart_review.review_chart(chart, bars)
                    grouping.set("val", previous)
                    chart.series[-1]._ser.xpath(".//c:cat//c:pt/c:v")[0].text = "North"
                    with self.assertRaisesRegex(ValueError, "分组"):
                        chart_review.review_chart(chart, bars)

            with self.subTest(kind=kind, levels=1):
                bars = dict(type=kind, levels=["East"], unit="ppb", values=["-3.00"])
                prs = stage.Presentation()
                s = prs.slides.add_slide(prs.slide_layouts[6])
                stage.native_chart(s, (0, 0, prs.slide_width, prs.slide_height), bars, stage.tint(s))
                chart = s.shapes[0].chart
                chart_review.review_chart(chart, bars)
                if kind == "line":
                    self.assertEqual(chart._element.xpath(".//c:ser/c:marker/c:symbol/@val"), ["circle"])

    @unittest.skipUnless(stage.Presentation, "python-pptx unavailable")
    def test_second_series_workbook_tampering(self):
        bars = dict(type="line", levels=["East", "West"], unit="ppb",
                    series=[dict(name="First", values=[1, 2]), dict(name="Last", values=[3, 4])])
        prs = stage.Presentation()
        s = prs.slides.add_slide(prs.slide_layouts[6])
        stage.native_chart(s, (0, 0, prs.slide_width, prs.slide_height), bars, stage.tint(s))
        chart = s.shapes[0].chart
        book = chart.part.chart_workbook.xlsx_part
        original = book.blob
        renamed = io.BytesIO()
        with ZipFile(io.BytesIO(original)) as src, ZipFile(renamed, "w") as dst:
            for part in src.namelist():
                data = src.read(part)
                dst.writestr(part, data.replace(b"Sheet1", b"Changed") if part == "xl/workbook.xml" else data)
        book.blob = renamed.getvalue()
        with self.assertRaisesRegex(ValueError, "工作簿"):
            chart_review.review_chart(chart, bars)
        buf = io.BytesIO()
        with ZipFile(io.BytesIO(original)) as src, ZipFile(buf, "w") as dst:
            for part in src.namelist():
                data = src.read(part)
                if part.endswith("/sheet1.xml"):
                    self.assertIn(b"<v>4</v>", data)
                    data = data.replace(b"<v>4</v>", b"<v>9</v>")
                dst.writestr(part, data)
        book.blob = buf.getvalue()
        with self.assertRaisesRegex(ValueError, "工作簿"):
            chart_review.review_chart(chart, bars)

    @staticmethod
    def cover():
        return dict(role="cover", clock=10, point="Patterns in the atmosphere", speech="Introduce the study scope.",
                    cite="Abstract", language="en", quote="Patterns in the atmosphere.", leaf=1)

    @unittest.skipUnless(stage.Presentation, "python-pptx unavailable")
    def test_plain_cover_colors_and_accent(self):
        prs = stage.Presentation()
        stage.paint(prs, self.cover(), [], "Arial")
        slide = prs.slides[0]
        self.assertEqual(lens.canvas(slide)[0], "10202E")
        self.assertEqual(str(slide.shapes.title.text_frame.paragraphs[0].runs[0].font.color.rgb), "FFFFFF")
        self.assertGreater(lens.contrast_audit(prs)["min_ratio"], 10)
        rule, = [s for s in slide.shapes if s.name == "cover-accent"]
        self.assertFalse(rule.has_text_frame)
        self.assertIn("Opening", slide.notes_slide.notes_text_frame.text)

    @unittest.skipUnless(stage.Presentation, "python-pptx unavailable")
    def test_master_and_layout_safety_without_seed_pages(self):
        from pptx.enum.shapes import MSO_SHAPE
        with air_space() as folder:
            prs = stage.Presentation()
            source = stage.Presentation()
            drawing = source.slides.add_slide(source.slide_layouts[6])
            w, h = prs.slide_width, prs.slide_height
            boxes = [(0, 0, w, h//5), (0, 9*h//10, w, h//10), (0, h//4, w//8, h//5)]
            for i, (owner, bounds) in enumerate(zip((prs.slide_master, prs.slide_master, prs.slide_layouts[0]), boxes)):
                obj = drawing.shapes.add_shape(MSO_SHAPE.RECTANGLE, *bounds)
                obj._element.xpath(".//p:cNvPr")[0].set("id", str(401+i))
                owner.shapes._spTree.append(copy.deepcopy(obj._element))
            template, deck = folder/"external.pptx", folder/"made.pptx"
            prs.save(template)
            profile = stage.plume.portrait(template, "Arial")
            self.assertGreaterEqual(len(profile["protected"]), 3)
            loaded = stage.Presentation(template)
            self.assertEqual(len(loaded.slides), 0)
            stage.paint(loaded, self.cover(), [], "Arial", profile=profile)
            stage.preserve(loaded, deck, template)
            self.assertEqual(lens.locks(template), lens.locks(deck))
            slide = stage.Presentation(deck).slides[0]
            self.assertNotEqual(lens.canvas(slide)[0], "10202E")
            for s in slide.shapes:
                for x, y, width, height in boxes:
                    self.assertTrue(s.left+s.width <= x or s.left >= x+width or
                                    s.top+s.height <= y or s.top >= y+height, s.name)

    def test_hints_and_structured_limits(self):
        with air_space() as inp:
            (inp/"source.md").write_bytes(b"The urban site remained stable.\nRural conditions varied seasonally.")
            task = "Based on template.pptx, make 12 slides, ~45 seconds per slide."
            plan = stage.infer_plan(dict(case_id="deck-89"), task, inp)
            self.assertEqual((len(plan["slides"]), plan["seconds"]), (2, 90))
            self.assertNotIn("skin", plan)
            case = dict(case_id="deck-89", constraints=dict(slide_count=1, seconds=40))
            with self.assertRaisesRegex(ValueError, "页数"):
                stage.check_limits(case, plan)
            with self.assertRaisesRegex(ValueError, "时长"):
                stage.check_limits(case, dict(plan, slides=plan["slides"][:1]))
            hard = stage.infer_plan(case, task, inp)
            self.assertEqual((len(hard["slides"]), hard["seconds"]), (1, 40))
            (inp/"source.md").write_bytes(b"Panel 1 A and Group 2 C measured 1.4 mA.")
            measured = stage.infer_plan(case, task, inp)
            self.assertEqual(measured["slides"][0]["facts"], ["1.4 mA"])
