'use client';

import { useState } from 'react';
import { Card, CardContent, CardHeader, CardTitle, Badge, Button } from '@/shared/components/ui';
import { useAuth } from '@/features/auth/hooks/use-auth';
import { useTenant } from '@/providers/TenantProvider';
import { useToast } from '@/shared/hooks/use-toast';
import { CAPABILITIES } from '@/shared/lib/capabilities';
import { extractApiErrorMessage } from '@/shared/lib/schemas';
import { useManagers } from '../hooks/use-managers';
import {
  type Invite,
  type Manager,
  type ManagerRole,
  type ManagerStatus,
  type TelegramLinkStatus,
  type ManagerWithInvite,
} from '../api/managers-api';
import { InviteManagerDialog } from './InviteManagerDialog';
import { EditManagerDialog } from './EditManagerDialog';
import { InviteLinkDialog } from './InviteLinkDialog';

const STATUS_LABEL: Record<ManagerStatus, string> = {
  invited: 'Приглашён',
  active: 'Активен',
  disabled: 'Отключён',
};

const STATUS_VARIANT: Record<ManagerStatus, 'warning' | 'success' | 'secondary'> = {
  invited: 'warning',
  active: 'success',
  disabled: 'secondary',
};

const TELEGRAM_LABEL: Record<TelegramLinkStatus, string> = {
  unlinked: 'не указан',
  pending: 'ожидает привязки',
  linked: 'привязан',
};

interface ShownInvite {
  invite: Invite;
  recipientLabel: string;
}

/**
 * Раздел «Менеджеры» в настройках. Скрыт без capability users.manage —
 * это только UX: backend проверяет право на каждый запрос заново.
 */
export function ManagersSection() {
  const { user, hasCapability } = useAuth();
  const canManage = hasCapability(CAPABILITIES.USERS_MANAGE);
  const canChangeRole = hasCapability(CAPABILITIES.ROLES_MANAGE);
  const { success, error } = useToast();
  const { currentTenantId } = useTenant();

  const { managers, isLoading, isError, refetch, resendInvite, disableManager, enableManager, changeRole } =
    useManagers(canManage);

  const [inviteOpen, setInviteOpen] = useState(false);
  const [editing, setEditing] = useState<Manager | null>(null);
  const [shownInvite, setShownInvite] = useState<ShownInvite | null>(null);

  if (!canManage) return null;

  const showInvite = ({ manager, invite }: ManagerWithInvite) =>
    setShownInvite({ invite, recipientLabel: manager.full_name || manager.email });

  const run = async (action: () => Promise<unknown>, okMessage: string, failMessage: string) => {
    try {
      await action();
      success(okMessage);
    } catch (err) {
      error(extractApiErrorMessage(err, failMessage));
    }
  };

  const handleResend = async (manager: Manager) => {
    try {
      showInvite(await resendInvite.mutateAsync(manager.id));
    } catch (err) {
      error(extractApiErrorMessage(err, 'Не удалось выдать приглашение'));
    }
  };

  const handleToggleAccess = (manager: Manager) => {
    if (manager.status === 'disabled') {
      return run(
        () => enableManager.mutateAsync(manager.id),
        'Доступ включён',
        'Не удалось включить доступ'
      );
    }
    if (!window.confirm(`Отключить доступ для ${manager.full_name || manager.email}?`)) return;
    return run(
      () => disableManager.mutateAsync(manager.id),
      'Доступ отключён',
      'Не удалось отключить доступ'
    );
  };

  const handleRole = (manager: Manager, role: ManagerRole) =>
    run(
      () => changeRole.mutateAsync({ id: manager.id, role }),
      'Роль изменена',
      'Не удалось изменить роль'
    );

  return (
    <>
      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
            Менеджеры
          </CardTitle>
          <Button size="sm" disabled={!currentTenantId} onClick={() => setInviteOpen(true)}>
            Пригласить менеджера
          </Button>
        </CardHeader>

        <CardContent className="space-y-3">
          {!currentTenantId && (
            <p className="text-sm text-muted-foreground">
              Выберите организацию в разделе «Организации», чтобы управлять её менеджерами.
            </p>
          )}

          {currentTenantId && isLoading && (
            <p className="text-sm text-muted-foreground">Загружаем список…</p>
          )}

          {isError && (
            <div className="text-sm">
              <span className="text-destructive">Не удалось загрузить менеджеров. </span>
              <button className="underline" onClick={() => refetch()}>
                Повторить
              </button>
            </div>
          )}

          {currentTenantId && !isLoading && !isError && managers.length === 0 && (
            <p className="text-sm text-muted-foreground">Менеджеров пока нет.</p>
          )}

          {managers.map((manager) => {
            const isSelf = manager.id === user?.id;
            return (
              <div key={manager.id} className="border rounded-lg p-3 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-medium truncate">
                      {manager.full_name || manager.email}
                      {isSelf && <span className="text-muted-foreground font-normal"> (вы)</span>}
                    </div>
                    <div className="text-sm text-muted-foreground truncate">{manager.email}</div>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant="outline">{manager.role === 'admin' ? 'Администратор' : 'Менеджер'}</Badge>
                    <Badge variant={STATUS_VARIANT[manager.status]}>{STATUS_LABEL[manager.status]}</Badge>
                  </div>
                </div>

                <div className="text-xs text-muted-foreground">
                  Telegram:{' '}
                  {manager.telegram_username ? `@${manager.telegram_username} · ` : ''}
                  {TELEGRAM_LABEL[manager.telegram_link_status]}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <Button variant="outline" size="sm" onClick={() => setEditing(manager)}>
                    Изменить
                  </Button>

                  {manager.status === 'invited' && (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={resendInvite.isPending}
                      onClick={() => handleResend(manager)}
                    >
                      Отправить приглашение повторно
                    </Button>
                  )}

                  {!isSelf && (
                    <Button
                      variant={manager.status === 'disabled' ? 'outline' : 'destructive'}
                      size="sm"
                      disabled={disableManager.isPending || enableManager.isPending}
                      onClick={() => handleToggleAccess(manager)}
                    >
                      {manager.status === 'disabled' ? 'Включить доступ' : 'Отключить доступ'}
                    </Button>
                  )}

                  {canChangeRole && !isSelf && (
                    <select
                      aria-label="Роль"
                      value={manager.role}
                      disabled={changeRole.isPending}
                      onChange={(e) => handleRole(manager, e.target.value as ManagerRole)}
                      className="h-7 px-2 border rounded-lg text-xs bg-background"
                    >
                      <option value="manager">Менеджер</option>
                      <option value="admin">Администратор</option>
                    </select>
                  )}
                </div>

                {manager.status === 'invited' && (
                  <p className="text-xs text-muted-foreground">
                    Пароль ещё не задан. Если ссылка потерялась или истекла — отправьте приглашение повторно.
                  </p>
                )}
              </div>
            );
          })}
        </CardContent>
      </Card>

      <InviteManagerDialog open={inviteOpen} onOpenChange={setInviteOpen} onInvited={showInvite} />
      <EditManagerDialog manager={editing} onClose={() => setEditing(null)} />
      <InviteLinkDialog
        invite={shownInvite?.invite ?? null}
        recipientLabel={shownInvite?.recipientLabel ?? ''}
        onClose={() => setShownInvite(null)}
      />
    </>
  );
}
