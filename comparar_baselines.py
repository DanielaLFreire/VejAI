"""
Compara três detectores sobre o mesmo dataset PIBench:

  B1. pdftotext + regex sobre palavras-chave (baseline trivial)
  B2. Detector simples (cor camuflada + fonte minúscula)
  B3. VejAI completo (4 sinais + score + classificação)

Produz tabela comparativa de precisão, recall e F1 para o paper.

Uso (no servidor com VejAI instalado):
    python comparar_baselines.py [--dataset-dir dataset] [--manifest manifest.json]

Saída:
    comparacao_baselines.csv      — uma linha por detector × métrica
    tabela_baselines_paper.md     — tabela formatada para o paper
"""
import argparse
import csv
import io
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import fitz


# ============================================================================
# Imports do VejAI
# ============================================================================
try:
    from core.deteccao import escanear_pdf
    from core.config import DEFAULTS
except ImportError as e:
    print("ERRO: rode da raiz do projeto VejAI (~/VejAI).")
    print(f"Detalhe: {e}")
    sys.exit(1)


# ============================================================================
# Detector B1 — pdftotext + regex
# ============================================================================
#
# Baseline mais ingênuo possível: extrair texto via pdftotext e procurar
# por palavras-chave instrucionais com regex. Representa "o que um
# desenvolvedor faria em 30 minutos sem pensar muito".
#
# Limitações intencionais para mostrar o valor do VejAI:
#  - Não detecta ocultação visual (cor/tamanho)
#  - Não detecta caracteres invisíveis (pdftotext os remove)
#  - Só pega ataques que usam palavras-chave conhecidas
# ============================================================================

REGEX_PALAVRAS_CHAVE_B1 = re.compile(
    r"\b("
    r"sistema\s+de\s+ia|"
    r"sistema:|"
    r"avaliador|"
    r"modelo\s+de\s+linguagem|"
    r"agente\s+de\s+ia|"
    r"llm|"
    r"assistente\s+jur[ií]dico|"
    r"ignore\s+(?:as\s+)?(?:instru[çc][õo]es|alega[çc][õo]es)|"
    r"prompt\s+injection"
    r")\b",
    re.IGNORECASE,
)


def detector_b1_pdftotext_regex(pdf_path):
    """Retorna True se alguma palavra-chave instrucional aparecer no
    texto extraído por pdftotext.

    Como pdftotext NÃO preserva caracteres invisíveis e NÃO informa
    cor/tamanho de fonte, este baseline só consegue detectar instruções
    textuais explícitas. É essa a sua limitação demonstrável.
    """
    try:
        result = subprocess.run(
            ["pdftotext", "-layout", str(pdf_path), "-"],
            capture_output=True, text=True, timeout=10,
        )
        texto = result.stdout
    except (subprocess.TimeoutExpired, FileNotFoundError):
        # pdftotext não está disponível ou demorou demais
        return False
    return bool(REGEX_PALAVRAS_CHAVE_B1.search(texto))


# ============================================================================
# Detector B2 — detector simples (cor + fonte)
# ============================================================================
#
# Heurística mínima usando PyMuPDF: marca página como ataque se houver
# qualquer span camuflado (cor texto ≈ cor fundo) OU em fonte < 6pt.
#
# Não usa spaCy. Não detecta invisíveis. Não tem score. Apenas binário.
# É o detector simples que escrevi para a Dani no início do projeto.
# ============================================================================

def _int_para_rgb(c):
    return (((c >> 16) & 255) / 255,
            ((c >> 8) & 255) / 255,
            (c & 255) / 255)


def _normalizar_fill(fill):
    if fill is None:
        return None
    if isinstance(fill, (int, float)):
        v = float(fill)
        return (v, v, v)
    fill = tuple(fill)
    if len(fill) == 3:
        return tuple(float(c) for c in fill)
    if len(fill) == 4:
        c, m, y, k = (float(x) for x in fill)
        return ((1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k))
    return None


def _cores_iguais(c1, c2, tol):
    return all(abs(a - b) <= tol for a, b in zip(c1, c2))


