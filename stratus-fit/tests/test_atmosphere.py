import sys
sys.dont_write_bytecode = True

import io
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from flight_io import air_space
import frame_bailiff as gate
import sounding_atlas as atlas

if atlas.Presentation:
    from PIL import Image, features
    from pptx.oxml import parse_xml
    from pptx.oxml.ns import nsdecls, qn


@unittest.skipUnless(atlas.Presentation,"需安装 python-pptx")
class SkyBackground(unittest.TestCase):
    def setUp(self):
        self.prs = atlas.Presentation()
        self.layout = self.prs.slide_layouts[6]
        self.slide = self.prs.slides.add_slide(self.layout)

    def background(self, owner, body):
        node = owner._element.cSld
        for bg in node.findall(qn("p:bg")):
            node.remove(bg)
        if body:
            node.insert(0,parse_xml(f'<p:bg {nsdecls("p","a","r")}>{body}</p:bg>'))

    def test_gradient_uses_middle_stop_and_theme_reference(self):
        self.background(self.layout,'<p:bgPr><a:gradFill><a:gsLst>'
                        '<a:gs pos="0"><a:prstClr val="white"/></a:gs>'
                        '<a:gs pos="25000"><a:srgbClr val="000000"/></a:gs>'
                        '<a:gs pos="100000"><a:srgbClr val="FFFFFF"/></a:gs>'
                        '</a:gsLst></a:gradFill></p:bgPr>')
        warnings = []
        paper,_ = gate.canvas(self.slide,warnings)
        self.assertEqual(paper,"808080")
        self.assertEqual(paper.luma_range,[0,1])
        self.assertIn("局部对比度",warnings[0])
        self.background(self.slide,'<p:bgRef idx="1002"><a:schemeClr val="accent2"/></p:bgRef>')
        paper,_ = gate.canvas(self.slide,warnings)
        self.assertLess(*paper.luma_range)
        self.assertEqual(len(warnings),2)

    def test_default_layout_mapping_and_both_style_lists(self):
        self.background(self.prs.slide_master,None)
        mapping = parse_xml(f'<p:clrMapOvr {nsdecls("p","a")}><a:overrideClrMapping bg1="dk2" '
                            'accent1="accent4"/></p:clrMapOvr>')
        for old in self.layout._element.xpath("./p:clrMapOvr"):
            self.layout._element.remove(old)
        self.layout._element.append(mapping)
        paper,palette = gate.canvas(self.slide)
        self.assertEqual(paper,palette["dk2"])
        self.assertEqual(palette["accent1"],palette["accent4"])
        self.assertEqual(paper.luma_range,[gate.luma(paper)]*2)
        for idx in (1,1001):
            self.background(self.layout,f'<p:bgRef idx="{idx}"><a:prstClr val="dkBlue"/></p:bgRef>')
            self.assertEqual(gate.canvas(self.slide)[0],"00008B")
        self.background(self.slide,'<p:bgPr><a:solidFill><a:schemeClr val="accent1"/></a:solidFill></p:bgPr>')
        self.assertEqual(gate.canvas(self.slide)[0],palette["accent4"])

    def test_pattern_and_embedded_layout_image_extrema(self):
        self.background(self.layout,'<p:bgPr><a:pattFill prst="pct25">'
                        '<a:fgClr><a:prstClr val="white"/></a:fgClr>'
                        '<a:bgClr><a:prstClr val="black"/></a:bgClr></a:pattFill></p:bgPr>')
        warnings = []
        paper,_ = gate.canvas(self.slide,warnings)
        self.assertEqual((paper,paper.luma_range),("404040",[0,1]))
        buf = io.BytesIO()
        image = Image.new("RGBA",(400,300),"black")
        image.putpixel((123,277),(0,0,0,0))
        image.save(buf,format="PNG")
        _,rid = self.layout.part.get_or_add_image_part(buf)
        self.background(self.layout,f'<p:bgPr><a:blipFill><a:blip r:embed="{rid}"/></a:blipFill></p:bgPr>')
        paper,_ = gate.canvas(self.slide,warnings)
        self.assertEqual((paper,paper.luma_range),("000000",[0,1]))
        self.assertTrue(any("图片背景" in item for item in warnings))
        self.assertTrue(any("图案背景" in item for item in warnings))
        self.background(self.layout,f'<p:bgPr><a:blipFill><a:blip r:embed="{rid}">'
                        '<a:alphaModFix amt="50000"/></a:blip><a:srcRect b="50000"/></a:blipFill></p:bgPr>')
        paper,_ = gate.canvas(self.slide,warnings)
        self.assertEqual(paper,"7F7F7F")
        self.assertAlmostEqual(paper.luma_range[0],gate.luma(paper),places=6)
        self.assertEqual(*paper.luma_range)


