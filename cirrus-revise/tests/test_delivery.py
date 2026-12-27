"""端到端交付回归。全部原件在本地临时生成，真实投影测试调用系统 LibreOffice。"""
import io, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from xml.etree import ElementTree as X
from unittest.mock import patch

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Inches
import pymupdf as pdf

S = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0,str(S))
from flight_io import load_json, sources, finalize_values, verify_delivery
from part_witness import NS, packets, save_json, sequence, verify_untouched_slides_sha256
from slide_suture import inspect_inputs, launch, resolved_job
from source_intake import extract
from test_cirrus import real_deck

PUBLIC = ["case_id","status","editable_source","export_artifact","content_map","compliance_checks","exceptions"]


def paper(path):
    # 同一篇原件中同时包含可提取的位图和只能按 PDF 坐标裁剪的矢量图。
    image = Image.new("RGB",(640,300),"#F1F6F7")
    pen = ImageDraw.Draw(image)
    for y in (60,120,180,240):
        pen.line((30,y,610,y),fill="#D2E3E4",width=2)
    pts = [(50,210),(155,140),(260,170),(365,98),(470,120),(575,57)]
    pen.line(pts,fill="#0A6665",width=6)
    for x,y in pts:
        pen.ellipse((x-9,y-9,x+9,y+9),fill="#0A6665")
    buf = io.BytesIO()
    image.save(buf,"PNG")
    with pdf.open() as doc:
        page = doc.new_page(width=600,height=640)
        page.insert_text((48,40),"1 Results")
        page.insert_text((48,65),"Recovery was 93.6%, while yield was 85%.")
        page.insert_image((48,95,528,320),stream=buf.getvalue())
        page.draw_rect((48,360,528,590),fill=(.96,.97,.98),color=None)
        for x,h,label in ((144,140,"93.6%"),(340,127,"85%")):
            page.draw_rect((x,555-h,x+92,555),fill=(.04,.37,.42),color=None)
            page.insert_text((x+20,545-h),label,fontsize=18)
        doc.set_toc([[1,"Results",1]])
        doc.save(path)


