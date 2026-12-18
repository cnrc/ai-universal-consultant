// src/features/dashboard/components/QuickActions.tsx
'use client';

import { memo } from 'react';
import Link from 'next/link';
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui';
import { Icon, type IconName } from '@/shared/components/ui/Icons';

interface QuickAction {
  label: string;
  desc: string;
  icon: IconName;
  href: string;
}

interface QuickActionsProps {
  items: QuickAction[];
}

function QuickActionsComponent({ items }: QuickActionsProps) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
          Быстрые действия
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-2">
        {items.map((action) => (
          <Link
            key={action.label}
            href={action.href}
            className="flex items-center gap-3 p-3 rounded-lg border hover:border-primary transition-colors"
          >
            <div className="w-9 h-9 rounded-md bg-primary/10 text-primary flex items-center justify-center shrink-0">
              <Icon name={action.icon} size={18} />
            </div>
            <div className="text-left">
              <div className="font-medium text-sm">{action.label}</div>
              <div className="text-xs text-muted-foreground">{action.desc}</div>
            </div>
          </Link>
        ))}
      </CardContent>
    </Card>
  );
}

export const QuickActions = memo(QuickActionsComponent);