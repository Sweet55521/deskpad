"""小包内回读，覆盖新页及定点对象，不依赖 Office 进程。"""
import io, sys, tempfile, unittest
from pathlib import Path
from xml.etree import ElementTree as X

S = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0, str(S))
from slide_suture import (NS, address, blank_package, edit_chart_title, image_bytes,
                          normalize, operate, packets, sequence, xml_integrity, zip_bytes)
from part_witness import audit_contrast, words
from PIL import Image
from pptx import Presentation


class Compose(unittest.TestCase):
    def test_academic_blocks_have_true_paragraphs_and_flat_effects(self):
        pkg = blank_package()
        job = normalize(dict(route="compose", basis=None, leaves=[
            dict(title="温度和能量", subtitle="观测方法", bullets="**正午** 采样\n**夜间** 对照",
                 takeaway="避免外推",citation="来源见附录"),
            dict(title="分区",metrics=[dict(label="温度",value=305,unit="K"),dict(label="组数",value=2)],
                 two_column={"left":{"title":"观测","bullets":["站点甲","站点乙"]},"right":"对照"})]))
        operate(pkg,job)
        xml_integrity(pkg)
        deck = Presentation(io.BytesIO(zip_bytes(pkg)))
        self.assertEqual((deck.slide_width,deck.slide_height),(12192000,6858000))
        self.assertEqual(deck.slides[0].shapes.title.text,"温度和能量")
        body = next(s for s in deck.slides[0].shapes if s.name=="Cirrus Body")
        self.assertEqual(len(body.text_frame.paragraphs),2)
        for para in body.text_frame.paragraphs:
            self.assertTrue(para.runs[0].font.bold)
            self.assertNotIn("**",para.text)
            self.assertIsNotNone(para.runs[0]._r.find("a:rPr/a:ea",NS))
        self.assertFalse(audit_contrast(pkg)["below"])
        page = X.fromstring(pkg[sequence(pkg)[1]])
        self.assertIn("305K",words(page))
        self.assertIn("站点乙",words(page))
        self.assertFalse(page.findall(".//a:outerShdw",NS))
        self.assertFalse(page.findall(".//p:style",NS))
        with self.assertRaisesRegex(ValueError,"空白页"):
            operate(pkg,normalize(dict(route="compose",leaves=[{}])))

    def test_template_footer_with_title_or_slots(self):
        pkg = blank_package()
        key = "ppt/slideLayouts/slideLayout6.xml"
        layout = X.fromstring(pkg[key])
        footer = next(s for s in layout.findall(".//p:sp",NS) if s.find(".//p:ph[@type='ftr']",NS) is not None)
        run = X.SubElement(footer.find("p:txBody/a:p", NS), "{%s}r"%NS["a"])
        X.SubElement(run, "{%s}t"%NS["a"]).text = "海气观测组"
        pkg[key] = original = X.tostring(layout)
        job = normalize(dict(route="compose",basis="model.potx",leaves=[
            dict(layout=6,title="首页"),dict(layout=6,slots=[dict(idx=0,words="**分组**\n第二节")])]))
        operate(pkg,job)
        self.assertEqual(pkg[key],original)
        for name in sequence(pkg):
            page = X.fromstring(pkg[name])
            types = [p.get("type") for p in page.findall(".//p:ph",NS)]
            self.assertTrue({"ftr","sldNum","dt"}<=set(types))
            self.assertNotIn("Cirrus Page number",pkg[name].decode())
            self.assertIn("海气观测组",words(page))
            self.assertNotIn("1/27/13",words(page))
            self.assertIsNotNone(page.find(".//a:fld[@type='slidenum']",NS))
        title = Presentation(io.BytesIO(zip_bytes(pkg))).slides[1].shapes.title
        self.assertEqual(title.text,"分组\n第二节")
        self.assertTrue(title.text_frame.paragraphs[0].runs[0].font.bold)

    def test_exact_decimal_values_and_chart_titles(self):
        numbers = ["0.1234567890123456789","-4.90","0"]
        spec = dict(title="原图题",axis_title={"value":"含量 (%)","category":"站点"},
                    categories=["A","B","C"],series={"回收率":numbers})
        pkg = blank_package()
        operate(pkg,normalize(dict(route="compose",leaves=[dict(title="结果",add_chart=spec)])))
        name, = sequence(pkg)
        obj = X.fromstring(pkg[name]).find(".//p:graphicFrame",NS)
        for i,v in enumerate(numbers,1):
            chart,_,a,book,_,_,_,b = address(pkg,name,obj,dict(series=1,point=i))
            self.assertEqual((a.text,b.text),(v,v))
        raw = pkg[book]
        edit_chart_title(pkg,name,obj,"新图题")
        root = X.fromstring(pkg[chart])
        for path, value in (("c:chart/c:title","新图题"),(".//c:valAx/c:title","含量 (%)"),
                            (".//c:catAx/c:title","站点")):
            self.assertEqual(words(root.find(path,NS)),value)
        self.assertEqual(pkg[book],raw)

    def test_picture_pixel_ratio_caption_and_work_bounds(self):
        with tempfile.TemporaryDirectory(dir=S.parent) as tmp:
            inbox, work = Path(tmp)/"in",Path(tmp)/"work"
            inbox.mkdir()
            (work/"figures").mkdir(parents=True)
            source = work/"figures"/"plot.png"
            Image.new("RGB",(60,120),"navy").save(source,dpi=(96,192))
            for prefix in ("work/figures/","/app/work/figures/","figures/"):
                self.assertEqual(image_bytes(prefix+"plot.png",inbox,work),source.read_bytes())
            with self.assertRaisesRegex(ValueError,"越界"):
                image_bytes("work/figures/../secret",inbox,work)
            item = dict(path="work/figures/plot.png",box=[6,2,4,3],caption="观测点")
            pkg = blank_package()
            operate(pkg,normalize(dict(route="compose",leaves=[dict(title="读数",add_image=item)])),inbox,work)
            page = Presentation(io.BytesIO(zip_bytes(pkg))).slides[0]
            image = next(s for s in page.shapes if s.name.startswith("Cirrus add_image"))
            self.assertAlmostEqual(image.width/image.height,.5,places=5)
            self.assertAlmostEqual((image.left+image.width/2)/914400,8,places=5)
            self.assertEqual(image.image.blob,source.read_bytes())
            self.assertEqual(page.shapes[-1].text,"观测点")
