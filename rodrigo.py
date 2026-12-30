"""Página do Rodrigo: próximas entregas e retiradas, com confirmação e fotos. Não mostra valores.

Abre apenas com a chave no link: https://ENDERECO-DA-PAGINA/?chave=...
Segredos usados: DB_URL_RODRIGO (acesso limitado ao banco) e CHAVE_RODRIGO (a chave do link).
Alerta automático (opcional): TELEGRAM_TOKEN e TELEGRAM_CHAT. Sem eles, aparece um botão de WhatsApp.
WHATSAPP_AVISO (opcional): número que recebe o aviso por esse botão, só números, com 55 e DDD.
Para cancelar o link, troque a CHAVE_RODRIGO.
"""
import datetime
import hmac
import html
import io
import re
from urllib.parse import quote, quote_plus
from zoneinfo import ZoneInfo

import requests
import streamlit as st
from PIL import Image, ImageOps
from sqlalchemy import create_engine, text

POSICOES_FOTO = ["Lateral esquerda", "Lateral direita", "Assento", "Apoio dos pés", "Encosto", "Parte de trás do encosto", "Detalhe / avaria"]
DIAS_SEMANA = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]

st.set_page_config(page_title="Entregas N&D Comfort", page_icon="📦", layout="centered")
st.markdown("""
    <style>
    [data-testid="stAppViewContainer"], [data-testid="stHeader"] { background-color: #FFF5F7; }
    h1, [data-testid="stCaptionContainer"] p, [data-testid="stTab"] p { color: #333 !important; }   /* legível também com o celular no modo escuro */
    h1 { font-size: 28px !important; }
    .dia { color: #7b020a; font-size: 20px; font-weight: 800; margin: 18px 0 4px 0; }
    .item { color: #333; line-height: 1.7; font-size: 16px; overflow-wrap: anywhere; }
    .tipo { font-weight: 800; font-size: 17px; }
    .troca { color: #dc3545; font-weight: 800; }
    .falta { color: #b45309; font-weight: 700; }
    </style>
""", unsafe_allow_html=True)

chave_certa = st.secrets.get("CHAVE_RODRIGO", "")
chave_link = st.query_params.get("chave", "")
if len(chave_certa) < 20 or not hmac.compare_digest(chave_link.encode(), chave_certa.encode()):
    st.error("Link inválido. Peça o link atualizado ao Matheus.")
    st.stop()

@st.cache_resource
def conectar():
    return create_engine(st.secrets["DB_URL_RODRIGO"], pool_pre_ping=True, pool_size=1, max_overflow=2, pool_recycle=60,
                         connect_args={"connect_timeout": 10})

@st.cache_data(ttl=60, show_spinner="Buscando as entregas...")
def carregar():
    with conectar().connect() as conn:
        return [dict(r) for r in conn.execute(text("SELECT * FROM entregas.agenda ORDER BY data, logistica_id NULLS LAST, ordem, tipo DESC, id")).mappings()]

def limpo(valor):
    return str(valor).strip() if valor is not None else ""

def numeros(texto):
    return set(re.findall(r"\d+", re.sub(r"\d{2}\.?\d{3}-?\d{3}", " ", texto)))

def link_whatsapp(telefone):
    digitos = "".join(c for c in telefone if c.isdigit()).lstrip("0")
    if len(digitos) in (10, 11):
        digitos = "55" + digitos
    return f"https://wa.me/{digitos}" if len(digitos) in (12, 13) else None

def preparar_foto(arquivo):
    """Corrige a rotação do celular e reduz a foto"""
    img = ImageOps.exif_transpose(Image.open(arquivo)).convert("RGB")
    img.thumbnail((1600, 1600))
    saida = io.BytesIO()
    img.save(saida, format="JPEG", quality=80)
    return saida.getvalue()

def avisar_telegram(mensagem):
    """Manda o alerta automático. Devolve False se não estiver configurado ou falhar"""
    token, chat = st.secrets.get("TELEGRAM_TOKEN", ""), st.secrets.get("TELEGRAM_CHAT", "")
    if not token or not chat:
        return False
    try:
        return requests.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": chat, "text": mensagem}, timeout=10).ok
    except requests.RequestException as e:
        print(f"Erro no alerta: {type(e).__name__}")
        return False

