import Link from 'next/link';
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui';
import { Bot, FileText, Database, Tag } from 'lucide-react';

const LINKS = [
  { label: 'Агенты', desc: 'Управление ИИ-консультантами', icon: Bot, href: '/agents' },
  { label: 'Промпты', desc: 'Системные промпты для агентов', icon: FileText, href: '/prompts' },
  { label: 'База знаний', desc: 'Документы для RAG-поиска', icon: Database, href: '/knowledge' },
  { label: 'Прайс-лист', desc: 'Товары, услуги и цены', icon: Tag, href: '/pricing' },
];

export function QuickLinks() {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
          Быстрые ссылки
        </CardTitle>
      </CardHeader>
      <CardContent className="grid grid-cols-2 gap-2">
        {LINKS.map((link) => (
          <Link
            key={link.label}
            href={link.href}
            className="flex flex-col items-center justify-center p-3 rounded-lg border hover:border-primary hover:bg-primary/5 transition-colors text-center"
          >
            <link.icon className="w-5 h-5 text-primary mb-1" />
            <span className="text-sm font-medium">{link.label}</span>
            <span className="text-xs text-muted-foreground">{link.desc}</span>
          </Link>
        ))}
      </CardContent>
    </Card>
  );
}