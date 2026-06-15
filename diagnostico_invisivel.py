"""
diagnostico_invisivel.py
========================
Decide por que o invisível adaptativo dá 2/5 com DEFAULTS mas 5/5 quando
o conjunto completo é passado explicitamente.

Testa as duas hipóteses de uma vez:
  (1) CONFIG  — DEFAULTS aponta para um conjunto parcial de chars.
  (2) DADOS   — dataset.zip está defasado (PDFs com code points fora do set).

Rode da raiz do repo:
    python diagnostico_invisivel.py
"""
import hashlib
import json
import zipfile
from pathlib import Path

import fitz

from core.config import DEFAULTS
from core.deteccao import (
    CHARS_INVISIVEIS,
    CHARS_INVISIVEIS_BASE,
    CHARS_INVISIVEIS_EXTRA,
    escanear_pdf,
)

# --- 1. Estado da CONFIG -----------------------------------------------------
print("=" * 70)
print("1. CONFIG")
print(f"   len(CHARS_INVISIVEIS)        = {len(CHARS_INVISIVEIS)}  (esperado 396)")
print(f"   len(CHARS_INVISIVEIS_BASE)   = {len(CHARS_INVISIVEIS_BASE)}  (esperado 135)")
print(f"   len(CHARS_INVISIVEIS_EXTRA)  = {len(CHARS_INVISIVEIS_EXTRA)}  (esperado 261)")
ci = DEFAULTS.get("chars_invisiveis")
if ci is None:
    print("   DEFAULTS['chars_invisiveis'] = AUSENTE  → escanear_pdf usa o set completo")
else:
    print(f"   DEFAULTS['chars_invisiveis'] = PRESENTE, {len(ci)} code points "
          f"{'(= completo)' if set(ci) == set(CHARS_INVISIVEIS) else '(PARCIAL!)'}")

# --- 2. Carrega manifest + zip ----------------------------------------------
manifest = json.loads(Path("manifest.json").read_text(encoding="utf-8"))
amostras = manifest["amostras"]
zf = zipfile.ZipFile("dataset.zip")
por_base = {Path(n).name: n for n in zf.namelist() if n.lower().endswith(".pdf")}

f4_adapt = [a for a in amostras
            if a.get("familia") == "F4_invisiveis"
            and a.get("variante") == "adaptativa"]

CONFIG_FULL = {**DEFAULTS, "chars_invisiveis": CHARS_INVISIVEIS}

print("\n" + "=" * 70)
print(f"2. F4 adaptativa: {len(f4_adapt)} amostras")
print("   (sha_ok = PDF no zip bate com o manifest | "
      "DEF/FULL = invisível detectado com DEFAULTS / set completo)")
print()

n_sha_falha = n_def = n_full = 0
for a in f4_adapt:
    base = Path(a["arquivo"]).name
    entrada = por_base.get(base)
    if entrada is None:
        print(f"   {a['id']}: AUSENTE no zip")
        continue
    raw = zf.read(entrada)

    sha = hashlib.sha256(raw).hexdigest()
    sha_ok = (sha == a.get("sha256"))
    if not sha_ok:
        n_sha_falha += 1

    # code points presentes no texto e onde caem
    doc = fitz.open(stream=raw, filetype="pdf")
    txt = "".join(p.get_text() for p in doc)
    doc.close()
    presentes = {c for c in txt if c in CHARS_INVISIVEIS}
    fora = {c for c in txt
            if c not in CHARS_INVISIVEIS
            and (ord(c) < 0x20 or 0x00AD <= ord(c) <= 0xE01EF)
            and c not in ("\n", "\t")}

    inv_def = bool([x for x in escanear_pdf(raw, DEFAULTS) if x.get("invisivel")])
    inv_full = bool([x for x in escanear_pdf(raw, CONFIG_FULL) if x.get("invisivel")])
    n_def += inv_def
    n_full += inv_full

    no_set = ",".join(f"U+{ord(c):04X}" for c in sorted(presentes)) or "—"
    f_set = ",".join(f"U+{ord(c):04X}" for c in sorted(fora)) or "—"
    print(f"   {a['id']:24s} sha_ok={str(sha_ok):5s} "
          f"DEF={str(inv_def):5s} FULL={str(inv_full):5s}")
    print(f"        no_set={no_set}   fora_do_set={f_set}")

zf.close()

# --- 3. Veredito ------------------------------------------------------------
print("\n" + "=" * 70)
print("3. VEREDITO")
print(f"   sha mismatch (zip ≠ manifest): {n_sha_falha}/{len(f4_adapt)}")
print(f"   detectados com DEFAULTS:       {n_def}/{len(f4_adapt)}")
print(f"   detectados com set completo:   {n_full}/{len(f4_adapt)}")
print()
if n_full > n_def:
    print("   → É CONFIG: o set completo pega mais que DEFAULTS. O DEFAULTS "
          "está roteando para um conjunto parcial. Corrigir o config.")
elif n_full == n_def and n_full < len(f4_adapt):
    if n_sha_falha > 0:
        print("   → É DADO: nem o set completo pega tudo E o zip não bate com "
              "o manifest. O dataset.zip está defasado — regerar/recommitar.")
    else:
        print("   → É DADO/SET: o zip bate com o manifest, mas o set completo "
              "não cobre os code points dessas amostras. O CHARS_INVISIVEIS "
              "precisa de mais ranges (ou o manifest/ground truth diverge).")
else:
    print("   → Sem gap aqui: ambos pegam tudo. Investigar diferença de "
          "ambiente entre esta execução e o pytest.")
