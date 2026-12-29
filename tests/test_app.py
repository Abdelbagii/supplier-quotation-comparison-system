import unittest
import tempfile
import io
from pathlib import Path
from app import create_app
from quotes.domain import FIELDS
ROOT=Path(__file__).resolve().parents[1]

class AppTests(unittest.TestCase):
    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app({"TESTING":True,"DB_PATH":Path(tmp)/"test.db","INTAKE_TOKEN":"testing"})
            with app.test_client() as c:
                self.assertEqual(c.get("/").status_code,200)
                with c.session_transaction() as s: csrf=s["csrf"]
                self.assertEqual(c.post("/demo",data={"csrf":csrf}).status_code,302)
                self.assertEqual(c.post("/demo",data={"csrf":csrf}).status_code,302)
                store=app.extensions["store"]; records=store.list()
                self.assertEqual(len(records),3)
                ids=[]
                for record in records[:2]:
                    id=record["id"]; ids.append(id); data=record["data"]
                    self.assertEqual(c.get(f"/quote/{id}").status_code,200)
                    payload={k:data[k] for k in FIELDS};payload.update(csrf=csrf,action="approve")
                    for k in ("sku","description","qty","uom","unit_price"): payload[k]=[x[k] for x in data["items"]]
                    self.assertEqual(c.post(f"/quote/{id}",data=payload).status_code,302)
                args="&".join("id="+str(i) for i in ids)
                self.assertEqual(c.get("/compare?"+args).status_code,200)
                self.assertEqual(c.get("/compare.csv?"+args).status_code,200)
                content=(ROOT/"samples"/"atlas.txt").read_text()
                body={"filename":"atlas.txt","source_text":content}
                self.assertEqual(c.post("/api/quotes/intake",json=body).status_code,401)
                result=c.post("/api/quotes/intake",json=body,headers={"Authorization":"Bearer testing"})
                self.assertEqual(result.status_code,200); self.assertTrue(result.json["duplicate"])
                self.assertEqual(c.post("/upload",data={"csrf":csrf,"file":(io.BytesIO(b"Supplier: Test"),"a.txt")},content_type="multipart/form-data").status_code,302)
                self.assertEqual(len(store.list()),4)