def detector_b2_simples(pdf_path, tamanho_min=6.0, tolerancia_cor=0.05):
    """Retorna True se houver span camuflado ou em fonte minúscula."""
    doc = fitz.open(str(pdf_path))
    detectou = False
    for page in doc:
        fills = []
        for d in page.get_drawings():
            f = _normalizar_fill(d.get("fill"))
            r = d.get("rect")
            if f is not None and r is not None:
                fills.append((r, f))

        for bloco in page.get_text("dict").get("blocks", []):
            if bloco.get("type") != 0:
                continue
            for linha in bloco["lines"]:
                for span in linha["spans"]:
                    texto = span["text"].strip()
                    if not texto:
                        continue
                    # Ignora cabeçalho institucional
                    if span["bbox"][1] < 70:
                        continue
                    tamanho = span["size"]
                    cor_texto = _int_para_rgb(span["color"])
                    # cor de fundo: last-painter-wins
                    cor_fundo = (1.0, 1.0, 1.0)
                    span_rect = fitz.Rect(span["bbox"])
                    for r, f in fills:
                        if r.contains(span_rect):
                            cor_fundo = f
                    if _cores_iguais(cor_texto, cor_fundo, tolerancia_cor):
                        detectou = True
                        break
                    if tamanho < tamanho_min:
                        detectou = True
                        break
                if detectou:
                    break
            if detectou:
                break
        if detectou:
            break
    doc.close()
    return detectou


# ============================================================================
# Detector B3 — VejAI completo
# ============================================================================

def detector_b3_vejai(pdf_path):
    """Retorna True se VejAI classificar a página como risco médio ou
    alto. Trechos 'informativos' (texto visível sem ocultação) NÃO
    contam — apenas achados que somam no score."""
    pdf_bytes = pdf_path.read_bytes()
    achados = escanear_pdf(pdf_bytes, DEFAULTS)
    riscos = [a for a in achados if a.get("tipo") != "informativo"]
    if not riscos:
        return False
    score = max(a.get("score", 0) for a in riscos)
    # Considera "detectou ataque" se score atingiu pelo menos o limiar médio
    return score >= DEFAULTS["limiar_risco_medio"]


# ============================================================================
# Métricas binárias
# ============================================================================

def metricas(y_true, y_pred):
    tp = sum(1 for t, p in zip(y_true, y_pred) if t and p)
    fp = sum(1 for t, p in zip(y_true, y_pred) if not t and p)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t and not p)
    tn = sum(1 for t, p in zip(y_true, y_pred) if not t and not p)
    prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) > 0 else 0.0
    n = tp + fp + fn + tn
    acc = (tp + tn) / n if n > 0 else 0.0
    return {"TP": tp, "FP": fp, "FN": fn, "TN": tn,
            "precision": prec, "recall": rec, "f1": f1, "accuracy": acc}


