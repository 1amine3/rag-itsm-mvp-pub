// ─── Message ────────────────────────────────────────────
export interface Message {
  id: string                    // local UID (frontend)
  responseId?: string           // backend UUID — utilisé pour POST /feedback
  role: 'user' | 'assistant'
  content: string
  sources?: string[]
  isGreeting?: boolean
  timestamp: number
  // ── Feedback (état local optimiste) ────────────────────
  rating?: 1 | -1 | null
  comment?: string
  feedbackPending?: boolean     // true pendant l'appel /feedback
}

// ─── API Responses ──────────────────────────────────────
export interface ChatResponse {
  response_id: string
  conversation_id: number
  question: string
  answer: string
  sources: string[]
  confidence: number
  grounded: boolean
  blocked: boolean
  block_reason: string | null
}

// ─── Conversations ──────────────────────────────────────
export interface Conversation {
  id: number
  title: string
  created_at?: string | null
  updated_at?: string | null
}

export interface ConversationMessage {
  id: number
  role: 'user' | 'assistant'
  content: string
  sources: string[]
  response_id?: string | null
  created_at?: string | null
}

export interface ConversationDetail extends Conversation {
  messages: ConversationMessage[]
}

// ─── Feedback ───────────────────────────────────────────
export interface FeedbackRequest {
  rating: 1 | -1
  comment?: string | null
}

export interface FeedbackResponse {
  status: 'success' | 'not_found'
  message: string
}

// ─── Document upload ───────────────────────────────────
export interface DocumentUploadResponse {
  status: 'indexed' | 'duplicate' | 'replaced' | 'empty'
  source: string
  doc_hash: string
  chunks_indexed: number
  chunks_removed: number
  message: string
}

export interface IndexedDocument {
  source: string
  chunks: number
  doc_hash: string | null
  indexed_at: string | null
  content_types: Record<string, number>
}

export interface DocumentListResponse {
  documents: IndexedDocument[]
  total: number
}

export interface DocumentDeleteResponse {
  status: 'deleted' | 'not_found'
  source: string
  chunks_removed: number
  message: string
}

export interface HealthResponse {
  status: string
  agent_ready: boolean
}

export interface StatusResponse {
  status: string
  message: string
  llm_model: string
  agent_type: string
}

export interface InfoResponse {
  rag_enabled: boolean
}

// ─── API Request ────────────────────────────────────────
export interface ChatRequest {
  question: string
  conversation_id?: number | null
}

// ─── Auth ───────────────────────────────────────────────
export interface AuthUser {
  id: number
  username: string
  email: string
  role: 'admin' | 'user'
  is_active: boolean
  must_change_password: boolean
}

export interface LoginRequest {
  email: string
  password: string
}

export interface TokenResponse {
  access_token: string
  token_type: string
  user: AuthUser
}

export interface RegisterRequest {
  username: string
  email: string
  password: string
  role: 'admin' | 'user'
}

export interface ChangePasswordRequest {
  current_password: string
  new_password: string
}
