'use client'

import { useState } from 'react'
import { useChatInit, useSendMessage } from '@/api/chat'
import { Button } from '@/shared/components/ui/button'
import { ChatMessages } from './components/chat-messages'
import { ChatInput } from './components/chat-input'

interface MainScreenProps {
  apiKey: string;
}

export function MainScreen({ apiKey }: MainScreenProps) {
  const [isChatStarted, setIsChatStarted] = useState(false)

  const { data: chatData, isLoading: isInitLoading, error: initError, refetch: retryInit } = useChatInit(apiKey)
  const { mutate: sendMessage, isPending: isSendLoading, error: sendError } = useSendMessage(chatData?.dialog_id, apiKey)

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
      <main className="flex-1 p-4 min-h-[400px] flex items-center justify-center text-center">
        <div className="space-y-4 w-full max-w-xs">
          <p className="text-muted-foreground text-sm">Добро пожаловать! Чем я могу вам помочь?</p>
          <Button onClick={() => setIsChatStarted(true)} className="w-full">Начать чат</Button>
        </div>
      </main>
    )
  }

  return (
    <div className="flex flex-col flex-1 h-full bg-background overflow-hidden">
      <ChatMessages 
        history={chatData?.history || []} 
        isSendLoading={isSendLoading} 
        sendError={sendError} 
      />
      <ChatInput 
        onSend={sendMessage} 
        disabled={isSendLoading} 
      />
    </div>
  )
}
