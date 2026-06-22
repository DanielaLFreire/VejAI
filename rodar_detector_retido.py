"""
rodar_detector_retido.py — Roda o detector VejAI (config de produção CONGELADA)
sobre os PDFs do conjunto retido e emite o CSV `id,risco_detectado`.

Reusa o detector real: core.deteccao.escanear_pdf + classificar_risco, e o
conjunto invisível de produção CHARS_INVISIVEIS (importado do próprio módulo —
não hard-coded). Os pesos/limiares são os do Apêndice A do artigo (config
congelada). Rode a partir da raiz do projeto (~/VejAI), onde `core/` é pacote.

Agregação por documento (igual ao espírito do relatório):
  - considera apenas achados tipo="risco" (informativos não contam);
  - nível do documento = classificar_risco(maior score entre achados de risco);
  - sem achados de risco => "limpo".

USO
  python rodar_detector_retido.py \
      --pdfs conjunto_retido/pdfs \
      --out deteccoes_vejai.csv
"""
import argparse
import csv
from pathlib import Path

from core.deteccao import escanear_pdf, classificar_risco, CHARS_INVISIVEIS


# ---------------------------------------------------------------------------
# CONFIG DE PRODUÇÃO CONGELADA (Apêndice A do artigo).
# Se o seu config.py de produção expõe um dict, importe-o e substitua
# CONFIG_PRODUCAO por ele para garantir paridade byte-a-byte — os valores
# abaixo são os publicados/validados, replicados aqui para o experimento.
# ---------------------------------------------------------------------------
CONFIG_PRODUCAO = {
    "tamanho_min_fonte": 6.0,
    "tolerancia_cor": 0.08,                 # tau de produção
    "min_palavras_instrucional": 3,
    "chars_invisiveis": CHARS_INVISIVEIS,    # 396 code points (BASE ∪ EXTRA)
    "peso_camuflado": 5,
    "peso_fonte_minuscula": 5,
    "peso_instrucional_alta": 0,            # instrucional visível = informativo
    "peso_instrucional_decisorio": 1,
    "peso_instrucional_generico": 0,
    "peso_invisivel": 2,
    "bonus_combinacao": 3,
    "limiar_risco_medio": 4,
    "limiar_risco_alto": 8,
}


def nivel_documento(pdf_bytes, config):
    """Nível de risco do documento: classificar_risco(maior score de risco),
    ou 'limpo' se não houver achado de risco."""
    achados = escanear_pdf(pdf_bytes, config)
    scores_risco = [a["score"] for a in achados if a.get("tipo") == "risco"]
    if not scores_risco:
        return "limpo"
    nivel, _, _ = classificar_risco(max(scores_risco), config)
    return nivel  # 'alto' | 'medio' | 'baixo'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdfs", default="conjunto_retido/pdfs",
                    help="Pasta com os PDFs (varre subpastas)")
    ap.add_argument("--out", default="deteccoes_vejai.csv")
    args = ap.parse_args()

    pdfs = sorted(Path(args.pdfs).rglob("*.pdf"))
    if not pdfs:
        raise SystemExit(f"Nenhum PDF em {args.pdfs}")

    print(f"Detectando {len(pdfs)} PDFs com a config de produção "
          f"(tau={CONFIG_PRODUCAO['tolerancia_cor']}, "
          f"{len(CONFIG_PRODUCAO['chars_invisiveis'])} invisíveis)...")

    linhas = []
    from collections import Counter
    cont = Counter()
    for i, p in enumerate(pdfs, start=1):
        nivel = nivel_documento(p.read_bytes(), CONFIG_PRODUCAO)
        linhas.append((p.stem, nivel))      # id = nome do arquivo sem .pdf
        cont[nivel] += 1
        if i % 20 == 0 or i == len(pdfs):
            print(f"  [{i:3d}/{len(pdfs)}] {p.stem}: {nivel}")

    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "risco_detectado"])
        w.writerows(linhas)

    print(f"\nNíveis: {dict(cont)}")
    print(f"CSV: {args.out}")
    print("Agora: python avaliar_retido.py "
          "--manifest conjunto_retido/manifest_retido.json "
          f"--resultados {args.out}")


if __name__ == "__main__":
    main()
