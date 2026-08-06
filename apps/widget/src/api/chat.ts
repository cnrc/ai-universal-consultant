import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { z } from 'zod'

export const MessageSchema = z.object({
  id: z.string().uuid(),
  role: z.enum(['user', 'assistant', 'system']),
  content: z.string(),
  created_at: z.string().optional(),
})

export const ChatInitSchema = z.object({
  dialog_id: z.string().uuid(),
  status: z.enum(['active', 'escalated', 'closed']),
  history: z.array(MessageSchema),
})

export type Message = z.infer<typeof MessageSchema>
export type ChatInitData = z.infer<typeof ChatInitSchema>

const DEFAULT_API_URL = process.env.NEXT_PUBLIC_API_URL || '/api/v1'

const getBaseUrl = (): string => {
  if (typeof window === 'undefined') return DEFAULT_API_URL

  const scriptTag = document.currentScript || document.querySelector('script[data-api-url]')
  const productionApiUrl = scriptTag?.getAttribute('data-api-url')

  if (productionApiUrl) {
    return productionApiUrl
  }

  return DEFAULT_API_URL
}

const BASE_URL = getBaseUrl()

export function getOrCreateVisitorId(): string {
  if (typeof window === 'undefined') return ''
  let id = localStorage.getItem('widget_visitor_id')
  if (!id) {
    id = crypto.randomUUID()
    localStorage.setItem('widget_visitor_id', id)
  }
  return id
}

async function fetchWithAuth(endpoint: string, apiKey: string, options: RequestInit = {}) {
  const headers = {
    'Content-Type': 'application/json',
    'X-Widget-API-Key': apiKey, 
    ...options.headers,
  }

  const response = await fetch(`${BASE_URL}${endpoint}`, { ...options, headers })

  if (response.status === 401 || response.status === 403) {
    throw new Error('Невалидный API ключ или домен не добавлен в белый список.')
  }
  if (!response.ok) {
    throw new Error('Произошла ошибка при соединении с сервером.')
  }

  return response.json()
}

export function useChatInit(apiKey: string) {
  const visitorId = getOrCreateVisitorId()

  return useQuery({
    queryKey: ['chat-init', visitorId, apiKey],
    queryFn: async () => {
      const data = await fetchWithAuth('/widget/chat/init', apiKey, {
        method: 'POST',
        body: JSON.stringify({ 
          visitor_id: visitorId,
          platform: 'web_widget'
        }),
      })
      return ChatInitSchema.parse(data)
    },
    enabled: !!visitorId && !!apiKey, 
    staleTime: Infinity,  
  })
}

export function useSendMessage(dialogId: string | undefined, apiKey: string) {
  const queryClient = useQueryClient()
  const visitorId = getOrCreateVisitorId()

  return useMutation({
    mutationFn: async (text: string) => {
      if (!dialogId) throw new Error('Диалог не инициализирован')
      if (!apiKey) throw new Error('Отсутствует API-ключ')
      
      const data = await fetchWithAuth('/widget/chat/message', apiKey, {
        method: 'POST',
        body: JSON.stringify({
          dialog_id: dialogId,
          visitor_id: visitorId,
          content: text,
        }),
      })
      return MessageSchema.parse(data) 
    },

    onMutate: async (newText: string) => {
      const queryKey = ['chat-init', visitorId, apiKey]
      await queryClient.cancelQueries({ queryKey })
      const previousChatData = queryClient.getQueryData<ChatInitData>(queryKey)
      queryClient.setQueryData<ChatInitData>(queryKey, (oldData) => {
        if (!oldData) return oldData
        return {
          ...oldData,
          history: [
            ...oldData.history,
            { 
              id: crypto.randomUUID(), 
              role: 'user', 
              content: newText 
            }
          ]
        }
      })

      return { previousChatData }
    },

    onSuccess: (botMessage) => {
      queryClient.setQueryData<ChatInitData>(['chat-init', visitorId, apiKey], (oldData) => {
        if (!oldData) return oldData
        return {
          ...oldData,
          history: [...oldData.history, botMessage] 
        }
      })
    },

    onError: (_err, _newText, context) => {
      if (context?.previousChatData) {
        queryClient.setQueryData(['chat-init', visitorId, apiKey], context.previousChatData)
      }
    }
  })
}
