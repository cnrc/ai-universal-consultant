import { useCallback, useRef } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTenant } from '@/providers/TenantProvider';
import { telegramApi, type TelegramConnectionState } from '../api/telegram-api';
import { readRefetchedConnectionState } from '../lib/connection-state';

export const telegramConnectionKey = (agentId: string, tenantId?: string | null) =>
  ['telegram-connection', tenantId ?? null, agentId] as const;

/**
 * Состояние подключения Telegram-бота агента + некэшируемые операции.
 *
 * ВАЖНО: здесь намеренно нет useMutation для операций с Bot Token/состоянием.
 * React Query mutation cache хранит `variables` (а значит и токен) в памяти
 * devtools; вместо этого хуки возвращают обычные async-функции, а результат
 * явно кладётся в кэш состояния (только masked state) через onState.
 */
export function useTelegramConnection(agentId: string, enabled = true) {
  const queryClient = useQueryClient();
  const { currentTenantId } = useTenant();
  const key = telegramConnectionKey(agentId, currentTenantId);
  const keyRef = useRef(key);
  keyRef.current = key;

  const stateQuery = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => telegramApi.getState(agentId, signal),
    enabled,
    // Состояние может поменять другой администратор — не держим его в кэше долго.
    staleTime: 0,
    gcTime: 30_000,
    refetchOnWindowFocus: false,
  });

  const applyState = useCallback((state: TelegramConnectionState) => {
    queryClient.setQueryData(keyRef.current, state);
  }, [queryClient]);

  const fetchConnectionState = useCallback(async () => {
    const result = await stateQuery.refetch();
    // При ошибке refetch React Query оставляет старые cached data — их нельзя
    // принимать за подтверждённый сервером результат.
    return readRefetchedConnectionState(result);
  }, [stateQuery]);

  const checkToken = useCallback(
    (token: string, signal?: AbortSignal) =>
      telegramApi.checkToken(agentId, token, signal),
    [agentId]
  );

  const connectToken = useCallback(
    (token: string, signal?: AbortSignal, operationId?: string) =>
      telegramApi.connect(agentId, token, signal, operationId),
    [agentId]
  );

  const retryWebhook = useCallback(
    (signal?: AbortSignal) => telegramApi.retryWebhook(agentId, signal),
    [agentId]
  );

  const verifyWebhook = useCallback(
    (signal?: AbortSignal) => telegramApi.verifyWebhook(agentId, signal),
    [agentId]
  );

  const disconnect = useCallback(
    (signal?: AbortSignal) => telegramApi.disconnect(agentId, signal),
    [agentId]
  );

  const cancelPending = useCallback(
    (signal?: AbortSignal) => telegramApi.cancelPending(agentId, signal),
    [agentId]
  );

  return {
    stateQuery,
    applyState,
    fetchConnectionState,
    checkToken,
    connectToken,
    retryWebhook,
    verifyWebhook,
    disconnect,
    cancelPending,
  };
}
