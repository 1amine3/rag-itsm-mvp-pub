'use client'

import { useState, useCallback, useEffect } from 'react'
import type { Message, Conversation } from '@/types'
import {
  sendMessage as sendMessageApi,
  submitFeedback,
  listConversations,
  getConversation,
  deleteConversation as deleteConversationApi,
  renameConversation as renameConversationApi,
} from '@/lib/api'

function uid(): string {
  return Math.random().toString(36).slice(2, 10)
}

const WELCOME_MESSAGE: Message = {
  id: 'welcome',
  role: 'assistant',
  content: 'Bonjour, comment puis-je vous aider avec le support ITSM ?',
  isGreeting: true,
  timestamp: Date.now(),
}

function freshWelcome(): Message {
  return { ...WELCOME_MESSAGE, id: uid(), timestamp: Date.now() }
}

export function useChat() {
  const [messages, setMessages] = useState<Message[]>([freshWelcome()])
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [currentId, setCurrentId] = useState<number | null>(null)
  const [isLoading, setIsLoading] = useState(false)

  // ── Charger la liste des conversations au montage ────────────────────
  const refreshConversations = useCallback(async () => {
    try {
      setConversations(await listConversations())
    } catch (err) {
      console.error('[CONV] list failed:', err)
    }
  }, [])

  useEffect(() => {
    refreshConversations()
  }, [refreshConversations])

  // ── Nouvelle conversation (vide ; créée côté backend au 1er message) ──
  const newConversation = useCallback(() => {
    setCurrentId(null)
    setMessages([freshWelcome()])
  }, [])

  // ── Sélectionner une conversation existante → charger ses messages ───
  const selectConversation = useCallback(async (id: number) => {
    if (id === currentId) return
    setIsLoading(true)
    try {
      const detail = await getConversation(id)
      const loaded: Message[] = detail.messages.map((m) => ({
        id: uid(),
        responseId: m.response_id ?? undefined,
        role: m.role,
        content: m.content,
        sources: m.sources,
        timestamp: m.created_at ? Date.parse(m.created_at) : Date.now(),
      }))
      setMessages(loaded.length ? loaded : [freshWelcome()])
      setCurrentId(id)
    } catch (err) {
      console.error('[CONV] load failed:', err)
    } finally {
      setIsLoading(false)
    }
  }, [currentId])

  // ── Envoyer un message ───────────────────────────────────────────────
  const sendMessage = useCallback(
    async (text: string) => {
      const trimmed = text.trim()
      if (!trimmed || isLoading) return

      const userMsg: Message = {
        id: uid(),
        role: 'user',
        content: trimmed,
        timestamp: Date.now(),
      }
      // Retire le message de bienvenue dès le 1er vrai échange
      setMessages((prev) => [...prev.filter((m) => !m.isGreeting), userMsg])
      setIsLoading(true)

      try {
        const res = await sendMessageApi(trimmed, currentId)

        // Conversation créée à la volée → on adopte son id
        if (currentId === null) setCurrentId(res.conversation_id)

        const assistantMsg: Message = {
          id: uid(),
          responseId: res.response_id,
          role: 'assistant',
          content: res.answer,
          sources: res.sources,
          timestamp: Date.now(),
        }
        setMessages((prev) => [...prev, assistantMsg])

        // Rafraîchit la liste (nouvelle conv, titre auto, ré-ordonnancement)
        refreshConversations()
      } catch (err) {
        const errorMsg: Message = {
          id: uid(),
          role: 'assistant',
          content:
            'Désolé, une erreur est survenue lors de la communication avec le serveur. Veuillez vérifier que le backend est en ligne.',
          timestamp: Date.now(),
        }
        setMessages((prev) => [...prev, errorMsg])
        console.error('Chat error:', err)
      } finally {
        setIsLoading(false)
      }
    },
    [currentId, isLoading, refreshConversations]
  )

  // ── Feedback 👍/👎 (patch optimiste + rollback) ──────────────────────
  const rateMessage = useCallback(
    async (messageId: string, rating: 1 | -1, comment?: string) => {
      const target = messages.find((m) => m.id === messageId)
      if (!target?.responseId) {
        console.warn('[FEEDBACK] No responseId on this message — skipping')
        return
      }
      setMessages((prev) =>
        prev.map((m) =>
          m.id === messageId ? { ...m, rating, comment, feedbackPending: true } : m
        )
      )
      try {
        await submitFeedback(target.responseId, rating, comment)
        setMessages((prev) =>
          prev.map((m) => (m.id === messageId ? { ...m, feedbackPending: false } : m))
        )
      } catch (err) {
        console.error('[FEEDBACK] submit failed:', err)
        setMessages((prev) =>
          prev.map((m) =>
            m.id === messageId
              ? { ...m, rating: null, comment: undefined, feedbackPending: false }
              : m
          )
        )
      }
    },
    [messages]
  )

  // ── Supprimer une conversation ───────────────────────────────────────
  const deleteConversation = useCallback(
    async (id: number) => {
      try {
        await deleteConversationApi(id)
        setConversations((prev) => prev.filter((c) => c.id !== id))
        if (id === currentId) newConversation()
      } catch (err) {
        console.error('[CONV] delete failed:', err)
      }
    },
    [currentId, newConversation]
  )

  // ── Renommer une conversation (optimiste) ────────────────────────────
  const renameConversation = useCallback(async (id: number, title: string) => {
    setConversations((prev) =>
      prev.map((c) => (c.id === id ? { ...c, title } : c))
    )
    try {
      await renameConversationApi(id, title)
    } catch (err) {
      console.error('[CONV] rename failed:', err)
      refreshConversations()
    }
  }, [refreshConversations])

  return {
    messages,
    conversations,
    currentId,
    isLoading,
    sendMessage,
    rateMessage,
    newConversation,
    selectConversation,
    deleteConversation,
    renameConversation,
  }
}
