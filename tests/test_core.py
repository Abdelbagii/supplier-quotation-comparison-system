import unittest
from pathlib import Path
from quotes.extraction import parse,extract_text
from quotes.domain import clean,compare,landed,decimal_value
from quotes.ollama import verify_suggestions
ROOT=Path(__file__).resolve().parents[1]
def sample(name):
    data,_,_=parse((ROOT/"samples"/name).read_text())
    return {**clean(data,True),"status":"Approved"}

class CoreTests(unittest.TestCase):
    def test_parse_and_evidence(self):
        text=(ROOT/"samples"/"northline.txt").read_text()
        data,evidence,warnings=parse(text)
        self.assertEqual(data["supplier"],"Northline Industrial Supply")
        self.assertEqual(len(data["items"]),3)
        self.assertIn("Supplier:",evidence["supplier"])
        self.assertFalse(warnings)
    def test_like_for_like(self):
        a,b=sample("northline.txt"),sample("meridian.txt")
        result=compare([a,b],"2027-01-01")
        self.assertTrue(result["comparable"])
        self.assertEqual(str(landed(a)),"2425.00")
        self.assertTrue(result["summaries"][1]["best"])
    def test_stated_total_mismatch(self):
        a,b=sample("northline.txt"),sample("meridian.txt")
        a["reported_total"]="2424.99"
        result=compare([a,b],"2027-01-01")
        self.assertFalse(result["comparable"])
        self.assertFalse(result["summaries"][0]["reconciled"])
        self.assertFalse(any(s["best"] for s in result["summaries"]))
        a["reported_total"]="2425.00"
        self.assertTrue(compare([a,b],"2027-01-01")["comparable"])
    def test_aligned_table(self):
        source="Supplier: Example\nQuote No.: Q-7\nQuote date: 2026-12-20\nCurrency: SAR\nSKU  Description  Qty  UOM  Unit Price\nA-7  Bearing seal  12  EA  8.25\nGrand total: 99.00"
        data,evidence,warnings=parse(source)
        self.assertEqual(data["reference"],"Q-7")
        self.assertEqual(data["items"][0]["unit_price"],"8.25")
        self.assertEqual(data["reported_total"],"99.00")
        self.assertEqual(len(data["items"]),1)
        self.assertFalse(warnings)
    def test_mismatch_and_unknown(self):
        a,b=sample("northline.txt"),sample("meridian.txt")
        b["currency"]="USD";b["shipping"]=""
        result=compare([a,b],"2027-01-01")
        self.assertFalse(result["comparable"])
        self.assertEqual(len(result["reasons"]),2)
        self.assertFalse(any(cell["best"] for row in result["rows"] for cell in row["cells"]))
    def test_expiry(self):
        a,b=sample("northline.txt"),sample("meridian.txt")
        result=compare([a,b],"2028-01-01")
        self.assertFalse(result["comparable"])
    def test_bad_data(self):
        a=sample("northline.txt")
        with self.assertRaises(ValueError): clean({**a,"currency":"XXX"},True)
        with self.assertRaises(ValueError): clean({**a,"items":[a["items"][0],a["items"][0]]},True)
        with self.assertRaises(ValueError): clean({**a,"shipping":"-1"},True)
    def test_llm_evidence(self):
        data={k:"" for k in ("supplier","reference","quote_date","expiry_date","currency","delivery_days","payment_terms","shipping","tax","discount")};data["supplier"]="Existing";evidence={}
        source="Vendor: Candidate\nTerms: Net 30"
        count=verify_suggestions(source,data,evidence,{"supplier":{"value":"Candidate","evidence":"Vendor: Candidate"},"payment_terms":{"value":"Net 30","evidence":"Terms: Net 30"},"tax":{"value":"0","evidence":"No tax"}})
        self.assertEqual(count,1);self.assertEqual(data["supplier"],"Existing");self.assertEqual(data["tax"],"");self.assertEqual(data["payment_terms"],"Net 30")
    def test_amount_format(self):
        self.assertEqual(str(decimal_value("1,234.5678")),"1234.5678")
        with self.assertRaises(ValueError): decimal_value("1,23")
    def test_text_and_invalid(self):
        self.assertEqual(extract_text("q.txt",b"Supplier: A")[0],"Supplier: A")
        with self.assertRaises(ValueError):extract_text("q.pdf",b"bad")
