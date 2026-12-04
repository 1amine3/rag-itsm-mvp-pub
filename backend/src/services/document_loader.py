import os
import re
import sys
from pathlib import Path
from langchain_community.document_loaders import TextLoader, PyPDFLoader
from langchain_core.documents import Document as LCDocument
from docx import Document as DocxDocument
from tqdm import tqdm
from docling.document_converter import DocumentConverter
from docling.datamodel.document import PictureItem, TableItem
from backend.src.services.vlm_captioner import generate_caption



# On initialise le convertisseur une seule fois pour plus de performance
doc_converter = DocumentConverter()


def load_txt(file_path: str):
    """Charge un fichier TXT avec gestion d'encodage"""
    # Essayer différents encodages
    encodings = ['utf-8', 'latin-1', 'cp1252', 'iso-8859-1']
    
    for encoding in encodings:
        try:
            loader = TextLoader(file_path, encoding=encoding)
            docs = loader.load()
            for doc in docs:
                doc.metadata["source"] = os.path.basename(file_path)
                doc.metadata["type"] = "txt"
            return docs
        except UnicodeDecodeError:
            continue
    
    # Si tous les encodages échouent, lire en mode binaire et ignorer les erreurs
    with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
        content = f.read()
    
    return [LCDocument(
        page_content=content,
        metadata={"source": os.path.basename(file_path), "type": "txt"}
    )]




def load_with_docling(file_path: str) -> list[LCDocument]:
    """
    Charge PDF/DOCX via Docling.
    Produit 3 types de chunks :
      - docx_text  : texte complet exporté en Markdown (découpé par ingestion.py)
      - docx_table : chaque tableau sérialisé en Markdown (atomique)
      - docx_image : caption VLM de chaque image (atomique)
    """

    source = os.path.basename(file_path)
    print(f"   🧠 Docling : {source}")

    try:
        result = doc_converter.convert(file_path)
        doc    = result.document
    except Exception as e:
        print(f"   ❌ Docling échec sur {source} : {e}")
        return []

    lc_docs = []
    n_tables, n_images = 0, 0

    # Suivi du dernier heading rencontré — plus fiable que remonter .parent en Docling 2.x
    last_heading = "Document"

    # ── Itérer sur les éléments pour attraper tables + images ─────────────────
    for element, _level in doc.iterate_items():

        # Mise à jour du heading courant
        label_str = str(getattr(element, "label", "")).lower()
        if any(kw in label_str for kw in ("section_header", "title", "heading")):
            text = getattr(element, "text", "")
            if text and text.strip():
                last_heading = text.strip()

        # Tableaux → Markdown atomique
        if isinstance(element, TableItem):
            try:
                md_table = element.export_to_markdown(doc=doc)
            except Exception:
                md_table = str(element)


            # ═══════════════════════════════════════════════════════
            # FIX : Nettoyer les placeholders DANS les tableaux aussi
            # ═══════════════════════════════════════════════════════
            md_table = re.sub(r'<!--\s*image\s*-->', '', md_table)
            md_table = re.sub(r'<!--\s*table\s*-->', '', md_table)
            md_table = re.sub(r'<!--.*?-->', '', md_table)  # Tous les commentaires HTML
            
            # Nettoyer les lignes vides et espaces multiples
            md_table = re.sub(r'\n{3,}', '\n\n', md_table)
            md_table = re.sub(r'[ \t]+', ' ', md_table)
            
            # Vérifier qu'il reste du contenu réel (pas juste des pipes)
            content_check = re.sub(r'[|\-:\s]', '', md_table)
            if len(content_check) < 50:
                # Tableau vide → on skip
                continue

            if md_table.strip():
                lc_docs.append(LCDocument(
                    page_content=md_table,
                    metadata={
                        "source":       source,
                        "type":         "docx_table",
                        "content_type": "tableau",
                        "section":      last_heading,
                    }
                ))
                n_tables += 1

        # Images → caption VLM atomique
        elif isinstance(element, PictureItem):
            pil = _extract_pil(element, doc)
            if pil is None:
                continue

            w, h = pil.size

            # Ignorer les images trop petites : logos, icônes, puces décoratives.
            # En dessous de 200×200 px, il n'y a généralement pas de contenu ITSM
            # exploitable — envoyer ces images au VLM polluerait Qdrant et
            # gaspillerait des appels API.
            if w < 200 or h < 200:
                print(f"      ⏭️  Image {w}×{h}px ignorée (logo/icône)")
                continue

            print(f"      🖼️  Image {w}×{h}px → VLM caption... (section: {last_heading})")
            caption = generate_caption(pil, context=source)

            lc_docs.append(LCDocument(
                page_content=caption,
                metadata={
                    "source":       source,
                    "type":         "docx_image",
                    "content_type": "image_caption",
                    "section":      last_heading,
                }
            ))
            n_images += 1

    # ── Texte global en Markdown (headings + paragraphes) ─────────────────────
    # ingestion.py le découpera ensuite via MarkdownHeaderTextSplitter
    markdown_text = doc.export_to_markdown()

    # Supprimer les placeholders <!-- image --> et <!-- table --> générés par Docling.
    # Ces placeholders vides sont indexés comme chunks texte et polluent le retrieval :
    # ils remontent à la place des vraies captions VLM car leur contexte sémantique
    # (la section qui les entoure) est similaire à la requête visuelle.
    markdown_text = re.sub(r'\n?<!--\s*image\s*-->\n?', '\n', markdown_text)
    markdown_text = re.sub(r'\n?<!--\s*table\s*-->\n?', '\n', markdown_text)
    markdown_text = re.sub(r'\n{3,}', '\n\n', markdown_text)  # nettoyer lignes vides

    if markdown_text.strip():
        lc_docs.append(LCDocument(
            page_content=markdown_text,
            metadata={
                "source":       source,
                "type":         "docx_text",
                "content_type": "texte",
                "method":       "docling",
            }
        ))

    print(f"   ✅ {source} → 1 bloc texte · {n_tables} tableaux · {n_images} images captionnées")
    return lc_docs


