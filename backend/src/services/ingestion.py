import os
from dotenv import load_dotenv
from langchain_community.document_loaders import TextLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter, MarkdownHeaderTextSplitter  # ← AJOUT
from langchain_qdrant import QdrantVectorStore, FastEmbedSparse, RetrievalMode
from qdrant_client import QdrantClient
from .document_loader import load_folder
from backend.src.services.model_manager import get_embeddings_model, get_sparse_embeddings_model
from backend.src.api.core.config import settings
from pathlib import Path
import re  # ← AJOUT pour détecter le type de contenu
load_dotenv()

# ---- Configuration ---- #
QDRANT_PATH = os.getenv("QDRANT_DB_PATH", "./vector_db/qdrant") 
COLLECTION_NAME = os.getenv("QDRANT_COLLECTION_NAME", "itsm_kb")
EMBEDDING_MODEL        = os.getenv("EMBEDDING_MODEL")
EMBEDDING_DEVICE       = os.getenv("EMBEDDING_DEVICE", "cpu")
DOCUMENTS_FOLDER       = os.getenv("DOCUMENTS_FOLDER")


# ============================================================
# PILIER 1+2 : Structure-Aware Chunking + Metadata Enrichment
# ============================================================
def smart_chunk_kb_docs(kb_docs):
    """
    Découpage intelligent avec gestion spécifique pour les images et tableaux.
    """
    # --- Splitters existants ---
    md_splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=[
            ("#", "titre_niveau_1"), ("##", "titre_niveau_2"),
            ("###", "titre_niveau_3"), ("####", "titre_niveau_4"),
        ],
        strip_headers=False,
    )

    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=1200,
        chunk_overlap=150,
        separators=["\n\n", "\n| ", "\n", ". ", " ", ""],
    )

    final_chunks = []

    for doc in kb_docs:
        source_name = os.path.basename(doc.metadata.get("source", "inconnu"))
        doc_type = doc.metadata.get("type") # docx_text, docx_table, docx_image

        # --- CAS SPÉCIFIQUE : Images et Tableaux (On ne découpe pas !) ---
        if doc_type in ["docx_image", "docx_table"]:
            section_title = doc.metadata.get("section", "Document")
            content_type = "tableau" if doc_type == "docx_table" else "image_caption"

            # Rejeter les captions VLM en erreur et les chunks trop courts
            if not _is_valid_chunk(doc.page_content, content_type):
                print(f"   ⚠️ Chunk [{content_type}] rejeté (vide ou erreur VLM) : "
                      f"{doc.page_content[:60].strip()!r}")
                continue

            doc.metadata.update({
                "source": source_name,
                "section_title": section_title,
                "chunk_index": 0,
                "content_type": content_type,
                "has_table": doc_type == "docx_table",
                "format": "markdown",
            })
            final_chunks.append(doc)
            continue

        # --- CAS GÉNÉRAL : Texte classique (Passe 1 & 2) ---
        try:
            md_chunks = md_splitter.split_text(doc.page_content)
        except Exception:
            md_chunks = [doc]

        # Préfixer les titres orphelins au chunk suivant (parent/child chunking).
        md_chunks = _merge_orphan_headings(md_chunks)

        sub_chunks = text_splitter.split_documents(md_chunks)
        n_rejected = 0

        for i, chunk in enumerate(sub_chunks):
            content_type = _detect_content_type(chunk.page_content)

            # Rejeter les chunks vides, trop courts ou uniquement composés d'un titre
            if not _is_valid_chunk(chunk.page_content, content_type):
                n_rejected += 1
                continue

            section_parts = [
                chunk.metadata.get(l)
                for l in ["titre_niveau_1", "titre_niveau_2", "titre_niveau_3", "titre_niveau_4"]
                if chunk.metadata.get(l)
            ]
            section_title = " > ".join(section_parts) if section_parts else "Sans section"

            chunk.metadata.update({
                "source":       source_name,
                "section_title": section_title,
                "chunk_index":  i,
                "content_type": content_type,
                "has_table":    content_type == "tableau",
                "format":       "markdown",
            })
            final_chunks.append(chunk)

        if n_rejected:
            print(f"   🧹 {n_rejected} chunk(s) pollué(s) rejeté(s) dans {source_name}")

    return final_chunks


