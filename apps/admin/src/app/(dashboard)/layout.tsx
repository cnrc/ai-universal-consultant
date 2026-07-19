'use client';

import { useEffect } from 'react';
import { useRouter, usePathname } from 'next/navigation';
import { Header } from '@/shared/components/Header';
import { Sidebar } from '@/shared/components/Sidebar';
import { useAuth } from '@/features/auth/hooks/use-auth';

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const { user, isAuthenticated, isLoading } = useAuth();

  useEffect(() => {
    if (!isLoading && !isAuthenticated) {
      router.push('/login');
      return;
    }

    if (!isLoading && isAuthenticated && user?.role === 'admin') {
      if (pathname === '/dashboard') {
        const currentOrgId = localStorage.getItem('currentOrgId');
        if (!currentOrgId) {
          router.push('/organizations');
          return;
        }
      }
      if (pathname !== '/organizations' && pathname !== '/dashboard') {
        const currentOrgId = localStorage.getItem('currentOrgId');
        if (!currentOrgId) {
          router.push('/organizations');
          return;
        }
      }
    }

  }, [isLoading, isAuthenticated, user, pathname, router]);

  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        Загрузка...
      </div>
    );
  }

  // Если не залогинен — ничего не показываем (редирект уже сработал)
  if (!isAuthenticated) {
    return null;
  }

  return (
    <div className="flex min-h-screen">
      <Sidebar />
      <div className="flex-1 flex flex-col min-w-0">
        <Header />
        <main className="flex-1 p-6 bg-muted/10">
          <div className="max-w-7xl mx-auto">{children}</div>
        </main>
      </div>
    </div>
  );
}