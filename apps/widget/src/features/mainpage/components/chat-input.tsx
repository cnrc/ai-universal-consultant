'use client'

import { useState } from 'react'
import { Button } from '@/shared/components/ui/button'

interface ChatInputProps {
  onSend: (text: string) => void
  disabled: boolean
}

export function ChatInput({ onSend, disabled }: ChatInputProps) {
  const [inputValue, setInputValue] = useState('')

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!inputValue.trim() || disabled) return
    onSend(inputValue.trim())
    setInputValue('')
  }

  return (
    <form onSubmit={handleSubmit} className="p-3 border-t flex gap-2 bg-card">
      <input
        type="text"
        value={inputValue}
        onChange={(e) => setInputValue(e.target.value)}
        placeholder="Напишите сообщение..."
        disabled={disabled}
        className="flex-1 px-3 py-2 text-sm bg-muted/20 border border-border rounded-md focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-50"
        autoFocus
      />
      <Button type="submit" disabled={disabled || !inputValue.trim()}>
        Отправить
      </Button>
    </form>
  )
}