def _detect_content_type(text: str) -> str:
    """Détecte le type de contenu d'un chunk (tableau, liste, code, texte)."""
    if re.search(r"\|.+\|.+\|", text) and "---" in text:
        return "tableau"
    if "```" in text:
        return "code"
    if re.search(r"^[\s]*[-*+]\s", text, re.MULTILINE) or re.search(r"^[\s]*\d+\.\s", text, re.MULTILINE):
        return "liste"
    return "texte"


# Seuil minimum : un chunk doit avoir au moins N caractères non-blancs pour être utile.
# Abaissé à 15 (vs 30) pour ne plus rejeter de titres de sections importants si jamais
# ils slippent à travers le merge des en-têtes orphelins ci-dessous.
_MIN_CHUNK_CHARS = 15


def _merge_orphan_headings(md_chunks):
    """Attache un en-tête sans corps comme préfixe au chunk suivant.

    `MarkdownHeaderTextSplitter` produit un Document distinct à chaque `##`, donc
    une section parente comme `## Expériences Professionnelles` qui n'a aucun
    texte avant le `##` suivant devient un chunk contenant uniquement la ligne
    d'en-tête. L'indexer seul est inutile (3-30 caractères sans signal), mais
    l'en-tête porte le contexte sémantique de toute la section : on le préfixe
    donc au prochain chunk qui a du contenu réel ("parent/child chunking").
    """
    if not md_chunks:
        return md_chunks

    merged = []
    pending_prefix = ""

    for chunk in md_chunks:
        stripped = chunk.page_content.strip()
        lines = [l for l in stripped.splitlines() if l.strip()]
        is_heading_only = len(lines) == 1 and re.match(r"^#{1,6}\s", lines[0])

        if is_heading_only:
            # Empile l'en-tête orphelin (peut y en avoir plusieurs consécutifs)
            pending_prefix = f"{pending_prefix}\n{stripped}".strip() if pending_prefix else stripped
            continue

        if pending_prefix:
            chunk.page_content = f"{pending_prefix}\n\n{chunk.page_content}"
            pending_prefix = ""
        merged.append(chunk)

    # Un en-tête final sans corps (rien après lui) est rejeté volontairement
    # car il n'apporte aucun signal de retrieval.
    return merged

def _is_valid_chunk(page_content: str, content_type: str = "texte") -> bool:
    """
    Retourne False si le chunk est trop pauvre pour être indexé :
      - vide ou quasi-vide (< _MIN_CHUNK_CHARS caractères significatifs)
      - caption VLM en erreur  ("[Image non décrite...")
      - uniquement des titres Markdown sans corps (ex: "## Titre\n")
    """
    stripped = page_content.strip()

    # 1. Contenu vide ou trop court
    meaningful = re.sub(r'\s+', '', stripped)   # retire tout l'espace
    if len(meaningful) < _MIN_CHUNK_CHARS:
        return False

    # 2. Caption VLM en erreur → inutilisable pour le retrieval
    if content_type == "image_caption" and stripped.startswith("[Image non décrite"):
        return False

    # 3. Chunk texte composé uniquement d'une ligne de titre Markdown
    #    (heading isolé sans corps — résidu du MarkdownHeaderTextSplitter)
    lines = [l for l in stripped.splitlines() if l.strip()]
    if len(lines) == 1 and re.match(r'^#{1,6}\s', lines[0]):
        return False

    return True


