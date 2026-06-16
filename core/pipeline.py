"""
Orquestrador da análise completa de um PDF.

Junta as três camadas de detecção:
  - escanear_pdf       — texto do CORPO (cor, fonte, instrução, invisíveis)
  - escanear_estrutura — texto em ESTRUTURAS internas (metadados, anotações,
                         formulários, anexos)
  - escanear_scripts   — JavaScript embarcado e ações automáticas
                         (/OpenAction, /AA, /JavaScript, /Launch)

Achados do corpo não têm o campo `origem` (→ None); achados estruturais e de
script têm `origem` preenchido (ex.: `metadados:author`, `script:javascript`)
e campos visuais (pagina/fonte/bbox) em None. Esse é o discriminador usado
pela UI e pelo relatório para roteá-los a seções distintas.
"""
from core.deteccao import escanear_pdf
from core.estrutura import escanear_estrutura
from core.scripts import escanear_scripts


def analisar_pdf(pdf_bytes, config):
    """Retorna a lista mesclada de achados (corpo + estrutura + scripts)."""
    achados = list(escanear_pdf(pdf_bytes, config))
    achados.extend(escanear_estrutura(pdf_bytes, config))
    achados.extend(escanear_scripts(pdf_bytes, config))
    return achados
