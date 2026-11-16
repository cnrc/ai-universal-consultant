'use client';

import { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, Eye, EyeOff, Loader2, RefreshCw, Send, X } from 'lucide-react';
import { useToast } from '@/shared/hooks/use-toast';
import { extractApiErrorMessage } from '@/shared/lib/schemas';
import { useTelegramConnection } from '../hooks/use-telegram-connection';
import type { TelegramBotInfo, TelegramConnectionState } from '../api/telegram-api';
import { isBotTokenFormatValid, normalizeBotToken } from '../lib/token';

interface TelegramConnectionDialogProps {
  agentId: string;
  agentName: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

const btn =
  'inline-flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium rounded-md border hover:bg-muted transition-colors disabled:opacity-50 disabled:cursor-not-allowed';
const btnPrimary =
  'inline-flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium rounded-md bg-primary text-primary-foreground hover:bg-primary/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed';

function BotCard({ bot, masked }: { bot: TelegramBotInfo | null; masked?: string | null }) {
  if (!bot) return null;
  return (
    <div className="rounded-lg border p-3 text-sm space-y-1">
      <div className="font-medium">{bot.first_name || 'Без имени'}</div>
      {bot.username && <div className="text-muted-foreground">@{bot.username}</div>}
      {bot.bot_id > 0 && <div className="text-xs text-muted-foreground">ID: {bot.bot_id}</div>}
      {masked && <div className="text-xs text-muted-foreground font-mono">Токен: {masked}</div>}
    </div>
  );
}

function StatusBlock({ state }: { state: TelegramConnectionState }) {
  if (state.status === 'active') {
    return (
      <div className="flex items-start gap-2 text-sm text-green-600">
        <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0" />
        <div>
          Бот подключён, webhook настроен.
          {state.webhook.configured_at && (
            <div className="text-xs text-muted-foreground">
              Настроен: {new Date(state.webhook.configured_at).toLocaleString('ru-RU')}
            </div>
          )}
        </div>
      </div>
    );
  }
  return (
    <div className="flex items-start gap-2 text-sm text-destructive">
      <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
      <div>
        <div>Токен сохранён, но webhook не настроен — бот пока не получает сообщения.</div>
        {state.webhook.last_error && (
          <div className="mt-1 text-xs text-foreground/80">{state.webhook.last_error}</div>
        )}
      </div>
    </div>
  );
}

/**
 * Подключение Telegram-бота к агенту: ввод токена → проверка (getMe) →
 * подтверждение, что это нужный бот → сохранение и настройка webhook.
 *
 * Токен живёт только в локальном состоянии формы: очищается после успешного
 * сохранения, при закрытии диалога и при смене режима. В URL, localStorage,
 * toast и сообщения об ошибках он не попадает.
 */
export function TelegramConnectionDialog({
  agentId,
  agentName,
  open,
  onOpenChange,
}: TelegramConnectionDialogProps) {
  const { success, error } = useToast();
  const { stateQuery, checkToken, connect, retryWebhook, disconnect } = useTelegramConnection(
    agentId,
    open
  );

  const [token, setToken] = useState('');
  const [showToken, setShowToken] = useState(false);
  const [editing, setEditing] = useState(false);
  // Токен, который успешно прошёл проверку: «Сохранить» доступно только для него.
  const [verifiedToken, setVerifiedToken] = useState<string | null>(null);
  const [verifiedBot, setVerifiedBot] = useState<TelegramBotInfo | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const clearSecrets = () => {
    setToken('');
    setShowToken(false);
    setVerifiedToken(null);
    setVerifiedBot(null);
    setFormError(null);
    checkToken.reset();
    connect.reset();
  };

  useEffect(() => {
    // При закрытии диалога токен и результат проверки стираются.
    if (!open) {
      clearSecrets();
      setEditing(false);
    }
  }, [open]);

  if (!open) return null;

  const state = stateQuery.data;
  const isConnected = !!state && state.status !== 'not_connected';
  const showForm = !!state && (!isConnected || editing);
  const normalized = normalizeBotToken(token);
  const formatOk = isBotTokenFormatValid(token);
  const isVerified = verifiedToken !== null && verifiedToken === normalized;

  const handleTokenChange = (value: string) => {
    setToken(value);
    setFormError(null);
    // Любое изменение токена сбрасывает результат проверки.
    setVerifiedToken(null);
    setVerifiedBot(null);
  };

  const handleCheck = async () => {
    setFormError(null);
    if (!formatOk) {
      setFormError('Токен выглядит некорректно. Скопируйте его целиком из @BotFather.');
      return;
    }
    try {
      const result = await checkToken.mutateAsync(normalized);
      setVerifiedToken(normalized);
      setVerifiedBot(result.bot);
    } catch (err) {
      setVerifiedToken(null);
      setVerifiedBot(null);
      setFormError(extractApiErrorMessage(err, 'Не удалось проверить токен'));
    } finally {
      checkToken.reset();
    }
  };

  const handleSave = async () => {
    if (!isVerified) return;
    setFormError(null);
    try {
      const result = await connect.mutateAsync(normalized);
      clearSecrets();
      setEditing(false);
      if (result.status === 'active') {
        success('Telegram-бот подключён');
      } else {
        error('Токен сохранён, но webhook настроить не удалось');
      }
    } catch (err) {
      setFormError(extractApiErrorMessage(err, 'Не удалось подключить бота'));
      connect.reset();
    }
  };

  const handleRetry = async () => {
    try {
      const result = await retryWebhook.mutateAsync();
      if (result.status === 'active') success('Webhook настроен');
      else error('Webhook по-прежнему не настроен');
    } catch (err) {
      error(extractApiErrorMessage(err, 'Не удалось настроить webhook'));
    }
  };

  const handleDisconnect = async () => {
    if (!confirm('Отключить Telegram-бота? Токен будет удалён, бот перестанет отвечать.')) return;
    try {
      await disconnect.mutateAsync();
      clearSecrets();
      setEditing(false);
      success('Telegram-бот отключён');
    } catch (err) {
      error(extractApiErrorMessage(err, 'Не удалось отключить бота'));
    }
  };

  const close = () => onOpenChange(false);
  const busy =
    checkToken.isPending || connect.isPending || retryWebhook.isPending || disconnect.isPending;

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="telegram-dialog-title"
        className="bg-background rounded-lg shadow-lg w-full max-w-lg max-h-[90vh] overflow-y-auto"
      >
        <div className="flex items-center justify-between p-4 border-b">
          <div>
            <h2 id="telegram-dialog-title" className="text-lg font-semibold flex items-center gap-2">
              <Send className="w-5 h-5" /> Telegram-бот
            </h2>
            <p className="text-xs text-muted-foreground">Агент: {agentName}</p>
          </div>
          <button
            onClick={close}
            aria-label="Закрыть"
            className="p-1 rounded hover:bg-muted transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-4 space-y-4">
          {stateQuery.isLoading && (
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="w-4 h-4 animate-spin" /> Загружаем состояние…
            </div>
          )}

          {stateQuery.isError && (
            <div className="text-sm text-destructive space-y-2">
              <div>{extractApiErrorMessage(stateQuery.error, 'Не удалось загрузить состояние')}</div>
              <button className={btn} onClick={() => stateQuery.refetch()}>
                <RefreshCw className="w-4 h-4" /> Повторить
              </button>
            </div>
          )}

          {state && isConnected && (
            <div className="space-y-3">
              <BotCard bot={state.bot} masked={state.token_masked} />
              <StatusBlock state={state} />
              <div className="flex flex-wrap gap-2">
                {state.status === 'webhook_error' && (
                  <button className={btnPrimary} onClick={handleRetry} disabled={busy}>
                    {retryWebhook.isPending ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <RefreshCw className="w-4 h-4" />
                    )}
                    Повторить настройку webhook
                  </button>
                )}
                {!editing && (
                  <button className={btn} onClick={() => setEditing(true)} disabled={busy}>
                    Заменить токен
                  </button>
                )}
                <button
                  className={`${btn} text-destructive hover:bg-destructive/10 ml-auto`}
                  onClick={handleDisconnect}
                  disabled={busy}
                >
                  {disconnect.isPending && <Loader2 className="w-4 h-4 animate-spin" />}
                  Отключить
                </button>
              </div>
            </div>
          )}