# ── Helpers privés ────────────────────────────────────────────────────────────
def _extract_pil(element, doc):
    """
    Extrait l'image PIL depuis un PictureItem Docling.
    Note : Docling >= 2.x exige le paramètre `doc` pour get_image().
    """
    from PIL import Image
    from io import BytesIO
    try:
        # API Docling >= 2.x : get_image(doc)
        if hasattr(element, "get_image"):
            img = element.get_image(doc)
            if img is not None:
                return img
 
        # Fallback accès direct (anciens objets)
        if hasattr(element, "image") and element.image is not None:
            img = element.image
            if isinstance(img, Image.Image):
                return img
            if hasattr(img, "pil_image") and img.pil_image:
                return img.pil_image
            if isinstance(img, (bytes, bytearray)):
                return Image.open(BytesIO(img))
    except Exception as e:
        print(f"      ⚠️  Extraction image échouée : {e}")
    return None






def load_document(file_path: str):
    """
    Dispatcher : choisit la bonne méthode de chargement selon l'extension.
    - .txt           → load_txt
    - .pdf, .docx, .doc → load_with_docling
    """
    extension = os.path.splitext(file_path)[1].lower()
    
    if extension == ".txt":
        return load_txt(file_path)
    elif extension in [".pdf", ".docx", ".doc"]:
        return load_with_docling(file_path)
    else:
        print(f"   ⚠️ Extension non supportée : {extension}")
        return []




def load_folder(folder_path: str):
    """Charge tous les documents d'un dossier"""
    folder = Path(folder_path)
    extensions = [".txt", ".pdf", ".docx", ".doc" ]
    files = [f for f in folder.iterdir() if f.suffix.lower() in extensions]
    
    all_documents = []
    print(f"📁 {len(files)} fichiers trouvés dans {folder_path}")
    
    for file_path in files:
        print(f"📄 Chargement : {file_path.name}")
        try:
            docs = load_document(str(file_path))
            all_documents.extend(docs)
            print(f"   ✅ {len(docs)} pages/chunks extraits")
        except Exception as e:
            print(f"   ❌ Erreur : {e}")
    
    return all_documents


