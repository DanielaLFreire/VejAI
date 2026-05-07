"""
Rate limiting por usuário com janela deslizante em memória.

Protege o servidor contra abuso (intencional ou acidental) — por exemplo,
um script que automatize uploads sem pausa entre requisições. Não é
proteção contra DDoS distribuído (isso fica a cargo do firewall/WAF
institucional do TJSP), e sim contra picos de uso individual.

Implementação:
  - Janela deslizante: para cada email, mantém lista de timestamps das
    últimas requisições. A cada nova chamada, descarta as antigas (fora
    da janela) e verifica se o limite foi atingido.
  - Estado em memória do processo: simples, sem dependência de Redis.
    Limitação: não compartilha entre múltiplas instâncias da app. Para
    o porte atual do VejAI, é aceitável.
  - Thread-safe via Lock — Streamlit pode chamar de threads diferentes.
"""
from collections import defaultdict
from threading import Lock
from time import time


class RateLimiter:
    """
    Janela deslizante por chave (tipicamente email do usuário).

    Uso:
        limiter = RateLimiter(max_eventos=10, janela_segundos=60)
        if not limiter.permitir(email):
            ...rejeita...
    """

    def __init__(self, max_eventos=10, janela_segundos=60):
        self.max_eventos = max_eventos
        self.janela_segundos = janela_segundos
        self._eventos = defaultdict(list)
        self._lock = Lock()

    def permitir(self, chave):
        """
        Retorna True se a requisição pode prosseguir, False se excedeu.

        Quando retorna True, registra o timestamp atual na janela.
        """
        chave = chave or "anonimo"
        agora = time()
        limite_inferior = agora - self.janela_segundos

        with self._lock:
            # Descarta eventos antigos (fora da janela)
            self._eventos[chave] = [
                t for t in self._eventos[chave] if t > limite_inferior
            ]

            if len(self._eventos[chave]) >= self.max_eventos:
                return False

            self._eventos[chave].append(agora)
            return True

    def segundos_ate_proximo(self, chave):
        """
        Quanto tempo falta (em segundos) para a próxima requisição ser
        permitida. Útil para mensagem de erro amigável.

        Retorna 0 se está disponível agora.
        """
        chave = chave or "anonimo"
        agora = time()
        limite_inferior = agora - self.janela_segundos

        with self._lock:
            eventos_validos = [
                t for t in self._eventos[chave] if t > limite_inferior
            ]
            if len(eventos_validos) < self.max_eventos:
                return 0
            # Mais antigo na janela determina quando "expira" um slot
            return max(0, int(eventos_validos[0] + self.janela_segundos - agora) + 1)


# Instância singleton para análise de PDF.
# 10 análises/minuto/usuário cobre uso normal com folga (uma análise
# leva 1-3s) e barra automação descontrolada.
limiter_analise = RateLimiter(max_eventos=10, janela_segundos=60)
