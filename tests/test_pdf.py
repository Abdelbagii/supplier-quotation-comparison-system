import unittest
import importlib.util
import tempfile
import base64
from pathlib import Path
from app import create_app
from quotes.domain import FIELDS
from quotes.extraction import extract_text,parse

def fixture_pdf(lines):
    """Small original single-page PDF fixture; valid xref and Helvetica text stream."""
    commands=["BT /F1 10 Tf 50 750 Td 14 TL"]
    for i,line in enumerate(lines):
        escaped=line.replace("\\","\\\\").replace("(","\\(").replace(")","\\)")
        commands.append(("T* " if i else "")+"("+escaped+") Tj")
    commands.append("ET")
    stream="\n".join(commands).encode("ascii")
    objects=[b"<< /Type /Catalog /Pages 2 0 R >>",b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
             b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
             b"<< /Length "+str(len(stream)).encode()+b" >>\nstream\n"+stream+b"\nendstream"]
    raw=b"%PDF-1.4\n"; offsets=[0]
    for i,obj in enumerate(objects,1):
        offsets.append(len(raw));raw+=str(i).encode()+b" 0 obj\n"+obj+b"\nendobj\n"
    xref=len(raw)
    raw+=b"xref\n0 6\n0000000000 65535 f \n"+b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets[1:])
    raw+=b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n"+str(xref).encode()+b"\n%%EOF\n"
    return raw

@unittest.skipUnless(importlib.util.find_spec("pypdf"),"pypdf not installed")
class PDFTests(unittest.TestCase):
    def test_pdf_extraction(self):
        raw=fixture_pdf(["Supplier: Fictional Vendor","Quote number: Q-100","Quote date: 2026-12-20","Currency: SAR","SKU | Description | Qty | UOM | Unit Price","ABC | Test bearing | 5 | EA | 12.50"])
        text,warnings=extract_text("quotation.pdf",raw)
        data,evidence,notes=parse(text)
        self.assertEqual(data["supplier"],"Fictional Vendor")
        self.assertEqual(data["items"][0]["unit_price"],"12.50")
        self.assertFalse(warnings)

    def test_pdf_intake_review_and_comparison(self):
        root=Path(__file__).resolve().parents[1]
        source=(root/"samples"/"northline.txt").read_text(encoding="utf-8")
        example=source.replace("Northline Industrial Supply","Fictional PDF Components").replace("NL-1027","PDF-0001")
        raw=fixture_pdf(example.splitlines())
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app({"TESTING":True,"DB_PATH":Path(tmp)/"test.db","INTAKE_TOKEN":"pdf-test"})
            with app.test_client() as client:
                auth={"Authorization":"Bearer pdf-test"}
                response=client.post("/api/quotes/intake",json={"filename":"test.pdf","content_base64":base64.b64encode(raw).decode()},headers=auth)
                self.assertEqual(response.status_code,201)
                pdf_id=response.json["id"]
                duplicate=client.post("/api/quotes/intake",json={"filename":"another.pdf","content_base64":base64.b64encode(raw).decode()},headers=auth)
                self.assertEqual(duplicate.status_code,200)
                self.assertEqual(duplicate.json["id"],pdf_id)
                other=client.post("/api/quotes/intake",json={"filename":"quote.txt","source_text":source},headers=auth)
                self.assertEqual(other.status_code,201)
                ids=[pdf_id,other.json["id"]]
                self.assertEqual(client.get("/").status_code,200)
                with client.session_transaction() as session: csrf=session["csrf"]
                for id in ids:
                    record=app.extensions["store"].get(id)
                    data=record["data"]
                    self.assertEqual(len(data["items"]),3)
                    self.assertEqual(client.get(f"/quote/{id}").status_code,200)
                    payload={k:data[k] for k in FIELDS}
                    payload.update(csrf=csrf,action="approve")
                    for key in ("sku","description","qty","uom","unit_price"):
                        payload[key]=[item[key] for item in data["items"]]
                    self.assertEqual(client.post(f"/quote/{id}",data=payload).status_code,302)
                    self.assertEqual(app.extensions["store"].get(id)["status"],"Approved")
                params="&".join("id="+str(id) for id in ids)
                self.assertEqual(client.get("/compare?"+params).status_code,200)
                csv=client.get("/compare.csv?"+params)
                self.assertEqual(csv.status_code,200)
                self.assertIn(b"Fictional PDF Components",csv.data)
