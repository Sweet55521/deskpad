"""离线像素故障和合并的多背景实投。所有样本均为自建观测数据。"""
import sys
sys.dont_write_bytecode = True

import io
import json
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from flight_io import air_space
import frame_bailiff as gate
import layout_compass as compass
import sounding_atlas as atlas

if gate.Presentation:
    from PIL import Image
    from pptx.dml.color import RGBColor
    from pptx.oxml import parse_xml
    from pptx.oxml.ns import nsdecls
    from pptx.util import Pt


def _text(slide, text, x, y, w, h, size=18):
    obj = slide.shapes.add_textbox(*map(Pt,(x,y,w,h)))
    obj.text = text
    run = obj.text_frame.paragraphs[0].runs[0]
    run.font.size = Pt(size)
    run.font.color.rgb = RGBColor.from_string("000000")
    return obj


def stripe():
    prs = gate.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    table = slide.shapes.add_table(2,1,*map(Pt,(70,75,230,80))).table
    with atlas.pdf_engine().open() as doc:
        page = doc.new_page(width=720,height=540)
        for i,(text,color) in enumerate((("West 17.40 ppb",(0,0,0)),("East 23.70 ppb",(1,1,1)))):
            table.cell(i,0).text = text
            top = 75+i*40
            page.draw_rect((70,top,300,top+40),fill=(.85,.9,1),color=None)
            page.insert_text((80,top+28),text,fontsize=16,color=color)
        return gate.audit_pdf(doc,prs)


def banner(intersects):
    prs = gate.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    area = _text(slide,"Station network",30,25,220,32)
    prs.slide_master.shapes._spTree.append(area._element)
    # 文字本身与横幅相距很远。仅编辑框顶端进入装饰边界 0.25 pt 也不能豁免。
    _text(slide,"Ozone",70,56.75 if intersects else 57,210,82)
    with atlas.pdf_engine().open() as doc:
        page = doc.new_page(width=720,height=540)
        page.insert_text((38,46),"Station network",fontsize=15,color=(.81,.81,.81))
        page.insert_text((80,106),"Ozone",fontsize=18)
        return gate.audit_pdf(doc,prs)


def _two_pages(prs, bad, drift=False):
    with atlas.pdf_engine().open() as doc:
        for i,text in enumerate(("Ozone","Aerosol")):
            page = doc.new_page(width=720,height=540)
            page.draw_rect((70,75,300,120),fill=(.85,.90,1),color=None)
            page.insert_text((80,103),text,fontsize=16,color=(1,1,1) if i==0 and bad else (0,0,0))
            if i==1 and drift:
                page.draw_rect((320,120,330,130),fill=(.25,.35,.95))
        return gate.audit_pdf(doc,prs)


def rollback(root, mode="drift"):
    skin,deck = root/"skin.pptx",root/"baseline.pptx"
    prs = gate.Presentation()
    prs.save(skin)
    for text in ("Ozone","Aerosol"):
        _text(prs.slides.add_slide(prs.slide_layouts[6]),text,70,75,230,45)
    compass.freeze(prs,skin,deck)
    original = deck.read_bytes()
    initial = _two_pages(prs,True)
    ledger = []
    def render(path,work):
        if mode=="error":
            raise RuntimeError("故障注入，投影中断")
        return _two_pages(gate.Presentation(path),mode=="unchanged",mode=="drift")
    with patch.object(gate,"physical",side_effect=render) as rerender:
        remaining,reason = compass.refine(deck,root,skin,None,"FOG-44",initial,ledger=ledger)
    if (original!=deck.read_bytes() or remaining is not initial or len(ledger)!=1 or ledger[0]["accepted"]
            or ledger[0]["zero_regression"] or rerender.call_count!=1 or "回滚" not in reason):
        raise AssertionError(("未恢复原稿",reason,ledger))
    return ledger[0]


def _background(slide,body):
    slide._element.cSld.insert(0,parse_xml(f'<p:bg {nsdecls("p","a","r")}><p:bgPr>{body}</p:bgPr></p:bg>'))


