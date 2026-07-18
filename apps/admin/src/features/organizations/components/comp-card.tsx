'use client'

import React from 'react'

// Строгая типизация пропсов на основе структуры ALL_ORGANIZATIONS
interface CompCardProps {
  id: string
  name: string
  desc: string
  status: 'active' | 'archived'
  created: string
  isAdmin: boolean
  onEdit: (id: string) => void
}

export function CompCard({ id, name, desc, status, created, isAdmin, onEdit }: CompCardProps) {
  // Хелпер для обрезки длинного ID (shortId из прототипа)
  const shortId = (orgId: string) => {
    return orgId ? `${orgId.slice(0, 8)}…${orgId.slice(-4)}` : '…'
  }

  const handleCopyId = (e: React.MouseEvent, text: string) => {
    e.stopPropagation() // Чтобы не триггерить клик по карточке
    navigator.clipboard.writeText(text)
    alert(`Скопировано: ${text}`)
  }

  return (
    <div className="bg-background border border-border rounded-xl p-5 shadow-sm hover:border-[#0F6E6E] dark:hover:border-[#37B7B4] transition-all flex flex-col justify-between group h-full">
      <div className="space-y-3">
        {/* Шапка карточки: Имя и статус */}
        <div className="flex justify-between items-start gap-3">
          <h3 className="font-semibold text-base text-foreground group-hover:text-[#0F6E6E] dark:group-hover:text-[#37B7B4] transition-colors line-clamp-1">
            {name}
          </h3>
          <span className={`inline-flex items-center gap-1.5 h-5 px-2.5 rounded-full text-[11px] font-semibold tracking-wide whitespace-nowrap ${
            status === 'active' 
              ? 'bg-[#EAF7F1] text-[#1A7F5A] dark:bg-[#0F2A20] dark:text-[#33FCBB]' 
              : 'bg-neutral-100 text-neutral-500 dark:bg-neutral-900 dark:text-neutral-400'
          }`}>
            <span className={`w-1.5 h-1.5 rounded-full ${status === 'active' ? 'bg-[#1A7F5A]' : 'bg-neutral-400'}`} />
            {status === 'active' ? 'Активна' : 'Архив'}
          </span>
        </div>

        {/* Описание компании */}
        <p className="text-xs text-muted-foreground line-clamp-2 h-8 leading-relaxed">
          {desc}
        </p>

        {/* Копирование ID (copyid из прототипа) */}
        <div className="inline-flex items-center gap-2 font-mono text-[11px] bg-secondary border border-border px-2 py-0.5 rounded-md text-muted-foreground">
          <span>ID: {shortId(id)}</span>
          <button 
            onClick={(e) => handleCopyId(e, id)}
            className="hover:text-[#0F6E6E] dark:hover:text-[#37B7B4] transition-colors"
            title="Скопировать полный ID"
          >
            📋
          </button>
        </div>
      </div>

      {/* Подвал карточки: Дата создания и кнопка управления */}
      <div className="flex justify-between items-center pt-4 mt-4 border-t border-border/60 text-[11px] text-muted-foreground font-mono">
        <span>Создана: {created}</span>
        
        {isAdmin ? (
          <button 
            onClick={() => onEdit(id)}
            className="text-xs font-sans font-medium px-2.5 py-1 bg-secondary border border-border rounded-md hover:bg-neutral-100 dark:hover:bg-neutral-800 text-foreground transition-colors"
          >
            ✏️ Изменить
          </button>
        ) : (
          <span className="font-sans text-[10px] text-neutral-400 tracking-tight">🔒 Только чтение</span>
        )}
      </div>
    </div>
  )
}