          {showForm && (
            <div className="space-y-3">
              {!isConnected && (
                <p className="text-sm text-muted-foreground">
                  Создайте бота в @BotFather и вставьте выданный токен. Токен хранится в
                  зашифрованном виде и больше не показывается.
                </p>
              )}
              {editing && (
                <p className="text-sm text-muted-foreground">
                  Введите новый токен. Прежний будет заменён после успешной проверки.
                </p>
              )}

              <div className="space-y-2">
                <label htmlFor="telegram-bot-token" className="text-sm font-medium">
                  Bot Token
                </label>
                <div className="flex gap-2">
                  <input
                    id="telegram-bot-token"
                    name="telegram-bot-token"
                    type="text"
                    value={token}
                    onChange={(e) => handleTokenChange(e.target.value)}
                    autoComplete="off"
                    autoCorrect="off"
                    autoCapitalize="off"
                    spellCheck={false}
                    data-lpignore="true"
                    data-1p-ignore="true"
                    data-bwignore="true"
                    data-form-type="other"
                    placeholder="123456789:AA…"
                    className={`flex-1 px-3 py-2 border rounded-lg text-sm bg-background font-mono focus:outline-none focus:ring-2 focus:ring-primary ${
                      showToken ? '' : '[-webkit-text-security:disc]'
                    }`}
                  />
                  <button
                    type="button"
                    className={btn}
                    onClick={() => setShowToken((v) => !v)}
                    aria-label={showToken ? 'Скрыть токен' : 'Показать токен'}
                  >
                    {showToken ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
              </div>

              {formError && (
                <div role="alert" className="text-sm text-destructive">
                  {formError}
                </div>
              )}

              {isVerified && verifiedBot && (
                <div className="space-y-2">
                  <div className="flex items-center gap-2 text-sm text-green-600">
                    <CheckCircle2 className="w-4 h-4" /> Токен действителен. Это ваш бот?
                  </div>
                  <BotCard bot={verifiedBot} />
                </div>
              )}

              <div className="flex flex-wrap gap-2">
                {!isVerified ? (
                  <button
                    className={btnPrimary}
                    onClick={handleCheck}
                    disabled={busy || normalized.length === 0}
                  >
                    {checkToken.isPending && <Loader2 className="w-4 h-4 animate-spin" />}
                    Проверить токен
                  </button>
                ) : (
                  <button className={btnPrimary} onClick={handleSave} disabled={busy}>
                    {connect.isPending && <Loader2 className="w-4 h-4 animate-spin" />}
                    {editing ? 'Заменить и настроить webhook' : 'Подключить и настроить webhook'}
                  </button>
                )}
                {editing && (
                  <button
                    className={btn}
                    onClick={() => {
                      clearSecrets();
                      setEditing(false);
                    }}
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
    </div>
  );
}
