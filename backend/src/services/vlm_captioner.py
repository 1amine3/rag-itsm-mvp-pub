import os
import base64
from io import BytesIO
from PIL import Image
from groq import Groq
from dotenv import load_dotenv

load_dotenv()

groq_client = Groq(api_key=os.getenv("GROQ_API_KEY"))

# ← Lit le modèle VLM depuis .env, avec fallback si absent
VLM_MODEL = os.getenv("GROQ_VLM_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct")

CAPTION_PROMPT = """Tu es un expert ITSM. Cette image provient d'un document interne ACS.
Produis une description structurée en français :
1. Type : logigramme / tableau / capture GLPI / schéma / autre
2. Sujet principal
3. Étapes, acteurs et décisions visibles (dans l'ordre)
4. Texte important extrait de l'image
Sois exhaustif — la description servira à la recherche documentaire."""


def _pil_to_b64(image: Image.Image) -> str:
    image.thumbnail((1024, 1024), Image.LANCZOS)
    if image.mode in ("RGBA", "P", "LA"):
        image = image.convert("RGB")
    buf = BytesIO()
    image.save(buf, format="JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


def _caption_image(pil_image: Image.Image, context: str = "") -> str:
    prompt = CAPTION_PROMPT
    if context:
        prompt += f"\n\nContexte : {context}"
    try:
        resp = groq_client.chat.completions.create(
            model=VLM_MODEL,   # ← utilise la variable lue depuis .env
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image_url",
                     "image_url": {"url": f"data:image/jpeg;base64,{_pil_to_b64(pil_image)}"}},
                    {"type": "text", "text": prompt}
                ]
            }],
            max_tokens=512,
            temperature=0.1,
        )
        return resp.choices[0].message.content.strip()
    except Exception as e:
        print(f"      ⚠️  VLM erreur : {e}")
        return f"[Image non décrite — erreur : {str(e)[:100]}]"

# ── Point d'entrée public appelé par document_loader.py ──────────────────────
def generate_caption(image: Image.Image, context: str = "") -> str:
    """Génère une caption via Groq VLM. Appelé par document_loader.py."""
    if not os.getenv("GROQ_API_KEY"):
        print("      ⚠️  GROQ_API_KEY absent dans .env — image ignorée")
        return "[Image non décrite — GROQ_API_KEY manquant]"
    return _caption_image(image, context)