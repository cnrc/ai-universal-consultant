import { memo } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/shared/components/ui';
import { Button } from '@/shared/components/ui';
import { useSettings } from '../hooks/use-settings';
import { useToast } from '@/shared/hooks/use-toast';
import { useTenant } from '@/providers/TenantProvider';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useRouter } from 'next/navigation';

export const DangerZone = memo(function DangerZone() {
  const { success, error } = useToast();
  const router = useRouter();
  const { clearTenant } = useTenant();
  const { isAdmin } = useAuth();
  const { organization, archiveOrganization, deleteOrganization, isArchiving, isDeleting, refetch } = useSettings();

  const handleArchive = async () => {
    if (!organization.id) {
      error('Организация не выбрана');
      return;
    }

    if (!confirm('Архивировать организацию? Агенты и виджет перестанут отвечать клиентам.')) {
      return;
    }

    try {
      await archiveOrganization.mutateAsync(organization.id);
      success('Организация архивирована');
      await refetch();
    } catch (err) {
      console.error('❌ Ошибка архивации:', err);
      error('Ошибка при архивации организации');
    }
  };

  const handleDelete = async () => {
    if (!organization.id) {
      error('Организация не выбрана');
      return;
    }

    if (!confirm('Удалить организацию? Это действие НЕОБРАТИМО. Будут удалены все агенты, промпты, документы, прайс-лист и API-ключи.')) {
      return;
    }

    try {
      await deleteOrganization.mutateAsync(organization.id);
      clearTenant();
      success('Организация удалена');
      router.push('/organizations');
    } catch (err) {
      console.error('❌ Ошибка удаления:', err);
      error('Ошибка при удалении организации');
    }
  };

  if (!organization.id) {
    return null;
  }

  const isArchived = organization.status === 'archived';

  return (
    <Card className="border-destructive/50">
      <CardHeader>
        <CardTitle className="text-sm font-medium text-destructive uppercase tracking-wider">
          Опасная зона
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex items-center justify-between py-2 border-b">
          <div>
            <div className="font-medium text-sm">Архивировать организацию</div>
            <div className="text-xs text-muted-foreground">
              {isArchived 
                ? 'Организация уже в архиве' 
                : 'Агенты и виджет перестанут отвечать клиентам'}
            </div>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={handleArchive}
            disabled={isArchiving || isArchived}
          >
            {isArchiving ? 'Архивация...' : isArchived ? 'В архиве' : 'Архивировать'}
          </Button>
        </div>

        {isAdmin && (
          <div className="flex items-center justify-between py-2">
            <div>
              <div className="font-medium text-sm">Удалить организацию</div>
              <div className="text-xs text-muted-foreground">
                Необратимо удалит все данные: агентов, промпты, документы, прайс
              </div>
            </div>
            <Button
              variant="destructive"
              size="sm"
              onClick={handleDelete}
              disabled={isDeleting}
            >
              {isDeleting ? 'Удаление...' : 'Удалить'}
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
});