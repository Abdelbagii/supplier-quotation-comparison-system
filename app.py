"""Local Flask quote intake and human-reviewed comparisons."""
import os
import base64
import binascii
import csv
import hashlib
import io
import secrets
from pathlib import Path
from flask import Flask, render_template, request, jsonify, redirect, url_for, session, flash, abort, Response
from werkzeug.utils import secure_filename
from quotes.extraction import extract_text,parse,MAX_BYTES
from quotes.domain import FIELDS,clean,compare
from quotes.store import Store
from quotes.ollama import supplement

ROOT=Path(__file__).resolve().parent

def create_app(config=None):
    app=Flask(__name__)
    app.config.update(SECRET_KEY=os.environ.get("SECRET_KEY",secrets.token_hex(32)),
                      DB_PATH=ROOT/"instance"/"quotes.db",INTAKE_TOKEN=os.environ.get("INTAKE_TOKEN",""),
                      OCR_ENABLED=os.environ.get("OCR_ENABLED")=="1",OLLAMA_MODEL=os.environ.get("OLLAMA_MODEL",""),MAX_CONTENT_LENGTH=12*1024*1024)
    if config: app.config.update(config)
    store=Store(app.config["DB_PATH"]); app.extensions["store"]=store

    @app.context_processor
    def context():
        if "csrf" not in session: session["csrf"]=secrets.token_hex(32)
        return {"csrf":session["csrf"]}

    def check_csrf():
        token=session.get("csrf")
        if not token or not secrets.compare_digest(token,request.form.get("csrf","")): abort(400)

    def ingest(filename,raw):
        filename=secure_filename(filename)
        if not filename: raise ValueError("Filename is required.")
        if not raw or len(raw)>MAX_BYTES: raise ValueError("Upload must be 1 byte to 8 MB.")
        digest=hashlib.sha256(raw).hexdigest()
        existing=store.find_digest(digest)
        if existing: return existing,True
        text,warnings=extract_text(filename,raw,app.config["OCR_ENABLED"])
        extracted,evidence,notes=parse(text)
        notes+=supplement(text,extracted,evidence,app.config["OLLAMA_MODEL"])
        return store.ingest(digest,filename,text,extracted,evidence,warnings+notes)

    @app.get("/")
    def index():
        records=store.list()
        return render_template("index.html",records=records,
            approved=sum(r["status"]=="Approved" for r in records),
            drafts=sum(r["status"]=="Draft" for r in records))

    @app.post("/upload")
    def upload():
        check_csrf()
        file=request.files.get("file")
        if not file or not file.filename:
            flash("Select a quotation file.","error"); return redirect(url_for("index"))
        try:
            id,duplicate=ingest(file.filename,file.read(MAX_BYTES+1))
            flash("Existing quotation opened (duplicate file)." if duplicate else "Draft created. Verify extraction against source.","success")
            return redirect(url_for("review",id=id))
        except ValueError as ex:
            flash(str(ex),"error"); return redirect(url_for("index"))

    @app.post("/demo")
    def demo():
        check_csrf()
        for path in sorted((ROOT/"samples").glob("*.txt")): ingest(path.name,path.read_bytes())
        flash("Sample quotations loaded as drafts. Review and approve them before comparing.","success")
        return redirect(url_for("index"))

    @app.get("/quote/<int:id>")
    def review(id):
        record=store.get(id)
        if not record: abort(404)
        return render_template("review.html",record=record,fields=FIELDS)

    @app.post("/quote/<int:id>")
    def save(id):
        check_csrf()
        record=store.get(id)
        if not record: abort(404)
        data={k:request.form.get(k,"") for k in FIELDS}
        columns=[request.form.getlist(k) for k in ("sku","description","qty","uom","unit_price")]
        if len(set(map(len,columns)))!=1 or len(columns[0])>100: abort(400)
        data["items"]=[dict(zip(("sku","description","qty","uom","unit_price"),row)) for row in zip(*columns)]
        approve=request.form.get("action")=="approve"
        try:
            validated=clean(data,approve)
            store.save(id,validated,"Approved" if approve else "Draft")
            flash("Quotation approved for comparison." if approve else "Draft saved.","success")
            return redirect(url_for("review",id=id))
        except ValueError as ex:
            flash(str(ex),"error")
            record["data"]=data
            return render_template("review.html",record=record,fields=FIELDS),422

    def selected():
        try: ids=list(dict.fromkeys(int(x) for x in request.args.getlist("id")))
        except ValueError as ex: raise ValueError("Invalid quotation selection.") from ex
        if not 2<=len(ids)<=6: raise ValueError("Select 2 to 6 quotations.")
        quotes=[]
        for id in ids:
            r=store.get(id)
            if not r: raise ValueError("Quotation not found.")
            quotes.append({**r["data"],"id":id,"status":r["status"]})
        return compare(quotes)

    @app.get("/compare")
    def comparison():
        try: result=selected()
        except ValueError as ex:
            flash(str(ex),"error"); return redirect(url_for("index"))
        return render_template("compare.html",result=result,ids=request.args.getlist("id"))

    @app.get("/compare.csv")
    def export():
        try: result=selected()
        except ValueError as ex: return str(ex),400
        # Neutralize spreadsheet formula injection in all text cells.
        def safe(x):
            x=str(x)
            return "'"+x if x.lstrip().startswith(("=","+","-","@")) or x.startswith(("\t","\r","\n")) else x
        out=io.StringIO(); writer=csv.writer(out)
        writer.writerow(["Supplier","Reference","Currency","Subtotal","Calculated landed total","Supplier-stated total","Valid","Overall comparable","Lowest comparable total"])
        for s in result["summaries"]:
            q=s["quote"];writer.writerow([safe(x) for x in [q["supplier"],q["reference"],q["currency"],s["subtotal"],s["total"],s["reported_total"],s["valid"],result["comparable"],s["best"]]])
        writer.writerow([]);writer.writerow(["Currency","SKU","Unit","Quantity","Supplier","Unit price","Lowest comparable unit price"])
        for row in result["rows"]:
            for q,cell in zip(result["quotes"],row["cells"]):
                writer.writerow([safe(x) for x in [row["currency"],row["sku"],row["uom"],row["qty"],q["supplier"],cell["price"],cell["best"]]])
        if result["reasons"]:
            writer.writerow([]);writer.writerow(["Comparison limitations",*result["reasons"]])
        return Response(out.getvalue(),mimetype="text/csv",headers={"Content-Disposition":"attachment; filename=quotation-comparison.csv"})

    @app.get("/api/health")
    def health(): return jsonify(status="ok",automation_enabled=bool(app.config["INTAKE_TOKEN"]))

    @app.post("/api/quotes/intake")
    def api_intake():
        token=app.config["INTAKE_TOKEN"]
        if not token: return jsonify(error="Configure INTAKE_TOKEN to enable automation."),503
        header=request.headers.get("Authorization","")
        if not secrets.compare_digest(header,"Bearer "+token): return jsonify(error="Unauthorized"),401
        body=request.get_json(silent=True)
        if not isinstance(body,dict) or not isinstance(body.get("filename"),str): return jsonify(error="Expected filename and content_base64."),400
        try:
            if isinstance(body.get("content_base64"),str):
                raw=base64.b64decode(body["content_base64"],validate=True)
            elif isinstance(body.get("source_text"),str) and body["filename"].lower().endswith(".txt"):
                raw=body["source_text"].encode("utf-8")
            else: raise ValueError("PDF requires content_base64; text accepts source_text.")
            id,duplicate=ingest(body["filename"],raw)
        except (ValueError,binascii.Error) as ex: return jsonify(error=str(ex)),422
        return jsonify(id=id,duplicate=duplicate,status=store.get(id)["status"],review_url=url_for("review",id=id)),200 if duplicate else 201

    return app

if __name__=="__main__":
    create_app().run(host="127.0.0.1",port=5000,debug=False)
