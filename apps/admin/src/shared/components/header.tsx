// ============================================================
// src/shared/components/Header.tsx
// ============================================================

'use client';

import { useSidebar } from '@/providers/sidebar-provider';
import { Button, Icons } from '@/shared/components/ui';
import { Menu, ChevronDown } from 'lucide-react';

export function Header() {
  const { open } = useSidebar();

  return (
    <header className="h-14 border-b bg-background flex items-center justify-between px-4 sticky top-0 z-10">
      <div className="flex items-center gap-4">
        <Button variant="ghost" size="icon" className="md:hidden" onClick={open}>
          <Menu className="w-5 h-5" />
        </Button>

        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2 px-3 py-1.5 bg-muted rounded-full border text-sm font-medium">
            <span className="w-2 h-2 rounded-full bg-primary" />
            <span>Все организации</span>
          </div>
          <span className="text-xs text-muted-foreground border px-2 py-0.5 rounded">
            Администратор
          </span>
          <span className="text-xs bg-primary/10 text-primary px-2 py-0.5 rounded">
            Полный доступ
          </span>
        </div>
      </div>

      <div className="flex items-center gap-3">
        <Button variant="outline" size="sm" className="gap-1">
          <Icons.Grid size={14} />
          <span className="hidden sm:inline">Сменить</span>
          <ChevronDown className="w-3 h-3" />
        </Button>

        <Button variant="ghost" size="icon" title="Настройки">
          <Icons.Cpu size={16} />
        </Button>

        <div className="w-8 h-8 rounded-full bg-primary text-primary-foreground flex items-center justify-center font-semibold text-sm">
          ДА
        </div>
      </div>
    </header>
  );
}