# ---- Qdrant Vector Store ---- #
def get_vector_store(texts=None):
    embeddings = get_embeddings_model()
    sparse_embeddings = get_sparse_embeddings_model()
    qdrant_url = f"http://{settings.qdrant_host}:{settings.qdrant_port}"
    os.makedirs(QDRANT_PATH, exist_ok=True)

    if texts:
        print(f"📥 Indexation de {len(texts)} éléments dans Qdrant ('{settings.qdrant_collection}')...")
        vectorstore = QdrantVectorStore.from_documents(
            documents=texts,
            embedding=embeddings,
            sparse_embedding=sparse_embeddings,
            retrieval_mode=RetrievalMode.HYBRID,
            collection_name=settings.qdrant_collection,
            url=qdrant_url,
            sparse_vector_name=settings.qdrant_sparse_vector_name,
        )
        print("✅ Indexation Qdrant terminée.")
        return vectorstore
    else:
        client = QdrantClient(
            host=settings.qdrant_host,
            port=settings.qdrant_port,
            timeout=120.0
        )
        vectorstore = QdrantVectorStore(
            client=client,
            collection_name=settings.qdrant_collection,
            embedding=embeddings,
            sparse_embedding=sparse_embeddings,
            retrieval_mode=RetrievalMode.HYBRID,
            sparse_vector_name=settings.qdrant_sparse_vector_name,
        )
        print(f"🔗 Connecté à Qdrant hybride ('{settings.qdrant_collection}')")
        return vectorstore


# ---- Ingestion principale ---- #
def ingest_folder(folder_path: str):
    """Pipeline complet : chargement KB + Indexation dans Qdrant."""

    # 1. Chargement de la Knowledge Base
    print("\n📚 ÉTAPE 1 : Chargement des documents non structurés de la KB...")
    kb_docs = load_folder(folder_path)
    print(f"📄 {len(kb_docs)} documents de la KB trouvés (PDF, TXT, DOCX...).")

    # 2. Découpage intelligent (Structure-Aware) + Metadata Enrichment
    if kb_docs:
        print(f"\n✂️ ÉTAPE 2 : Découpage intelligent (Structure-Aware Chunking)...")
        chunked_kb_docs = smart_chunk_kb_docs(kb_docs)

        # Statistiques par type de contenu
        types_count = {}
        for chunk in chunked_kb_docs:
            ct = chunk.metadata.get("content_type", "inconnu")
            types_count[ct] = types_count.get(ct, 0) + 1
        print(f"🧩 {len(chunked_kb_docs)} chunks générés → {types_count}")
    else:
        chunked_kb_docs = []
        print("\n✂️ ÉTAPE 2 : Aucun document KB à découper.")

    # 3. Rassemblement final
    final_texts = chunked_kb_docs
    print(f"\n✅ ÉTAPE 3 : {len(final_texts)} documents au total prêts à être indexés.")
    
    if not final_texts:
        raise ValueError("Aucun document à indexer !")

    # 4. Indexer dans Qdrant
    print("\n🧠 ÉTAPE 4 : Indexation vectorielle dans Qdrant...")
    return get_vector_store(final_texts)


# ---- Utilisation ---- #
if __name__ == "__main__":
    client = QdrantClient(
        host=settings.qdrant_host, 
        port=settings.qdrant_port,
        timeout=120.0
    )
    
    if client.collection_exists(settings.qdrant_collection):
        print(f"🗑️ Suppression de l'ancienne collection Qdrant ({settings.qdrant_collection})...")
        client.delete_collection(collection_name=settings.qdrant_collection)
    
    vectorstore = ingest_folder(DOCUMENTS_FOLDER)

    try:
        count = vectorstore.client.get_collection(settings.qdrant_collection).points_count
        print(f"\n📊 Total documents indexés dans Qdrant : {count}")
    except Exception as e:
        print(f"\n📊 Base Qdrant prête (Impossible de récupérer le compte exact : {e})")

    # Test avec MMR (Pilier 3)
    retriever = vectorstore.as_retriever(
        search_type="mmr",
        search_kwargs={"k": 8, "fetch_k": 30, "lambda_mult": 0.75}
    )
    query = "Quels est la définition d'une Demande de service ?"
    results = retriever.invoke(query)

    print(f"\n📝 Résultats pour : '{query}'")
    for i, doc in enumerate(results, 1):
        print(f"\n--- Résultat {i} [{doc.metadata.get('content_type', doc.metadata.get('type'))}] ---")
        print(doc.page_content + "...")
        print(f"Source  : {doc.metadata.get('source')}")
        print(f"Section : {doc.metadata.get('section_title', 'N/A')}")  # ← NOUVEAU