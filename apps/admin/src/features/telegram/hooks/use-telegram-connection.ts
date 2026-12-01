import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTenant } from '@/providers/TenantProvider';
import { telegramApi, type TelegramConnectionState } from '../api/telegram-api';

export const telegramConnectionKey = (agentId: string, tenantId?: string | null) =>
  ['telegram-connection', tenantId ?? null, agentId] as const;

/**
 * Состояние подключения Telegram-бота агента + мутации.
 *
 * Мутации, принимающие Bot Token, создаются с gcTime: 0, а вызывающий код
 * обязан вызвать reset() после завершения: иначе react-query хранит
 * `variables` (то есть токен) в кэше мутаций.
 */
export function useTelegramConnection(agentId: string, enabled = true) {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const key = telegramConnectionKey(agentId, currentTenantId);

  const stateQuery = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => telegramApi.getState(agentId, signal),
    enabled,
    // Состояние может поменять другой администратор — не держим его в кэше долго.
    staleTime: 0,
    gcTime: 30_000,
  });

  const setState = (state: TelegramConnectionState) => queryClient.setQueryData(key, state);

  const checkToken = useMutation({
    mutationFn: (botToken: string) => telegramApi.checkToken(agentId, botToken),
    gcTime: 0,
  });

  const connect = useMutation({
    mutationFn: (botToken: string) => telegramApi.connect(agentId, botToken),
    gcTime: 0,
    onSuccess: setState,
  });

  const retryWebhook = useMutation({
    mutationFn: () => telegramApi.retryWebhook(agentId),
    onSuccess: setState,
  });

  const disconnect = useMutation({
    mutationFn: () => telegramApi.disconnect(agentId),
    onSuccess: setState,
  });

  return { stateQuery, checkToken, connect, retryWebhook, disconnect };
}
