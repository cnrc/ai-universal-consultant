import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { z } from 'zod'

// 1. Zod-схемы для строгой валидации ответов от backend API
export const MessageSchema = z.object({
  id: z.string().uuid(),
  role: z.enum(['user', 'assistant', 'system']),
  content: z.string(),
  created_at: z.string().optional(),
})

export const ChatInitSchema = z.object({
  dialog_id: z.string().uuid(),
  history: z.array(MessageSchema),
})

export type Message = z.infer<typeof MessageSchema>

// Базовый URL берется динамически из .env
const BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1"

// 2. Вспомогательная функция для работы с localStorage (Visitor ID)
export function getOrCreateVisitorId(): string {
  if (typeof window === 'undefined') return ''
  let id = localStorage.getItem('widget_visitor_id')
  if (!id) {
    id = crypto.randomUUID()
    localStorage.setItem('widget_visitor_id', id)
  }
  return id
}

// 3. Базовый fetcher (теперь принимает apiKey аргументом)
async function fetchWithAuth(endpoint: string, apiKey: string, options: RequestInit = {}) {
  const headers = {
    'Content-Type': 'application/json',
    'X-Widget-API-Key': apiKey, // Динамически передаем API Key в заголовках
    ...options.headers,
  }

  const response = await fetch(`${BASE_URL}${endpoint}`, { ...options, headers })

  if (response.status === 401 || response.status === 403) {
    // Бэкенд выкинет 401/403, если не совпал хэш ключа или домен не в белом списке
    throw new Error('Невалидный API ключ или домен не добавлен в белый список.')
  }
  if (!response.ok) {
    throw new Error('Произошла ошибка при соединении с сервером.')
  }

  return response.json()
}

// 4. TanStack Query Хуки
export function useChatInit(apiKey: string) {
  const visitorId = getOrCreateVisitorId()

  return useQuery({
    // Добавляем apiKey в queryKey, чтобы при смене ключа кэш сбрасывался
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
    enabled: !!visitorId && !!apiKey, // Запрос пойдет только когда есть и visitorId, и apiKey
    staleTime: Infinity,  // Инициализируем сессию один раз за сессию приложения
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
      return MessageSchema.parse(data) // Возвращает сохраненный ответ агента
    },
    // Декларативно обновляем кэш сообщений при успешном ответе бэкенда
    onSuccess: (botMessage) => {
      queryClient.setQueryData(['chat-init', visitorId, apiKey], (oldData: any) => {
        if (!oldData) return oldData
        return {
          ...oldData,
          history: [...oldData.history, botMessage]
        }
      })
    }
  })
}
