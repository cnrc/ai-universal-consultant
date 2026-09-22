'use client';

import { useRouter, usePathname } from 'next/navigation';
import { useSidebar } from '@/providers/sidebar-provider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useTenant } from '@/providers/TenantProvider';
import { Button } from '@/shared/components/ui';
import { Icon } from '@/shared/components/ui/Icons';
import { Menu, ArrowLeft } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { organizationsApi } from '@/features/organizations/api/organizations-api';
import { useToast } from '@/shared/hooks/use-toast';
import { queryKeys, STALE_TIMES } from '@/shared/lib/query-keys';

export function Header() {
  const router = useRouter();
  const pathname = usePathname();
  const { open } = useSidebar();
  const { user, isAdmin, logout } = useAuth();
  const { currentTenantId, clearTenant } = useTenant();
  const { success } = useToast();

  const { data: myOrganization } = useQuery({
    queryKey: queryKeys.organizations.me(),
    queryFn: ({ signal }) => organizationsApi.getMyOrganization(signal),
    enabled: !isAdmin && !!user,
    staleTime: STALE_TIMES.ORGANIZATIONS,
  });

  const { data: adminOrganization } = useQuery({
    queryKey: queryKeys.organizations.detail(currentTenantId),
    queryFn: ({ signal }) => {
      if (currentTenantId) {
        return organizationsApi.getById(currentTenantId, signal);
      }
      return null;
    },
    enabled: isAdmin && !!currentTenantId,
    staleTime: STALE_TIMES.ORGANIZATIONS,
  });

  const getCurrentOrgName = (): string | null => {
    if (!isAdmin && myOrganization) {
      return myOrganization.name;
    }

    if (isAdmin) {
      if (adminOrganization) {
        return adminOrganization.name;
      }
      if (currentTenantId) {
        return `Организация ${currentTenantId.slice(0, 8)}...`;
      }
      return null;
    }

    return null;
  };

  const handleExitOrganization = () => {
    const orgName = getCurrentOrgName();
    clearTenant();
    if (orgName) {
      success(`Вы вышли из организации: ${orgName}`);
    } else {
      success('Вы вышли из организации');
    }
    router.push('/organizations');
  };

  const handleLogout = () => {
    logout();
    router.push('/login');
  };

  if (!user) return null;

  const currentOrg = getCurrentOrgName();
  const userName = user.email?.split('@')[0] || 'User';
  const userInitial = userName.charAt(0).toUpperCase();
  const showExitOrg = isAdmin && currentTenantId && pathname !== '/organizations';

  return (
    <header className="h-14 border-b bg-background flex items-center justify-between px-4 sticky top-0 z-10">
      <div className="flex items-center gap-4">
        <Button variant="ghost" size="icon" className="md:hidden" onClick={open}>
          <Menu className="w-5 h-5" />
        </Button>

        <div className="flex items-center gap-3">
          {currentOrg ? (
            <div className="flex items-center gap-2 px-3 py-1.5 bg-muted rounded-full border text-sm font-medium">
              <span className="w-2 h-2 rounded-full bg-primary" />
              <span>{currentOrg}</span>
            </div>
          ) : (
            <div className="flex items-center gap-2 px-3 py-1.5 bg-muted rounded-full border text-sm font-medium text-muted-foreground">
              <span className="w-2 h-2 rounded-full bg-gray-400" />
              <span>Организация не выбрана</span>
            </div>
          )}
          {showExitOrg && (
            <button
              onClick={handleExitOrganization}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-full border border-primary/20 text-primary hover:bg-primary/10 transition-colors"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              К организациям
            </button>
          )}

          <span className="text-xs text-muted-foreground border px-2 py-0.5 rounded">
            {isAdmin ? 'Админ' : 'Менеджер'}
          </span>

          {isAdmin && (
            <span className="text-xs bg-primary/10 text-primary px-2 py-0.5 rounded">
              Полный доступ
            </span>
          )}
        </div>
      </div>

      <div className="flex items-center gap-3">
        <Button
          variant="ghost"
          size="icon"
          title="Настройки"
          onClick={() => router.push('/settings')}
        >
          <Icon name="Settings" size={16} />
        </Button>

        <div className="w-8 h-8 rounded-full bg-primary text-primary-foreground flex items-center justify-center font-semibold text-sm">
          {userInitial}
        </div>

        <Button variant="ghost" size="sm" className="gap-2" onClick={handleLogout}>
          <Icon name="LogOut" size={16} />
          <span className="hidden sm:inline">Выйти</span>
        </Button>
      </div>
    </header>
  );
}