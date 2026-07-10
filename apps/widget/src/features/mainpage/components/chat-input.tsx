'use client'

import { useState, useRef, useEffect } from 'react'
import { Button } from '@/shared/components/ui/button' // Ваша shared-кнопка

interface ChatInputProps {
  onSend: (text: string) => void
  disabled: boolean
}

export function ChatInput({ onSend, disabled }: ChatInputProps) {
  const [text, setText] = useState('')
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    const textarea = textareaRef.current
    if (!textarea) return

    textarea.style.height = 'auto'
    textarea.style.height = `${Math.min(textarea.scrollHeight, 120)}px`
  }, [text])

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!text.trim() || disabled) return
    onSend(text.trim())
    setText('')
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSubmit(e)
    }
  }

  return (
    <form onSubmit={handleSubmit} className="p-3 border-t bg-background flex items-end gap-2">
      {}
      <textarea
        ref={textareaRef}
        rows={1}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder="Введите сообщение..."
        disabled={disabled}
        className="flex-1 min-h-10 max-h-30 p-2 text-sm border rounded-xl resize-none bg-zinc-50 dark:bg-zinc-900/50 focus:outline-none focus:ring-1 focus:ring-primary scrollbar-none"
        style={{ height: '40px' }}
      />
      <Button 
        type="submit" 
        disabled={!text.trim() || disabled} 
        className="h-10 px-4 rounded-xl text-xs font-medium"
      >
        Отправить
      </Button>
    </form>
  )
}

