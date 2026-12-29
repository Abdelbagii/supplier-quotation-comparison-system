"""Evidence-preserving extraction. Unknown values remain blank."""
import re
import io
from .domain import FIELDS, decimal_value

MAX_BYTES=8*1024*1024
MAX_TEXT=200000
MAX_PAGES=30
ALIASES={"supplier":("supplier","vendor"),"reference":("quote number","quotation number","quotation ref","quote ref","reference","quotation no","quotation no.","quote no","quote no."),
"quote_date":("quote date","quotation date","date"),"expiry_date":("valid until","expiry date","validity date"),
"currency":("currency",),"delivery_days":("delivery days","lead time","delivery"),"payment_terms":("payment terms","payment"),
"shipping":("shipping","freight","shipping cost"),"tax":("tax","tax amount","vat amount"),"discount":("discount","discount amount"),"reported_total":("grand total","quoted total","total amount","quotation total")}

def extract_text(filename,raw,ocr=False):
    if not raw or len(raw)>MAX_BYTES: raise ValueError("Upload must be 1 byte to 8 MB.")
    if filename.lower().endswith(".txt"):
        try: text=raw.decode("utf-8-sig")
        except UnicodeDecodeError as ex: raise ValueError("Text files must be UTF-8.") from ex
        return text[:MAX_TEXT],["Text exceeded extraction limit."] if len(text)>MAX_TEXT else []
    if not filename.lower().endswith(".pdf") or not raw.startswith(b"%PDF-"):
        raise ValueError("Upload a PDF or UTF-8 TXT file.")
    try:
        from pypdf import PdfReader
    except ImportError as ex:
        raise ValueError("PDF support requires pypdf; run pip install -r requirements.txt.") from ex
    try:
        reader=PdfReader(io.BytesIO(raw))
        if reader.is_encrypted: raise ValueError("Encrypted PDFs are not supported.")
        if len(reader.pages)>MAX_PAGES: raise ValueError("PDFs may contain at most 30 pages.")
        pages=[]
        for page in reader.pages:
            # Layout mode retains spacing for labeled tabular columns. Fall back to plain text.
            try:
                text=page.extract_text(extraction_mode="layout") or ""
            except (TypeError,NotImplementedError):
                text=page.extract_text() or ""
            if not text.strip():
                text=page.extract_text() or ""
            pages.append(text)
    except ValueError: raise
    except Exception as ex: raise ValueError("The PDF could not be read.") from ex
    warnings=[]
    missing=[i for i,s in enumerate(pages) if len(s.strip())<15]
    if missing and ocr:
        try:
            import fitz
            from PIL import Image
            import pytesseract
            with fitz.open(stream=raw,filetype="pdf") as doc:
                for i in missing:
                    pix=doc[i].get_pixmap(matrix=fitz.Matrix(2,2),alpha=False)
                    pages[i]=pytesseract.image_to_string(Image.frombytes("RGB",(pix.width,pix.height),pix.samples),timeout=25)
            warnings.append("OCR was used; verify all recognized text against the original.")
        except Exception:
            warnings.append("OCR unavailable or failed; inspect the original PDF and enter missing data.")
    if any(len(s.strip())<15 for s in pages): warnings.append("One or more pages lack extractable text. Review original PDF; scanning/OCR may be required.")
    text="\n".join(pages)
    if len(text)>MAX_TEXT: warnings.append("Text exceeded extraction limit and was truncated.")
    return text[:MAX_TEXT],warnings

def parse(text):
    data={k:"" for k in FIELDS}; data["items"]=[]
    evidence={}; warnings=[]; alias={a:k for k,v in ALIASES.items() for a in v}
    table_active=False
    header_names=[{"sku","item","item code","part number"},{"description","item description"},{"qty","quantity"},
                  {"uom","unit","unit of measure"},{"unit price","price per unit"}]
    for line in text.splitlines():
        line=line.strip()
        if not line: continue
        if ":" in line:
            left,right=line.split(":",1)
            field=alias.get(re.sub(r"\s+"," ",left.strip().lower()))
            if field and right.strip():
                if data[field]:
                    warnings.append(f"Multiple {field} values found; verify first extracted value.")
                    continue
                value=right.strip()
                if field=="delivery_days":
                    m=re.fullmatch(r"(\d+)\s*(?:business\s+|calendar\s+)?days?",value,re.I)
                    if m: value=m[1]
                    elif not value.isdigit(): warnings.append("Delivery period is not a single explicit day count; enter manually."); continue
                if field in ("shipping","tax","discount","reported_total"):
                    try:
                        if decimal_value(value) is None: continue
                    except ValueError:
                        warnings.append(f"{field} is not an explicit numeric amount; enter manually."); continue
                data[field]=value
                evidence[field]=line
        # Only infer space-aligned columns within an explicitly recognized header.
        pipe="|" in line
        parts=[x.strip() for x in line.split("|")] if pipe else re.split(r"\s{2,}|\t+",line)
        normalized=[re.sub(r"\s+"," ",part.lower()) for part in parts]
        header=len(parts)==5 and all(part in names for part,names in zip(normalized,header_names))
        if header:
            table_active=True
            continue
        if not pipe and not table_active:
            continue
        if len(parts)!=5:
            if not pipe and (":" in line or re.match(r"^(total|subtotal|notes|terms)\b",line,re.I)): table_active=False
            continue
        if pipe or table_active:
            sku,desc,qty,uom,price=parts
            try:
                if decimal_value(qty) is None or decimal_value(qty)<=0 or decimal_value(price) is None: raise ValueError()
            except ValueError:
                warnings.append("An item row could not be parsed; verify source."); continue
            if len(data["items"])>=100:
                if "Item row limit reached; inspect remaining lines manually." not in warnings: warnings.append("Item row limit reached; inspect remaining lines manually.")
                continue
            data["items"].append(dict(sku=sku,description=desc,qty=qty,uom=uom,unit_price=price))
            evidence.setdefault("items",[]).append(line)
    for key in ("supplier","reference","quote_date","currency"):
        if not data[key]: warnings.append(f"{key.replace('_',' ')} not extracted.")
    if not data["items"]: warnings.append("No structured item rows found. Enter line items manually.")
    if not text.strip(): warnings.append("No usable text extracted.")
    return data,evidence,warnings
