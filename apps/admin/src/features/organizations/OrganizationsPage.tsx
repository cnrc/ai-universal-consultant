'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useOrganizations } from './hooks/use-organizations';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useTenant } from '@/providers/TenantProvider';
import { Icon } from '@/shared/components/ui/Icons';
import { Badge } from '@/shared/components/ui';
import { useToast } from '@/shared/hooks/use-toast';
import { Organization } from './api/organizations-api';
import { CreateOrganizationDialog } from './components/CreateOrganizationDialog';
import { EditOrganizationDialog } from './components/EditOrganizationDialog';

export function OrganizationsPage() {
  const router = useRouter();
  const { success, error } = useToast();
  const { isAdmin } = useAuth();
  const { setCurrentTenant } = useTenant();
  const { 
    organizations, 
    organizationsAgentsCount, // ← получаем counts
    isLoading, 
    isError, 
    refetch, 
    updateOrganization 
  } = useOrganizations();
  const [isCreateOpen, setIsCreateOpen] = useState(false);
  const [editingOrg, setEditingOrg] = useState<Organization | null>(null);

  const handleEnterOrg = (orgId: string, orgName: string) => {
    setCurrentTenant(orgId);
    success(`Вы в организации: ${orgName}`);
    router.push('/dashboard');
  };

  const handleEdit = (org: Organization) => {
    setEditingOrg(org);
  };

  const handleUpdateOrg = async (data: { name: string; description: string; status: 'active' | 'archived' }) => {
    if (!editingOrg) return;
    try {
      await updateOrganization.mutateAsync({
        id: editingOrg.id,
        data: {
          name: data.name,
          description: data.description,
          status: data.status,
        },
      });
      success('Организация обновлена');
      setEditingOrg(null);
    } catch {
      error('Ошибка при обновлении организации');
    }
  };

  const getInitials = (name: string) => {
    return name.replace(/[«»"ООО]/g, '').trim().slice(0, 2).toUpperCase();
  };

  const formatDate = (dateString: string) => {
    if (!dateString) return '—';
    try {
      const date = new Date(dateString);
      return date.toLocaleDateString('ru-RU', {
        day: '2-digit',
        month: '2-digit',
        year: 'numeric',
      });
    } catch {
      return dateString;
    }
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

  if (isError) {
    return (
      <div className="text-center py-12">
        <p className="text-destructive">Ошибка загрузки организаций</p>
        <button
          onClick={() => refetch()}
          className="mt-4 text-primary hover:underline"
        >
          Попробовать снова
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex justify-between items-center">
        <div>
          <h1 className="text-2xl font-bold">Организации</h1>
          <p className="text-muted-foreground text-sm">
            {isAdmin
              ? 'Выберите организацию, чтобы войти в неё и настроить агентов, промпты, базу знаний и прайс'
              : 'Доступ только к вашей организации'}
          </p>
        </div>
        {isAdmin && (
          <button
            onClick={() => setIsCreateOpen(true)}
            className="inline-flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90"
          >
            <Icon name="Plus" size={16} />
            Создать организацию
          </button>
        )}
      </div>

      {organizations.length === 0 ? (
        <div className="text-center py-12 border rounded-lg">
          <p className="text-muted-foreground">Организации не найдены</p>
          {isAdmin && (
            <button
              onClick={() => setIsCreateOpen(true)}
              className="mt-4 text-primary hover:underline"
            >
              Создать первую организацию
            </button>
          )}
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {organizations.map((org) => {
            const isArchived = org.status === 'archived';
            const initials = getInitials(org.name);
            const agentCount = organizationsAgentsCount[org.id] ?? 0;

            return (
              <div
                key={org.id}
                onClick={() => handleEnterOrg(org.id, org.name)}
                className={`group bg-background border rounded-xl shadow-sm p-5 cursor-pointer transition-all hover:border-primary hover:shadow-md hover:-translate-y-0.5 ${
                  isArchived ? 'opacity-70' : ''
                }`}
              >
                <div className="flex justify-between items-start">
                  <div className="w-11 h-11 rounded-xl bg-primary/10 text-primary flex items-center justify-center font-bold text-sm">
                    {initials}
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant={isArchived ? 'secondary' : 'default'}>
                      {isArchived ? 'Архив' : 'Активна'}
                    </Badge>
                    {isAdmin && (
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          handleEdit(org);
                        }}
                        className="p-1.5 rounded-md hover:bg-muted transition-colors opacity-0 group-hover:opacity-100"
                        title="Редактировать организацию"
                      >
                        <Icon name="Edit" size={14} />
                      </button>
                    )}
                  </div>
                </div>

                <div className="font-semibold text-base mt-3">{org.name}</div>
                <div className="text-sm text-muted-foreground mt-1">{org.description}</div>

                <div className="flex justify-between items-center text-sm text-muted-foreground mt-4 pt-3 border-t">
                  <span className="flex items-center gap-1.5">
                    <Icon name="Bot" size={16} />
                    {agentCount} {agentCount === 1 ? 'агент' : 'агентов'} {/* ✅ используем count */}
                  </span>
                  <span className="font-mono text-muted-foreground/70">
                    с {formatDate(org.created_at)}
                  </span>
                </div>

                <div className="flex items-center gap-1.5 text-primary font-semibold text-sm mt-3 opacity-0 group-hover:opacity-100 transition-opacity">
                  Войти в организацию
                  <Icon name="ArrowRight" size={16} />
                </div>
              </div>
            );
          })}
        </div>
      )}

      <CreateOrganizationDialog
        open={isCreateOpen}
        onOpenChange={setIsCreateOpen}
      />

      {editingOrg && (
        <EditOrganizationDialog
          open={!!editingOrg}
          onOpenChange={() => setEditingOrg(null)}
          initialData={{
            id: editingOrg.id,
            name: editingOrg.name,
            description: editingOrg.description,
            status: editingOrg.status,
          }}
          onSubmit={handleUpdateOrg}
          isSubmitting={updateOrganization.isPending}
        />
      )}
    </div>
  );
}