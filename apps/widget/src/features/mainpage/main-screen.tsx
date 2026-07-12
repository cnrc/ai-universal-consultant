'use client'

import { useState, useEffect } from 'react'
import { useQueryClient } from '@tanstack/react-query' 
import { useChatInit, useSendMessage, Message, ChatInitData } from '@/api/chat'
import { Button } from '@/shared/components/ui/button'
import { ChatMessages } from './components/chat-messages'
import { ChatInput } from './components/chat-input'

interface MainScreenProps {
  apiKey: string;
}

export function MainScreen({ apiKey }: MainScreenProps) {
  const [isMounted, setIsMounted] = useState(false)
  const [isChatStarted, setIsChatStarted] = useState(false)
  const [isDialogEscalated, setIsDialogEscalated] = useState(false)
  const queryClient = useQueryClient()
  
  useEffect(() => {
    setIsMounted(true)
  }, [])

  const { data: chatData, isLoading: isInitLoading, error: initError, refetch: retryInit } = useChatInit(apiKey)
  const { mutate: sendMessage, isPending: isSendLoading, error: sendError } = useSendMessage(chatData?.dialog_id, apiKey)

  useEffect(() => {
    if (chatData && 'status' in chatData && chatData.status === 'escalated') {
      setIsDialogEscalated(true)
    }
  }, [chatData])
  const handleSendMessage = (text: string) => {
    sendMessage(text, {
      onSuccess: (botMessage: Message) => {
        const content = botMessage?.content || ''
        if (content.includes("Переключаю вас на специалиста") || content.includes("подождите")) {
          setIsDialogEscalated(true)
          
          if (typeof window !== 'undefined') {
            const visitorId = localStorage.getItem('widget_visitor_id') || ''
            queryClient.setQueryData(['chat-init', visitorId, apiKey], (oldData: ChatInitData | undefined) => {
              if (!oldData) return oldData
              return { ...oldData, status: 'escalated' }
            })
          }
        }
      }
    })
  }

  if (!isMounted) {
    return (
      <main className="flex-1 p-4 flex items-center justify-center">
        <div className="animate-pulse text-xs text-muted-foreground">Инициализация...</div>
      </main>
    )
  }

  if (initError) {
    return (
      <main className="flex-1 p-4 flex items-center justify-center">
        <div className="bg-destructive/10 border border-destructive/20 rounded-xl p-4 max-w-sm w-full text-center space-y-3">
          <h3 className="font-semibold text-destructive text-sm">Ошибка авторизации</h3>
          <p className="text-xs text-destructive/80 leading-relaxed">{initError.message}</p>
          <Button onClick={() => retryInit()} className="w-full text-xs">Повторить попытку</Button>
        </div>
      </main>
    )
  }

  if (isInitLoading) {
    return (
      <main className="flex-1 p-4 flex items-center justify-center">
        <div className="space-y-2 text-center">
          <div className="animate-spin rounded-full h-5 w-5 border-b-2 border-primary mx-auto"></div>
          <p className="text-xs text-muted-foreground animate-pulse">Загрузка диалога...</p>
        </div>
      </main>
    )
  }

  if (!isChatStarted) {
    return (
      <main className="flex-1 p-4 min-h-100 flex items-center justify-center text-center">
        <div className="space-y-4 w-full max-w-xs">
          <p className="text-muted-foreground text-sm">Добро пожаловать! Чем я могу вам помочь?</p>
          <Button onClick={() => setIsChatStarted(true)} className="w-full">Начать чат</Button>
        </div>
      </main>
    )
  }

  return (
    <div className="flex flex-col flex-1 h-full w-full bg-background overflow-hidden">
      <ChatMessages 
        history={chatData?.history || []} 
        isSendLoading={isSendLoading} 
        sendError={sendError} 
      />
      {isDialogEscalated ? (
        <div className="p-4 border-t bg-amber-50/50 dark:bg-amber-950/10 text-center space-y-1 animate-fade-in">
          <p className="text-xs font-medium text-amber-700 dark:text-amber-400">
            ИИ-ассистент передал диалог оператору
          </p>
          <p className="text-[11px] text-muted-foreground animate-pulse">
            Менеджер поддержки скоро подключится к чату...
          </p>
        </div>
      ) : (
        <div className="p-4 border-t bg-background">
          <ChatInput 
            onSend={handleSendMessage} 
            disabled={isSendLoading} 
          />
        </div>
      )}
    </div>
  )
}
