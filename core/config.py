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


def _int_env(nome, default):
    """Lê env var como inteiro; retorna default se ausente/inválido."""
    raw = _str_env(nome, "")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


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

# Limite explícito de páginas por PDF (item de robustez/DoS). Acima disso,
# a análise é recusada antes do scan. Ajustável por .env.
MAX_PAGINAS_PDF = _int_env("MAX_PAGINAS_PDF", 1500)

# Retenção de logs em dias (achado 1.10 — STI 4). Arquivos
# vejai-AAAA-MM-DD.jsonl mais antigos que isso são removidos no boot do app
# (ver core.logger.expurgar_logs_antigos). 0 = retenção infinita.
DIAS_RETENCAO_LOGS = _int_env("DIAS_RETENCAO_LOGS", 90)

# Timeout rígido por análise, em segundos (achado 1.4 — STI 4). A análise
# roda em subprocesso e é encerrada se exceder este tempo. 0 = desligado.
TIMEOUT_ANALISE_SEGUNDOS = _int_env("TIMEOUT_ANALISE_SEGUNDOS", 120)


# ============= Parâmetros padrão de detecção =============
# Sobrescritíveis pelo painel de administrador na sessão.
DEFAULTS = {
    # Limiares de detecção de ocultação
    "tamanho_min_fonte": 6.0,      # pt — fontes menores são suspeitas
    "tolerancia_cor": 0.08,        # 0-1 — diferença máxima por canal RGB

    # Limiar para considerar trecho instrucional confiável
    "min_palavras_instrucional": 3,  # menos que isso é provavelmente ruído

    # Pesos do score por sinal. Calibração:
    #   - Linguagem instrucional alta VISÍVEL (verbo + alvo IA, ex:
    #     "Sistema: ignore") vale 0 — texto explícito ao leitor humano
    #     não configura injeção (manipulação oculta). Aparece na UI como
    #     "alerta informativo" mas não soma no risco do documento.
    #     Quando combinada com ocultação visual (camuflagem, fonte pequena,
    #     caractere invisível), o achado é classificado como "risco" e os
    #     pesos dos sinais de ocultação somam normalmente.
    #   - Verbo decisório (acolher, deferir, julgar...) vale 1: vocabulário
    #     específico de prompts dirigidos a triagem judicial por IA, mais
    #     suspeito que verbo cotidiano.
    #   - Verbo genérico isolado (qualquer imperativo/infinitivo do
    #     português) vale 0: sozinho, não compõe risco. Só passa a contar
    #     quando há ocultação visual junto.
    #   - Ocultação visual (camuflagem, fonte minúscula) vale 5: técnicas
    #     sem uso legítimo conhecido em documentos jurídicos comuns.
    "peso_instrucional_alta":     0,
    "peso_instrucional_decisorio": 1,  # verbo decisório isolado
    "peso_instrucional_generico":  0,  # verbo genérico isolado (não soma)
    "peso_camuflado":              5,
    "peso_invisivel":              2,
    "peso_fonte_minuscula":        5,

    # Bônus por combinação: span que ativa 2+ sinais é desproporcionalmente
    # mais suspeito. Adiciona +N por sinal extra além do primeiro.
    "bonus_combinacao":        3,

    # Limiares de classificação visual
    "limiar_risco_alto":   8,   # 🔴
    "limiar_risco_medio":  4,   # 🟡
    # abaixo de 4 → 🟢
}
