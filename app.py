"""
VejAI — entrypoint do aplicativo Streamlit (app.py).

Este arquivo é o ponto de entrada que:
  1. Configura a página (título, ícone, layout)
  2. Aplica CSS global
  3. Autentica o usuário (OAuth ou modo visitante)
  4. Renderiza a sidebar (logo, identidade, sair, footer)
  5. Configura a navegação multi-página via st.navigation

A lógica de detecção, autenticação e renderização das páginas está
distribuída em módulos:
  - core/         — lógica pura (sem Streamlit) e helpers de auth/render
  - paginas/      — uma página da UI por arquivo (executado top-level)

Para rodar: streamlit run app.py
"""

import html

import streamlit as st

from core.config import (
    APP_ENVIRONMENT,
    APP_VERSION,
    DEFAULTS,
    LOGO_PATH,
)
from core.auth import autenticar_usuario, carregar_logo_b64
from core.admin import eh_admin, renderizar_painel_admin


# =============================================================================
# Configuração da página (st.set_page_config DEVE ser o primeiro st.* call)
# =============================================================================
APP_TITLE = "VejAI"
page_icon = str(LOGO_PATH) if LOGO_PATH.exists() else "👁️"

st.set_page_config(
    page_title=APP_TITLE,
    page_icon=page_icon,
    layout="wide",
    initial_sidebar_state="expanded",
)


# =============================================================================
# CSS global
# =============================================================================
st.markdown(
    """
<style>
    .titulo-app { text-align: center; }
    .footer {
        text-align: center;
        margin-top: 30px;
        color: grey;
        font-size: 0.9em;
    }
    div[data-testid="stExpander"] details summary p { font-weight: 500; }
    .swatch {
        display: inline-block;
        width: 12px;
        height: 12px;
        border: 1px solid #888;
        vertical-align: middle;
        margin-right: 3px;
    }
    /* Linhas compactas dentro do expander */
    div[data-testid="stExpander"] [data-testid="stMarkdownContainer"] p {
        margin-bottom: 0.4rem;
        line-height: 1.6;
    }
</style>
""",
    unsafe_allow_html=True,
)


# =============================================================================
# Manutenção de boot: expurgo de logs antigos (achado 1.10)
# =============================================================================
# Roda UMA vez por processo (st.cache_resource memoiza o resultado), no
# arranque do app, antes mesmo da tela de login. Remove os arquivos de log
# diários além do período de retenção (DIAS_RETENCAO_LOGS no .env).
@st.cache_resource
def _expurgo_inicial_logs():
    from core.logger import expurgar_logs_antigos
    expurgar_logs_antigos()
    return True


_expurgo_inicial_logs()


# =============================================================================
# Manutenção de boot: pre-warm da análise (timeout / achado 1.4)
# =============================================================================
# Carrega o spaCy uma vez no processo-pai para que os subprocessos de análise
# (timeout rígido) herdem o modelo já quente e não recarreguem a cada análise.
@st.cache_resource
def _prewarm_analise():
    from core.analise_timeout import prewarm_analise
    prewarm_analise()
    return True


_prewarm_analise()


# =============================================================================
# Autenticação
# =============================================================================
# Quando ENABLE_AUTH=true e o usuário não está logado, autenticar_usuario()
# renderiza a tela de login e chama st.stop() — o resto deste arquivo
# não executa. A sidebar e a navegação só aparecem após login bem-sucedido.
usuario = autenticar_usuario()
st.session_state["usuario"] = usuario  # disponível para todas as páginas


# =============================================================================
# Sidebar
# =============================================================================
with st.sidebar:
    # Logo
    logo_b64 = carregar_logo_b64(LOGO_PATH)
    if logo_b64:
        st.markdown(
            f"<div style='display:flex; flex-direction:column; "
            f"align-items:center; margin-bottom:20px;'>"
            f"<img src='data:image/png;base64,{logo_b64}' width='180'>"
            f"</div>",
            unsafe_allow_html=True,
        )

    # Título da sidebar
    st.markdown(
        """
    <div style='text-align:center;'>
        <h3><strong>
            <span style='color:black;'>Vej</span><span style='color:red;'>AI</span>
        </strong></h3>
    </div>
    """,
        unsafe_allow_html=True,
    )
    st.markdown(
        "<div style='text-align:center; margin-bottom:20px;'>"
        "Análise de documentos PDF"
        "</div>",
        unsafe_allow_html=True,
    )
    st.markdown("---")

    # Bloco de identidade
    nome_completo = usuario.get("name", "Visitante")
    primeiro_nome = nome_completo.split()[0] if nome_completo else "Visitante"
    st.markdown(
        f"<h4 style='text-align:center; margin-bottom:0;'>"
        f"Bem-vindo, {html.escape(primeiro_nome)}!</h4>",
        unsafe_allow_html=True,
    )
    st.markdown(
        "<div style='text-align:center; color:#64748b; font-size:0.85em; "
        "margin-bottom:12px;'>Você está autenticado.</div>",
        unsafe_allow_html=True,
    )
    col_l, col_c, col_r = st.columns([1, 1.5, 1])
    with col_c:
        if st.button("Sair", use_container_width=True):
            for k in list(st.session_state.keys()):
                del st.session_state[k]
            st.rerun()

    st.markdown("---")

    # Painel de configuração avançada — visível apenas para administradores
    # (emails listados em USUARIOS_ADM no .env). Fica na sidebar, antes do
    # footer, e a configuração definida aqui vale para todas as páginas.
    if "config" not in st.session_state:
        st.session_state.config = dict(DEFAULTS)
    if eh_admin():
        renderizar_painel_admin(st.session_state.config)
        st.markdown("---")

    # Footer com versão e ambiente vindos do .env
    cores_ambiente = {
        "PRODUÇÃO": "#059669",
        "PRODUCAO": "#059669",
        "HOMOLOGAÇÃO": "#d97706",
        "HOMOLOGACAO": "#d97706",
        "DESENVOLVIMENTO": "#64748b",
    }
    cor_amb = cores_ambiente.get(APP_ENVIRONMENT, "#64748b")
    st.markdown(
        f"<div class='footer'>"
        f"<a href='https://tjsp.jus.br/' target='_blank'>TJSP</a><br>"
        f"VejAI v{APP_VERSION}<br>"
        f"<span style='color:{cor_amb}; font-weight:600; font-size:0.85em;'>"
        f"{APP_ENVIRONMENT}</span>"
        f"</div>",
        unsafe_allow_html=True,
    )


# =============================================================================
# Navegação multi-página
# =============================================================================
# st.navigation cria um menu na sidebar com cada página. As páginas são
# carregadas sob demanda — só executa o código da página selecionada.
pg_inicio = st.Page(
    "paginas/inicio.py",
    title="Início",
    icon="🏠",
    default=True,
)
pg_analise = st.Page(
    "paginas/analise.py",
    title="Análise de documento",
    icon="📄",
)

# Páginas disponíveis a todos
paginas = [pg_inicio, pg_analise]

# Página de métricas só aparece no menu para administradores
if eh_admin():
    pg_metricas = st.Page(
        "paginas/metricas.py",
        title="Métricas de uso",
        icon="📊",
    )
    paginas.append(pg_metricas)

navegacao = st.navigation(paginas)
navegacao.run()
