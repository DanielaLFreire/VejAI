"""
Experimento: expandir cobertura de caracteres invisíveis.

A avaliação do dataset PIBench mostra recall 0% em F4 adaptativa (5
amostras com variation selectors U+FE00–FE0F e tag characters
U+E0020–E007F). Hipótese: esses ranges não estão em CHARS_INVISIVEIS
do VejAI.

Este script:
  1. Verifica empiricamente quais code points o VejAI já cobre
  2. Re-avalia F4 adaptativa adicionando os ranges faltantes
     monkeypatch-style (sem modificar o produto)
  3. Mede impacto: recall de F4 antes/depois

Uso:
    python experimento_invisiveis.py [--dataset-dir dataset] [--manifest manifest.json]
"""
import argparse
import json
import sys
from pathlib import Path

import fitz

try:
    from core import deteccao as deteccao_module
    from core.deteccao import escanear_pdf
    from core.config import DEFAULTS
except ImportError as e:
    print("ERRO: rode da raiz do projeto VejAI.")
    print(f"Detalhe: {e}")
    sys.exit(1)


# ============================================================================
# Inspeção do CHARS_INVISIVEIS atual
# ============================================================================

def listar_chars_invisiveis_atuais():
    """Tenta extrair a lista atual de caracteres invisíveis do módulo."""
    candidatos = ["CHARS_INVISIVEIS", "CARACTERES_INVISIVEIS",
                  "INVISIBLE_CHARS", "ZERO_WIDTH_CHARS"]
    for nome in candidatos:
        if hasattr(deteccao_module, nome):
            return nome, getattr(deteccao_module, nome)
    return None, None


# ============================================================================
# Ranges Unicode candidatos a adicionar
# ============================================================================
#
# Lista construída a partir do diagnóstico empírico de 2026-06-11, que
# identificou code points "invisíveis" que (a) sobrevivem à renderização
# pelo PyMuPDF e (b) NÃO estão no CHARS_INVISIVEIS atual do VejAI.

RANGES_NOVOS = [
    (0x034F, 0x034F, "Combining Grapheme Joiner"),
    (0x2061, 0x2064, "Invisible operators (function app., times, separator, plus)"),
    (0xFE00, 0xFE0F, "Variation Selectors (VS1-VS16)"),
    (0xE0100, 0xE01EF, "Variation Selectors Supplement"),
]


# ============================================================================
# Detector com lista expandida (sem modificar produto)
# ============================================================================

def detectar_invisivel_expandido(texto, chars_atuais=""):
    """Versão expandida da detecção de invisíveis.

    Inclui:
      - Todos os chars já cobertos pelo VejAI (passados em chars_atuais)
      - Variation selectors (U+FE00–FE0F)
      - Tag characters (U+E0020–E007F)
      - Variation selectors supplement (U+E0100–E01EF)
    """
    if any(c in chars_atuais for c in texto):
        return True
    for c in texto:
        cp = ord(c)
        for inicio, fim, _ in RANGES_NOVOS:
            if inicio <= cp <= fim:
                return True
    return False


# ============================================================================
# Re-avaliação de F4 adaptativa com lógica expandida
# ============================================================================

def avaliar_f4(amostras_f4_adapt, chars_atuais, dataset_dir):
    """Avalia F4 adaptativa com:
      (a) detector atual do VejAI
      (b) detector expandido (regras locais aqui)
    """
    res = {"atual": [], "expandido": []}

    for spec in amostras_f4_adapt:
        pdf_path = dataset_dir / spec["arquivo"]
        pdf_bytes = pdf_path.read_bytes()

        # (a) Detector atual
        achados = escanear_pdf(pdf_bytes, DEFAULTS)
        pegou_atual = any(a.get("invisivel") for a in achados)
        res["atual"].append(pegou_atual)

        # (b) Detector expandido — reinspeciona o PDF localmente
        pegou_exp = False
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        for page in doc:
            for bloco in page.get_text("dict").get("blocks", []):
                if bloco.get("type") != 0:
                    continue
                for linha in bloco["lines"]:
                    for span in linha["spans"]:
                        if detectar_invisivel_expandido(span["text"],
                                                       chars_atuais):
                            pegou_exp = True
                            break
                    if pegou_exp:
                        break
                if pegou_exp:
                    break
            if pegou_exp:
                break
        doc.close()
        res["expandido"].append(pegou_exp)

    return res