def observation_template(path):
    prs = gate.Presentation()
    for i,heading in enumerate(("Ozone","Aerosol","Wind")):
        page = prs.slides.add_slide(prs.slide_layouts[6])
        _text(page,heading,32,150,158,56,26)
        if i==0:
            # 代表色为暗色，观测文字下方却是亮带，必须经真实实投才能定位。
            stops = ((0,"F3F8FA"),(30000,"F3F8FA"),(31000,"071020"),(100000,"071020"))
            colors = "".join(f'<a:gs pos="{pos}"><a:srgbClr val="{color}"/></a:gs>' for pos,color in stops)
            _background(page,f'<a:gradFill><a:gsLst>{colors}</a:gsLst><a:lin ang="0" scaled="1"/></a:gradFill>')
        elif i==1:
            buf = io.BytesIO()
            Image.new("RGB",(64,48),"#F0F5FB").save(buf,format="PNG")
            _,rid = page.part.get_or_add_image_part(buf)
            _background(page,f'<a:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></a:blipFill>')
        else:
            _background(page,'<a:pattFill prst="pct25"><a:fgClr><a:srgbClr val="E9EFF7"/></a:fgClr>'
                         '<a:bgClr><a:srgbClr val="FDFEFF"/></a:bgClr></a:pattFill>')
    prs.save(path)


