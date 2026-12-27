"""旧稿角色路由、版式槽位、字号和少行表的离线回归。"""
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import frame_bailiff as gate
import layout_compass as fit
from flight_io import air_space

if fit.Presentation:
    from PIL import Image
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches, Pt


@unittest.skipUnless(fit.Presentation, "需 python-pptx")
class Migration(unittest.TestCase):
    def migrate(self, original, target):
        original.slide_width = Inches(40/3)
        warnings = []
        with air_space() as area:
            old = area/"station.pptx"
            original.save(old)
            size = fit.install(target,old,[])
            records = fit.layout(target,size,"Noto Sans CJK SC","NO-LEAK",warnings=warnings)
        return records,warnings

    def test_wide_cover_body_section_columns_and_slide_fields(self):
        source,target = Presentation(),Presentation()
        for index,title,body in ((0,"边界层观测","海陆风个例"),(1,"近地面风场","西站偏北风"),
                                 (2,"观测仪器",""),(2,"采样时段","仅采用白天样本"),
                                 (3,"海陆对比","海风"),(4,"站间比较","西站")):
            slide = source.slides.add_slide(source.slide_layouts[index])
            slide.shapes.title.text = title
            slide.shapes.title.left = Inches(2)
            if body:
                slide.placeholders[1].text = body
                slide.placeholders[1].width = Inches(11)
                if index in (3,4):
                    for s in list(slide.placeholders)[2:]:
                        s.text = "东站"
        records,_ = self.migrate(source,target)
        self.assertEqual([r["layout_type"] for r in records],
                         ["title","obj","secHead","obj","twoObj","twoTxTwoObj"])
        for n,slide in enumerate(target.slides,1):
            self.assertEqual(slide._element.xpath(".//a:fld[@type='slidenum']/a:t/text()"),[str(n)])
            for obj in slide.placeholders:
                slot = slide.slide_layout.placeholders.get(obj.placeholder_format.idx)
                self.assertEqual(gate.bounds(obj),gate.bounds(slot))
        def size(s):
            return s.text_frame.paragraphs[0].runs[0].font.size.pt
        cover,body = target.slides[0],target.slides[1]
        self.assertTrue(36<=size(cover.shapes.title)<=54)
        self.assertTrue(18<=size(cover.placeholders[1])<=24)
        self.assertTrue(28<=size(body.shapes.title)<=36)
        self.assertTrue(18<=size(body.placeholders[1])<size(body.shapes.title))
        self.assertEqual(body.shapes.title.top,target.slides[3].shapes.title.top)

    def test_section_with_data_or_image_uses_content_and_compact_table(self):
        source,target = Presentation(),Presentation()
        page = source.slides.add_slide(source.slide_layouts[2])
        page.shapes.title.text = "能见度"
        table = page.shapes.add_table(3,2,Inches(2),Inches(2),Inches(8),Inches(5)).table
        for i,row in enumerate((("时次","能见度"),("早晨","2 km"),("午后","5 km"))):
            for j,text in enumerate(row):
                table.cell(i,j).text = text
        cell = table.cell(1,0)
        cell.fill.solid()
        cell.fill.fore_color.rgb = RGBColor.from_string("123040")
        page = source.slides.add_slide(source.slide_layouts[2])
        page.shapes.title.text = "云图"
        stream = io.BytesIO()
        Image.new("RGB",(120,60),"darkblue").save(stream,"PNG")
        page.shapes.add_picture(stream,Inches(2),Inches(2))
        records,_ = self.migrate(source,target)
        self.assertEqual([r["layout_type"] for r in records],["obj","obj"])
        grid = next(s for s in target.slides[0].shapes if s.has_table)
        slot = target.slide_layouts[1].placeholders.get(1)
        self.assertEqual(gate.bounds(grid)[:3],gate.bounds(slot)[:3])
        self.assertLess(grid.height,slot.height/2)
        self.assertFalse(grid._element.xpath(".//a:tableStyleId"))
        self.assertEqual(str(grid.table.cell(1,0).fill.fore_color.rgb),"123040")
        for c in grid.table.iter_cells():
            ink = c.text_frame.paragraphs[0].runs[0].font.color.rgb
            self.assertGreaterEqual(gate.ratio(str(ink),str(c.fill.fore_color.rgb)),4.5)
        pic = next(s for s in target.slides[1].shapes if s._element.tag.endswith("}pic"))
        self.assertAlmostEqual(pic.width/pic.height,2,places=5)
        self.assertAlmostEqual(pic.left+pic.width/2,slot.left+slot.width/2,delta=1)
        self.assertGreater(pic.width,Inches(8))

    def test_custom_canvas_and_top_banner_keep_title_height(self):
        for blank in (False,True):
            with self.subTest(custom=blank):
                source,target = Presentation(),Presentation()
                page = source.slides.add_slide(source.slide_layouts[1])
                page.shapes.title.text = "近地面温度"
                page.placeholders[1].text = "温度计置于百叶箱内"
                temp = target.slides.add_slide(target.slide_layouts[6])
                bar = temp.shapes.add_shape(MSO_SHAPE.RECTANGLE,0,0,target.slide_width,Inches(.9))
                target.slide_master.shapes._spTree.append(bar._element)
                if blank:
                    for layout in target.slide_layouts:
                        layout._element.set("type","cust")
                        for shape in list(layout.placeholders):
                            shape._element.getparent().remove(shape._element)
                records,warnings = self.migrate(source,target)
                title = target.slides[0].shapes.title
                self.assertGreater(title.top,Inches(.9))
                self.assertGreater(title.height,Pt(50))
                self.assertFalse(gate.crosses(gate.bounds(title),gate.bounds(target.slides[0].placeholders[1])))
                for shape in target.slides[0].shapes:
                    self.assertFalse(any(gate.crosses(gate.bounds(shape),zone) for zone in records[0]["avoid"]))
                if blank:
                    self.assertIn("安全画布",str(warnings))


if __name__=="__main__":
    unittest.main()
