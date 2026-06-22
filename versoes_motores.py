#!/usr/bin/env python3
"""Imprime as versões dos motores de PDF e das dependências do PhantomLint
LENDO DO AMBIENTE ATUAL. Rode no .venv que executou o experimento de ingestão
(Apêndice C) e o PhantomLint — não confie no requirements-dev.txt nem no .lock,
que podem ser de outro ambiente.

Uso:
    source .venv/bin/activate
    python versoes_motores.py
"""
import importlib.metadata as md
import shutil
import subprocess
import sys


def ver(dist):
    try:
        return md.version(dist)
    except md.PackageNotFoundError:
        return "AUSENTE"


print(f"Python: {sys.version.split()[0]}\n")

print("== Motores de PDF (Apêndice C) ==")
for dist in ["pypdf", "PyMuPDF", "pdfplumber", "pdfminer.six", "pypdfium2", "unstructured"]:
    print(f"  {dist:16s} {ver(dist)}")

print("\n== Dependências do PhantomLint (§4.4) ==")
for dist in ["pytesseract", "sentence-transformers", "transformers", "torch", "pdf2image"]:
    print(f"  {dist:22s} {ver(dist)}")

# Tesseract é binário do sistema, não pacote pip:
tb = shutil.which("tesseract")
if tb:
    out = subprocess.run([tb, "--version"], capture_output=True, text=True)
    primeira = (out.stdout or out.stderr).splitlines()[0]
    print(f"\n  tesseract (binário): {primeira}")
    langs = subprocess.run([tb, "--list-langs"], capture_output=True, text=True)
    linhas = langs.stdout.splitlines()
    print("  idiomas instalados:", " ".join(linhas[1:]) if len(linhas) > 1 else "?")
else:
    print("\n  tesseract: binário não encontrado no PATH "
          "(instale tesseract-ocr e o pacote de idioma por-PT)")
