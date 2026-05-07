"""
Configurações de ambiente e parâmetros padrão de detecção.

Este módulo:
- Carrega variáveis de `.env` via python-dotenv (no boot).
- Expõe constantes lidas do .env: ENABLE_AUTH, APP_ENVIRONMENT,
  APP_VERSION, USUARIOS_ADM.
- Define DEFAULTS — pesos e limiares do detector, sobrescritíveis pelo
  painel de administrador.
"""

import os
from pathlib import Path

# Carrega .env antes de qualquer leitura de env var.
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    # python-dotenv não instalado: o app ainda funciona lendo do shell.
    pass


# ============= Caminhos =============
DIR_BASE = Path(__file__).resolve().parent.parent  # raiz do projeto
LOGO_PATH = DIR_BASE / "images" / "logo.png"


# ============= Helpers de leitura de .env =============
def _bool_env(nome, default=False):
    """Converte env var em bool aceitando 'true', '1', 'yes', 'sim'."""
    val = os.environ.get(nome, "").strip().strip('"').strip("'").lower()
    if not val:
        return default
    return val in ("true", "1", "yes", "sim", "on")


def _str_env(nome, default=""):
    """Lê env var removendo aspas que .env às vezes inclui."""
    return os.environ.get(nome, default).strip().strip('"').strip("'")


def _emails_env(nome):
    """
    Lê env var como conjunto de emails normalizados (lowercase, sem
    espaços). Aceita separação por vírgula. Conjunto = lookup O(1).
    """
    raw = _str_env(nome, "")
    if not raw:
        return set()
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


# ============= Constantes lidas do .env =============
# Lidas uma vez no boot, centralizadas para facilitar debug e auditoria.
ENABLE_AUTH = _bool_env("ENABLE_AUTH", default=False)
APP_ENVIRONMENT = _str_env("APP_ENVIRONMENT", "DESENVOLVIMENTO").upper()
APP_VERSION = _str_env("APP_VERSION", "1.0")
USUARIOS_ADM = _emails_env("USUARIOS_ADM")


# ============= Parâmetros padrão de detecção =============
# Sobrescritíveis pelo painel de administrador na sessão.
DEFAULTS = {
    # Limiares de detecção de ocultação
    "tamanho_min_fonte": 6.0,      # pt — fontes menores são suspeitas
    "tolerancia_cor": 0.05,        # 0-1 — diferença máxima por canal RGB

    # Limiar para considerar trecho instrucional confiável
    "min_palavras_instrucional": 3,  # menos que isso é provavelmente ruído

    # Pesos do score por sinal (0-10 cada). Calibração:
    #   - instrucional é o sinal mais específico → maior peso
    #   - fonte minúscula sozinha é sinal fraco (disclaimers usam 4-5pt)
    "peso_instrucional_alta":  5,
    "peso_instrucional_media": 2,
    "peso_camuflado":          3,
    "peso_invisivel":          2,
    "peso_fonte_minuscula":    1,

    # Bônus por combinação: span que ativa 2+ sinais é desproporcionalmente
    # mais suspeito. Adiciona +N por sinal extra além do primeiro.
    "bonus_combinacao":        3,

    # Limiares de classificação visual
    "limiar_risco_alto":   8,   # 🔴
    "limiar_risco_medio":  4,   # 🟡
    # abaixo de 4 → 🟢
}