def paper_plan(inbox,work,out):
    save_json(inbox/"case.json",dict(case_id="study-27",output_contract=PUBLIC))
    paper(inbox/"paper.pdf")
    opts = ["--input",str(inbox),"--work",str(work),"--output",str(out)]
    before = sources(inbox)
    assert inspect_inputs(opts)==0
    job = load_json(work/"suture.starter.json")
    assert job["route"]=="compose" and "basis" not in job
    extract(opts)
    extract([*opts,"--pdf","paper.pdf","--page","1","--rect","48","360","480","230","--dpi","240"])
    raster,crop = load_json(work/"figures/manifest.json")["figures"]
    assert before==sources(inbox) and not out.exists()
    job.update(target_minutes=4,claims=[dict(source="paper.pdf",source_page=1,metric="Recovery",
        value=93.6,unit="%",quote="We observed recovery of 93.6%.")],leaves=[
        dict(title="回收率与产率反映不同环节的表现",subtitle="对照实验的指标口径与结果",
             bullets="**回收率**衡量回收量占投入量的比例。\n**产率**以理论产量为分母。",
             metrics={"基线回收率":"93.6%","新方法产率":"85%"},
             takeaway="两个指标的分母不同，不能用差值解释工艺改进。",
             citation="实验记录，第 1 页", notes="先明确分母，再解释两个百分数。"),
        dict(title="六次观测中，读数呈波动上升趋势",bullets=["**前段**第二次观测后出现回落。","**后段**第六次读数最高。"],
             add_image=dict(path="work/"+raster["path"],caption="图 1　原文嵌入的观测序列"),
             citation="实验记录，图 1",notes="曲线中有两处回落，因此不能描述为持续增加。"),
        dict(title="两项结果按原始口径分别列示",
             add_chart=dict(title="分项结果",axis_title="百分比（%）",categories=["回收率","产率"],series={"结果":[93.6,85]}),
             add_table=dict(rows=[["指标","分母","结果"],["回收率","投入量","93.6%"],["产率","理论产量","85%"]]),
             citation="实验记录，结果表",notes="图表里的两项结果采用不同分母。"),
        dict(title="复核时要核对指标、数值和单位",
             two_column=[dict(title="回收率",body="原文报告为 93.6%。"),dict(title="产率",body="原文报告为 85%。")],
             add_image=dict(path=crop["path"],caption="图 2　从论文矢量图裁出的原始读数"),
             takeaway="保留原图与数据表，便于逐项核读。",citation="实验记录，图 2",notes="最后回到原图，分别核对两项结果。")])
    return job


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=S.parent/"tests")
        self.addCleanup(tmp.cleanup)
        self.inbox,self.work,self.out = (Path(tmp.name)/v for v in ("input","work","output"))
        self.inbox.mkdir()
        self.work.mkdir()
        self.plan = self.work/"suture.json"

    def verify(self):
        cmd = [sys.executable,"-B",S/"part_witness.py",self.plan,self.inbox,self.out]
        result = subprocess.run(cmd,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)

    @unittest.skipUnless(shutil.which("soffice") or shutil.which("libreoffice"),"需要真实 LibreOffice")
    def test_paper_public_contract_and_render(self):
        job = paper_plan(self.inbox,self.work,self.out)
        save_json(self.plan,job)
        cmd = [sys.executable,"-B",S/"slide_suture.py","build",self.plan,self.inbox,self.out]
        proc = subprocess.run(cmd,capture_output=True)
        self.assertEqual(proc.returncode,0,proc.stderr)
        self.verify()
        result = load_json(self.out/"result.json")
        self.assertTrue(all(result[k] is not None for k in PUBLIC))
        self.assertEqual((result["status"],result["exceptions"]),("completed",[]))
        self.assertEqual(result["editable_source"],"presentation.pptx")
        self.assertEqual(result["export_artifact"],"presentation.pdf")
        self.assertEqual(result["compliance_checks"]["render"],"PDF+pixels")
        self.assertIn("演讲时长",str(result["warnings"]))
        self.assertIn("unverified_warning",str(result["warnings"]))
        self.assertTrue(load_json(self.out/"evidence_map.json")["quotes"][0]["review_required"])
        for field in ("content_map","slide_plan","speaker_notes","claim_source_map","change_log","overview"):
            self.assertTrue((self.out/result[field]).stat().st_size)
        with Image.open(self.out/"overview.png") as overview:
            self.assertGreater(overview.width,1200)
            self.assertGreater(overview.height,700)
        with pdf.open(self.out/"presentation.pdf") as doc:
            self.assertEqual(len(doc),4)
            for entry,page in zip(job["leaves"],doc):
                self.assertIn(entry["title"],"".join(page.get_text().split()))
        checks = result["preview"]["checks"]
        self.assertEqual(len(checks),4)
        self.assertFalse(any(c["clipped"] or c["overlap_candidates"] for c in checks),checks)
        deck = Presentation(self.out/"presentation.pptx")
        self.assertAlmostEqual(deck.slide_width/deck.slide_height,16/9,places=4)
        body = next(s for s in deck.slides[0].shapes if s.name=="Cirrus Body")
        self.assertEqual(len(body.text_frame.paragraphs),2)
        self.assertTrue(all(p.runs[0].font.bold for p in body.text_frame.paragraphs))
        for i,ratio in ((1,640/300),(3,480/230)):
            pic = next(s for s in deck.slides[i].shapes if s.shape_type==13)
            self.assertLess(abs(pic.width/pic.height/ratio-1),.02)
        self.assertEqual(next(s for s in deck.slides[2].shapes if s.has_chart).chart.series[0].values,(93.6,85.0))
        self.assertEqual(next(s for s in deck.slides[2].shapes if s.has_table).table.cell(2,2).text,"85%")
        self.assertEqual([s.notes_slide.notes_text_frame.text for s in deck.slides],[r["notes"] for r in job["leaves"]])

    def test_revise_append_lock_and_whitelist(self):
        src = self.inbox/"draft.pptx"
        src.write_bytes(real_deck())
        Image.new("RGB",(86,43),"navy").save(self.inbox/"figure.png")
        keys = ["slide_plan","speaker_notes","claim_source_map","change_log","exceptions","sample_count"]
        contract = dict(allowed_files=["final.pptx"],required=keys,files=["final.pptx"])
        case = dict(case_id="edit-27",output_contract=contract)
        save_json(self.inbox/"case.json",case)
        job = dict(basis=src.name,edits=[
            dict(page=1,shape=4,point=2,series=1,value=9.1),
            dict(page=1,shape=4,op="chart_title",title="臭氧通量"),
            dict(page=1,notes="原始记录为 8。"),
            dict(page=1,op="add_image",path="figure.png",box=[.5,3,1.7,2],caption="站点位置")],
            reorder=[2,1,3],append=[dict(title="观测总结",notes="汇总校准结果。")])
        save_json(self.plan,job)
        with patch("part_witness.shutil.which",return_value=None):
            self.assertEqual(launch(self.plan,self.inbox,self.out),2)
        partial = load_json(self.work/"result.json")
        self.assertEqual(partial["exceptions"],["sample_count"])
        values = self.work/"actual.json"
        save_json(values,dict(sample_count=2))
        result = finalize_values(self.inbox,self.out,self.work,values)
        self.assertEqual((result["status"],result["exceptions"]),("completed",[]))
        self.assertIn("残留旧值 8",str(result["warnings"]))
        self.assertEqual({p.name for p in self.out.iterdir()},{"final.pptx"})
        self.verify()
        self.assertEqual(len(load_json(self.work/"slide_plan.json")["slides"]),4)
        notes = (self.work/"speaker_notes.md").read_text("utf8")
        self.assertLess(notes.index("原始记录"),notes.index("West site"))
        self.assertLess(notes.index("West site"),notes.index("汇总校准"))
        dst = self.out/"final.pptx"
        self.assertEqual(set(verify_untouched_slides_sha256(src,dst,[1],[2,1,3],appended=1)),{"2","3"})
        deck = Presentation(dst)
        self.assertEqual(deck.slides[1].shapes[2].chart.chart_title.text_frame.text,"臭氧通量")
        pic = next(s for s in deck.slides[1].shapes if s.shape_type==13)
        self.assertAlmostEqual(pic.width/pic.height,2,places=4)
        self.assertEqual(deck.slides[3].shapes.title.text,"观测总结")
        self.assertEqual(verify_delivery(case,self.inbox,self.out,self.work)["sample_count"],2)

    def test_missing_pdf_is_hard_and_cannot_be_faked(self):
        case = dict(case_id="missing-27",output_contract=PUBLIC)
        save_json(self.inbox/"case.json",case)
        save_json(self.plan,dict(route="compose",basis=None,leaves=[dict(title="研究结果")]))
        with patch("part_witness.shutil.which",return_value=None):
            self.assertEqual(launch(self.plan,self.inbox,self.out),2)
        packet = load_json(self.out/"result.json")
        self.assertIsNone(packet["export_artifact"])
        self.assertEqual(packet["status"],"partial")
        self.assertIn("未导出",str(packet["exceptions"]))
        self.assertTrue((self.out/"presentation.pptx").is_file())
        self.assertFalse((self.out/"presentation.pdf").exists())
        values = self.work/"values.json"
        save_json(values,{"export_artifact":"made-up.pdf"})
        with self.assertRaises(ValueError):
            finalize_values(self.inbox,self.out,self.work,values)

    def test_targets_and_declared_sidecars(self):
        raw = dict(basis="draft.pptx",edits=[])
        case = dict(case_id="plan-27")
        self.assertEqual(resolved_job(raw,case,None)["file"],"talk.pptx")
        (self.inbox/"task.md").write_bytes("请提供 presentation.pptx。".encode())
        inferred = resolved_job(raw,case,None,self.inbox)
        self.assertEqual((inferred["file"],inferred["pdf"]),("presentation.pptx","presentation.pdf"))
        explicit = resolved_job(dict(raw,file="other.pptx"),case,None,self.inbox)
        self.assertEqual(explicit["file"],"other.pptx")
        self.assertNotIn("pdf",explicit)
        (self.inbox/"draft.pptx").write_bytes(real_deck())
        case["output_contract"] = dict(required=["claim_source_map","content_map","compliance_checks"],
            files={"claim_source_map":"claims/claim_source_map.json"},
            properties={"content_map":{"type":"array"},"compliance_checks":{"type":"object"}})
        save_json(self.inbox/"case.json",case)
        save_json(self.plan,explicit)
        with patch("part_witness.shutil.which",return_value=None):
            self.assertEqual(launch(self.plan,self.inbox,self.out),0)
        packet = load_json(self.out/"result.json")
        self.assertEqual(len(packet["content_map"]),3)
        self.assertEqual(packet["claim_source_map"],"claims/claim_source_map.json")
        self.assertTrue((self.out/packet["claim_source_map"]).is_file())

    def test_workorder_rebuild_prunes_examples_and_keeps_template(self):
        deck = Presentation()
        for filename,color in (("draft.pptx","navy"),("faculty-template.pptx","maroon")):
            deck = Presentation()
            page = deck.slides.add_slide(deck.slide_layouts[6])
            sample = io.BytesIO()
            Image.new("RGB",(150,70),color).save(sample,"PNG")
            page.shapes.add_picture(sample,Inches(1),Inches(1))
            page.shapes.add_textbox(0,0,Inches(2),Inches(1)).text = "旧样例"
            page.notes_slide.notes_text_frame.text = "样例讲稿"
            deck.save(self.inbox/filename)
        save_json(self.inbox/"case.json",dict(case_id="template-27"))
        (self.inbox/"artifacts").mkdir()
        save_json(self.inbox/"artifacts/slide-workorder.json",dict(
            target_template="faculty-template.pptx",starting_deck="draft.pptx",duration_minutes=3))
        (self.inbox/"task.md").write_bytes("套用目标模板，保留原稿插图。".encode())
        opts = ["--input",str(self.inbox),"--work",str(self.work),"--output",str(self.out)]
        inspect_inputs(opts)
        job = load_json(self.work/"suture.starter.json")
        self.assertEqual((job["route"],job["reference_deck"],job["basis"]),("compose","draft.pptx","faculty-template.pptx"))
        job["leaves"] = [dict(layout=6,slots=[dict(idx=0,words="**观测**与分析")],notes="校验来源。",
            add_image=dict(path="draft.pptx!ppt/media/image1.png",caption="原稿观测图"))]
        save_json(self.plan,job)
        with patch("part_witness.shutil.which",return_value=None):
            self.assertEqual(launch(self.plan,self.inbox,self.out),0)
        self.verify()
        before = packets(self.inbox/job["basis"])
        after = packets(self.out/"talk.pptx")
        for key in before:
            if key.startswith(("ppt/slideLayouts/","ppt/slideMasters/","ppt/theme/")):
                self.assertEqual(after[key],before[key],key)
        self.assertEqual([v for k,v in after.items() if k.startswith("ppt/media/")],
                         [packets(self.inbox/"draft.pptx")["ppt/media/image1.png"]])
        part, = sequence(after)
        types = {p.get("type") for p in X.fromstring(after[part]).findall(".//p:ph",NS)}
        self.assertTrue({"ftr","dt","sldNum"}<=types)
        self.assertNotIn("旧样例".encode(),after[part])
        self.assertNotIn("样例讲稿".encode(),b"".join(after.values()))
        self.assertNotIn(b"1/27/13",after[part])
        self.assertEqual(load_json(self.out/"slide_plan.json")["target_seconds"],180)

    def test_hard_claim_error_before_publication(self):
        (self.inbox/"result.txt").write_bytes("基线回收率 93.6%，新方法产率 85%。".encode())
        save_json(self.inbox/"case.json",dict(case_id="metric-27",output_contract=PUBLIC))
        claim = dict(metric="回收率",value=85,unit="%",quote="回收率 93.6%，新方法产率 85%",source="result.txt")
        save_json(self.plan,dict(route="compose",claims=[claim],leaves=[dict(title="回收率 85%")]))
        with self.assertRaisesRegex(ValueError,"metric_mismatch"):
            launch(self.plan,self.inbox,self.out)
        result = load_json(self.out/"result.json")
        self.assertEqual(result["status"],"partial")
        self.assertIn("metric_mismatch",str(result["exceptions"]))
        self.assertFalse((self.out/"presentation.pptx").exists())