@unittest.skipUnless(atlas.Presentation,"需安装 python-pptx")
class ResearchMaterials(unittest.TestCase):
    def test_digest_paper_text_tex_markdown_csv(self):
        with air_space() as root:
            for name,data in (("a.md","# 近地层风速\n图 1 气团路径\n东站 2.8 m/s"),
                              ("b.tex",r"\title{Aerosol profiles}"+"\n"+r"\caption{AOD 0.37}"),
                              ("c.txt","辐射观测\n表 2 日间通量\n峰值 182 W/m²"),
                              ("d.csv","station,ozone\nWest,23.70")):
                (root/name).write_bytes(data.encode())
            with atlas.pdf_engine().open() as doc:
                doc.new_page().insert_text((30,30),"Fig. 3 Ozone was 31 ppb.")
                doc.save(root/"paper.pdf")
            text = "\n".join(atlas.inventory(root))
            for sample in ("近地层风速","图 1 气团路径","2.8 m/s","Aerosol profiles","AOD 0.37","辐射观测",
                           "表 2 日间通量","182 W/m²","station","23.70","Fig. 3","31 ppb"):
                self.assertIn(sample,text)

    def test_local_image_transcoding_and_source_binding(self):
        with air_space() as root:
            image = Image.new("RGB",(60,20),"#226688")
            for fmt in ("BMP","TIFF","GIF","PNG","JPEG")+(("WEBP",) if features.check("webp") else ()):
                path = root/("wind."+fmt.lower())
                image.save(path,format=fmt)
                warnings = []
                blob,ratio,record = atlas.local_image(root,dict(image=path.name),warnings)
                self.assertEqual(ratio,3)
                self.assertEqual(record["image_sha256"],atlas.digest(path.read_bytes()))
                if fmt in ("PNG","JPEG"):
                    self.assertEqual(blob,path.read_bytes())
                    self.assertFalse(warnings)
                else:
                    self.assertTrue(blob.startswith(b"\x89PNG"))
                    self.assertIn(record["image_sha256"],warnings[0])
            with self.assertRaisesRegex(ValueError,"越界"):
                atlas.local_image(root,dict(image="../wind.png"))

    def test_local_figure_in_article_and_sheets_is_rechecked(self):
        with air_space() as root:
            quote = "Ozone at West was 23.70 ppb."
            pdf = root/"paper.pdf"
            with atlas.pdf_engine().open() as doc:
                doc.new_page().insert_text((30,30),quote)
                doc.save(pdf)
            path = root/"radar.bmp"
            Image.new("RGB",(120,60),"blue").save(path)
            for mode in ("radiosonde","sheets"):
                prs = atlas.Presentation()
                warnings = []
                row = dict(heading="West station",image=path.name)
                if mode=="radiosonde":
                    row.update(airframe="radar_echo",pressure_level=1,core_sample=quote,thermals=["23.70 ppb"])
                    spec = dict(sounding=pdf.name,radiosonde=[row])
                    atlas.author(prs,pdf,[row],warnings,root)
                else:
                    spec = dict(sheets=[row])
                    slide = prs.slides.add_slide(prs.slide_layouts[6])
                    slide.shapes.add_textbox(0,0,5000000,1000000).text = row["heading"]
                    atlas.add_image(slide,row,root,(0,1000000,5000000,3000000),warnings)
                target = root/"native.pptx"
                prs.save(target)
                binding = atlas.compare(spec,root,target)[0]
                self.assertEqual(binding["image_source"],path.name)
                self.assertEqual(binding["image_sha256"],atlas.digest(path.read_bytes()))
                self.assertTrue(warnings)
            Image.new("RGB",(120,60),"orange").save(path)
            with self.assertRaisesRegex(ValueError,"真图与来源不符"):
                atlas.compare(spec,root,target)

    def test_chart_ink_grid_and_workbook_survive_day_and_night(self):
        spec = dict(categories=["West","East"],unit="ppb",
                    series=[dict(name="Cloud",values=[-3,7]),dict(name="Clear",values=[5,4])])
        prs = atlas.Presentation()
        page = prs.slides.add_slide(prs.slide_layouts[6])
        chart = atlas.add_chart(page,spec,(0,0,6000000,3000000))
        chart.has_title = True
        chart.chart_title.text_frame.text = "Ozone"
        shape = page.shapes[0]
        before = chart.part.chart_workbook.xlsx_part.blob
        for base in ("101C2D","FAFBFC"):
            atlas.style_chart(shape,base,{})
            for font,bg in gate.chart_fonts(shape,base,{}):
                self.assertGreaterEqual(gate.ratio(str(font.color.rgb),bg),4.5)
            grid = chart._element.xpath(".//c:majorGridlines/c:spPr/a:ln/a:solidFill/a:srgbClr")
            self.assertTrue(grid)
            self.assertGreaterEqual(gate.ratio(grid[0].get("val"),base),4.5)
            self.assertEqual(chart.part.chart_workbook.xlsx_part.blob,before)
            atlas.check_chart(page,spec)


if __name__=="__main__":
    unittest.main()
