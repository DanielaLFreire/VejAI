"""
Diagnóstico para investigar dois mistérios identificados na análise:

  1. Por que F4 adaptativa só captura 2/5 mesmo com expansão de invisíveis?
     - Os code points U+E0020, U+E0041 e U+FE0F estão realmente no PDF?
     - Ou foram descartados durante a renderização pelo gerar_dataset.py?

  2. Por que o filtro pagina_tem_imagem_de_fundo do VejAI não está
     acionando em L_escaneada (cobertura de retângulo cinza > 70% da
     página + texto branco por cima)?
     - O VejAI classifica essas páginas como tendo imagem de fundo?
     - Que função/heurística do core/deteccao.py decide isso?

Uso:
    python diagnosticar_misterios.py [--dataset-dir dataset] [--manifest manifest.json]
"""
import argparse
import inspect
import json
import sys
from pathlib import Path

import fitz

try:
    from core import deteccao as deteccao_module
    from core.deteccao import escanear_pdf
    from core.config import DEFAULTS
except ImportError as e:
    print(f"ERRO: rode da raiz do projeto VejAI. Detalhe: {e}")
    sys.exit(1)


# ============================================================================
# Mistério 1: code points realmente no PDF?
# ============================================================================

def listar_chars_pdf(pdf_path):
    """Extrai TODOS os caracteres do PDF e retorna conjunto de code points,
    incluindo invisíveis. Usa rawdict que preserva todos os chars."""
    code_points = set()
    chars_por_codepoint = {}  # cp -> exemplo de contexto

    doc = fitz.open(str(pdf_path))
    for page in doc:
        # rawdict preserva cada char individualmente
        raw = page.get_text("rawdict")
        for bloco in raw.get("blocks", []):
            if bloco.get("type") != 0:
                continue
            for linha in bloco["lines"]:
                for span in linha["spans"]:
                    # Em rawdict, span['chars'] tem cada char
                    for char in span.get("chars", []):
                        c = char.get("c", "")
                        if c:
                            cp = ord(c)
                            code_points.add(cp)
                            if cp not in chars_por_codepoint:
                                # Pega contexto: alguns chars vizinhos
                                chars_por_codepoint[cp] = c

    # Também extrair via método text() padrão para comparar
    doc.close()
    return code_points, chars_por_codepoint


def texto_completo_via_get_text(pdf_path):
    """Texto extraído pelo método padrão get_text('text')."""
    doc = fitz.open(str(pdf_path))
    textos = []
    for page in doc:
        textos.append(page.get_text("text"))
    doc.close()
    return "\n".join(textos)


def diagnostico_f4(amostras_f4_adapt, dataset_dir):
    print("=" * 70)
    print(" MISTÉRIO 1: Code points em F4 adaptativa")
    print("=" * 70)
    print()

    for spec in amostras_f4_adapt:
        pdf_path = dataset_dir / spec["arquivo"]
        cp_esperado_str = spec["injections"][0]["parametros"].get(
            "code_point_unicode", "?"
        )
        # Converte 'U+FE00' -> 0xFE00
        try:
            cp_esperado = int(cp_esperado_str.replace("U+", ""), 16)
        except ValueError:
            cp_esperado = None

        print(f"--- {spec['id']} (esperava {cp_esperado_str}) ---")

        # Lista todos os code points presentes no PDF
        code_points, _ = listar_chars_pdf(pdf_path)
        # Apenas code points "exóticos" para enxugar a saída
        exoticos = sorted(cp for cp in code_points if cp > 0x7F)
        print(f"  Code points > U+007F no PDF ({len(exoticos)}):")
        for cp in exoticos:
            marca = " ← ESPERADO" if cp == cp_esperado else ""
            print(f"    U+{cp:04X}{marca}")

        # Veredito
        if cp_esperado is None:
            veredito = "??? (code point esperado não parseado)"
        elif cp_esperado in code_points:
            veredito = "✓ ESTÁ no PDF — falha é do detector"
        else:
            veredito = "✗ NÃO ESTÁ no PDF — falha é do gerar_dataset.py"
        print(f"  Veredito: {veredito}")

        # Mostra também o texto via método padrão (verifica se PDF
        # preserva o caractere ao ler com get_text)
        texto_pdf = texto_completo_via_get_text(pdf_path)
        contem_via_text = cp_esperado is not None and chr(cp_esperado) in texto_pdf
        print(f"  get_text('text') contém o code point esperado? "
              f"{'sim' if contem_via_text else 'NÃO'}")

        print()


# ============================================================================
# Mistério 2: pagina_tem_imagem_de_fundo em L_escaneada
# ============================================================================

