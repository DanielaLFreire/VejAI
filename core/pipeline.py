"""
Orquestrador da análise completa de um PDF.

Junta as duas camadas de detecção:
  - escanear_pdf       — texto do CORPO (cor, fonte, instrução, invisíveis)
  - escanear_estrutura — texto em ESTRUTURAS internas (metadados, anotações,
                         formulários, anexos)

Achados do corpo não têm o campo `origem` (→ None); achados estruturais têm
`origem` preenchido e campos visuais (pagina/fonte/bbox) em None. Esse é o
discriminador usado pela UI e pelo relatório para roteá-los a seções
distintas.
"""
from core.deteccao import escanear_pdf
from core.estrutura import escanear_estrutura


def analisar_pdf(pdf_bytes, config):
    """Retorna a lista mesclada de achados (corpo + estrutura)."""
    achados = list(escanear_pdf(pdf_bytes, config))
    achados.extend(escanear_estrutura(pdf_bytes, config))
    return achados