@st.dialog("Confirmar")
def confirmar(r):
    tipo = r['tipo']
    st.markdown(f"**{tipo}: {html.escape(limpo(r['nome']))}**")
    st.caption("Cada foto é salva assim que carrega. Se a página fechar, é só abrir de novo e continuar.")
    salvas = st.session_state.setdefault('fotos_salvas', {}).setdefault((r['id'], tipo), set(r['fotos']))
    processados = st.session_state.setdefault('arquivos_processados', set())

    for i, posicao in enumerate(POSICOES_FOTO):
        opcional = " (se precisar)" if posicao == POSICOES_FOTO[-1] else ""
        espaco = st.empty()
        arquivo = st.file_uploader(posicao, type=["jpg", "jpeg", "png", "webp"], key=f"foto_{r['id']}_{tipo}_{i}", label_visibility="collapsed")
        if arquivo is not None and arquivo.file_id not in processados:
            try:
                imagem = preparar_foto(arquivo)
            except Exception:
                st.error("Não consegui ler esta foto. Tire outra ou envie em JPG.")
            else:
                try:
                    with st.spinner("Salvando..."), conectar().begin() as conn:
                        conn.execute(text("SELECT entregas.enviar_foto(:id, :t, :p, :img)"), {"id": r['id'], "t": tipo, "p": posicao, "img": imagem})
                    processados.add(arquivo.file_id)
                    salvas.add(posicao)
                    carregar.clear()
                except Exception as e:
                    print(f"Erro ao salvar foto: {type(e).__name__}")
                    st.error("A foto não foi salva. Confira a internet e envie de novo.")
        espaco.markdown(f"{'✅' if posicao in salvas else '📷'} **{posicao}**{opcional}")

    faltando = [p for p in POSICOES_FOTO[:-1] if p not in salvas]
    observacao = st.text_area("Alguma avaria ou observação?", max_chars=500, key=f"obs_{r['id']}_{tipo}")
    sem_fotos = False
    if faltando:
        st.warning(f"Faltam {len(faltando)} foto(s): {', '.join(faltando)}.")
        sem_fotos = st.checkbox("Não consegui tirar todas. Vou explicar na observação.", key=f"sem_{r['id']}_{tipo}")
    if st.button(f"✅ Confirmar {tipo.lower()} feita", type="primary", use_container_width=True, disabled=bool(faltando) and not sem_fotos):
        if faltando and not observacao.strip():
            st.error("Escreva na observação por que faltaram fotos.")
            return
        try:
            with conectar().begin() as conn:
                nova = conn.execute(text("SELECT entregas.confirmar(:id, :t, :o)"), {"id": r['id'], "t": tipo, "o": observacao}).scalar()
        except Exception as e:
            print(f"Erro ao confirmar: {type(e).__name__}")
            st.error("Não consegui confirmar. Confira a internet e tente de novo.")
            return
        carregar.clear()
        if nova:
            hora = datetime.datetime.now(ZoneInfo("America/Sao_Paulo")).strftime('%d/%m às %H:%M')
            onde = ", ".join(limpo(r[c]) for c in ['rua', 'numero', 'complemento', 'bairro'] if limpo(r[c]))
            mensagem = f"✅ {tipo} feita: {limpo(r['nome']).split(' ')[0]}\n📍 {onde or 'endereço não preenchido'}\n💺 {limpo(r['poltrona'])}\n{hora} | {len(salvas)} foto(s)"
            if faltando:
                mensagem += f"\n⚠️ Faltaram fotos: {', '.join(faltando)}"
            if observacao.strip():
                mensagem += f"\nObs.: {observacao.strip()}"
            st.session_state['confirmada'] = {"tipo": tipo, "mensagem": mensagem, "avisado": avisar_telegram(mensagem)}
        st.rerun()

