import os
import streamlit as st
from openai import OpenAI
from huggingface_hub import HfApi, hf_hub_download

# --- CONFIGURACIÓN DE PÁGINA ---
st.set_page_config(page_title="Asistente de Clientes", page_icon="💬", layout="centered")

st.markdown("""
<style>
/* Ajuste del cuadro de respuesta para PC y móvil */
div[data-testid="stCode"] pre,
div[data-testid="stCode"] code {
    white-space: pre-wrap !important;
    word-break: break-word !important;
    overflow-x: hidden !important;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif !important;
    font-size: 16px !important;
    line-height: 1.5 !important;
}

/* Botón de copiar más visible y fácil de tocar en celular */
div[data-testid="stCode"] button {
    opacity: 1 !important;
    transform: scale(1.15);
    top: 8px !important;
    right: 8px !important;
}

/* Mejor aprovechamiento del ancho en pantallas de teléfono */
@media (max-width: 640px) {
    .block-container {
        padding-left: 0.9rem !important;
        padding-right: 0.9rem !important;
        padding-top: 1.2rem !important;
    }
    div[data-testid="stCode"] pre,
    div[data-testid="stCode"] code {
        font-size: 15px !important;
    }
}
</style>
""", unsafe_allow_html=True)

# --- PANTALLA DE CONTRASEÑA ---
if "autenticado" not in st.session_state:
    st.session_state.autenticado = False

if not st.session_state.autenticado:
    st.title("🔒 Acceso Privado")
    pwd = st.text_input("Contraseña:", type="password")
    if st.button("Entrar", use_container_width=True):
        if pwd == os.environ.get("APP_PASSWORD"):
            st.session_state.autenticado = True
            st.rerun()
        else:
            st.error("Contraseña incorrecta")
    st.stop()

# --- CONEXIONES (IA + ALMACENAMIENTO) ---
client = OpenAI(
    base_url="https://openrouter.ai/api/v1",  # Cambia a https://openrouter.ai/api/v1 si usas OpenRouter
    api_key=os.environ.get("OPENROUTER_API_KEY"),
)

hf_api = HfApi(token=os.environ.get("HF_TOKEN"))
DATASET_ID = os.environ.get("HF_DATASET_ID")
ARCHIVO_REGLAS = "reglas.md"

def leer_reglas():
    ruta = hf_hub_download(
        repo_id=DATASET_ID,
        filename=ARCHIVO_REGLAS,
        repo_type="dataset",
        token=os.environ.get("HF_TOKEN"),
        force_download=True
    )
    with open(ruta, "r", encoding="utf-8") as f:
        return f.read()

def guardar_reglas(nuevo_contenido):
    hf_api.upload_file(
        path_or_fileobj=nuevo_contenido.encode("utf-8"),
        path_in_repo=ARCHIVO_REGLAS,
        repo_id=DATASET_ID,
        repo_type="dataset",
        commit_message="Actualización de reglas desde la app"
    )

# --- INTERFAZ PRINCIPAL ---
st.title("💬 Respuestas a Clientes")

modelo = st.selectbox(
    "Modelo activo:",
    ["openrouter/free", "deepseek/deepseek-r1:free", "qwen/qwen-2.5-72b-instruct:free"], # En OpenRouter usa "openrouter/free"
    index=0
)

tab1, tab2, tab3 = st.tabs(["⚡ Responder", "🧠 Aprender de chat", "📝 Ver/Editar reglas"])

