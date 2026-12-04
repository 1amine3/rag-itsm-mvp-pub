'use client'

import { useState, useEffect, useCallback, useMemo } from 'react'
import { useRouter } from 'next/navigation'
import { useAuth } from '@/contexts/AuthContext'
import { listDocuments, deleteDocument } from '@/lib/api'
import type { IndexedDocument } from '@/types'

// Import date is ISO-8601 (or null for documents indexed before the field existed).
function formatDate(iso: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleDateString('fr-FR', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export default function DocumentsPage() {
  const { user, isLoading: authLoading, isAdmin } = useAuth()
  const router = useRouter()

  const [documents, setDocuments] = useState<IndexedDocument[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')

  const [deleteSource, setDeleteSource] = useState<string | null>(null)
  const [deleteLoading, setDeleteLoading] = useState(false)
  const [detailDoc, setDetailDoc] = useState<IndexedDocument | null>(null)

  // Redirect if not admin
  useEffect(() => {
    if (!authLoading && (!user || !isAdmin)) {
      router.replace('/')
    }
  }, [user, authLoading, isAdmin, router])

  const fetchDocuments = useCallback(async () => {
    setError('')
    try {
      const data = await listDocuments()
      setDocuments(data.documents)
    } catch (err) {
      setError('Impossible de charger les documents indexés')
      console.error(err)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (isAdmin) fetchDocuments()
  }, [isAdmin, fetchDocuments])

  async function handleDelete(source: string) {
    setDeleteLoading(true)
    try {
      await deleteDocument(source)
      setDeleteSource(null)
      setDetailDoc(null)
      await fetchDocuments()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Suppression échouée')
      console.error('Document delete failed:', err)
    } finally {
      setDeleteLoading(false)
    }
  }

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return documents
    return documents.filter((d) => d.source.toLowerCase().includes(q))
  }, [documents, search])

  const totalChunks = useMemo(
    () => documents.reduce((sum, d) => sum + d.chunks, 0),
    [documents]
  )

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
        <div className="max-w-6xl mx-auto px-6 h-16 flex items-center justify-between">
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
                Base de connaissances
              </h1>
              <p className="text-[11px] text-[var(--text-tertiary)]">
                Documents indexés et consultables par l&apos;assistant
              </p>
            </div>
          </div>

          <a
            href="/admin"
            className="flex items-center gap-2 px-4 py-2 text-sm font-medium text-[var(--text-secondary)] border border-[var(--border)] rounded-xl hover:border-[var(--accent)] hover:text-[var(--accent)] transition-all cursor-pointer"
          >
            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 16.5V9.75m0 0l3 3m-3-3l-3 3M6.75 19.5a4.5 4.5 0 01-1.41-8.775 5.25 5.25 0 0110.233-2.33 3 3 0 013.758 3.848A3.752 3.752 0 0118 19.5H6.75z" />
            </svg>
            Importer un document
          </a>
        </div>
      </header>

      <main className="max-w-6xl mx-auto px-6 py-8">
        {/* Summary stats */}
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-4 mb-6">
          <div className="p-4 bg-[var(--surface-solid)] rounded-2xl border border-[var(--border)] shadow-sm">
            <p className="text-[11px] font-semibold text-[var(--text-tertiary)] uppercase tracking-wider">
              Documents
            </p>
            <p className="text-2xl font-bold text-[var(--text-primary)] mt-1 tabular-nums">
              {loading ? '—' : documents.length}
            </p>
          </div>
          <div className="p-4 bg-[var(--surface-solid)] rounded-2xl border border-[var(--border)] shadow-sm">
            <p className="text-[11px] font-semibold text-[var(--text-tertiary)] uppercase tracking-wider">
              Chunks indexés
            </p>
            <p className="text-2xl font-bold text-[var(--text-primary)] mt-1 tabular-nums">
              {loading ? '—' : totalChunks}
            </p>
          </div>
          <div className="p-4 bg-[var(--surface-solid)] rounded-2xl border border-[var(--border)] shadow-sm col-span-2 sm:col-span-1">
            <p className="text-[11px] font-semibold text-[var(--text-tertiary)] uppercase tracking-wider">
              Moyenne / document
            </p>
            <p className="text-2xl font-bold text-[var(--text-primary)] mt-1 tabular-nums">
              {loading || documents.length === 0
                ? '—'
                : Math.round(totalChunks / documents.length)}
            </p>
          </div>
        </div>

        {error && (
          <div className="login-error mb-6">
            <svg className="h-4 w-4 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m9-.75a9 9 0 11-18 0 9 9 0 0118 0zm-9 3.75h.008v.008H12v-.008z" />
            </svg>
            <span>{error}</span>
          </div>
        )}

        {/* Documents table */}
        <div className="bg-[var(--surface-solid)] rounded-2xl border border-[var(--border)] shadow-sm overflow-hidden">
          <div className="px-6 py-4 border-b border-[var(--border)] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <h2 className="text-sm font-bold text-[var(--text-primary)]">
              Documents indexés {!loading && `(${filtered.length})`}
            </h2>

            <div className="flex items-center gap-2">
              <div className="relative">
                <svg className="h-4 w-4 absolute left-3 top-1/2 -translate-y-1/2 text-[var(--text-tertiary)]" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-5.197-5.197m0 0A7.5 7.5 0 105.196 5.196a7.5 7.5 0 0010.607 10.607z" />
                </svg>
                <input
                  type="search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Rechercher un document…"
                  className="w-full sm:w-64 pl-9 pr-3 py-2 text-xs bg-[var(--bg)] border border-[var(--border)] rounded-xl outline-none focus:border-[var(--accent)] focus:ring-4 focus:ring-[var(--accent)]/10 transition-all"
                />
              </div>
              <button
                type="button"
                onClick={fetchDocuments}
                disabled={loading}
                className="text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] px-3 py-2 rounded-xl border border-[var(--border)] hover:bg-[var(--border-light)] transition-colors cursor-pointer disabled:opacity-50"
                title="Rafraîchir la liste"
              >
                Rafraîchir
              </button>
            </div>
          </div>

          {loading ? (
            <div className="p-12 flex justify-center">
              <div className="login-spinner" />
            </div>
          ) : filtered.length === 0 ? (
            <div className="p-12 text-center">
              <svg className="h-10 w-10 mx-auto text-[var(--text-tertiary)] opacity-40" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 14.25v-2.625a3.375 3.375 0 00-3.375-3.375h-1.5A1.125 1.125 0 0113.5 7.125v-1.5a3.375 3.375 0 00-3.375-3.375H8.25m2.25 0H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 00-9-9z" />
              </svg>
              <p className="mt-3 text-sm text-[var(--text-tertiary)]">
                {search
                  ? `Aucun document ne correspond à « ${search} »`
                  : 'Aucun document indexé pour l\'instant.'}
              </p>
              {!search && (
                <a
                  href="/admin"
                  className="inline-block mt-4 text-xs font-semibold text-[var(--accent)] hover:underline"
                >
                  Importer un premier document
                </a>
              )}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="admin-table">
                <thead>
                  <tr>
                    <th>Nom du document</th>
                    <th className="text-right">Chunks</th>
                    <th>Répartition par type</th>
                    <th>Date d&apos;import</th>
                    <th className="text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((doc) => (
                    <tr key={doc.source}>
                      <td>
                        <div className="flex items-center gap-2.5">
                          <div className="h-7 w-7 rounded-lg bg-gradient-to-br from-sky-500 to-cyan-500 flex items-center justify-center text-white flex-shrink-0">
                            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                              <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 14.25v-2.625a3.375 3.375 0 00-3.375-3.375h-1.5A1.125 1.125 0 0113.5 7.125v-1.5a3.375 3.375 0 00-3.375-3.375H8.25m2.25 0H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 00-9-9z" />
                            </svg>
                          </div>
                          <span className="font-medium break-all">{doc.source}</span>
                        </div>
                      </td>
                      <td className="text-right font-semibold tabular-nums">{doc.chunks}</td>
                      <td>
                        <div className="flex flex-wrap gap-1.5">
                          {Object.entries(doc.content_types).map(([type, count]) => (
                            <span
                              key={type}
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-medium bg-[var(--border-light)] text-[var(--text-secondary)]"
                            >
                              {type}
                              <span className="font-semibold text-[var(--text-primary)]">{count}</span>
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="text-xs text-[var(--text-secondary)] whitespace-nowrap">
                        {formatDate(doc.indexed_at)}
                      </td>
                      <td className="text-right">
                        {deleteSource === doc.source ? (
                          <div className="flex items-center justify-end gap-2">
                            <span className="text-xs text-red-600 font-medium">Confirmer ?</span>
                            <button
                              onClick={() => handleDelete(doc.source)}
                              disabled={deleteLoading}
                              className="text-xs font-semibold text-white bg-red-600 px-3 py-1.5 rounded-lg hover:bg-red-700 transition-colors cursor-pointer disabled:opacity-50"
                            >
                              {deleteLoading ? '...' : 'Oui'}
                            </button>
                            <button
                              onClick={() => setDeleteSource(null)}
                              className="text-xs font-medium text-[var(--text-secondary)] px-3 py-1.5 rounded-lg hover:bg-[var(--border-light)] transition-colors cursor-pointer"
                            >
                              Non
                            </button>
                          </div>
                        ) : (
                          <div className="flex items-center justify-end gap-1">
                            <button
                              onClick={() => setDetailDoc(doc)}
                              className="text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--accent)] px-3 py-1.5 rounded-lg hover:bg-[var(--border-light)] transition-all cursor-pointer"
                            >
                              Voir les détails
                            </button>
                            <button
                              onClick={() => setDeleteSource(doc.source)}
                              className="text-xs font-medium text-red-500 hover:text-red-700 px-3 py-1.5 rounded-lg hover:bg-red-50 transition-all cursor-pointer"
                            >
                              Supprimer
                            </button>
                          </div>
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

      {/* ─── Detail modal ─────────────────────────────────── */}
      {detailDoc && (
        <div className="modal-overlay" onClick={() => setDetailDoc(null)}>
          <div
            className="modal-card !max-w-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-4 mb-6">
              <div className="min-w-0">
                <h2 className="text-lg font-bold text-[var(--text-primary)] break-all">
                  {detailDoc.source}
                </h2>
                <p className="text-xs text-[var(--text-tertiary)] mt-1">
                  Détails du document indexé
                </p>
              </div>
              <button
                onClick={() => setDetailDoc(null)}
                className="h-8 w-8 flex items-center justify-center rounded-lg hover:bg-[var(--border-light)] transition-colors cursor-pointer flex-shrink-0"
                title="Fermer"
              >
                <svg className="h-4 w-4 text-[var(--text-secondary)]" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                </svg>
              </button>
            </div>

            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <p className="text-[11px] font-semibold text-[var(--text-tertiary)] uppercase tracking-wider mb-1">
                    Chunks indexés
                  </p>
                  <p className="text-sm font-semibold text-[var(--text-primary)] tabular-nums">
                    {detailDoc.chunks}
                  </p>
                </div>
                <div>
                  <p className="text-[11px] font-semibold text-[var(--text-tertiary)] uppercase tracking-wider mb-1">
                    Date d&apos;import
                  </p>
                  <p className="text-sm font-semibold text-[var(--text-primary)]">
                    {formatDate(detailDoc.indexed_at)}
                  </p>
                </div>
              </div>

              <div>
                <p className="text-[11px] font-semibold text-[var(--text-tertiary)] uppercase tracking-wider mb-2">
                  Répartition par type de contenu
                </p>
                <div className="space-y-1.5">
                  {Object.entries(detailDoc.content_types)
                    .sort((a, b) => b[1] - a[1])
                    .map(([type, count]) => (
                      <div key={type} className="flex items-center gap-3">
                        <span className="text-xs text-[var(--text-secondary)] w-28 flex-shrink-0">
                          {type}
                        </span>
                        <div className="flex-1 h-2 bg-[var(--border-light)] rounded-full overflow-hidden">
                          <div
                            className="h-full bg-gradient-to-r from-violet-500 to-indigo-500 rounded-full"
                            style={{ width: `${(count / detailDoc.chunks) * 100}%` }}
                          />
                        </div>
                        <span className="text-xs font-semibold text-[var(--text-primary)] tabular-nums w-8 text-right">
                          {count}
                        </span>
                      </div>
                    ))}
                </div>
              </div>

              <div>
                <p className="text-[11px] font-semibold text-[var(--text-tertiary)] uppercase tracking-wider mb-1">
                  Empreinte du contenu (SHA-256)
                </p>
                <p className="text-[11px] font-mono text-[var(--text-secondary)] break-all bg-[var(--bg)] border border-[var(--border)] rounded-lg p-2.5">
                  {detailDoc.doc_hash ?? 'Non disponible (document indexé avant le suivi des empreintes)'}
                </p>
              </div>
            </div>

            <div className="flex justify-end gap-3 mt-6 pt-4 border-t border-[var(--border)]">
              <button
                onClick={() => setDetailDoc(null)}
                className="px-5 py-2.5 text-sm font-medium text-[var(--text-secondary)] rounded-xl hover:bg-[var(--border-light)] transition-colors cursor-pointer"
              >
                Fermer
              </button>
              <button
                onClick={() => {
                  setDeleteSource(detailDoc.source)
                  setDetailDoc(null)
                }}
                className="px-5 py-2.5 text-sm font-semibold text-white bg-red-600 rounded-xl hover:bg-red-700 transition-colors cursor-pointer"
              >
                Supprimer ce document
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