def mostrar(itens):
    if not itens:
        st.info("Nada marcado neste período.")
        return
    dia, parada = None, 0
    for r in itens:
        if r['data'] != dia:
            dia, parada = r['data'], 0
            aviso = " (não confirmada)" if dia < hoje else " (hoje)" if dia == hoje else " (amanhã)" if dia == hoje + datetime.timedelta(days=1) else ""
            st.markdown(f"<div class='dia'>{DIAS_SEMANA[dia.weekday()]}, {dia.strftime('%d/%m')}{aviso}</div>", unsafe_allow_html=True)

        campos = {c: limpo(r[c]) for c in ['nome', 'telefone', 'rua', 'numero', 'complemento', 'bairro', 'cep', 'observacoes', 'poltrona']}
        endereco = ", ".join(campos[c] for c in ['rua', 'numero', 'complemento', 'bairro'] if campos[c])
        titulo, cor = ("🔄 RETIRADA", "#b45309") if r['tipo'] == 'Retirada' else ("📦 ENTREGA", "#15803d")
        poltrona = "a definir" if r['poltrona_a_definir'] else f"{campos['poltrona']} ({'com' if r['tem_lift'] else 'sem'} lift)"
        guardado = limpo(r['endereco_guardado'])
        faltas = [nome for c, nome in [('telefone', 'contato'), ('rua', 'endereço')] if not campos[c]]
        if r['poltrona_a_definir'] and r['tipo'] == 'Entrega':
            faltas.append('poltrona')

        if r['logistica_id']:
            parada += 1
            titulo = f"{parada}ª parada: {titulo}"
        linhas = [f"<span class='tipo' style='color: {cor}'>{titulo}</span>", f"<b>{html.escape(campos['nome'])}</b>", f"💺 {html.escape(poltrona)}"]
        if r['troca_com']:
            acao = "higienizar e levar esta poltrona para" if r['tipo'] == 'Retirada' else "esta poltrona vem da retirada de"
            linhas.append(f"<span class='troca'>🚨 TROCA NO MESMO DIA: {acao} {html.escape(limpo(r['troca_com']))}</span>")
        if campos['telefone']:
            linhas.append(f"📞 {html.escape(campos['telefone'])}")
        if endereco:
            linhas.append(f"📍 {html.escape(endereco)}")
        if campos['cep']:
            linhas.append(f"CEP {html.escape(campos['cep'])}")
        if campos['observacoes']:
            linhas.append(f"📝 {html.escape(campos['observacoes'])}")
        if guardado and not numeros(guardado) <= numeros(endereco):
            linhas.append(f"<span class='falta'>⚠️ Confira o número: também está anotado {html.escape(guardado)}</span>")
        if faltas:
            linhas.append(f"<span class='falta'>⚠️ Matheus vai confirmar: {', '.join(faltas)}</span>")

        with st.container(border=True):
            st.markdown(f"<div class='item'>{'<br>'.join(linhas)}</div>", unsafe_allow_html=True)
            c1, c2 = st.columns(2)
            if campos['rua']:
                destino = ", ".join(campos[c] for c in ['rua', 'numero', 'bairro', 'cep'] if campos[c])
                c1.link_button("🗺️ Abrir no mapa", f"https://www.google.com/maps/search/?api=1&query={quote_plus(destino)}", use_container_width=True)
            zap = link_whatsapp(campos['telefone'])
            if zap:
                c2.link_button("💬 Chamar no WhatsApp", zap, use_container_width=True)
            if r['confirmada_em']:
                st.success(f"Feita em {r['confirmada_em'].astimezone(ZoneInfo('America/Sao_Paulo')).strftime('%d/%m às %H:%M')}")
            elif r['pode_confirmar']:
                if st.button(f"✅ Confirmar {r['tipo'].lower()} e enviar fotos", key=f"conf_{r['id']}_{r['tipo']}", type="primary", use_container_width=True):
                    confirmar(r)

agora = datetime.datetime.now(ZoneInfo("America/Sao_Paulo"))
hoje = agora.date()

st.title("📦 Entregas e retiradas")
try:
    agenda = carregar()
except Exception as e:
    print(f"Erro ao buscar a agenda: {type(e).__name__}")
    st.error("Não consegui buscar as entregas agora. Tente de novo em alguns minutos ou fale com o Matheus.")
    st.stop()

feita = st.session_state.get('confirmada')
if feita:
    if feita['avisado']:
        st.success(f"{feita['tipo']} confirmada. O Matheus já foi avisado.")
    else:
        st.success(f"{feita['tipo']} confirmada e salva. Toque abaixo para avisar o Matheus.")
        st.link_button("📲 Avisar o Matheus no WhatsApp", f"https://wa.me/{st.secrets.get('WHATSAPP_AVISO', '')}?text={quote(feita['mensagem'])}", type="primary", use_container_width=True)

limite = hoje + datetime.timedelta(days=7)
semana = [r for r in agenda if r['data'] <= limite]
depois = [r for r in agenda if r['data'] > limite]
st.caption(f"Atualizado às {agora.strftime('%H:%M')} de {agora.strftime('%d/%m')}. Para atualizar, recarregue a página.")

aba_semana, aba_depois = st.tabs([f"Próximos 7 dias ({len(semana)})", f"Mais para frente ({len(depois)})"])
with aba_semana:
    mostrar(semana)
with aba_depois:
    mostrar(depois)
