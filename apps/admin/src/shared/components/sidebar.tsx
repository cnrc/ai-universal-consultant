// ============================================================
// src/shared/components/Sidebar.tsx
// ============================================================

'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { cn } from '@/shared/lib/utils';
import { useSidebar } from '@/providers/sidebar-provider';
import { Icons } from '@/shared/components/ui';
import { X } from 'lucide-react';

const NAV_ITEMS = [
  { id: 'dashboard', label: 'Дашборд', icon: Icons.Grid },
  { id: 'organizations', label: 'Организации', icon: Icons.Building },
  { id: 'agents', label: 'Агенты', icon: Icons.Bot },
  { id: 'llm', label: 'LLM-провайдеры', icon: Icons.Cpu },
  { id: 'prompts', label: 'Промпты', icon: Icons.File },
  { id: 'knowledge', label: 'База знаний', icon: Icons.Db },
  { id: 'pricing', label: 'Прайс-лист', icon: Icons.Tag },
  { id: 'chats', label: 'Чаты', icon: Icons.Message },
  { id: 'settings', label: 'Настройки', icon: Icons.Cpu },
];

export function Sidebar() {
  const pathname = usePathname();
  const { isOpen, close } = useSidebar();

  return (
    <>
      <div
        className={cn(
          'fixed inset-0 bg-black/50 z-40 md:hidden transition-opacity',
          isOpen ? 'opacity-100' : 'opacity-0 pointer-events-none'
        )}
        onClick={close}
      />

      <aside
        className={cn(
          'fixed md:sticky top-0 h-screen bg-background border-r flex flex-col transition-all duration-300 z-50',
          'w-64',
          isOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'
        )}
      >
        <div className="h-14 border-b flex items-center gap-3 px-4 flex-shrink-0">
          <div className="w-8 h-8 rounded-md bg-primary text-primary-foreground flex items-center justify-center font-bold text-sm">
            AI
          </div>
          <span className="font-semibold text-sm">AI Universal Consultant</span>
          <button onClick={close} className="ml-auto md:hidden p-1 rounded-md hover:bg-muted">
            <X className="w-5 h-5" />
          </button>
        </div>

        <nav className="flex-1 px-3 py-4 overflow-y-auto">
          {NAV_ITEMS.map((item) => {
            const isActive = pathname === `/${item.id}` || pathname.startsWith(`/${item.id}/`);
            const Icon = item.icon;

            return (
              <Link
                key={item.id}
                href={`/${item.id}`}
                onClick={close}
                className={cn(
                  'flex items-center gap-3 px-3 py-2.5 rounded-md text-sm font-medium transition-colors',
                  isActive
                    ? 'bg-primary/10 text-primary'
                    : 'text-muted-foreground hover:bg-muted hover:text-foreground'
                )}
              >
                <Icon className="w-5 h-5 flex-shrink-0" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="p-3 border-t">
          <div className="flex items-center gap-3 px-2 py-2">
            <div className="w-8 h-8 rounded-full bg-primary/10 text-primary flex items-center justify-center font-semibold text-sm">
              ДА
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium truncate">Дарья Админова</p>
              <p className="text-xs text-muted-foreground truncate">Администратор</p>
            </div>
          </div>
          <button className="flex items-center gap-2 px-3 py-2 w-full rounded-md text-sm text-muted-foreground hover:bg-muted hover:text-foreground transition-colors">
            <svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
              <polyline points="16 17 21 12 16 7" />
              <line x1="21" y1="12" x2="9" y2="12" />
            </svg>
            <span>Выйти</span>
          </button>
        </div>
      </aside>
    </>
  );
}