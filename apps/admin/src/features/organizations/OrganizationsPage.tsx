'use client';

import { useRouter } from 'next/navigation';
import { useOrganizations } from './hooks/use-organizations';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { Plus, Bot, ArrowRight } from 'lucide-react';
import { Badge } from '@/shared/components/ui';

export function OrganizationsPage() {
  const router = useRouter();
  const { user } = useAuth();
  const { organizations, isLoading } = useOrganizations();

  const handleEnterOrg = (orgId: string) => {
    localStorage.setItem('currentOrgId', orgId);
    router.push('/dashboard');
  };

  const getInitials = (name: string) => {
    return name.replace(/[«»"ООО]/g, '').trim().slice(0, 2).toUpperCase();
  };

  if (isLoading) {
    return (
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {[1, 2, 3].map((i) => (
          <div key={i} className="animate-pulse bg-muted rounded-xl h-48" />
        ))}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex justify-between items-center">
        <div>
          <h1 className="text-2xl font-bold">Организации</h1>
          <p className="text-muted-foreground text-sm">
            {user?.role === 'admin' 
              ? 'Выберите организацию, чтобы войти в неё и настроить агентов, промпты, базу знаний и прайс'
              : 'Доступ только к вашей организации'}
          </p>
        </div>
        {user?.role === 'admin' && (
          <button className="inline-flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90">
            <Plus className="w-4 h-4" />
            Создать организацию
          </button>
        )}
      </div>

      {organizations.length === 0 ? (
        <div className="text-center py-12 border rounded-lg">
          <p className="text-muted-foreground">Организации не найдены</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {organizations.map((org) => {
            const isArchived = org.status === 'archived';
            const initials = getInitials(org.name);
            return (
              <div
                key={org.id}
                className={`bg-background border rounded-xl shadow-sm p-5 cursor-pointer transition-all hover:border-primary hover:shadow-md hover:-translate-y-0.5 ${
                  isArchived ? 'opacity-70' : ''
                }`}
                onClick={() => handleEnterOrg(org.id)}
              >
                <div className="flex justify-between items-start">
                  <div className="w-11 h-11 rounded-xl bg-primary/10 text-primary flex items-center justify-center font-bold text-sm">
                    {initials}
                  </div>
                  <Badge variant={isArchived ? 'secondary' : 'default'}>
                    {isArchived ? 'Архив' : 'Активна'}
                  </Badge>
                </div>
                <div className="font-semibold text-base mt-3">{org.name}</div>
                <div className="text-sm text-muted-foreground mt-1">{org.description}</div>
                <div className="flex justify-between items-center text-sm text-muted-foreground mt-4 pt-3 border-t">
                  <span className="flex items-center gap-1.5">
                    <Bot className="w-4 h-4" />
                    {org.agentsCount || 0} {org.agentsCount === 1 ? 'агент' : 'агента'}
                  </span>
                  <span className="font-mono text-muted-foreground/70">
                    с {org.created_at}
                  </span>
                </div>
                <div className="flex items-center gap-1.5 text-primary font-semibold text-sm mt-3 opacity-0 group-hover:opacity-100 transition-all">
                  Войти в организацию
                  <ArrowRight className="w-4 h-4" />
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}