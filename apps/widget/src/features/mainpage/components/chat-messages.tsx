'use client'

import { useEffect, useRef } from 'react'
import { Message } from '@/api/chat'

interface ChatMessagesProps {
  history: Message[]
  isSendLoading: boolean
  sendError: Error | null
}

export function ChatMessages({ history, isSendLoading, sendError }: ChatMessagesProps) {
  const messagesEndRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [history, isSendLoading])

  return (
    <div 
      className="flex-1 p-4 overflow-y-auto space-y-4 flex flex-col bg-slate-50/30 dark:bg-zinc-950/10 custom-scrollbar-container"
    >
      {}
      <style>{`
        .custom-scrollbar-container::-webkit-scrollbar {
          width: 5px; /* Очень тонкий, всего 5 пикселей */
        }
        .custom-scrollbar-container::-webkit-scrollbar-track {
          background: transparent; 
        }
        .custom-scrollbar-container::-webkit-scrollbar-thumb {
          background-color: rgba(156, 163, 175, 0.5); /* Полупрозрачный серый цвет (Тailwind gray-400) */
          border-radius: 9999px; /* Идеально круглые края */
        }
        .custom-scrollbar-container::-webkit-scrollbar-thumb:hover {
          background-color: rgba(156, 163, 175, 0.8);
        }
        .custom-scrollbar-container {
          scrollbar-width: thin;
          scrollbar-color: rgba(156, 163, 175, 0.5) transparent;
        }
      `}</style>

      {history.length === 0 && (
        <p className="text-center text-muted-foreground text-xs m-auto">
          История пуста. Напишите первое сообщение ассистенту.
        </p>
      )}
      
      {history.map((msg) => (
        <div key={msg.id} className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
          <div className={`max-w-[85%] p-3 rounded-2xl text-sm shadow-sm ${
            msg.role === 'user' 
              ? 'bg-primary text-primary-foreground rounded-br-none' 
              : 'bg-muted text-foreground rounded-bl-none border'
          } wrap-break-word whitespace-pre-wrap`}>
            {msg.content}
          </div>
        </div>
      ))}

      {isSendLoading && (
        <div className="flex justify-start">
          <div className="bg-muted border text-muted-foreground px-3 py-2 rounded-2xl text-xs animate-pulse rounded-bl-none">
            Агент печатает...
          </div>
        </div>
      )}

      {sendError && (
        <p className="text-xs text-destructive text-center p-1 bg-destructive/10 rounded">
          Ошибка при отправке. Попробуйте еще раз.
        </p>
      )}
      
      <div ref={messagesEndRef} />
    </div>
  )
}