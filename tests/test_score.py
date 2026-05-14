"""Testes do score e classificação de risco (puro Python)."""
import pytest

from core.config import DEFAULTS
from core.deteccao import calcular_score, classificar_risco


class TestCalcularScore:
    def test_sinais_vazios_zero(self):
        assert calcular_score({}, DEFAULTS) == 0

    def test_apenas_fonte_minuscula(self):
        score = calcular_score({"fonte_minuscula": True}, DEFAULTS)
        assert score == DEFAULTS["peso_fonte_minuscula"]

    def test_apenas_camuflado(self):
        score = calcular_score({"camuflado": True}, DEFAULTS)
        assert score == DEFAULTS["peso_camuflado"]

    def test_apenas_instrucional_alta(self):
        score = calcular_score({"instrucional": "alta"}, DEFAULTS)
        assert score == DEFAULTS["peso_instrucional_alta"]

    def test_apenas_instrucional_decisorio(self):
        """Verbo decisório isolado usa peso_instrucional_decisorio (default 1)."""
        score = calcular_score({"instrucional": "decisorio"}, DEFAULTS)
        assert score == DEFAULTS["peso_instrucional_decisorio"]

    def test_apenas_instrucional_generico(self):
        """Verbo genérico isolado usa peso_instrucional_generico (default 0)."""
        score = calcular_score({"instrucional": "generico"}, DEFAULTS)
        assert score == DEFAULTS["peso_instrucional_generico"]

    def test_instrucional_media_compat(self):
        """
        Compatibilidade: o nível 'media' (modelo antigo) agora é tratado
        como 'decisorio' no novo modelo. Garante que código existente que
        passa "media" continua funcionando.
        """
        score = calcular_score({"instrucional": "media"}, DEFAULTS)
        # No novo modelo, "media" usa o peso de decisorio
        assert score == DEFAULTS["peso_instrucional_decisorio"]

    def test_apenas_invisivel(self):
        score = calcular_score({"invisivel": True}, DEFAULTS)
        assert score == DEFAULTS["peso_invisivel"]

    def test_combinacao_aplica_bonus(self):
        """2 sinais → soma + bônus pela combinação."""
        sinais = {"camuflado": True, "instrucional": "alta"}
        score = calcular_score(sinais, DEFAULTS)
        esperado = (
            DEFAULTS["peso_camuflado"]
            + DEFAULTS["peso_instrucional_alta"]
            + DEFAULTS["bonus_combinacao"]
        )
        assert score == esperado

    def test_tres_sinais_dois_bonus(self):
        """3 sinais ativos → 2 bônus de combinação (sinais_ativos - 1)."""
        sinais = {
            "camuflado": True,
            "instrucional": "alta",
            "invisivel": True,
        }
        score = calcular_score(sinais, DEFAULTS)
        esperado = (
            DEFAULTS["peso_camuflado"]
            + DEFAULTS["peso_instrucional_alta"]
            + DEFAULTS["peso_invisivel"]
            + 2 * DEFAULTS["bonus_combinacao"]
        )
        assert score == esperado

    def test_pesos_customizados_alteram_resultado(self):
        custom = dict(DEFAULTS, peso_camuflado=10)
        sinais = {"camuflado": True}
        assert calcular_score(sinais, custom) == 10


class TestClassificarRisco:
    def test_score_zero_baixo(self):
        nivel, emoji, _ = classificar_risco(0, DEFAULTS)
        assert nivel == "baixo"
        assert emoji == "🟢"

    def test_score_no_limiar_medio(self):
        nivel, emoji, _ = classificar_risco(DEFAULTS["limiar_risco_medio"], DEFAULTS)
        assert nivel == "medio"
        assert emoji == "🟡"

    def test_score_no_limiar_alto(self):
        nivel, emoji, _ = classificar_risco(DEFAULTS["limiar_risco_alto"], DEFAULTS)
        assert nivel == "alto"
        assert emoji == "🔴"

    def test_score_um_ponto_abaixo_do_medio_e_baixo(self):
        s = DEFAULTS["limiar_risco_medio"] - 1
        assert classificar_risco(s, DEFAULTS)[0] == "baixo"

    def test_classificacao_devolve_cor_hex_valida(self):
        for score in [0, 5, 11]:
            _, _, cor = classificar_risco(score, DEFAULTS)
            assert cor.startswith("#")
            assert len(cor) == 7  # #RRGGBB

    def test_limiares_customizados(self):
        """Admin pode mudar os limiares no painel — classificação acompanha."""
        custom = dict(DEFAULTS, limiar_risco_alto=3, limiar_risco_medio=2)
        # Score 5 normalmente seria 'medio', mas com alto=3 vira 'alto'
        nivel, _, _ = classificar_risco(5, custom)
        assert nivel == "alto"
