from pydantic_settings import BaseSettings, SettingsConfigDict
import os

class Settings(BaseSettings):
    # ==========================================
    # GROQ (L'API Key n'a pas de valeur par défaut, elle est obligatoire)
    # ==========================================
    groq_api_key: str
    groq_model: str = "llama-3.3-70b-versatile"  # Modèle par défaut
    groq_temperature: float = 0.1
    groq_max_tokens: int = 1024
 

    
    # ==========================================
    # LANGSMITH (Observability)
    # ==========================================
    langsmith_tracing: str = "false"
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_api_key: str = ""
    langsmith_project: str = "rag-itsm-v0"


    documents_folder: str = "./documents"

    # ==========================================
    # Postgres (SQLAlchemy sync + psycopg v3)
    # ==========================================
    # En local : localhost:5432 (service docker exposé). En Docker : host=postgres
    # (override via la variable d'env DATABASE_URL dans docker-compose).
    database_url: str = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://itsm:itsm@localhost:5432/itsm",
    )


    # ==========================================
    # Qdrant & RAG
    # ==========================================
    qdrant_host: str = os.getenv("QDRANT_HOST", "localhost")
    qdrant_port: int = int(os.getenv("QDRANT_PORT", 6333))
    qdrant_collection: str = os.getenv("COLLECTION_NAME", "rag-itsm-kb")
    qdrant_sparse_vector_name: str = "sparse-text" # Nom arbitraire pour Qdrant

    model_name: str = "llama3-8b-8192" 

    # ==========================================
    # EMBEDDINGS
    # ==========================================
    embedding_model: str = "intfloat/multilingual-e5-small"
    embedding_device: str = "cpu"

    # ==========================================
    # REDIS / SEMANTIC CACHE
    # ==========================================
    redis_host: str = os.getenv("REDIS_HOST", "localhost")
    redis_port: int = int(os.getenv("REDIS_PORT", 6379))
    redis_password: str = os.getenv("REDIS_PASSWORD", "")
    cache_enabled: bool = True
    cache_similarity_threshold: float = 0.96  # cosine similarity ∈ [0, 1]
    cache_ttl_seconds: int = 3600              # 1 hour

    # ==========================================
    # GUARDRAILS
    # ==========================================
    guard_enabled: bool = True                 # regex prompt-injection layer
    judge_enabled: bool = False                # LLM-as-judge hallucination check
    judge_max_retries: int = 1                 # retries on not-grounded answers

    # ==========================================
    # API
    # ==========================================
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # ==========================================
    # JWT AUTH
    # ==========================================
    jwt_secret_key: str = "dev-secret-change-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expiration_minutes: int = 60  # 1h — plus sécurisé que 8h

    # ==========================================
    # DEV/TEST
    # ==========================================
    log_level: str = "INFO"
    mock_llm: bool = False
    seed_data_on_startup: bool = False

    # Configuration interne de Pydantic
    model_config = SettingsConfigDict(
        env_file=".env",             # Dit à Pydantic de chercher le fichier .env
        env_file_encoding="utf-8",   # Gère les accents au cas où
        extra="ignore"               # Si tu ajoutes un truc dans le .env sans le mettre ici, ça ne plantera pas
    )

# On crée une instance unique (Singleton) que l'on va importer partout
settings = Settings()

if settings.jwt_secret_key == "dev-secret-change-in-production":
    import warnings
    warnings.warn(
        "⚠️  JWT_SECRET_KEY utilise la valeur par défaut — définir JWT_SECRET_KEY dans .env avant toute mise en production.",
        stacklevel=1,
    )



# ==========================================
# INJECTION AUTOMATIQUE POUR LANGSMITH
# ==========================================
if settings.langsmith_api_key and settings.langsmith_tracing.lower() == "true":
    os.environ["LANGSMITH_TRACING"]  = settings.langsmith_tracing
    os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
    os.environ["LANGSMITH_API_KEY"]  = settings.langsmith_api_key
    os.environ["LANGSMITH_PROJECT"]  = settings.langsmith_project
    print(f"[OK] LangSmith enabled (project: {settings.langsmith_project})")
else:
    print("[--] LangSmith disabled (missing API key or tracing off)")