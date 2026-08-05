'use client';

import Link from 'next/link';
import { Card, CardContent } from '@/shared/components/ui';
import { Icon, type IconName } from '@/shared/components/ui/Icons';

interface QuickLink {
  label: string;
  icon: IconName;
  href: string;
  sub?: string;
}

const LINKS: QuickLink[] = [
  { label: 'Агенты', icon: 'Bot', href: '/agents', sub: 'Управление ИИ-консультантами' },
  { label: 'Промпты', icon: 'FileText', href: '/prompts', sub: 'Системные промпты для агентов' },
  { label: 'База знаний', icon: 'Database', href: '/knowledge', sub: 'Документы для RAG-поиска' },
  { label: 'Прайс-лист', icon: 'Tag', href: '/pricing', sub: 'Товары, услуги и цены' },
];

export function QuickLinks() {
  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
      {LINKS.map((link) => (
        <Link key={link.label} href={link.href}>
          <Card className="hover:border-primary hover:shadow-md transition-all cursor-pointer h-full">
            <CardContent className="pt-6">
              <div className="flex justify-between items-start">
                <Icon name={link.icon} size={20} className="text-primary" />
              </div>
              <div className="text-sm font-semibold mt-2">{link.label}</div>
              <div className="text-xs text-muted-foreground mt-0.5">{link.sub}</div>
            </CardContent>
          </Card>
        </Link>
      ))}
    </div>
  );
}