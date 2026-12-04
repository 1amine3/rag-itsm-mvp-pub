<div align="center">

# Assistant ITSM intelligent — RAG multimodal

**Assistant conversationnel qui répond aux questions du support IT à partir de la documentation interne (procédures, politiques ITIL), avec citation des sources, garde-fous anti-hallucination et observabilité de bout en bout.**

*Projet de Fin d'Études (PFE) — stage réalisé chez Atlas Cloud Services*

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![LangChain](https://img.shields.io/badge/LangChain-1C3C3C?logo=langchain&logoColor=white)
![Qdrant](https://img.shields.io/badge/Qdrant-hybrid%20search-DC244C)
![Redis](https://img.shields.io/badge/Redis%20Stack-semantic%20cache-DC382D?logo=redis&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-15-000000?logo=nextdotjs&logoColor=white)
![Docker](https://img.shields.io/badge/Docker%20Compose-2496ED?logo=docker&logoColor=white)
![Prometheus](https://img.shields.io/badge/Prometheus-E6522C?logo=prometheus&logoColor=white)
![Grafana](https://img.shields.io/badge/Grafana-F46800?logo=grafana&logoColor=white)

</div>

---

## 1. Contexte et problématique

Dans un datacenter cloud, les équipes support s'appuient sur des dizaines de procédures internes : sauvegarde, bascule et reprise d'activité, gestion du changement, gestion de la demande… Retrouver la bonne étape dans le bon document prend du temps, surtout pendant un incident.

**Objectif :** concevoir un assistant qui

- répond en langage naturel (français / anglais) en s'appuyant **uniquement** sur la documentation officielle ;
- **cite ses sources** (document et section) pour que l'agent puisse vérifier ;
- comprend aussi le **contenu visuel** des documents (logigrammes, captures d'outils ITSM, tableaux) ;
- préfère dire « je ne sais pas » plutôt que d'**halluciner** ;
- est **exploitable en production** : authentification, administration de la base documentaire, monitoring, alerting, évaluation de la qualité.

> 🔒 Les documents de l'entreprise sont **confidentiels** et ne sont pas inclus dans ce dépôt. Le dossier `documents/` est vide : le système fonctionne avec n'importe quel corpus `.docx` / `.pdf` / `.txt`.

---

## 2. Fonctionnalités clés

| Domaine | Ce qui est implémenté |
|---|---|
| **Recherche** | Recherche **hybride** dense (E5 multilingue) + sparse (BM25) dans Qdrant |
| **Multimodal** | Les images des documents sont décrites par un **VLM** (Llama 4 Scout) puis indexées comme du texte : l'assistant peut répondre sur un logigramme |
| **Conversation** | Reformulation multi-tours (la question est réécrite avec l'historique) + routeur LLM `conversation` / `rag` |
| **Performance** | **Cache sémantique** Redis (index HNSW, similarité cosinus ≥ 0,96) : une question déjà posée sous une autre forme est servie sans appel LLM |
| **Fiabilité** | Garde-fou anti **prompt injection** (regex, ~0,1 ms) + **LLM-as-judge** anti-hallucination (activable) avec nouvelle tentative et réponse de repli sûre |
| **Traçabilité** | Sources citées, score de confiance, feedback 👍/👎, journal d'audit complet dans PostgreSQL |
| **Administration** | Upload / suppression de documents à chaud, **déduplication SHA-256**, remplacement des anciennes versions, invalidation automatique du cache |
| **Sécurité** | JWT, contrôle d'accès par rôle (RBAC), hachage bcrypt, rate limiting du login, protection IDOR sur les conversations |
| **Observabilité** | Métriques Prometheus métier (tokens, latence LLM, taux de réponses fondées, hit-rate du cache), 4 dashboards Grafana, 14 règles d'alerte, traces LangSmith |
| **Évaluation** | Pipeline **RAGAS** sur dataset synthétique (faithfulness, answer relevancy, context recall / precision) |

---

## 3. Architecture globale

```mermaid
flowchart LR
    U([Agent support]) --> UI["Next.js 15<br/>Chat · Admin · Documents"]
    UI -->|REST + JWT| API["FastAPI<br/>Orchestrateur RAG"]

    subgraph Data["Couche données"]
        Q[("Qdrant<br/>dense + BM25")]
        R[("Redis Stack<br/>cache sémantique · rate limit")]
        P[("PostgreSQL<br/>users · conversations · audit")]
    end

    subgraph AI["Modèles"]
        LLM["Groq<br/>Llama 3.3 70B"]
        EMB["E5 multilingual<br/>local · CPU"]
        VLM["Groq VLM<br/>Llama 4 Scout"]
    end

    API --> Q
    API --> R
    API --> P
    API --> LLM
    API --> EMB

    subgraph Ingest["Ingestion"]
        D["DOCX · PDF"] --> DL["Docling<br/>texte · tableaux · images"]
        DL -->|images| VLM
        DL --> CH["Chunking structurel<br/>+ métadonnées"]
        CH --> Q
    end

    subgraph Obs["Observabilité"]
        PR[Prometheus] --> G[Grafana]
        LS[LangSmith]
    end
    API -.->|/metrics| PR
    API -.->|traces| LS
```

L'ensemble du système (11 conteneurs) se lance avec un seul `docker compose up`, sur un réseau Docker isolé, avec healthchecks et ordre de démarrage maîtrisé. Les migrations de base de données sont appliquées automatiquement au démarrage de l'API.

---

## 4. Le parcours d'une question

```mermaid
sequenceDiagram
    autonumber
    participant U as Utilisateur
    participant API as FastAPI
    participant G as Guardrail
    participant LLM as LLM (Groq)
    participant C as Cache Redis
    participant Q as Qdrant
    participant J as Judge

    U->>API: question + conversation_id
    API->>G: détection de prompt injection
    G-->>API: OK / bloquée
    API->>LLM: reformulation avec l'historique
    API->>LLM: routage (conversation | rag)
    API->>C: recherche sémantique (cos ≥ 0,96)
    alt cache hit
        C-->>API: réponse + sources
    else cache miss
        API->>Q: recherche hybride dense + BM25 (k=4)
        API->>Q: + descriptions d'images si question visuelle
        API->>LLM: génération avec le contexte
        API->>J: la réponse est-elle fondée sur le contexte ?
        J-->>API: fondée / nouvelle tentative / repli sûr
        API->>C: mise en cache (si fondée et sourcée)
    end
    API-->>U: réponse + sources + score de confiance
```

---

## 5. Choix techniques et justifications

- **Recherche hybride plutôt que vectorielle seule.** Les procédures ITSM contiennent beaucoup de termes exacts (noms d'outils, acronymes comme CAB, SLA, VCDA). Le BM25 les retrouve là où l'embedding échoue ; l'embedding gère les reformulations. Qdrant fusionne les deux.
- **E5 avec préfixes asymétriques `query:` / `passage:`.** Le modèle est entraîné ainsi ; sans ces préfixes, la qualité du retrieval chute. Un wrapper dédié garantit la convention partout.
- **Chunking structurel.** Docling convertit les documents en Markdown, qui est découpé par titres en conservant la hiérarchie des sections dans les métadonnées : un chunk ne mélange jamais deux procédures.
- **Description des images par le VLM à l'ingestion, pas à la requête.** Chaque image est décrite une seule fois : aucun coût au moment de la question, et les schémas deviennent cherchables comme du texte.
- **Cache indexé sur la question brute**, pas sur la version reformulée (qui contient l'historique et ne correspondrait jamais). Les réponses non fondées ou du type « je ne sais pas » ne sont **jamais** mises en cache.
- **Dégradation gracieuse.** Si Redis, le judge ou le guardrail tombent, le pipeline continue en mode dégradé au lieu de renvoyer une erreur 500.
- **Prompts externalisés** en YAML + Jinja2 (`StrictUndefined`) : versionnés et modifiables sans toucher au code.
- **Prometheus indépendant de l'API** : le monitoring doit survivre précisément quand l'API tombe (alerte `APIDown`).
- **Image Docker allégée** : PyTorch en version CPU, ce qui évite plusieurs Go de dépendances CUDA inutiles.

---

## 6. Observabilité et exploitation

**Métriques métier exposées** sur `/metrics` : appels et tokens LLM par modèle, latence LLM et retrieval, taux de réponses fondées, distribution du score de confiance, hit-rate du cache sémantique, blocages du guardrail, feedback utilisateurs.

**Dashboards Grafana provisionnés automatiquement :**

| Dashboard | Contenu |
|---|---|
| API Overview | Débit par route, taux d'erreur 5xx, latence p95 |
| RAG & LLM Quality | Réponses fondées, confiance, tokens, cache, feedback |
| Datastores | Qdrant (points indexés), Redis (mémoire, hit/miss, évictions), PostgreSQL (connexions, cache hit ratio, deadlocks) |
| SLO & Santé | Disponibilité sur 24 h (SLO 99,5 %), % de requêtes < 5 s, latences p50/p95/p99, alertes actives |

**Alerting (14 règles)** : service indisponible, latence p95 élevée, taux d'erreur, budget de tokens proche de la limite, **taux de réponses fondées en baisse** (dérive de qualité), pic de tentatives d'injection, mémoire Redis, connexions PostgreSQL, disque, redémarrages de conteneurs.

---

## 7. Évaluation de la qualité

La qualité est mesurée avec **RAGAS** sur un dataset de questions/réponses généré à partir du corpus, avec un LLM juge différent du LLM de génération.

| Métrique | Score | Ce qu'elle mesure |
|---|:---:|---|
| Context recall | **0,98** | Le retrieval ramène l'information nécessaire |
| Answer relevancy | **0,92** | La réponse répond bien à la question posée |
| Context precision | **0,91** | Les chunks remontés sont pertinents |
| Faithfulness | **0,87** | La réponse est fidèle aux documents (pas d'invention) |

*Évaluation sur 10 questions : résultats indicatifs d'un MVP, à consolider sur un dataset plus large.*

---

## 8. Stack technique

| Couche | Technologies |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, uv |
| IA / RAG | LangChain, Groq (Llama 3.3 70B, Llama 4 Scout), `multilingual-e5-small`, FastEmbed BM25, Docling |
| Données | Qdrant, Redis Stack (RediSearch), PostgreSQL 16 |
| Frontend | Next.js 15, React 19, TypeScript, Tailwind CSS 4 |
| Ops | Docker Compose, Prometheus, Grafana, cAdvisor, exporters node / Redis / PostgreSQL |
| Qualité | RAGAS, LangSmith |

---

## 9. Structure du projet

```
├── backend/
│   ├── src/
│   │   ├── api/            # Endpoints FastAPI, schémas, configuration, métriques, rate limit
│   │   ├── auth/           # JWT, RBAC, hachage des mots de passe
│   │   ├── services/       # Cœur RAG : ingestion, retrieval, génération, cache, guardrails
│   │   └── evaluation/     # Dataset synthétique, RAGAS, LangSmith
│   ├── prompts/            # Prompts YAML versionnés (RAG, routeur, judge, reformulation)
│   ├── alembic/            # Migrations PostgreSQL
│   └── scripts/            # Utilitaires (migration SQLite → PostgreSQL, déchiffrement DOCX)
├── frontend-next/          # Interface Next.js (chat, administration, gestion documentaire)
├── monitoring/             # Prometheus, règles d'alerte, dashboards Grafana
├── documents/              # Corpus à indexer (vide : documents confidentiels)
└── docker-compose.yml
```

---

## 10. Démarrage rapide

**Prérequis :** Docker et Docker Compose, une clé API [Groq](https://console.groq.com) (offre gratuite disponible).

```bash
git clone https://github.com/1amine3/<nom-du-repo>.git
cd <nom-du-repo>

cp .env.example .env     # renseigner au minimum GROQ_API_KEY et JWT_SECRET_KEY
# placer vos documents (.docx / .pdf) dans ./documents

docker compose up -d --build
```

| Service | URL |
|---|---|
| Interface utilisateur | http://localhost:8501 |
| API + documentation Swagger | http://localhost:8000/docs |
| Grafana | http://localhost:3000 |
| Prometheus | http://localhost:9090 |

Les documents s'ajoutent ensuite depuis l'interface d'administration, ou s'indexent en lot :

```bash
uv run python -m backend.src.services.ingestion
```

---

## 11. Perspectives

- Reranking par cross-encoder après la recherche hybride
- Intégration avec l'outil de ticketing (création et enrichissement de tickets)
- Dataset d'évaluation plus large, annoté par les experts métier
- Déploiement Kubernetes et CI/CD avec tests de non-régression RAGAS

---

## Auteur

**Mohamed-Amine Smounate** — Projet de Fin d'Études

[GitHub](https://github.com/1amine3) · [LinkedIn](https://www.linkedin.com/in/mohamedamine-smounate/)
