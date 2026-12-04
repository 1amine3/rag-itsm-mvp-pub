import type {
  ChatRequest,
  ChatResponse,
  HealthResponse,
  StatusResponse,
  InfoResponse,
  TokenResponse,
  LoginRequest,
  RegisterRequest,
  AuthUser,
  ChangePasswordRequest,
  FeedbackRequest,
  FeedbackResponse,
  DocumentUploadResponse,
  DocumentListResponse,
  DocumentDeleteResponse,
  Conversation,
  ConversationDetail,
} from '@/types'

const BASE_URL =
  process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'

// ─── Token helper ───────────────────────────────────────
function getToken(): string | null {
  if (typeof window === 'undefined') return null
  return localStorage.getItem('access_token')
}

// ─── Generic request with auto-auth ────────────────────
async function request<T>(
  path: string,
  options?: RequestInit
): Promise<T> {
  const token = getToken()

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(options?.headers as Record<string, string> || {}),
  }

  const res = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers,
  })

  if (res.status === 401) {
    // Token expired or invalid — clear storage but don't redirect if already on /login
    if (typeof window !== 'undefined') {
      localStorage.removeItem('access_token')
      localStorage.removeItem('auth_user')
      if (window.location.pathname !== '/login') {
        window.location.href = '/login'
      }
    }
    throw new Error('Session expirée')
  }

  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(body.detail || `API ${res.status}: ${res.statusText}`)
  }
  return res.json() as Promise<T>
}

// ─── Auth Endpoints ─────────────────────────────────────

export async function loginUser(
  email: string,
  password: string
): Promise<TokenResponse> {
  const body: LoginRequest = { email, password }
  // Login is a public endpoint — don't send token
  const res = await fetch(`${BASE_URL}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })

  if (!res.ok) {
    const data = await res.json().catch(() => ({ detail: 'Erreur de connexion' }))
    throw new Error(data.detail || 'Email ou mot de passe incorrect')
  }

  return res.json() as Promise<TokenResponse>
}

export async function changePassword(
  data: ChangePasswordRequest
): Promise<{ status: string; message: string }> {
  return request('/auth/change-password', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

// ─── Admin Endpoints ────────────────────────────────────

export async function getUsers(): Promise<AuthUser[]> {
  return request<AuthUser[]>('/admin/users')
}

export async function registerUser(
  data: RegisterRequest
): Promise<AuthUser> {
  return request<AuthUser>('/admin/users', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function deleteUser(
  userId: number
): Promise<{ status: string; message: string }> {
  return request(`/admin/users/${userId}`, {
    method: 'DELETE',
  })
}

// Upload a document for indexing. Uses multipart/form-data (NOT JSON) — the
// browser will set Content-Type with the right boundary, so we must NOT spread
// the default JSON headers here.
export async function uploadDocument(file: File): Promise<DocumentUploadResponse> {
  const token = getToken()
  const formData = new FormData()
  formData.append('file', file)

  const res = await fetch(`${BASE_URL}/admin/documents`, {
    method: 'POST',
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    body: formData,
  })

  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(body.detail || `Upload failed: ${res.status}`)
  }
  return res.json() as Promise<DocumentUploadResponse>
}

// List every indexed document (aggregated by source filename).
export async function listDocuments(): Promise<DocumentListResponse> {
  return request<DocumentListResponse>('/admin/documents')
}

// Delete a document (all its chunks + on-disk file). `source` is path-encoded.
export async function deleteDocument(
  source: string
): Promise<DocumentDeleteResponse> {
  return request<DocumentDeleteResponse>(
    `/admin/documents/${encodeURIComponent(source)}`,
    { method: 'DELETE' }
  )
}

// ─── Existing Endpoints ─────────────────────────────────

// L'historique multi-tour est désormais géré côté backend (Postgres) par
// conversation_id. On n'envoie plus l'historique depuis le client.
export async function sendMessage(
  question: string,
  conversationId?: number | null
): Promise<ChatResponse> {
  const body: ChatRequest = {
    question,
    conversation_id: conversationId ?? null,
  }
  return request<ChatResponse>('/chat', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

// ─── Conversations ──────────────────────────────────────
export async function listConversations(): Promise<Conversation[]> {
  return request<Conversation[]>('/conversations')
}

export async function getConversation(id: number): Promise<ConversationDetail> {
  return request<ConversationDetail>(`/conversations/${id}`)
}

export async function createConversation(title?: string): Promise<Conversation> {
  return request<Conversation>('/conversations', {
    method: 'POST',
    body: JSON.stringify({ title: title ?? null }),
  })
}

export async function renameConversation(
  id: number,
  title: string
): Promise<Conversation> {
  return request<Conversation>(`/conversations/${id}`, {
    method: 'PATCH',
    body: JSON.stringify({ title }),
  })
}

export async function deleteConversation(
  id: number
): Promise<{ status: string; message: string }> {
  return request(`/conversations/${id}`, { method: 'DELETE' })
}

// ─── Feedback ───────────────────────────────────────────
export async function submitFeedback(
  responseId: string,
  rating: 1 | -1,
  comment?: string | null
): Promise<FeedbackResponse> {
  const body: FeedbackRequest = { rating, comment: comment ?? null }
  return request<FeedbackResponse>(`/chat/${responseId}/feedback`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export async function getHealth(): Promise<HealthResponse> {
  return request<HealthResponse>('/health')
}

export async function getStatus(): Promise<StatusResponse> {
  return request<StatusResponse>('/')
}

export async function getInfo(): Promise<InfoResponse> {
  return request<InfoResponse>('/info')
}
