'use client';

import { useEffect } from 'react';
import { useRouter, usePathname } from 'next/navigation';
import { Header } from '@/shared/components/Header';
import { Sidebar } from '@/shared/components/Sidebar';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { Icon } from '@/shared/components/ui/Icons';

const PUBLIC_FOR_ADMIN = ['/organizations', '/analytics', '/settings'];

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const { user, isAuthenticated, isLoading, isAdmin, getCustomerId } = useAuth();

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
  }, [isLoading, isAuthenticated, user, isAdmin, pathname, router, getCustomerId]);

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