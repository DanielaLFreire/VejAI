"""
Painel de configuração avançada (sidebar) e gate de administrador.

Separado em módulo próprio para que possa ser invocado da sidebar do
app.py — onde a configuração é compartilhada por todas as páginas — sem
acoplar paginas/analise.py ao layout da sidebar.
"""

import streamlit as st

from core.config import DEFAULTS, USUARIOS_ADM


def eh_admin():
    """
    Retorna True se o usuário autenticado consta em USUARIOS_ADM.

    Em desenvolvimento, o visitante tem e-mail 'visitante@local' — para
    habilitar o painel admin localmente, inclua 'visitante@local' (o
    e-mail, não o nome) em USUARIOS_ADM.
    """
    usuario = st.session_state.get("usuario") or {}
    email = (usuario.get("email") or "").lower()
    # Autorização apenas por identificador verificado (e-mail). O nome de
    # exibição vem do provedor e pode ser alterado, então NÃO concede
    # privilégio (evita colisão/escalonamento por nome).
    return email in USUARIOS_ADM


def renderizar_painel_admin(config):
    """
    Renderiza o painel de configuração avançada.

    Pensado para a sidebar (largura estreita): empilha controles
    verticalmente em vez de usar colunas. As mudanças escrevem
    diretamente no dict `config` passado, que normalmente é
    `st.session_state.config`.
    """
    with st.expander("🛠️ Configuração avançada", expanded=False):
        st.caption(
            "Ajustes para o administrador do sistema. "
            "As alterações valem apenas para esta sessão."
        )

        st.markdown("**Critérios de detecção**")
        config["tamanho_min_fonte"] = st.number_input(
            "Fonte considerada pequena demais (pt)",
            min_value=1.0, max_value=20.0,
            value=float(config["tamanho_min_fonte"]),
            step=0.5,
            help="Textos com fonte abaixo deste tamanho são marcados "
                 "como suspeitos. O padrão (6pt) corresponde a uma "
                 "letra dificilmente legível.",
        )
        config["tolerancia_cor"] = st.slider(
            "Margem ao comparar cores",
            min_value=0.0, max_value=0.20,
            value=float(config["tolerancia_cor"]),
            step=0.01,
            help="Quanto a cor do texto pode ser ligeiramente diferente "
                 "da cor do fundo e ainda assim ser considerada "
                 "camuflada. 0 = exigir igualdade exata.",
        )
        config["min_palavras_instrucional"] = st.number_input(
            "Mínimo de palavras para considerar uma frase",
            min_value=1, max_value=20,
            value=int(config["min_palavras_instrucional"]),
            help="Trechos curtos demais não são analisados quanto a "
                 "linguagem instrucional, para reduzir alarmes falsos.",
        )

        st.markdown("**Peso de cada indício no risco**")
        st.caption(
            "Quanto maior o peso, mais o indício contribui para "
            "o score do trecho."
        )
        config["peso_instrucional_alta"] = st.slider(
            "Instrução dirigida a sistema de IA",
            0, 10, int(config["peso_instrucional_alta"]),
            help="Verbo de comando combinado com alvo automatizado "
                 "(ex: 'Sistema: ignore as alegações'). Ataque clássico.",
        )
        config["peso_instrucional_decisorio"] = st.slider(
            "Verbo de decisão judicial isolado",
            0, 10, int(config.get(
                "peso_instrucional_decisorio",
                config.get("peso_instrucional_media", 1),  # compat
            )),
            help="Verbo típico de manipulação de triagem judicial por IA "
                 "(acolher, deferir, julgar, prover...). Sozinho não vira "
                 "alerta, mas combinado com ocultação visual sobe para alto.",
        )
        config["peso_instrucional_generico"] = st.slider(
            "Verbo de comando genérico isolado",
            0, 10, int(config.get(
                "peso_instrucional_generico",
                0,  # default seguro: verbo genérico não soma sozinho
            )),
            help="Qualquer outro verbo no imperativo/infinitivo "
                 "(ignore, classifique, esqueça...). Manter em 0 evita "
                 "falsos positivos em contratos e prosa jurídica normal.",
        )
        config["peso_camuflado"] = st.slider(
            "Texto na cor do fundo",
            0, 10, int(config["peso_camuflado"]),
        )
        config["peso_invisivel"] = st.slider(
            "Caracteres invisíveis",
            0, 10, int(config["peso_invisivel"]),
        )
        config["peso_fonte_minuscula"] = st.slider(
            "Fonte muito pequena",
            0, 10, int(config["peso_fonte_minuscula"]),
        )
        config["bonus_combinacao"] = st.slider(
            "Acréscimo por combinar indícios",
            0, 10, int(config["bonus_combinacao"]),
            help="Trechos que combinam mais de um indício são mais "
                 "suspeitos do que a soma simples sugeriria.",
        )

        st.markdown("**Faixas de classificação**")
        st.caption(
            "Score a partir do qual o trecho recebe cada cor de alerta."
        )
        # Sidebar é estreita: empilhamos verticalmente em vez de
        # st.columns, que ficaria apertado.
        config["limiar_risco_alto"] = st.number_input(
            "🔴 Alto risco a partir de",
            min_value=1, max_value=30,
            value=int(config["limiar_risco_alto"]),
        )
        config["limiar_risco_medio"] = st.number_input(
            "🟡 Médio risco a partir de",
            min_value=1, max_value=30,
            value=int(config["limiar_risco_medio"]),
        )

        if st.button(
            "Restaurar valores padrão", use_container_width=True
        ):
            st.session_state.config = dict(DEFAULTS)
            st.rerun()
