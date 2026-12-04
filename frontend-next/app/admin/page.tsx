'use client'

import { useState, useEffect, useCallback, useRef } from 'react'
import { useRouter } from 'next/navigation'
import { useAuth } from '@/contexts/AuthContext'
import { getUsers, registerUser, deleteUser, uploadDocument } from '@/lib/api'
import type { AuthUser, DocumentUploadResponse } from '@/types'

export default function AdminPage() {
  const { user, isLoading: authLoading, isAdmin } = useAuth()
  const router = useRouter()

  const [users, setUsers] = useState<AuthUser[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  // ─── New user form ────────────────────────────────────
  const [showForm, setShowForm] = useState(false)
  const [formData, setFormData] = useState({
    username: '',
    email: '',
    password: '',
    role: 'user' as 'admin' | 'user',
  })
  const [formLoading, setFormLoading] = useState(false)
  const [formError, setFormError] = useState('')
  const [formSuccess, setFormSuccess] = useState('')

  // ─── Delete confirmation ──────────────────────────────
  const [deleteId, setDeleteId] = useState<number | null>(null)
  const [deleteLoading, setDeleteLoading] = useState(false)

  // ─── Document upload ──────────────────────────────────
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [uploadFile, setUploadFile] = useState<File | null>(null)
  const [uploading, setUploading] = useState(false)
  const [uploadResult, setUploadResult] = useState<DocumentUploadResponse | null>(null)
  const [uploadError, setUploadError] = useState('')

  async function handleUpload() {
    if (!uploadFile || uploading) return
    setUploadError('')
    setUploadResult(null)
    setUploading(true)
    try {
      const res = await uploadDocument(uploadFile)
      setUploadResult(res)
      setUploadFile(null)
      if (fileInputRef.current) fileInputRef.current.value = ''
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : 'Erreur lors de l\'upload')
    } finally {
      setUploading(false)
    }
  }

  // Redirect if not admin
  useEffect(() => {
    if (!authLoading && (!user || !isAdmin)) {
      router.replace('/')
    }
  }, [user, authLoading, isAdmin, router])

  const fetchUsers = useCallback(async () => {
    try {
      const data = await getUsers()
      setUsers(data)
    } catch (err) {
      setError('Impossible de charger les utilisateurs')
      console.error(err)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (isAdmin) fetchUsers()
  }, [isAdmin, fetchUsers])

  async function handleCreateUser(e: React.BaseSyntheticEvent) {
    e.preventDefault()
    setFormError('')
    setFormSuccess('')
    setFormLoading(true)

    try {
      await registerUser(formData)
      setFormSuccess(`Utilisateur "${formData.username}" créé avec succès`)
      setFormData({ username: '', email: '', password: '', role: 'user' })
      await fetchUsers()
      setTimeout(() => {
        setFormSuccess('')
        setShowForm(false)
      }, 2000)
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Erreur lors de la création')
    } finally {
      setFormLoading(false)
    }
  }

  async function handleDelete(userId: number) {
    setDeleteLoading(true)
    try {
      await deleteUser(userId)
      setDeleteId(null)
      await fetchUsers()
    } catch (err) {
      console.error('Delete failed:', err)
    } finally {
      setDeleteLoading(false)
    }
  }

  if (authLoading || !user || !isAdmin) {
    return (
      <div className="flex items-center justify-center h-dvh bg-[var(--bg)]">
        <div className="login-spinner" />
      </div>
    )
  }

  return (
    <div className="min-h-dvh bg-[var(--bg)]">
      {/* Header */}
      <header className="bg-[var(--surface-solid)] border-b border-[var(--border)] sticky top-0 z-20">
        <div className="max-w-5xl mx-auto px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-4">
            <a
              href="/"
              className="h-8 w-8 flex items-center justify-center rounded-lg hover:bg-[var(--border-light)] transition-colors cursor-pointer"
              title="Retour au chat"
            >
              <svg className="h-4 w-4 text-[var(--text-secondary)]" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M10.5 19.5L3 12m0 0l7.5-7.5M3 12h18" />
              </svg>
            </a>
            <div>
              <h1 className="text-base font-bold text-[var(--text-primary)]">
                Administration
              </h1>
              <p className="text-[11px] text-[var(--text-tertiary)]">
                Gestion des utilisateurs et de la base de connaissances
              </p>
            </div>
          </div>

          <button
            onClick={() => {
              setShowForm(!showForm)
              setFormError('')
              setFormSuccess('')
            }}
            className="flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-gradient-to-br from-violet-600 to-indigo-600 rounded-xl shadow-md shadow-violet-500/20 hover:shadow-lg hover:-translate-y-0.5 active:translate-y-0 transition-all cursor-pointer"
          >
            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
            </svg>
            Nouvel utilisateur
          </button>
        </div>
      </header>

      <main className="max-w-5xl mx-auto px-6 py-8">
        {/* Create user form */}
        {showForm && (
          <div className="mb-8 p-6 bg-[var(--surface-solid)] rounded-2xl border border-[var(--border)] shadow-sm animate-[cardIn_0.3s_ease-out]">
            <h2 className="text-sm font-bold text-[var(--text-primary)] mb-4">
              Créer un utilisateur
            </h2>

            {formError && (
              <div className="login-error mb-4">
                <svg className="h-4 w-4 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m9-.75a9 9 0 11-18 0 9 9 0 0118 0zm-9 3.75h.008v.008H12v-.008z" />
                </svg>
                <span>{formError}</span>
              </div>
            )}

            {formSuccess && (
              <div className="flex items-center gap-2 p-3 mb-4 bg-green-50 text-green-700 rounded-xl text-sm font-medium">
                <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M9 12.75L11.25 15 15 9.75M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                </svg>
                {formSuccess}
              </div>
            )}

            <form onSubmit={handleCreateUser} className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-semibold text-[var(--text-secondary)] uppercase tracking-wider mb-1.5">
                  Nom d&apos;utilisateur
                </label>
                <input
                  type="text"
                  value={formData.username}
                  onChange={(e) => setFormData({ ...formData, username: e.target.value })}
                  required
                  minLength={3}
                  className="w-full px-4 py-2.5 text-sm bg-[var(--bg)] border border-[var(--border)] rounded-xl outline-none focus:border-[var(--accent)] focus:ring-4 focus:ring-[var(--accent)]/10 transition-all"
                  placeholder="jean.dupont"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-[var(--text-secondary)] uppercase tracking-wider mb-1.5">
                  Email
                </label>
                <input
                  type="email"
                  value={formData.email}
                  onChange={(e) => setFormData({ ...formData, email: e.target.value })}
                  required
                  className="w-full px-4 py-2.5 text-sm bg-[var(--bg)] border border-[var(--border)] rounded-xl outline-none focus:border-[var(--accent)] focus:ring-4 focus:ring-[var(--accent)]/10 transition-all"
                  placeholder="jean@itsm.local"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-[var(--text-secondary)] uppercase tracking-wider mb-1.5">
                  Mot de passe
                </label>
                <input
                  type="password"
                  value={formData.password}
                  onChange={(e) => setFormData({ ...formData, password: e.target.value })}
                  required
                  minLength={8}
                  className="w-full px-4 py-2.5 text-sm bg-[var(--bg)] border border-[var(--border)] rounded-xl outline-none focus:border-[var(--accent)] focus:ring-4 focus:ring-[var(--accent)]/10 transition-all"
                  placeholder="•••••••• (min 8)"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-[var(--text-secondary)] uppercase tracking-wider mb-1.5">
                  Rôle
                </label>
                <select
                  value={formData.role}
                  onChange={(e) => setFormData({ ...formData, role: e.target.value as 'admin' | 'user' })}
                  className="w-full px-4 py-2.5 text-sm bg-[var(--bg)] border border-[var(--border)] rounded-xl outline-none focus:border-[var(--accent)] focus:ring-4 focus:ring-[var(--accent)]/10 transition-all cursor-pointer appearance-none"
                >
                  <option value="user">Utilisateur</option>
                  <option value="admin">Administrateur</option>
                </select>
              </div>

              <div className="sm:col-span-2 flex justify-end gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setShowForm(false)}
                  className="px-5 py-2.5 text-sm font-medium text-[var(--text-secondary)] rounded-xl hover:bg-[var(--border-light)] transition-colors cursor-pointer"
                >
                  Annuler
                </button>
                <button
                  type="submit"
                  disabled={formLoading}
                  className="login-btn !w-auto px-6"
                >
                  {formLoading ? (
                    <span className="flex items-center gap-2">
                      <span className="login-spinner login-spinner--sm" />
                      Création...
                    </span>
                  ) : (
                    'Créer l\'utilisateur'
                  )}
                </button>
              </div>
            </form>

            <p className="text-[11px] text-[var(--text-tertiary)] mt-3">
              ⓘ L&apos;utilisateur devra changer son mot de passe à la première connexion.
            </p>
          </div>
        )}

        {/* Error */}
        {error && (
          <div className="login-error mb-6">
            <span>{error}</span>
          </div>
        )}

        {/* ─── Document Upload ─────────────────────────────── */}
        <div className="mb-8 bg-[var(--surface-solid)] rounded-2xl border border-[var(--border)] shadow-sm overflow-hidden">
          <div className="px-6 py-4 border-b border-[var(--border)] flex items-center justify-between">
            <div>
              <h2 className="text-sm font-bold text-[var(--text-primary)]">
                Base de connaissances
              </h2>
              <p className="text-[11px] text-[var(--text-tertiary)] mt-0.5">
                Importer un document (.pdf, .docx, .txt) — les doublons sont détectés automatiquement.
              </p>
            </div>
          </div>

          <div className="p-6">
            {/* While indexing: full-width spinner with explanatory text */}
            {uploading ? (
              <div className="flex flex-col items-center justify-center py-10 gap-4">
                <div className="login-spinner" />
                <div className="text-center">
                  <p className="text-sm font-semibold text-[var(--text-primary)]">
                    Indexation du document en cours…
                  </p>
                  <p className="text-xs text-[var(--text-tertiary)] mt-1">
                    Cette opération peut prendre 5 à 30 secondes selon la taille du document.
                  </p>
                </div>
              </div>
            ) : (
              <div className="flex flex-col sm:flex-row sm:items-center gap-3">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".pdf,.docx,.doc,.txt"
                  onChange={(e) => {
                    setUploadFile(e.target.files?.[0] ?? null)
                    setUploadResult(null)
                    setUploadError('')
                  }}
                  className="text-xs text-[var(--text-secondary)]
                             file:mr-4 file:py-2 file:px-4 file:rounded-xl file:border-0
                             file:text-xs file:font-semibold
                             file:bg-[var(--border-light)] file:text-[var(--text-primary)]
                             hover:file:bg-[var(--border)] file:cursor-pointer cursor-pointer"
                />
                <button
                  type="button"
                  onClick={handleUpload}
                  disabled={!uploadFile}
                  className="px-5 py-2.5 text-xs font-semibold text-white bg-gradient-to-br from-violet-600 to-indigo-600 rounded-xl shadow-md shadow-violet-500/20 hover:shadow-lg hover:-translate-y-0.5 active:translate-y-0 transition-all cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed disabled:shadow-none disabled:translate-y-0"
                >
                  Importer & indexer
                </button>
              </div>
            )}

            {/* Result feedback (success / duplicate / replaced / empty) */}
            {uploadResult && !uploading && (
              <div className={`mt-4 flex items-start gap-2 p-3 rounded-xl text-xs font-medium
                ${uploadResult.status === 'duplicate'
                  ? 'bg-amber-50 text-amber-800'
                  : uploadResult.status === 'empty'
                  ? 'bg-rose-50 text-rose-800'
                  : 'bg-green-50 text-green-800'}`}>
                <svg className="h-4 w-4 mt-0.5 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                  {uploadResult.status === 'duplicate' ? (
                    <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m9-.75a9 9 0 11-18 0 9 9 0 0118 0zm-9 3.75h.008v.008H12v-.008z" />
                  ) : uploadResult.status === 'empty' ? (
                    <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                  ) : (
                    <path strokeLinecap="round" strokeLinejoin="round" d="M9 12.75L11.25 15 15 9.75M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                  )}
                </svg>
                <div className="flex-1">
                  <p className="font-semibold">{uploadResult.source}</p>
                  <p className="font-normal mt-0.5">{uploadResult.message}</p>
                </div>
              </div>
            )}

            {uploadError && !uploading && (
              <div className="mt-4 login-error">
                <svg className="h-4 w-4 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m9-.75a9 9 0 11-18 0 9 9 0 0118 0zm-9 3.75h.008v.008H12v-.008z" />
                </svg>
                <span>{uploadError}</span>
              </div>
            )}
          </div>

          {/* Lien vers la page dédiée — la liste vit désormais sur /documents */}
          <div className="px-6 py-4 border-t border-[var(--border)] flex items-center justify-between gap-3">
            <p className="text-[11px] text-[var(--text-tertiary)]">
              Consultez, inspectez et supprimez les documents depuis la base de connaissances.
            </p>
            <a
              href="/documents"
              className="flex items-center gap-2 px-4 py-2 text-xs font-semibold text-[var(--text-secondary)] border border-[var(--border)] rounded-xl hover:border-[var(--accent)] hover:text-[var(--accent)] transition-all cursor-pointer whitespace-nowrap"
            >
              Voir les documents indexés
              <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M13.5 4.5L21 12m0 0l-7.5 7.5M21 12H3" />
              </svg>
            </a>
          </div>
        </div>

        {/* Users table */}
        <div className="bg-[var(--surface-solid)] rounded-2xl border border-[var(--border)] shadow-sm overflow-hidden">
          <div className="px-6 py-4 border-b border-[var(--border)]">
            <h2 className="text-sm font-bold text-[var(--text-primary)]">
              Utilisateurs ({users.length})
            </h2>
          </div>

          {loading ? (
            <div className="p-8 flex justify-center">
              <div className="login-spinner" />
            </div>
          ) : users.length === 0 ? (
            <div className="p-8 text-center text-sm text-[var(--text-tertiary)]">
              Aucun utilisateur trouvé
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="admin-table">
                <thead>
                  <tr>
                    <th>Utilisateur</th>
                    <th>Email</th>
                    <th>Rôle</th>
                    <th>Statut</th>
                    <th className="text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td>
                        <div className="flex items-center gap-2.5">
                          <div className="h-7 w-7 rounded-lg bg-gradient-to-br from-violet-500 to-indigo-500 flex items-center justify-center text-white text-xs font-bold flex-shrink-0">
                            {u.username.charAt(0).toUpperCase()}
                          </div>
                          <span className="font-medium">{u.username}</span>
                        </div>
                      </td>
                      <td className="text-[var(--text-secondary)]">{u.email}</td>
                      <td>
                        <span className={`role-badge ${u.role === 'admin' ? 'role-badge--admin' : 'role-badge--user'}`}>
                          {u.role}
                        </span>
                      </td>
                      <td>
                        {u.must_change_password ? (
                          <span className="text-xs text-amber-600 font-medium">Mot de passe à changer</span>
                        ) : (
                          <span className="text-xs text-green-600 font-medium">Actif</span>
                        )}
                      </td>
                      <td className="text-right">
                        {u.id === user?.id ? (
                          <span className="text-xs text-[var(--text-tertiary)] italic">Vous</span>
                        ) : deleteId === u.id ? (
                          <div className="flex items-center justify-end gap-2">
                            <span className="text-xs text-red-600 font-medium">Confirmer ?</span>
                            <button
                              onClick={() => handleDelete(u.id)}
                              disabled={deleteLoading}
                              className="text-xs font-semibold text-white bg-red-600 px-3 py-1.5 rounded-lg hover:bg-red-700 transition-colors cursor-pointer disabled:opacity-50"
                            >
                              {deleteLoading ? '...' : 'Oui'}
                            </button>
                            <button
                              onClick={() => setDeleteId(null)}
                              className="text-xs font-medium text-[var(--text-secondary)] px-3 py-1.5 rounded-lg hover:bg-[var(--border-light)] transition-colors cursor-pointer"
                            >
                              Non
                            </button>
                          </div>
                        ) : (
                          <button
                            onClick={() => setDeleteId(u.id)}
                            className="text-xs font-medium text-red-500 hover:text-red-700 px-3 py-1.5 rounded-lg hover:bg-red-50 transition-all cursor-pointer"
                          >
                            Supprimer
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </main>
    </div>
  )
}