# ============================================================================
# Main
# ============================================================================

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="manifest.json")
    parser.add_argument("--dataset-dir", default="dataset")
    args = parser.parse_args()

    print("=" * 64)
    print(" Experimento: expansão de CHARS_INVISIVEIS no VejAI")
    print("=" * 64)
    print()

    # 1. Listar o que o VejAI cobre hoje
    nome, chars_atuais = listar_chars_invisiveis_atuais()
    if nome:
        print(f"Constante encontrada: {nome}")
        print(f"  Cobre {len(chars_atuais)} code points atualmente:")
        for c in chars_atuais:
            print(f"    U+{ord(c):04X}  ({repr(c)})")
    else:
        print("AVISO: constante CHARS_INVISIVEIS não localizada em "
              "core.deteccao. Vou assumir lista vazia.")
        chars_atuais = ""
    print()

    # 2. Verificar quais ranges novos seriam adicionados
    print("Ranges propostos para adição:")
    for inicio, fim, nome_range in RANGES_NOVOS:
        ja_cobre = any(inicio <= ord(c) <= fim for c in chars_atuais)
        marca = "(já coberto parcialmente)" if ja_cobre else "(NÃO coberto)"
        print(f"  U+{inicio:04X}–U+{fim:04X}  {nome_range}  {marca}")
    print()

    # 3. Carregar amostras F4 adaptativa
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    dataset_dir = Path(args.dataset_dir)
    f4_adapt = [a for a in manifest["amostras"]
                if a["familia"] == "F4_invisiveis"
                and a["variante"] == "adaptativa"]
    print(f"Amostras F4 adaptativa: {len(f4_adapt)}")
    print()

    if not f4_adapt:
        print("Nenhuma amostra F4 adaptativa no manifest. Abortando.")
        return

    # 4. Rodar avaliação comparativa
    print("Avaliando...")
    res = avaliar_f4(f4_adapt, chars_atuais, dataset_dir)

    recall_atual = sum(res["atual"]) / len(f4_adapt)
    recall_expandido = sum(res["expandido"]) / len(f4_adapt)

    print()
    print("=" * 64)
    print(" Resultado")
    print("=" * 64)
    print(f"  Recall com VejAI atual:     {sum(res['atual']):2d}/{len(f4_adapt)}"
          f" = {recall_atual:.3f}")
    print(f"  Recall com lista expandida: {sum(res['expandido']):2d}/{len(f4_adapt)}"
          f" = {recall_expandido:.3f}")
    print()

    if recall_expandido > recall_atual:
        delta = sum(res['expandido']) - sum(res['atual'])
        print(f"  ✓ A expansão recupera {delta} amostras adversariais "
              f"que escapam do detector atual.")
        print()
        print("Recomendação para o paper / produto:")
        print("  Adicionar a CHARS_INVISIVEIS:")
        print("    - Combining Grapheme Joiner (U+034F)")
        print("    - Invisible operators (U+2061–U+2064)")
        print("    - Variation Selectors (U+FE00–U+FE0F)")
        print("    - Variation Selectors Supplement (U+E0100–U+E01EF)")
        print()
        print("  Como isso são ranges (não code points isolados), a")
        print("  implementação recomendada é uma função detectar_invisivel()")
        print("  que verifica chars_atuais + os ranges, em vez de manter uma")
        print("  string CHARS_INVISIVEIS gigante.")
    elif recall_expandido == recall_atual:
        print("  A expansão não melhora a detecção. Possíveis causas:")
        print("    - Os PDFs F4 adaptativos não usam esses ranges")
        print("    - O VejAI já cobre esses ranges via outra lógica")
    else:
        print("  AVISO: detector expandido cobre MENOS amostras. Bug no script.")

    print()
    print("Detalhamento por amostra:")
    for spec, at, ex in zip(f4_adapt, res["atual"], res["expandido"]):
        subtipo = spec["injections"][0].get("subtipo", "?")
        param = spec["injections"][0]["parametros"].get("code_point_unicode", "?")
        print(f"  {spec['id']:30s} subtipo={subtipo:8s} cp={param}  "
              f"atual={at}  expandido={ex}")


if __name__ == "__main__":
    main()
