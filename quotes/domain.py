"""Money, validation and comparisons. No currency conversion or purchase approval."""
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import date

CURRENCIES={"USD","MYR","SAR","EUR","GBP","AED","SGD","AUD","CAD","JPY","CNY","INR","QAR","KWD","BHD","OMR"}
FIELDS=("supplier","reference","quote_date","expiry_date","currency","delivery_days","payment_terms","shipping","tax","discount","reported_total")
MONEY=("shipping","tax","discount")
def decimal_value(value, maximum=Decimal("100000000000")):
    if value is None or str(value).strip()=="":
        return None
    s=str(value).strip()
    if not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,4})?",s):
        raise ValueError("Use a non-negative decimal with up to 4 decimal places.")
    try:
        d=Decimal(s.replace(",",""))
    except InvalidOperation as ex:
        raise ValueError("Invalid decimal.") from ex
    if not d.is_finite() or d<0 or d>maximum:
        raise ValueError("Amount outside allowed range.")
    return d

def fmt(value):
    if value is None: return "—"
    rendered=format(value,",f")
    whole,_,fraction=rendered.partition(".")
    return whole+"."+fraction.rstrip("0").ljust(2,"0")

def clean(data, approve=False):
    out={}
    for k in FIELDS:
        v=data.get(k)
        value=str(v).strip() if v is not None else ""
        if len(value)>240: raise ValueError(f"{k} is too long.")
        out[k]=value
    out["currency"]=out["currency"].upper()
    if out["currency"] and out["currency"] not in CURRENCIES:
        raise ValueError("Use a supported ISO currency code (e.g. MYR, SAR, USD).")
    for k in ("quote_date","expiry_date"):
        if out[k]:
            try: out[k]=date.fromisoformat(out[k]).isoformat()
            except ValueError as ex: raise ValueError(f"{k} must be YYYY-MM-DD.") from ex
    if out["quote_date"] and out["expiry_date"] and out["expiry_date"]<out["quote_date"]:
        raise ValueError("Expiry date cannot precede quote date.")
    if out["delivery_days"] and (not out["delivery_days"].isdigit() or int(out["delivery_days"])>3650):
        raise ValueError("Delivery days must be a whole number from 0 to 3650.")
    for k in (*MONEY,"reported_total"):
        val=decimal_value(out[k]); out[k]=str(val) if val is not None else ""
    items=[]; seen=set()
    for row in data.get("items",[]):
        if len(items)>=100: raise ValueError("Limit of 100 line items.")
        item={k:str(row.get(k,"")).strip() for k in ("sku","description","qty","uom","unit_price")}
        if not any(item.values()): continue
        if any(len(v)>240 for v in item.values()): raise ValueError("Line item is too long.")
        item["sku"]=item["sku"].upper(); item["uom"]=item["uom"].upper()
        if not item["sku"] or not item["description"] or not item["uom"]:
            raise ValueError("Every line needs SKU, description and unit.")
        qty=decimal_value(item["qty"]); price=decimal_value(item["unit_price"])
        if qty is None or qty<=0 or price is None:
            raise ValueError("Line items need positive quantity and a non-negative unit price.")
        key=(item["sku"],item["uom"])
        if key in seen: raise ValueError("Duplicate SKU/unit; combine matching lines manually.")
        seen.add(key); item["qty"]=str(qty); item["unit_price"]=str(price)
        items.append(item)
    out["items"]=items
    if approve and (not all(out[k] for k in ("supplier","reference","quote_date","currency")) or not items):
        raise ValueError("Approval needs supplier, reference, date, currency and at least one valid item.")
    subtotal=sum((Decimal(x["qty"])*Decimal(x["unit_price"]) for x in items),Decimal(0))
    if items and all(out[k] for k in MONEY) and Decimal(out["discount"])>subtotal+Decimal(out["shipping"])+Decimal(out["tax"]):
        raise ValueError("Discount cannot exceed subtotal plus shipping and tax.")
    return out

def subtotal(q):
    return sum((Decimal(i["qty"])*Decimal(i["unit_price"]) for i in q["items"]),Decimal(0))

def landed(q):
    if not q["items"] or not all(q.get(k,"")!="" for k in MONEY): return None
    return subtotal(q)+Decimal(q["shipping"])+Decimal(q["tax"])-Decimal(q["discount"])

def compare(quotes, today=None):
    if len(quotes)<2 or len(quotes)>6: raise ValueError("Select 2 to 6 approved quotations.")
    if any(q.get("status")!="Approved" for q in quotes): raise ValueError("Only approved quotations can be compared.")
    today=today or date.today().isoformat()
    def basket(q):
        return (q["currency"],tuple(sorted((i["sku"],i["uom"],Decimal(i["qty"])) for i in q["items"])))
    same_basket=all(basket(q)==basket(quotes[0]) for q in quotes)
    valid=[bool(q.get("expiry_date")) and q["expiry_date"]>=today and q["quote_date"]<=today for q in quotes]
    totals=[landed(q) for q in quotes]
    reconciled=[t is not None and (not q.get("reported_total") or t==Decimal(q["reported_total"]))
                for q,t in zip(quotes,totals)]
    reasons=[]
    if not same_basket: reasons.append("Currencies, SKU coverage, units or quantities differ; overall totals are not like-for-like.")
    if any(t is None for t in totals): reasons.append("Shipping, tax or discount is unknown in at least one quotation. Unknown is not zero.")
    if not all(valid): reasons.append("At least one quotation is expired, missing an expiry date, or not yet valid.")
    if any(t is not None and not ok for t,ok in zip(totals,reconciled)):
        reasons.append("A supplier-stated total disagrees with the calculated landed amount; resolve the difference before comparing overall costs.")
    overall=not reasons
    lowest=min(totals) if overall else None
    groups={}
    for idx,q in enumerate(quotes):
        for item in q["items"]:
            key=(q["currency"],item["sku"],item["uom"],Decimal(item["qty"]))
            group=groups.setdefault(key,[None]*len(quotes))
            group[idx]=item
    rows=[]
    for (currency,sku,uom,qty),items in sorted(groups.items()):
        prices=[Decimal(i["unit_price"]) if i else None for i in items]
        eligible=[p for p,v in zip(prices,valid) if p is not None and v]
        # At least two valid quotes with the identical item basis before highlighting.
        best=min(eligible) if len(eligible)>=2 else None
        rows.append({"currency":currency,"sku":sku,"uom":uom,"qty":str(qty),
            "cells":[{"price":fmt(p),"best":best is not None and p==best and valid[idx],
                      "description":items[idx]["description"] if items[idx] else ""}
                     for idx,p in enumerate(prices)]})
    summaries=[{"quote":q,"subtotal":fmt(subtotal(q)),"total":fmt(t),"valid":v,
                "reported_total":fmt(Decimal(q["reported_total"])) if q.get("reported_total") else "-",
                "reconciled":ok,"best":overall and t==lowest} for q,t,v,ok in zip(quotes,totals,valid,reconciled)]
    return {"quotes":quotes,"summaries":summaries,"rows":rows,"comparable":overall,"reasons":reasons}
