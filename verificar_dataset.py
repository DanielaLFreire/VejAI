"""
verificar_dataset.py
====================
Compara o diretório dataset/ e o dataset.zip, amostra por amostra, contra
o sha256 gravado no manifest. Diz qual fonte é canônica e quantas amostras
de cada uma divergem.

Rode da raiz do repo:
    python verificar_dataset.py
"""
import hashlib
import json
import zipfile
from collections import Counter
from pathlib import Path

manifest = json.loads(Path("manifest.json").read_text(encoding="utf-8"))
amostras = manifest["amostras"]

# --- diretório ---
def sha_dir(arquivo):
    p = Path("dataset") / arquivo
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None

# --- zip ---
zip_path = Path("dataset.zip")
por_base = {}
if zip_path.exists():
    zf = zipfile.ZipFile(zip_path)
    por_base = {Path(n).name: n for n in zf.namelist() if n.lower().endswith(".pdf")}

def sha_zip(arquivo):
    if not por_base:
        return None
    e = por_base.get(Path(arquivo).name)
    return hashlib.sha256(zf.read(e)).hexdigest() if e else None

dir_ok = dir_mis = dir_falta = 0
zip_ok = zip_mis = zip_falta = 0
mis_dir, mis_zip = [], []
mis_zip_por_familia = Counter()

for a in amostras:
    esp = a.get("sha256")
    sd, sz = sha_dir(a["arquivo"]), sha_zip(a["arquivo"])

    if sd is None:
        dir_falta += 1
    elif sd == esp:
        dir_ok += 1
    else:
        dir_mis += 1
        mis_dir.append(a["id"])

    if sz is None:
        zip_falta += 1
    elif sz == esp:
        zip_ok += 1
    else:
        zip_mis += 1
        mis_zip.append(a["id"])
        mis_zip_por_familia[(a.get("familia"), a.get("variante"))] += 1

if por_base:
    zf.close()

n = len(amostras)
print(f"Total de amostras no manifest: {n}\n")
print(f"diretório dataset/ : ok={dir_ok}  divergentes={dir_mis}  ausentes={dir_falta}")
print(f"dataset.zip        : ok={zip_ok}  divergentes={zip_mis}  ausentes={zip_falta}")

if mis_zip:
    print(f"\nDivergências no zip por família/variante:")
    for (fam, var), c in sorted(mis_zip_por_familia.items()):
        print(f"  {fam} / {var}: {c}")
    print(f"  (primeiros ids: {mis_zip[:8]})")

print("\nVEREDITO:")
if dir_ok == n:
    print("  ✔ O diretório dataset/ é CANÔNICO (bate 100% com o manifest).")
    print("    Regerar o zip a partir dele:")
    print("        cd dataset && zip -r ../dataset.zip pdfs/ && cd ..")
    print("    (o teste usa basename, então a estrutura interna do zip não importa)")
elif dir_mis or dir_falta:
    print("  ✘ O diretório também diverge do manifest. Regerar do gerador:")
    print("        python gerar_dataset.py --manifest manifest.json --out dataset/")
    print("    e então re-verificar com este script antes de zipar.")
