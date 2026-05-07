"""Testes do rate limiter (core/rate_limit.py)."""
import time
import pytest

from core.rate_limit import RateLimiter


class TestRateLimiter:
    def test_primeiro_evento_permitido(self):
        rl = RateLimiter(max_eventos=3, janela_segundos=60)
        assert rl.permitir("user@x") is True

    def test_dentro_do_limite_permitido(self):
        rl = RateLimiter(max_eventos=3, janela_segundos=60)
        assert rl.permitir("user@x") is True
        assert rl.permitir("user@x") is True
        assert rl.permitir("user@x") is True

    def test_excede_limite_bloqueado(self):
        rl = RateLimiter(max_eventos=3, janela_segundos=60)
        for _ in range(3):
            rl.permitir("user@x")
        # 4ª tentativa
        assert rl.permitir("user@x") is False

    def test_chaves_diferentes_isoladas(self):
        """Um usuário no limite não afeta outros."""
        rl = RateLimiter(max_eventos=2, janela_segundos=60)
        rl.permitir("alice@x")
        rl.permitir("alice@x")
        assert rl.permitir("alice@x") is False  # alice no limite
        assert rl.permitir("bob@x") is True     # bob começa zerado

    def test_janela_desliza(self):
        """Eventos antigos saem da janela e liberam espaço."""
        rl = RateLimiter(max_eventos=2, janela_segundos=1)  # janela de 1s
        rl.permitir("user@x")
        rl.permitir("user@x")
        assert rl.permitir("user@x") is False

        time.sleep(1.1)  # espera janela deslizar
        assert rl.permitir("user@x") is True

    def test_chave_none_tratada_como_anonimo(self):
        rl = RateLimiter(max_eventos=2, janela_segundos=60)
        # None é convertido para 'anonimo' e funciona
        assert rl.permitir(None) is True
        assert rl.permitir(None) is True
        assert rl.permitir(None) is False

    def test_segundos_ate_proximo_zero_quando_disponivel(self):
        rl = RateLimiter(max_eventos=3, janela_segundos=60)
        assert rl.segundos_ate_proximo("novo@x") == 0

    def test_segundos_ate_proximo_positivo_quando_bloqueado(self):
        rl = RateLimiter(max_eventos=2, janela_segundos=60)
        rl.permitir("user@x")
        rl.permitir("user@x")
        # Próximo só será permitido daqui ~60s
        s = rl.segundos_ate_proximo("user@x")
        assert s > 0
        assert s <= 61  # margem para arredondamento