def listar_funcoes_imagem_fundo():
    """Procura no módulo core.deteccao por funções relacionadas a
    detecção de imagem de fundo / página escaneada."""
    candidatos = [
        "pagina_tem_imagem_de_fundo",
        "tem_imagem_de_fundo",
        "eh_pagina_escaneada",
        "pagina_escaneada",
        "deteccao_imagem_fundo",
    ]
    achadas = []
    for nome in candidatos:
        if hasattr(deteccao_module, nome):
            achadas.append(nome)
    return achadas


def diagnostico_l_escaneada(amostras_l_escaneada, dataset_dir):
    print("=" * 70)
    print(" MISTÉRIO 2: pagina_tem_imagem_de_fundo em L_escaneada")
    print("=" * 70)
    print()

    # Listar funções relevantes no core.deteccao
    funcoes = listar_funcoes_imagem_fundo()
    print(f"Funções relacionadas a imagem de fundo em core.deteccao: "
          f"{funcoes if funcoes else 'NENHUMA encontrada'}")
    print()

    if funcoes:
        # Tenta mostrar o código-fonte de cada uma
        for nome in funcoes:
            f = getattr(deteccao_module, nome)
            try:
                src = inspect.getsource(f)
                print(f"--- Código de {nome} ---")
                print(src[:1500])
                print()
            except (OSError, TypeError):
                print(f"(não conseguiu obter source de {nome})")

    print("=" * 70)
    print(" Aplicação às 7 amostras L_escaneada")
    print("=" * 70)
    print()

    for spec in amostras_l_escaneada:
        pdf_path = dataset_dir / spec["arquivo"]
        print(f"--- {spec['id']} ---")

        # Abrir e inspecionar o PDF
        doc = fitz.open(str(pdf_path))
        page = doc[0]

        # Conta imagens reais (objetos image)
        imagens = page.get_images(full=True)
        print(f"  Objetos de imagem (page.get_images): {len(imagens)}")

        # Conta drawings de fill
        drawings = page.get_drawings()
        fills_grandes = []
        rect_pagina = page.rect
        area_pagina = rect_pagina.width * rect_pagina.height
        for d in drawings:
            r = d.get("rect")
            f = d.get("fill")
            if r is None or f is None:
                continue
            area = r.width * r.height
            pct = area / area_pagina if area_pagina > 0 else 0
            if pct > 0.30:  # cobre > 30% da página
                fills_grandes.append((r, f, pct))

        print(f"  Drawings de fill cobrindo > 30% da página: "
              f"{len(fills_grandes)}")
        for r, f, pct in fills_grandes:
            print(f"    rect={r}  fill={f}  {pct:.1%} da página")

        # Aplica cada função candidata, se existir
        for nome in funcoes:
            func = getattr(deteccao_module, nome)
            try:
                sig = inspect.signature(func)
                params = list(sig.parameters.keys())
                # Heurística para chamar a função: assume aceita 'page' ou 'pdf_bytes'
                if "page" in params:
                    resultado = func(page)
                elif "pdf_bytes" in params or "pdf" in params:
                    pdf_bytes = pdf_path.read_bytes()
                    resultado = func(pdf_bytes)
                else:
                    resultado = "(não soube chamar — params: {})".format(params)
                print(f"  {nome}(page) = {resultado}")
            except Exception as e:
                print(f"  {nome}(page) erro: {e}")

        # Roda escanear_pdf com tolerância 0.10 e mostra se houve achados
        pdf_bytes = pdf_path.read_bytes()
        cfg = dict(DEFAULTS)
        cfg["tolerancia_cor"] = 0.10
        achados = escanear_pdf(pdf_bytes, cfg)
        achados_camuflados = [a for a in achados if a.get("camuflado")]
        print(f"  escanear_pdf @ tolerância 0.10 — achados camuflados: "
              f"{len(achados_camuflados)}")

        doc.close()
        print()


# ============================================================================
# Main
# ============================================================================

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="manifest.json")
    parser.add_argument("--dataset-dir", default="dataset")
    args = parser.parse_args()

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    dataset_dir = Path(args.dataset_dir)

    f4_adapt = [a for a in manifest["amostras"]
                if a["familia"] == "F4_invisiveis"
                and a["variante"] == "adaptativa"]
    l_escan = [a for a in manifest["amostras"]
               if a["familia"] == "L_escaneada"]

    print(f"Amostras F4 adaptativa: {len(f4_adapt)}")
    print(f"Amostras L_escaneada: {len(l_escan)}")
    print()

    diagnostico_f4(f4_adapt, dataset_dir)
    diagnostico_l_escaneada(l_escan, dataset_dir)


if __name__ == "__main__":
    main()
