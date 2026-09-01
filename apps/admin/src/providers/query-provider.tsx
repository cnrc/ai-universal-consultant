'use client'

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'

export default function QueryProvider({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            // Раньше рефетчилось при каждом возврате фокуса на вкладку —
            // это одна из причин "зависаний" при переключении между
            // вкладками браузера (переоткрытие всех запросов страницы).
            refetchOnWindowFocus: false,
            // Данные считаются свежими 30с — повторное открытие той же
            // страницы в течение этого времени не бьёт в сеть заново.
            // Явно короче любых данных, которые должны быть "живыми"
            // (см. refetchInterval в useKnowledge для статусов документов).
            staleTime: 30_000,
            // Кэш хранится дольше staleTime, чтобы навигация между
            // страницами не показывала пустое состояние при возврате.
            gcTime: 5 * 60_000,
            // Один повтор при сетевой ошибке — не 3 (дефолт), чтобы не
            // размазывать время до видимой ошибки на количество ретраев.
            retry: 1,
          },
          mutations: {
            // Мутации (создание/удаление/импорт) не ретраим автоматически —
            // повтор должен быть явным действием пользователя.
            retry: 0,
          },
        },
      })
  )

  return (
    <QueryClientProvider client={queryClient}>
      {children}
    </QueryClientProvider>
  )
}
