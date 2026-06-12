"""
Registro estruturado de eventos de uso do VejAI.

Formato: JSON Lines (uma linha JSON por evento), com rotação diária —
o arquivo do dia é `logs/vejai-YYYY-MM-DD.jsonl`. Esse formato é
amigável para ferramentas de BI (cada linha é um registro independente)
e para inspeção manual via `cat`/`grep`.

Princípios:
  - Tudo é registrado em try/except: falha de log NUNCA quebra o app.
  - Não se registra conteúdo do PDF — apenas hash (SHA-256), nome do
    arquivo MASCARADO (só a extensão) e métricas agregadas. Isso atende o
    princípio de minimização de dados pessoais.
  - Os logs ficam em disco no servidor, fora da estrutura do
    aplicativo, e o acesso é exclusivo da equipe de operação (não há
    interface para download via app).
"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from core.config import APP_ENVIRONMENT, APP_VERSION, DIR_BASE


# Diretório de logs no servidor. Vive fora da hierarquia de páginas/core
# para deixar claro que NÃO é parte do app — é dado operacional.
DIR_LOGS = DIR_BASE / "logs"


def _arquivo_do_dia():
    """Retorna o Path do arquivo de log do dia atual (UTC)."""
    hoje = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return DIR_LOGS / f"vejai-{hoje}.jsonl"


def _mascarar_nome(nome):
    """
    Mascara o nome do arquivo para registro em log.

    Nomes de PDFs em contexto jurídico podem conter dados pessoais (número
    de processo, nomes de partes). Mantém apenas a extensão (tipo do
    arquivo) e redige o restante. A correlação ao documento específico é
    feita pelo hash SHA-256 (campo pdf_hash), não pelo nome.

    Observação: o e-mail e o nome do PRÓPRIO usuário autenticado continuam
    sendo registrados -- são necessários para a trilha de auditoria
    (accountability de quem realizou cada ação).
    """
    if not nome:
        return ""
    ext = os.path.splitext(nome)[1].lower()
    return f"[nome-mascarado]{ext}" if ext else "[nome-mascarado]"


def _registrar(evento):
    """
    Escreve um evento (dict) no arquivo de log do dia. Acrescenta
    timestamp ISO 8601, ambiente e versão automaticamente.

    Falhas são silenciosas — log não é crítico para o usuário.
    """
    try:
        DIR_LOGS.mkdir(parents=True, exist_ok=True)

        # Permissão restritiva no diretório (somente owner — operação
        # típica de Linux; em Windows o flag é ignorado silenciosamente).
        try:
            os.chmod(DIR_LOGS, 0o700)
        except OSError:
            pass

        registro = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "ambiente": APP_ENVIRONMENT,
            "versao_app": APP_VERSION,
            **evento,
        }

        # Modo append: cada linha é uma entrada independente
        with open(_arquivo_do_dia(), "a", encoding="utf-8") as f:
            f.write(json.dumps(registro, ensure_ascii=False) + "\n")
    except Exception:
        # Não propaga: logger silencioso é mais seguro que app que
        # quebra por causa de log indisponível.
        pass


# =============================================================================
# Funções públicas — uma por tipo de evento
# =============================================================================

def log_analise_iniciada(usuario, pdf_hash, nome_arquivo, num_paginas):
    """Usuário clicou em 'Analisar documento' e o scan começou."""
    _registrar({
        "acao": "analise_iniciada",
        "usuario_email": (usuario.get("email") or "").lower(),
        "usuario_nome": usuario.get("name") or "",
        "pdf_hash": pdf_hash,
        "pdf_nome": _mascarar_nome(nome_arquivo),
        "pdf_num_paginas": num_paginas,
    })


def log_analise_concluida(
    usuario, pdf_hash, nome_arquivo, num_paginas,
    num_achados, score_maximo, nivel_risco,
    duracao_segundos=None,
    num_alertas_informativos=0,
):
    """
    Scan terminou com sucesso. Registra métricas do resultado para
    permitir BI sobre prevalência de cada tipo de risco.

    num_achados conta apenas trechos com tipo="risco" (somam no score).
    num_alertas_informativos conta separadamente trechos com linguagem
    instrucional VISÍVEL (texto explícito que não configura injeção).
    """
    _registrar({
        "acao": "analise_concluida",
        "usuario_email": (usuario.get("email") or "").lower(),
        "usuario_nome": usuario.get("name") or "",
        "pdf_hash": pdf_hash,
        "pdf_nome": _mascarar_nome(nome_arquivo),
        "pdf_num_paginas": num_paginas,
        "num_achados": num_achados,
        "num_alertas_informativos": num_alertas_informativos,
        "score_maximo": score_maximo,
        "nivel_risco": nivel_risco,    # "alto" | "medio" | "baixo" | "limpo"
        "duracao_segundos": duracao_segundos,
    })


def log_analise_falhou(usuario, pdf_hash, nome_arquivo, mensagem_erro):
    """Scan terminou com erro. Mensagem reduzida (sem stack trace)."""
    _registrar({
        "acao": "analise_falhou",
        "usuario_email": (usuario.get("email") or "").lower(),
        "usuario_nome": usuario.get("name") or "",
        "pdf_hash": pdf_hash,
        "pdf_nome": _mascarar_nome(nome_arquivo),
        "erro": str(mensagem_erro)[:200],
    })


def log_relatorio_baixado(
    usuario, pdf_hash, nome_arquivo,
    num_achados, score_maximo,
):
    """
    Usuário baixou o PDF do relatório. Auditoria importante: comprova
    quem levou um resultado para fora do sistema.
    """
    _registrar({
        "acao": "relatorio_baixado",
        "usuario_email": (usuario.get("email") or "").lower(),
        "usuario_nome": usuario.get("name") or "",
        "pdf_hash": pdf_hash,
        "pdf_nome": _mascarar_nome(nome_arquivo),
        "num_achados": num_achados,
        "score_maximo": score_maximo,
    })


def log_login(usuario):
    """Usuário autenticou (apenas quando ENABLE_AUTH=true)."""
    _registrar({
        "acao": "login",
        "usuario_email": (usuario.get("email") or "").lower(),
        "usuario_nome": usuario.get("name") or "",
    })
