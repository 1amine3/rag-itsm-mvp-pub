from langchain_groq import ChatGroq
from backend.src.services.prompt_loader import load_prompt


class ITSMRouter:
    """Routeur binaire : `conversation` (salutations / hors-sujet) ou `rag`
    (toute requête d'information sur la base de connaissances)."""

    def __init__(self, llm: ChatGroq = None):
        if llm is None:
            from backend.src.api.core.config import settings
            self.llm = ChatGroq(
                api_key=settings.groq_api_key,
                model_name=settings.groq_model,
                temperature=0,
                max_tokens=10,
            )
        else:
            self.llm = llm

    def get_route(self, question: str) -> str:
        """Analyse la question et retourne la destination (conversation / rag)."""
        print(f"🚦 [ROUTER] Analyse de la question : '{question}'")

        prompt = load_prompt("router_prompt", question=question)
        destination = self.llm.invoke(prompt).content.strip().lower()

        if destination not in ("conversation", "rag"):
            print(f"⚠️ [ROUTER WARNING] Destination inconnue '{destination}', fallback sur 'rag'.")
            return "rag"

        print(f"✅ [ROUTER] Décision prise -> {destination.upper()}")
        return destination
