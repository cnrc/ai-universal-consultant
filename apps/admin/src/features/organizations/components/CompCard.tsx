'use client';

import React from 'react';
import { Icon } from '@/shared/components/ui/Icons';
import { useToast } from '@/shared/hooks/use-toast';

interface CompCardProps {
  id: string;
  name: string;
  desc: string;
  status: 'active' | 'archived';
  created: string;
  isAdmin: boolean;
  onEdit: (id: string) => void;
}

export function CompCard({ id, name, desc, status, created, isAdmin, onEdit }: CompCardProps) {
  const { success } = useToast();

  const shortId = (orgId: string) => {
    return orgId ? `${orgId.slice(0, 8)}…${orgId.slice(-4)}` : '…';
  };

  const handleCopyId = (e: React.MouseEvent, text: string) => {
    e.stopPropagation();
    navigator.clipboard.writeText(text);
    success('ID организации скопирован');
  };

  return (
    <div className="bg-background border border-border rounded-xl p-5 shadow-sm hover:border-primary transition-all flex flex-col justify-between group h-full">
      <div className="space-y-3">
        <div className="flex justify-between items-start gap-3">
          <h3 className="font-semibold text-base text-foreground group-hover:text-primary transition-colors line-clamp-1">
            {name}
          </h3>
          <span
            className={`inline-flex items-center gap-1.5 h-5 px-2.5 rounded-full text-[11px] font-semibold tracking-wide whitespace-nowrap ${
              status === 'active'
                ? 'bg-success/10 text-success'
                : 'bg-muted text-muted-foreground'
            }`}
          >
            <span
              className={`w-1.5 h-1.5 rounded-full ${
                status === 'active' ? 'bg-success' : 'bg-muted-foreground'
              }`}
            />
            {status === 'active' ? 'Активна' : 'Архив'}
          </span>
        </div>

        <p className="text-xs text-muted-foreground line-clamp-2 h-8 leading-relaxed">{desc}</p>

        <div className="inline-flex items-center gap-2 font-mono text-[11px] bg-secondary border border-border px-2 py-0.5 rounded-md text-muted-foreground">
          <span>ID: {shortId(id)}</span>
          <button
            onClick={(e) => handleCopyId(e, id)}
            className="hover:text-primary transition-colors"
            title="Скопировать полный ID"
          >
            <Icon name="Copy" size={12} />
          </button>
        </div>
      </div>

      <div className="flex justify-between items-center pt-4 mt-4 border-t border-border/60 text-[11px] text-muted-foreground font-mono">
        <span>Создана: {created}</span>

        {isAdmin ? (
          <button
            onClick={() => onEdit(id)}
            className="text-xs font-sans font-medium px-2.5 py-1 bg-secondary border border-border rounded-md hover:bg-muted text-foreground transition-colors"
          >
            <Icon name="Edit" size={12} className="inline mr-1" />
            Изменить
          </button>
        ) : (
          <span className="font-sans text-[10px] text-muted-foreground/70 tracking-tight">
            🔒 Только чтение
          </span>
        )}
      </div>
    </div>
  );
}