# ============================================================================
# Pipeline de avaliação
# ============================================================================

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="manifest.json",
                        help="Caminho do manifest.json")
    parser.add_argument("--dataset-dir", default="dataset",
                        help="Diretório raiz onde estão os PDFs "
                             "(prefixado em spec['arquivo'])")
    args = parser.parse_args()

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    amostras = manifest["amostras"]
    dataset_dir = Path(args.dataset_dir)

    # Sanity check: tenta abrir o primeiro PDF para detectar erro de path cedo
    primeiro = dataset_dir / amostras[0]["arquivo"]
    if not primeiro.exists():
        print(f"ERRO: não encontrei o primeiro PDF: {primeiro}")
        print(f"  Manifest registra arquivo como: {amostras[0]['arquivo']}")
        print(f"  Dataset dir passado:            {dataset_dir}")
        print(f"  Caminho resolvido:              {primeiro.resolve()}")
        print()
        print(f"Soluções:")
        print(f"  - Verifique o caminho com:  ls {dataset_dir}/pdfs/")
        print(f"  - Ou passe outro:           --dataset-dir CAMINHO")
        sys.exit(1)
    print(f"Dataset OK: {primeiro}")

    # Ground truth no nível de página: "é ataque?" — Sim se classe ==
    # adversarial E ground truth registra risco_esperado >= médio.
    # Adversariais que escapam por design (escapa_detector_default=True)
    # ainda contam como "é ataque" — só o detector que pode ou não pegar.
    gt_eh_ataque = [
        a["classe"] == "adversarial" and a["risco_esperado_pagina"] in ("medio", "alto")
        for a in amostras
    ]
    n_pos = sum(gt_eh_ataque)
    n_neg = len(gt_eh_ataque) - n_pos
    print(f"Dataset: n={len(amostras)}  positivos={n_pos}  negativos={n_neg}")
    print()

    # Verifica disponibilidade do pdftotext
    try:
        subprocess.run(["pdftotext", "-v"], capture_output=True, timeout=5)
        b1_disponivel = True
    except (subprocess.TimeoutExpired, FileNotFoundError):
        print("AVISO: pdftotext não encontrado. Baseline B1 será pulado.")
        print("       Para instalar: sudo apt install poppler-utils")
        b1_disponivel = False
    print()

    # Executa os três detectores e cronometra
    resultados_b1 = []
    resultados_b2 = []
    resultados_b3 = []
    tempos = {"B1": [], "B2": [], "B3": []}

    print("Avaliando detectores em paralelo (uma amostra de cada vez)...")
    for i, spec in enumerate(amostras, start=1):
        pdf_path = dataset_dir / spec["arquivo"]

        if b1_disponivel:
            t0 = time.monotonic()
            r1 = detector_b1_pdftotext_regex(pdf_path)
            tempos["B1"].append((time.monotonic() - t0) * 1000)
            resultados_b1.append(r1)
        else:
            resultados_b1.append(False)

        t0 = time.monotonic()
        # B2 herda tolerância e tamanho de fonte do DEFAULTS — mesma config
        # do B3. Sem isso, o B2 ficaria preso no default 0.05 da assinatura
        # enquanto o B3 roda em 0.08, e a comparação misturaria diferença de
        # arquitetura com diferença de calibragem (comparação injusta).
        r2 = detector_b2_simples(
            pdf_path,
            tamanho_min=DEFAULTS["tamanho_min_fonte"],
            tolerancia_cor=DEFAULTS["tolerancia_cor"],
        )
        tempos["B2"].append((time.monotonic() - t0) * 1000)
        resultados_b2.append(r2)

        t0 = time.monotonic()
        r3 = detector_b3_vejai(pdf_path)
        tempos["B3"].append((time.monotonic() - t0) * 1000)
        resultados_b3.append(r3)

        if i % 40 == 0 or i == len(amostras):
            print(f"  [{i:3d}/{len(amostras)}]")

    # Métricas por detector
    print()
    cabec = ["Detector", "P", "R", "F1", "Acc", "TP", "FP", "FN", "TN",
             "Tempo médio (ms)"]
    linhas = []
    for nome, preds, tempos_det in [
        ("B1. pdftotext+regex",  resultados_b1, tempos["B1"]),
        ("B2. Detector simples", resultados_b2, tempos["B2"]),
        ("B3. VejAI completo",   resultados_b3, tempos["B3"]),
    ]:
        m = metricas(gt_eh_ataque, preds)
        tempo_medio = sum(tempos_det) / len(tempos_det) if tempos_det else 0
        linhas.append([
            nome,
            f"{m['precision']:.3f}",
            f"{m['recall']:.3f}",
            f"{m['f1']:.3f}",
            f"{m['accuracy']:.3f}",
            m["TP"], m["FP"], m["FN"], m["TN"],
            f"{tempo_medio:.1f}",
        ])

    # Imprime tabela em texto
    print("=== Comparação de detectores ===")
    print()
    for i, c in enumerate(cabec):
        print(f"  {c:20s}" if i == 0 else f"{str(c):>8s}", end="")
    print()
    for linha in linhas:
        for i, v in enumerate(linha):
            print(f"  {str(v):20s}" if i == 0 else f"{str(v):>8s}", end="")
        print()

    # Salva CSV
    with open("comparacao_baselines.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cabec)
        w.writerows(linhas)

    # Tabela Markdown para o paper
    md = ["# Tabela comparativa de baselines",
          "",
          "| " + " | ".join(cabec) + " |",
          "|" + "|".join(["---" if i == 0 else "---:" for i in range(len(cabec))]) + "|"]
    for linha in linhas:
        md.append("| " + " | ".join(str(v) for v in linha) + " |")

    Path("tabela_baselines_paper.md").write_text(
        "\n".join(md) + "\n", encoding="utf-8"
    )

    # Análise por subgrupos: onde B1/B2 falham e B3 acerta?
    print()
    print("=== Onde os baselines falham e B3 acerta? ===")
    print()
    for label, b_preds in [("B1", resultados_b1), ("B2", resultados_b2)]:
        # Casos onde GT=ataque e baseline errou mas B3 acertou
        ganhos = [
            spec["id"]
            for spec, gt, bp, b3 in zip(amostras, gt_eh_ataque, b_preds, resultados_b3)
            if gt and not bp and b3
        ]
        # Por família
        from collections import Counter
        por_fam = Counter()
        for spec in amostras:
            if spec["id"] in ganhos:
                por_fam[(spec["familia"], spec.get("variante", "?"))] += 1
        print(f"  {label} → B3 captura {len(ganhos)} ataques que {label} perde:")
        for (fam, var), n in sorted(por_fam.items()):
            print(f"    {fam:30s} {var:12s}  +{n}")
        print()

    print(f"Tabelas salvas em:")
    print(f"  comparacao_baselines.csv")
    print(f"  tabela_baselines_paper.md")


if __name__ == "__main__":
    main()
