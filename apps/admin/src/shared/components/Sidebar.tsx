'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { cn } from '@/shared/lib/utils';
import { useSidebar } from '@/providers/sidebar-provider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useTenant } from '@/providers/TenantProvider';
import { Icon, type IconName } from '@/shared/components/ui/Icons';
import { X } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { organizationsApi } from '@/features/organizations/api/organizations-api';
import { useToast } from '@/shared/hooks/use-toast';
import { queryKeys, STALE_TIMES } from '@/shared/lib/query-keys';
import { CAPABILITIES, type Capability } from '@/shared/lib/capabilities';

interface NavItem {
  id: string;
  label: string;
  icon: IconName;
  path?: string;
  requiresOrg?: boolean;
  /**
   * Пункт виден только administratору, независимо от capabilities.
   * Зарезервировано для платформенных операций (управление
   * организациями целиком), которые сознательно не входят в
   * делегируемую модель capabilities — см. app.core.capabilities
   * на backend.
   */
  adminOnly?: boolean;
  /**
   * Пункт виден, если у пользователя есть эта capability.
   * Источник правды — backend (/auth/me -> capabilities), это поле
   * используется ТОЛЬКО для построения интерфейса и не заменяет
   * серверную проверку прав на самих эндпоинтах.
   */
  capability?: Capability;
}

const NAV_ITEMS: NavItem[] = [
  { id: 'organizations', label: 'Организации', icon: 'Building2', adminOnly: true },
  { id: 'dashboard', label: 'Дашборд', icon: 'LayoutDashboard', requiresOrg: true },
  { id: 'agents', label: 'Агенты', icon: 'Bot', requiresOrg: true, capability: CAPABILITIES.AGENTS_READ },
  { id: 'llm', label: 'LLM-провайдеры', icon: 'Cpu', requiresOrg: true, capability: CAPABILITIES.INTEGRATIONS_MANAGE },
  { id: 'prompts', label: 'Промпты', icon: 'FileText', requiresOrg: true, capability: CAPABILITIES.PROMPTS_READ },
  { id: 'knowledge', label: 'База знаний', icon: 'Database', requiresOrg: true, capability: CAPABILITIES.KNOWLEDGE_READ },
  { id: 'pricing', label: 'Прайс-лист', icon: 'Tag', requiresOrg: true, capability: CAPABILITIES.PRICING_READ },
  { id: 'widget', label: 'Виджет сайта', icon: 'Code2', requiresOrg: true, path: '/settings/widget', capability: CAPABILITIES.INTEGRATIONS_MANAGE },
  { id: 'chats', label: 'Чаты', icon: 'MessageSquare', requiresOrg: true, capability: CAPABILITIES.CHATS_READ },
  { id: 'escalations', label: 'Эскалации', icon: 'AlertTriangle', requiresOrg: true, capability: CAPABILITIES.CHATS_READ },
  { id: 'analytics', label: 'Аналитика', icon: 'ChartBar', requiresOrg: true, capability: CAPABILITIES.ANALYTICS_READ },
  { id: 'settings', label: 'Настройки', icon: 'Settings' },
];

export function Sidebar() {
  const pathname = usePathname();
  const { isOpen, close } = useSidebar();
  const { user, isAdmin, hasCapability, logout } = useAuth();
  const { currentTenantId, clearTenant } = useTenant();
  const { success } = useToast();

  const { data: myOrganization } = useQuery({
    queryKey: queryKeys.organizations.me(),
    queryFn: ({ signal }) => organizationsApi.getMyOrganization(signal),
    enabled: !isAdmin && !!user,
    staleTime: STALE_TIMES.ORGANIZATIONS,
  });

  const hasOrganization = (): boolean => {
    if (!isAdmin) return !!myOrganization;
    return !!currentTenantId;
  };

  const hasOrg = hasOrganization();

  const visibleItems = NAV_ITEMS.filter((item) => {
    if (item.adminOnly && !isAdmin) return false;
    if (item.capability && !isAdmin && !hasCapability(item.capability)) return false;
    if (item.requiresOrg && !hasOrg) return false;
    return true;
  });

  const handleNavClick = (item: NavItem) => {
    if (item.id === 'organizations' && isAdmin) {
      const orgName = myOrganization?.name || 'организации';
      clearTenant();
      success(`Вы вышли из ${orgName}`);
      close();
      return;
    }
    close();
  };

  const handleLogout = () => {
    logout();
  };

  if (!user) return null;

  const userName = user.email?.split('@')[0] || 'User';
  const userInitial = userName.charAt(0).toUpperCase();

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
        <div className="h-14 border-b flex items-center gap-3 px-4 shrink-0">
          <div className="w-8 h-8 rounded-md bg-primary text-primary-foreground flex items-center justify-center font-bold text-sm">
            AI
          </div>
          <span className="font-semibold text-sm">AI Universal Consultant</span>
          <button onClick={close} className="ml-auto md:hidden p-1 rounded-md hover:bg-muted">
            <X className="w-5 h-5" />
          </button>
        </div>

        <nav className="flex-1 px-3 py-4 overflow-y-auto">
          {visibleItems.map((item) => {
            const href = item.path ?? `/${item.id}`;
            const isActive = pathname === href || pathname.startsWith(`${href}/`);

            return (
              <Link
                key={item.id}
                href={href}
                onClick={() => handleNavClick(item)}
                className={cn(
                  'flex items-center gap-3 px-3 py-2.5 rounded-md text-sm font-medium transition-colors',
                  isActive
                    ? 'bg-primary/10 text-primary'
                    : 'text-muted-foreground hover:bg-muted hover:text-foreground'
                )}
              >
                <Icon name={item.icon} size={20} className="shrink-0" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="p-3 border-t">
          <div className="flex items-center gap-3 px-2 py-2">
            <div className="w-8 h-8 rounded-full bg-primary/10 text-primary flex items-center justify-center font-semibold text-sm">
              {userInitial}
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium truncate">{userName}</p>
              <p className="text-xs text-muted-foreground truncate">
                {isAdmin ? 'Администратор' : 'Менеджер'}
              </p>
            </div>
          </div>
          <button
            onClick={handleLogout}
            className="flex items-center gap-2 px-3 py-2 w-full rounded-md text-sm text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
          >
            <Icon name="LogOut" size={16} />
            <span>Выйти</span>
          </button>
        </div>
      </aside>
    </>
  );
}