# --- PESTAÑA 1: RESPONDER ---
with tab1:
    pregunta = st.text_area("Pega la pregunta del cliente:", height=110, placeholder="Ej: Hola, ¿qué horario tienen hoy y cuánto cuesta...?")
    contexto_extra = st.text_input("Dato puntual opcional (ej. nombre del cliente o disponibilidad hoy):", placeholder="Ej: Se llama Carlos, hoy hay cupo a las 5pm")
    
    col1, col2 = st.columns(2)
    generar = col1.button("✨ Generar respuesta", type="primary", use_container_width=True)
    regenerar = col2.button("🔄 Otra variante", use_container_width=True)

    if (generar or regenerar) and pregunta.strip():
        with st.spinner("Redactando..."):
            reglas = leer_reglas()
            prompt_sistema = f"""Eres el asistente de atención al cliente. Responde basándote ÚNICAMENTE en estos lineamientos y ejemplos de estilo:

{reglas}

REGLAS ESTRICTAS:
1. Nunca inventes precios, horarios ni políticas que no estén en los lineamientos. Si falta un dato específico, coloca [COMPLETAR DATO].
2. Imita el tono, cercanía y estilo de los ejemplos reales del documento.
3. Varía ligeramente la estructura de las frases, el saludo o los conectores para que cada respuesta se sienta humana y orgánica, nunca como plantilla copiada.
4. Entrega SOLO el mensaje listo para enviar al cliente, sin explicaciones adicionales."""

            mensaje_usuario = f"Pregunta del cliente: {pregunta}"
            if contexto_extra.strip():
                mensaje_usuario += f"\nContexto puntual: {contexto_extra}"

            res = client.chat.completions.create(
                model=modelo,
                temperature=0.75,
                messages=[
                    {"role": "system", "content": prompt_sistema},
                    {"role": "user", "content": mensaje_usuario}
                ]
            )
            st.session_state.ultima_respuesta = res.choices[0].message.content

    if "ultima_respuesta" in st.session_state:
        st.success("Respuesta lista (toca el ícono de copiar arriba a la derecha del cuadro):")
        st.code(respuesta, language=None, wrap_lines=True)

# --- PESTAÑA 2: APRENDER DE CONVERSACIÓN ---
with tab2:
    st.caption("Pega una conversación real (Cliente + Tu respuesta) para extraer reglas nuevas y guardar tu forma de contestar.")
    chat_real = st.text_area("Conversación:", height=160, placeholder="Cliente: ...\nYo: ...")
    
    if st.button("🔍 Analizar y aprender", type="primary", use_container_width=True) and chat_real.strip():
        with st.spinner("Extrayendo reglas y estilo..."):
            reglas_actuales = leer_reglas()
            res_aprendizaje = client.chat.completions.create(
                model=modelo,
                temperature=0.2,
                messages=[
                    {
                        "role": "system",
                        "content": f"""Analiza esta conversación real comparándola con el documento actual y extrae ÚNICAMENTE lo nuevo en formato Markdown limpio:

### Nueva regla o dato (si aplica)
- [Escribe solo políticas, precios o condiciones nuevas; si no hay, omite esta sección]

### Ejemplo de estilo
- **Cliente:** [pregunta resumida]
- **Respuesta ideal:** [tu respuesta real limpia]

Documento actual:
{reglas_actuales}"""
                    },
                    {"role": "user", "content": chat_real}
                ]
            )
            extraido = res_aprendizaje.choices[0].message.content
            nuevo_doc = reglas_actuales.strip() + "\n\n" + extraido.strip()
            guardar_reglas(nuevo_doc)
            st.success("¡Aprendido y guardado en tu base de reglas!")
            st.markdown(extraido)

# --- PESTAÑA 3: EDITOR MANUAL ---
with tab3:
    st.caption("Aquí puedes revisar, corregir o borrar reglas directamente desde tu PC o teléfono.")
    if st.button("🔄 Cargar reglas actuales"):
        st.session_state.texto_editor = leer_reglas()
    
    if "texto_editor" not in st.session_state:
        st.session_state.texto_editor = leer_reglas()

    texto_editado = st.text_area("Contenido de reglas.md:", value=st.session_state.texto_editor, height=300)
    if st.button("💾 Guardar cambios", type="primary", use_container_width=True):
        guardar_reglas(texto_editado)
        st.session_state.texto_editor = texto_editado
        st.success("Reglas actualizadas correctamente.")
