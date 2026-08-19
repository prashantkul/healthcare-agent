# Act 3 — the agent reads the PDF itself

Real notes aren't clean strings — they're documents. The corpus has 52 synthetic
clinic-letterhead PDFs (SOAP, EHR-table and narrative layouts, all identifiers
fictional). The file is sent to Gemini **natively** as an `application/pdf` part —
there is no OCR stage to maintain or to fail.

```bash
python -m demo.cli --note data/notes_pdf/std03_cap_pcn_anaph.pdf --theme midnight
```{{exec}}

The CLI first shows the PDF's extracted text layer so you can see what the model sees,
then the same structured assessment as before: pneumonia, CURB-65 computed by tool,
and — because this patient also reports penicillin anaphylaxis — the beta-lactams land
on the avoid list again.

Same contract whether the input is pasted text or a document. That matters for the
next act, because documents are also the **attack surface**.
