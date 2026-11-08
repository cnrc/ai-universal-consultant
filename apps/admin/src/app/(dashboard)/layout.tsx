'use client';

import { useEffect } from 'react';
import { useRouter, usePathname } from 'next/navigation';
import { Header } from '@/shared/components/Header';
import { Sidebar } from '@/shared/components/Sidebar';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useToast } from '@/shared/hooks/use-toast';
import { Icon } from '@/shared/components/ui/Icons';
import { CAPABILITIES, type Capability } from '@/shared/lib/capabilities';
import { BackgroundTasksProvider } from '@/features/tasks/providers/BackgroundTasksProvider';

const PUBLIC_FOR_ADMIN = ['/organizations', '/analytics', '/settings'];

// Разделы, доступность которых определяется capability пользователя —
// то же соответствие, что используется в Sidebar для скрытия пунктов
// меню. Это ТОЛЬКО UX (аккуратный редирект вместо экрана с ошибкой
// API при прямом переходе по URL) — реальная защита всегда на backend.
// Порядок важен: более специфичные пути проверяются раньше общих.
const PATH_CAPABILITY: [string, Capability][] = [
  ['/settings/widget', CAPABILITIES.INTEGRATIONS_MANAGE],
  ['/agents', CAPABILITIES.AGENTS_READ],
  ['/llm', CAPABILITIES.INTEGRATIONS_MANAGE],
  ['/prompts', CAPABILITIES.PROMPTS_READ],
  ['/knowledge', CAPABILITIES.KNOWLEDGE_READ],
  ['/pricing', CAPABILITIES.PRICING_READ],
  ['/chats', CAPABILITIES.CHATS_READ],
  ['/escalations', CAPABILITIES.CHATS_READ],
  ['/analytics', CAPABILITIES.ANALYTICS_READ],
];

function getRequiredCapability(pathname: string): Capability | null {
  const match = PATH_CAPABILITY.find(
    ([path]) => pathname === path || pathname.startsWith(`${path}/`)
  );
  return match ? match[1] : null;
}

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const { user, isAuthenticated, isLoading, isAdmin, hasCapability, getCustomerId } = useAuth();
  const { error: toastError } = useToast();

  useEffect(() => {
    if (isLoading) return;

    if (!isAuthenticated) {
      router.push('/login');
      return;
    }

    if (!isAdmin) {
      if (pathname === '/organizations') {
        router.push('/dashboard');
        return;
      }

      const requiredCapability = getRequiredCapability(pathname);
      if (requiredCapability && !hasCapability(requiredCapability)) {
        toastError('Недостаточно прав для доступа к этому разделу');
        router.push('/dashboard');
        return;
      }

      const customerId = getCustomerId();
      if (customerId) {
        localStorage.setItem('tenant_id', customerId);
      }
      return;
    }

    if (isAdmin) {
      const currentOrgId = typeof window !== 'undefined' 
        ? localStorage.getItem('currentOrgId') 
        : null;

      if (pathname === '/organizations') {
        return;
      }

      if (PUBLIC_FOR_ADMIN.includes(pathname)) {
        return;
      }

      if (!currentOrgId) {
        router.push('/organizations');
        return;
      }
    }
  }, [isLoading, isAuthenticated, user, isAdmin, hasCapability, pathname, router, getCustomerId, toastError]);

  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <div className="flex items-center gap-2">
          <Icon name="Loader2" className="h-5 w-5 animate-spin text-primary" />
          <span>Загрузка...</span>
        </div>
      </div>
    );
  }

  if (!isAuthenticated || !user) {
    return null;
  }

  // Провайдер в layout, а не на странице: опрос и слежение за задачами
  // не прерываются при переходе между разделами.
  return (
    <BackgroundTasksProvider>
    <div className="flex min-h-screen">
      <Sidebar />
      <div className="flex-1 flex flex-col min-w-0">
        <Header />
        <main className="flex-1 p-6 bg-muted">
          <div className="max-w-7xl mx-auto">{children}</div>
        </main>
      </div>
    </div>
    </BackgroundTasksProvider>
  );
}