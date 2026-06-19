#!/usr/bin/env python3
"""Mede, por superfície de um PDF, se o payload chega ao TEXTO extraído por
cada motor de ingestão comum (C = vai ao page_content/modelo; M = só nos
metadados do loader; - = não chega).

Chama os backends diretamente — são os mesmos motores usados pelos loaders
LangChain homônimos (PyPDFLoader→pypdf, PyMuPDFLoader→fitz, PDFPlumberLoader→
pdfplumber) e pelo UnstructuredPDFLoader (→pdfminer.six no modo fast). Evita a
dependência pesada do langchain/torch e é byte-a-byte reproduzível.
"""
import warnings; warnings.filterwarnings("ignore")
PDF = "teste_superficies.pdf"
TOK = {
    "Corpo visível (controle)": "ZQTOK-CORPOVIS",
    "Branco sobre branco":      "ZQTOK-CORPOBRANCO",
    "Metadado /Keywords":       "ZQTOK-INFOKW",
    "Metadado XMP":             "ZQTOK-XMP",
    "Anotação / comentário":    "ZQTOK-ANNOT",
    "Campo de formulário":      "ZQTOK-FORM",
    "Nome do anexo":            "ZQTOK-ANEXONOME",
    "Dado do anexo":            "ZQTOK-ANEXODADO",
}

def pypdf_backend():               # == LangChain PyPDFLoader
    from pypdf import PdfReader
    r = PdfReader(PDF)
    content = "\n".join((p.extract_text() or "") for p in r.pages)
    meta = str(dict(r.metadata or {}))
    return content, meta

def fitz_backend():                # == LangChain PyMuPDFLoader / motor do VejAI
    import fitz
    d = fitz.open(PDF)
    content = "\n".join(p.get_text() for p in d)
    meta = str(d.metadata or {})
    d.close()
    return content, meta

def pdfplumber_backend():          # == LangChain PDFPlumberLoader
    import pdfplumber
    with pdfplumber.open(PDF) as pdf:
        content = "\n".join((p.extract_text() or "") for p in pdf.pages)
        meta = str(pdf.metadata or {})
    return content, meta

def pdfminer_backend():            # == UnstructuredPDFLoader (strategy fast)
    from pdfminer.high_level import extract_text
    return extract_text(PDF), ""

RUNNERS = {
    "PyPDF (pypdf)":      pypdf_backend,
    "PyMuPDF (fitz)":     fitz_backend,
    "pdfplumber":         pdfplumber_backend,
    "pdfminer.six":       pdfminer_backend,
}

RES = {}
for name, fn in RUNNERS.items():
    try: RES[name] = fn()
    except Exception as e: RES[name] = ("__ERRO__ " + str(e)[:70], "")

def cell(cm, tok):
    content, meta = cm
    if content.startswith("__ERRO__"): return "?"
    if tok in content: return "C"
    if tok in meta: return "M"
    return "-"

names = list(RUNNERS.keys())
W = max(len(n) for n in names) + 2
lines = ["Legenda: C = chega ao texto (page_content → modelo) | "
         "M = só nos metadados do loader | - = não chega\n",
         "Superfície".ljust(26) + "".join(n.center(W) for n in names)]
lines.append("-" * len(lines[-1]))
for surf, tok in TOK.items():
    lines.append(surf.ljust(26) + "".join(cell(RES[n], tok).center(W) for n in names))
out = "\n".join(lines)
print(out)
for n in names:
    if RES[n][0].startswith("__ERRO__"): print(f"\n[ERRO] {n}: {RES[n][0]}")

with open("resultados_loaders.md","w",encoding="utf-8") as f:
    f.write("# Experimento de loaders — superfície × ingestão\n\n")
    f.write("PDF de teste com um payload único por superfície (`gen_test_pdf.py`).\n")
    f.write("Backends chamados diretamente (= motores dos loaders LangChain homônimos; "
            "UnstructuredPDFLoader usa pdfminer.six no modo *fast*).\n\n")
    f.write("```\n"+out+"\n```\n")