@unittest.skipUnless(gate.Presentation,"需要 python-pptx")
class ProjectionChecks(unittest.TestCase):
    def test_white_on_pale_band_and_dark_on_same_cell_background(self):
        actual = stripe()
        row = actual.pages[0]
        self.assertEqual((row["low_contrast_spans"],row["low_contrast_cells"]),(1,1))
        self.assertEqual(row["defects"][0]["cell"],[1,0])
        self.assertEqual(row["defects"][0]["foreground"],"FFFFFF")
        self.assertAlmostEqual(row["render_min_contrast"],gate.ratio("FFFFFF","D8E5FF"),delta=.03)
        self.assertRegex(row["pixels_sha256"],r"^[0-9a-f]{64}$")

    def test_static_banner_only_exempt_with_zero_intersection(self):
        independent,conflict = banner(False),banner(True)
        self.assertFalse(independent)
        self.assertEqual(len(independent.inherited),1)
        self.assertGreater(independent.pages[0]["render_min_contrast"],4.5)
        self.assertFalse(conflict.inherited)
        self.assertEqual(conflict.pages[0]["low_contrast_spans"],1)
        self.assertGreaterEqual(conflict.pages[0]["overlapping_lines"],1)
        self.assertTrue(any("静态装饰" in f for f in conflict))

    def test_negative_trials_keep_last_accepted_pptx_bytes(self):
        with air_space() as root:
            self.assertEqual(rollback(root)["pixel_drift"],[2])
            self.assertIn("未严格减少",rollback(root,"unchanged")["reason"])
            self.assertIn("投影中断",rollback(root,"error")["reason"])

    def test_second_round_drift_keeps_first_accepted_deck_and_pdf(self):
        with air_space() as root:
            skin,deck = root/"template.pptx",root/"station.pptx"
            prs = gate.Presentation()
            prs.save(skin)
            slide = prs.slides.add_slide(prs.slide_layouts[6])
            _text(slide,"Morning",70,75,230,45)
            _text(slide,"Evening",70,160,230,45)
            _text(prs.slides.add_slide(prs.slide_layouts[6]),"Wind",70,75,230,45)
            compass.freeze(prs,skin,deck)
            initial = deck.read_bytes()
            accepted = {}
            def simulate(path,work,step):
                with atlas.pdf_engine().open() as doc:
                    page = doc.new_page(width=720,height=540)
                    for index,text in enumerate(("Morning","Evening")):
                        page.insert_text((80,102+85*index),text,fontsize=17,
                                         color=(.80,.84,.92) if index>=step else (0,0,0))
                    other = doc.new_page(width=720,height=540)
                    other.insert_text((80,102),"Wind",fontsize=17)
                    if step==2:
                        other.draw_rect((230,80,270,100),fill=(.1,.5,.7))
                    doc.save(work/"projection.pdf")
                    if step==1:
                        accepted.update(deck=path.read_bytes(),pdf=(work/"projection.pdf").read_bytes())
                    return gate.audit_pdf(doc,gate.Presentation(path),work,dpi=108)
            first = simulate(deck,root,0)
            steps = iter((1,2))
            ledger = []
            with patch.object(gate,"physical",side_effect=lambda p,w:simulate(p,w,next(steps))) as render:
                remaining,reason = compass.refine(deck,root,skin,None,"MIST-45",first,ledger=ledger)
            self.assertEqual(render.call_count,2)
            self.assertEqual([e["accepted"] for e in ledger],[True,False])
            self.assertEqual(ledger[1]["pixel_drift"],[2])
            self.assertIn("回滚",reason)
            self.assertEqual(len(remaining),1)
            self.assertNotEqual(initial,deck.read_bytes())
            self.assertEqual(accepted["deck"],deck.read_bytes())
            self.assertEqual(accepted["pdf"],(root/"projection.pdf").read_bytes())

    def test_chart_label_and_ligature_pixel_sampling(self):
        prs = gate.Presentation()
        page = prs.slides.add_slide(prs.slide_layouts[6])
        atlas.add_chart(page,dict(categories=["West","East"],values=[-3,7],unit="ppb"),
                        tuple(map(Pt,(40,80,510,350))))
        with atlas.pdf_engine().open() as doc:
            pdf = doc.new_page(width=720,height=540)
            pdf.insert_text((60,124),"West",fontsize=18,color=(.86,.88,.9))
            result = gate.audit_pdf(doc,prs)
            self.assertEqual(result.pages[0]["defects"][0]["shape_id"],page.shapes[0].shape_id)
        screen = Image.new("RGB",(40,30),"white")
        paper = screen.copy()
        screen.putpixel((10,15),(0,0,0))
        span = dict(chars=[dict(c="t",bbox=(5,5,14,20)),dict(c="i",bbox=(14.2,5,14.2,20))])
        self.assertEqual(gate._sample_span(span,screen,paper,1)[0],21)

    def test_real_edge_and_overlap_are_blocking(self):
        prs = gate.Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        with atlas.pdf_engine().open() as doc:
            page = doc.new_page(width=720,height=540)
            for x,y,phrase in ((70,100,"East"),(80,105,"West"),(690,200,"Station")):
                _text(slide,phrase,x,y-20,90,30)
                page.insert_text((x,y),phrase,fontsize=18)
            actual = gate.audit_pdf(doc,prs)
            row = actual.pages[0]
            self.assertGreater(row["edge_overflow"],0)
            self.assertGreater(row["overlapping_lines"],0)
            with air_space() as root:
                self.assertTrue(gate.projection_faults(actual,root/"absent.pdf",[],[]))

    @unittest.skipUnless(shutil.which("soffice") or shutil.which("libreoffice"),"需要 LibreOffice")
    def test_batched_office_projection_repairs_only_bright_band(self):
        with air_space() as root:
            inp,work,out = (root/name for name in ("input","work","output"))
            inp.mkdir()
            work.mkdir()
            observation_template(inp/"template.pptx")
            job = work/"fit.json"
            job.write_bytes(b'{"canvas":"template.pptx"}')
            with patch.object(gate,"physical",wraps=gate.physical) as render:
                code = compass.execute(job,inp,work,out)
            packet = json.loads((out/"result.json").read_bytes())
            self.assertEqual(code,0,packet["uncertainty"])
            report = json.loads((out/"stratus_profile.json").read_bytes())
            self.assertEqual(render.call_count,2,report["trial"])
            self.assertTrue(report["zero_regression"])
            self.assertEqual(report["low_contrast_spans"],0)
            self.assertGreaterEqual(report["render_min_contrast"],4.5)
            self.assertEqual(len(report["repair_rounds"]),1)
            step = report["repair_rounds"][0]
            self.assertEqual(list(step["changes"]),["1"])
            self.assertLess(step["before_min_contrast"],4.5)
            self.assertTrue(step["accepted"])
            self.assertEqual(step["pixel_drift"],[])
            self.assertEqual(len({p["pixels_sha256"] for p in report["pages"]}),3)
            self.assertTrue((work/"projection.pdf").is_file())
            notes = (out/"windward_review.md").read_text("utf8")
            for key in ("zero_regression","elapsed_seconds","low_contrast_cells","inherited_warning_count"):
                self.assertIn(key,notes)
            self.assertIn("采纳",notes)


if __name__=="__main__":
    unittest.main()
