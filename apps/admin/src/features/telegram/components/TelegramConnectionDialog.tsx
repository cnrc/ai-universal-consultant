'use client';

import {
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react';
import { createPortal } from 'react-dom';
import {
  AlertTriangle,
  CheckCircle2,
  Info,
  Loader2,
  RefreshCw,
  Send,
  ShieldCheck,
  X,
} from 'lucide-react';
import { ApiAbortError, ApiTimeoutError } from '@/api/client';
import { useToast } from '@/shared/hooks/use-toast';
import { extractApiErrorMessage } from '@/shared/lib/schemas';
import { useTenant } from '@/providers/TenantProvider';
import { useTelegramConnection } from '../hooks/use-telegram-connection';
import { useModalAccessibility } from '../hooks/use-modal-accessibility';
import type {
  TelegramBotInfo,
  TelegramConnectionState,
} from '../api/telegram-api';
import {
  TelegramDialogController,
  type TelegramDialogSnapshot,
} from '../lib/connection-controller';
import { describeTelegramStatus } from '../lib/status';
import { TelegramTokenField } from './TelegramTokenField';

interface TelegramConnectionDialogProps {
  agentId: string;
  agentName: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

interface InnerProps extends TelegramConnectionDialogProps {
  tenantId: string | null;
}

const btn =
  'inline-flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium rounded-md border hover:bg-muted transition-colors disabled:opacity-50 disabled:cursor-not-allowed';
const btnPrimary =
  'inline-flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium rounded-md bg-primary text-primary-foreground hover:bg-primary/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed';

function BotCard({
  bot,
  masked,
}: {
  bot: TelegramBotInfo | null;
  masked?: string | null;
}) {
  if (!bot) return null;
  return (
    <div className="rounded-lg border p-3 text-sm space-y-1">
      <div className="font-medium">{bot.first_name || 'Без имени'}</div>
      {bot.username && (
        <div className="text-muted-foreground">@{bot.username}</div>
      )}
      {bot.bot_id > 0 && (
        <div className="text-xs text-muted-foreground">ID: {bot.bot_id}</div>
      )}
      {masked && (
        <div className="text-xs text-muted-foreground font-mono">
          Токен: {masked}
        </div>
      )}
    </div>
  );
}

function StatusBlock({ state }: { state: TelegramConnectionState }) {
  const desc = describeTelegramStatus(state);
  const icon =
    desc.tone === 'success' ? (
      <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0" />
    ) : desc.tone === 'warning' || desc.tone === 'neutral' ? (
      <Info className="w-4 h-4 mt-0.5 shrink-0" />
    ) : (
      <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
    );
  const toneClass =
    desc.tone === 'success'
      ? 'text-green-600'
      : desc.tone === 'error'
        ? 'text-destructive'
        : 'text-amber-600';
  return (
    <div className={`flex items-start gap-2 text-sm ${toneClass}`}>
      {icon}
      <div>
        <div>{desc.title}</div>
        {desc.detail && (
          <div className="mt-1 text-xs text-foreground/80">{desc.detail}</div>
        )}
        {state.webhook.configured_at && (
          <div className="text-xs text-muted-foreground">
            Настроен:{' '}
            {new Date(state.webhook.configured_at).toLocaleString('ru-RU')}
          </div>
        )}
        {state.webhook.verified_at && (
          <div className="text-xs text-muted-foreground">
            Подтверждён:{' '}
            {new Date(state.webhook.verified_at).toLocaleString('ru-RU')}
          </div>
        )}
      </div>
    </div>
  );
}

function SnapshotAlerts({ snapshot }: { snapshot: TelegramDialogSnapshot }) {
  return (
    <>
      {snapshot.error && (
        <div
          role="alert"
          className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive"
        >
          {snapshot.error}
        </div>
      )}
      {snapshot.notice && (
        <div
          role="status"
          className="rounded-md border bg-muted/50 p-3 text-sm text-foreground"
        >
          {snapshot.notice}
        </div>
      )}
    </>
  );
}

/**
 * Внешняя обёртка: ключует внутренний диалог по (agentId, tenant) и
 * закрывает его при смене tenant, чтобы секреты/запросы старого контекста
 * были гарантированно уничтожены.
 */
export function TelegramConnectionDialog(props: TelegramConnectionDialogProps) {
  const { currentTenantId } = useTenant();
  const prevTenantRef = useRef<string | null>(currentTenantId);
  const { onOpenChange, open } = props;

  useEffect(() => {
    if (prevTenantRef.current !== currentTenantId) {
      prevTenantRef.current = currentTenantId;
      onOpenChange(false);
    }
  }, [currentTenantId, onOpenChange]);

  if (!open) return null;
  return (
    <TelegramConnectionDialogInner
      key={`${props.agentId}:${currentTenantId ?? ''}`}
      {...props}
      tenantId={currentTenantId}
    />
  );
}

function TelegramConnectionDialogInner({
  agentId,
  agentName,
  open,
  onOpenChange,
  tenantId,
}: InnerProps) {
  const { success, error: toastError } = useToast();
  const {
    stateQuery,
    applyState,
    fetchConnectionState,
    checkToken,
    connectToken,
    retryWebhook,
    verifyWebhook,
    disconnect,
    cancelPending,
  } = useTelegramConnection(agentId, open);

  const state = stateQuery.data;
  const latestRef = useRef({
    state,
    applyState,
    fetchConnectionState,
    checkToken,
    connectToken,
    retryWebhook,
    verifyWebhook,
    disconnect,
    cancelPending,
    onToast: (kind: 'success' | 'error', message: string) => {
      if (kind === 'success') success(message);
      else toastError(message);
    },
  });
  latestRef.current = {
    state,
    applyState,
    fetchConnectionState,
    checkToken,
    connectToken,
    retryWebhook,
    verifyWebhook,
    disconnect,
    cancelPending,
    onToast: (kind: 'success' | 'error', message: string) => {
      if (kind === 'success') success(message);
      else toastError(message);
    },
  };

  const controller = useMemo(
    () =>
      new TelegramDialogController({
        agentId,
        tenantId,
        getConnectionState: () => latestRef.current.state,
        fetchConnectionState: () =>
          latestRef.current.fetchConnectionState(),
        checkToken: (token, signal) =>
          latestRef.current.checkToken(token, signal),
        connectToken: (token, signal, operationId) =>
          latestRef.current.connectToken(token, signal, operationId),
        retryWebhook: (signal) => latestRef.current.retryWebhook(signal),
        verifyWebhook: (signal) => latestRef.current.verifyWebhook(signal),
        disconnect: (signal) => latestRef.current.disconnect(signal),
        cancelPending: (signal) => latestRef.current.cancelPending(signal),
        onState: (next) => latestRef.current.applyState(next),
        onToast: (kind, message) => latestRef.current.onToast(kind, message),
        extractError: extractApiErrorMessage,
        isAbortError: (err) =>
          err instanceof ApiAbortError ||
          (err instanceof Error &&
            (err.name === 'AbortError' || err.name === 'ApiAbortError')),
        isUncertainError: (err) =>
          err instanceof ApiTimeoutError ||
          (err instanceof TypeError && !(err instanceof ApiAbortError)),
      }),
    [agentId, tenantId]
  );

  useEffect(() => () => controller.release(), [controller]);

  const snapshot = useSyncExternalStore(
    controller.subscribe,
    controller.getSnapshot,
    controller.getSnapshot
  );

  const overlayRef = useRef<HTMLDivElement | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  const handleClose = () => {
    if (controller.requestClose()) onOpenChange(false);
  };

  useModalAccessibility({
    overlayRef,
    dialogRef,
    active: mounted && open,
    busy: snapshot.busy !== null,
    onEscape: handleClose,
  });

  // Данные кэша остаются на экране во время фонового refetch, чтобы форма и
  // uncontrolled-поле токена не размонтировались и не теряли ввод. Если refetch
  // завершился ошибкой, форма скрывается, а эффект ниже синхронно стирает
  // токен/подтверждение в контроллере.
  // При ошибке refetch cached data не считается подтверждённым состоянием:
  // форма и действия скрываются до успешного обновления.
  const freshState = stateQuery.isError ? undefined : state;
  const isConnected = !!freshState && freshState.status !== 'not_connected';
  const showForm = !!freshState && (!isConnected || snapshot.editing);

  useEffect(() => {
    if (!open || !mounted) return;
    if (!showForm) controller.detachTokenField();
    // busy в зависимостях: если форма скрылась во время запроса, очистка
    // должна выполниться и после его завершения.
  }, [open, mounted, showForm, snapshot.busy, controller]);

  if (!open || !mounted) return null;

  const busy = snapshot.busy !== null;
  const loading =
    (stateQuery.isPending && !state) ||
    (stateQuery.isError && stateQuery.isFetching);
  const refreshing =
    stateQuery.isFetching && !!state && !stateQuery.isError;
  const queryError = stateQuery.isError && !stateQuery.isFetching;
  // Legacy-подключения полностью игнорируются до переподключения: для них
  // доступно только повторное подключение токеном и отключение.
  const isLegacy = freshState?.status === 'legacy_unverified';
  // Повторная настройка webhook доступна для подключённого не-legacy бота:
  // getWebhookInfo подтверждает только URL, а секрет можно восстановить
  // повторным setWebhook с сохранённым токеном.
  const canRetryWebhook = !!freshState && isConnected && !isLegacy;

  return createPortal(
    <div
      ref={overlayRef}
      className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) handleClose();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="telegram-dialog-title"
        tabIndex={-1}
        className="bg-background rounded-lg shadow-lg w-full max-w-lg max-h-[90vh] overflow-y-auto focus:outline-none"
      >
        <div className="flex items-center justify-between p-4 border-b">
          <div>
            <h2
              id="telegram-dialog-title"
              className="text-lg font-semibold flex items-center gap-2"
            >
              <Send className="w-5 h-5" /> Telegram-бот
            </h2>
            <p className="text-xs text-muted-foreground">Агент: {agentName}</p>
          </div>
          <button
            type="button"
            onClick={handleClose}
            aria-label="Закрыть"
            disabled={!snapshot.canClose}
            className="p-1 rounded hover:bg-muted transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-4 space-y-4">
          <SnapshotAlerts snapshot={snapshot} />

          {loading && (
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="w-4 h-4 animate-spin" /> Загружаем
              состояние…
            </div>
          )}
          {refreshing && (
            <div
              role="status"
              className="flex items-center gap-2 text-xs text-muted-foreground"
            >
              <Loader2 className="w-3 h-3 animate-spin" /> Обновляем
              состояние…
            </div>
          )}

          {queryError && (
            <div className="text-sm text-destructive space-y-2">
              <div>
                {extractApiErrorMessage(
                  stateQuery.error,
                  'Не удалось загрузить состояние'
                )}
              </div>
              <button
                type="button"
                className={btn}
                onClick={() => void stateQuery.refetch()}
                disabled={stateQuery.isFetching}
              >
                <RefreshCw className="w-4 h-4" /> Повторить
              </button>
            </div>
          )}

          {freshState && freshState.last_error && !snapshot.error && (
            <div
              role="status"
              className="rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-sm text-amber-700"
            >
              {freshState.last_error}
            </div>
          )}

          {freshState && isConnected && (
            <div className="space-y-3">
              <BotCard
                bot={freshState.bot}
                masked={freshState.token_masked}
              />
              <StatusBlock state={freshState} />
              <div className="flex flex-wrap gap-2">
                {!isLegacy && (
                  <button
                    type="button"
                    className={btn}
                    onClick={() => void controller.verifyWebhook()}
                    disabled={busy}
                  >
                    {snapshot.busy === 'verify' ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <ShieldCheck className="w-4 h-4" />
                    )}
                    Проверить состояние webhook
                  </button>
                )}
                {canRetryWebhook && (
                  <button
                    type="button"
                    className={btnPrimary}
                    onClick={() => void controller.retryWebhook()}
                    disabled={busy}
                  >
                    {snapshot.busy === 'retry' ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <RefreshCw className="w-4 h-4" />
                    )}
                    Повторить настройку webhook
                  </button>
                )}
                {freshState.pending_operation && (
                  <button
                    type="button"
                    className={btn}
                    onClick={() => void controller.cancelPending()}
                    disabled={busy}
                  >
                    {snapshot.busy === 'cancel_pending' ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <X className="w-4 h-4" />
                    )}
                    Отменить незавершённую замену
                  </button>
                )}
                {!snapshot.editing && (
                  <button
                    type="button"
                    className={btn}
                    onClick={() => controller.startEditing()}
                    disabled={busy}
                  >
                    {isLegacy ? 'Подключить заново' : 'Заменить токен'}
                  </button>
                )}
                <button
                  type="button"
                  className={`${btn} text-destructive hover:bg-destructive/10 ml-auto`}
                  onClick={() => controller.requestDisconnect()}
                  disabled={busy || snapshot.confirmDisconnect}
                >
                  {snapshot.busy === 'disconnect' && (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  )}
                  Отключить
                </button>
              </div>

              {snapshot.confirmDisconnect && (
                <div
                  role="alertdialog"
                  aria-label="Подтверждение отключения"
                  className="rounded-md border border-destructive/40 bg-destructive/5 p-3 space-y-3"
                >
                  <div className="text-sm text-destructive">
                    Отключить Telegram-бота? Webhook будет снят в Telegram,
                    сохранённый токен удалён, бот перестанет отвечать клиентам.
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      className={`${btnPrimary} bg-destructive text-destructive-foreground hover:bg-destructive/90`}
                      onClick={() => void controller.confirmDisconnectAction()}
                      disabled={busy}
                    >
                      {snapshot.busy === 'disconnect' && (
                        <Loader2 className="w-4 h-4 animate-spin" />
                      )}
                      Отключить бота
                    </button>
                    <button
                      type="button"
                      className={btn}
                      onClick={() => controller.cancelDisconnect()}
                      disabled={busy}
                    >
                      Отмена
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          {freshState && showForm && (
            <div className="space-y-3">
              {!isConnected && (
                <p className="text-sm text-muted-foreground">
                  Создайте бота в @BotFather и вставьте выданный токен. Токен
                  хранится в зашифрованном виде и больше не показывается.
                </p>
              )}
              {snapshot.editing && (
                <p className="text-sm text-muted-foreground">
                  Введите новый токен. Прежний бот останется подключён, пока
                  webhook нового бота не будет подтверждён Telegram.
                </p>
              )}

              <TelegramTokenField
                showToken={snapshot.showToken}
                disabled={busy}
                clearNonce={snapshot.clearInputNonce}
                inputRef={inputRef}
                onChange={(value) => controller.setToken(value)}
                onToggleVisibility={() => controller.toggleShowToken()}
              />

              {snapshot.verified && snapshot.verifiedBot && (
                <div className="space-y-2">
                  <div className="flex items-center gap-2 text-sm text-green-600">
                    <CheckCircle2 className="w-4 h-4" /> Токен действителен. Это
                    ваш бот?
                  </div>
                  <BotCard bot={snapshot.verifiedBot} />
                </div>
              )}

              <div className="flex flex-wrap gap-2">
                {!snapshot.verified ? (
                  <button
                    type="button"
                    className={btnPrimary}
                    onClick={() => void controller.check()}
                    disabled={busy || !snapshot.hasToken}
                  >
                    {snapshot.busy === 'check' && (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    )}
                    Проверить токен
                  </button>
                ) : (
                  <button
                    type="button"
                    className={btnPrimary}
                    onClick={() => void controller.save()}
                    disabled={busy || !snapshot.canSave}
                  >
                    {snapshot.busy === 'connect' && (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    )}
                    {snapshot.editing
                      ? 'Заменить и настроить webhook'
                      : 'Подключить и настроить webhook'}
                  </button>
                )}
                {snapshot.editing && (
                  <button
                    type="button"
                    className={btn}
                    onClick={() => controller.cancelEditing()}
                    disabled={busy}
                  >
                    Отмена
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>,
    document.body
  );
}
