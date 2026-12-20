import type {
  TelegramBotInfo,
  TelegramConnectionState,
  TelegramTokenCheck,
} from '../api/telegram-api';
import { isBotTokenFormatValid, normalizeBotToken } from './token';

/**
 * Framework-agnostic контроллер диалога подключения Telegram-бота.
 *
 * Зачем отдельный класс:
 * - Bot Token хранится только в приватном поле (и в uncontrolled-input),
 *   НЕ попадает в React Query / mutation cache / snapshot / ошибки;
 * - все асинхронные результаты проверяются на актуальность (revision токена,
 *   epoch сессии/арендатора, номер запроса), поэтому устаревшая проверка не
 *   может примениться после редактирования/закрытия/смены tenant;
 * - таймаут/сетевая ошибка изменяющей операции не трактуется как успех или
 *   неудача: состояние перечитывается с сервера, токен очищается;
 * - при неудачной замене явно сообщается, что прежний бот остался подключён.
 */

export type TelegramBusyAction =
  | null
  | 'check'
  | 'connect'
  | 'retry'
  | 'verify'
  | 'disconnect';

export interface TelegramDialogSnapshot {
  hasToken: boolean;
  formatOk: boolean;
  showToken: boolean;
  editing: boolean;
  verified: boolean;
  verifiedBot: TelegramBotInfo | null;
  busy: TelegramBusyAction;
  error: string | null;
  notice: string | null;
  confirmDisconnect: boolean;
  /** Увеличивается, когда uncontrolled input нужно очистить. */
  clearInputNonce: number;
  canClose: boolean;
  canSave: boolean;
}

export interface TelegramDialogDeps {
  agentId: string;
  tenantId: string | null;
  getConnectionState: () => TelegramConnectionState | null | undefined;
  fetchConnectionState: () => Promise<TelegramConnectionState | null>;
  checkToken: (
    token: string,
    signal: AbortSignal
  ) => Promise<TelegramTokenCheck>;
  connectToken: (
    token: string,
    signal: AbortSignal
  ) => Promise<TelegramConnectionState>;
  retryWebhook: (signal: AbortSignal) => Promise<TelegramConnectionState>;
  verifyWebhook: (signal: AbortSignal) => Promise<TelegramConnectionState>;
  disconnect: (signal: AbortSignal) => Promise<TelegramConnectionState>;
  onState: (state: TelegramConnectionState) => void;
  onToast?: (kind: 'success' | 'error', message: string) => void;
  extractError?: (err: unknown, fallback?: string) => string;
  isAbortError?: (err: unknown) => boolean;
  isUncertainError?: (err: unknown) => boolean;
}

export const MSG_CHECK_FAILED = 'Не удалось проверить токен';
export const MSG_CONNECT_FAILED = 'Не удалось подключить бота';
export const MSG_REPLACE_FAILED =
  'Замена не выполнена — прежний бот остался подключён.';
export const MSG_TIMEOUT_RESULT_UNKNOWN =
  'Ответ не получен вовремя. Состояние не подтверждено — обновите данные и повторите.';
export const MSG_TIMEOUT_CONNECT_NO_CHANGE =
  'Ответ не получен вовремя. Состояние проверено: подключение не изменилось — попробуйте снова.';
export const MSG_TIMEOUT_CONNECT_APPLIED =
  'Ответ не получен вовремя, но состояние обновлено: изменения применены.';
export const MSG_TIMEOUT_CONNECT_REFRESH_FAILED =
  'Ответ не получен вовремя. Не удалось подтвердить результат — обновите состояние.';
export const MSG_TIMEOUT_DISCONNECT_ACTIVE =
  'Ответ не получен вовремя. Состояние проверено: бот всё ещё подключён (webhook не снят).';

function defaultExtractError(err: unknown, fallback = 'Что-то пошло не так'): string {
  if (err instanceof Error && err.message) return err.message;
  if (typeof err === 'string') return err;
  return fallback;
}

function defaultIsAbortError(err: unknown): boolean {
  return (
    err instanceof Error &&
    (err.name === 'ApiAbortError' ||
      err.name === 'AbortError' ||
      err.message === 'Запрос отменён.')
  );
}

function defaultIsUncertainError(err: unknown): boolean {
  if (!(err instanceof Error)) return false;
  return (
    err.name === 'ApiTimeoutError' ||
    err.name === 'TypeError' ||
    /fetch|network|networkerror|failed to fetch/i.test(err.message)
  );
}

function connectionApplied(
  previous: TelegramConnectionState | null | undefined,
  current: TelegramConnectionState | null | undefined
): boolean {
  if (!current) return false;
  const prev = previous ?? null;
  const prevConnected = !!prev && prev.status !== 'not_connected';
  const nowConnected = current.status !== 'not_connected';
  if (!prevConnected && nowConnected) return true;
  if (!prevConnected && !nowConnected) return false;
  if (prevConnected && nowConnected) {
    if (prev?.bot?.bot_id !== current.bot?.bot_id) return true;
    if (prev?.verified_at !== current.verified_at) return true;
    if (prev?.webhook.status !== current.webhook.status) return true;
    if (prev?.webhook.verified_at !== current.webhook.verified_at) return true;
    if (prev?.status !== current.status) return true;
  }
  return false;
}

export class TelegramDialogController {
  private deps: TelegramDialogDeps;
  private readonly listeners = new Set<() => void>();
  private disposed = false;
  private epoch = 0;
  private requestSeq = 0;
  private abortController: AbortController | null = null;

  private token = '';
  private revision = 0;
  private verifiedRevision = -1;
  private verifiedBot: TelegramBotInfo | null = null;
  private showToken = false;
  private editing = false;
  private busy: TelegramBusyAction = null;
  private error: string | null = null;
  private notice: string | null = null;
  private confirmDisconnect = false;
  private clearInputNonce = 0;
  private snapshot: TelegramDialogSnapshot;

  constructor(deps: TelegramDialogDeps) {
    this.deps = deps;
    this.snapshot = this.buildSnapshot();
  }

  // ---------------------------------------------------------------- store

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  getSnapshot = (): TelegramDialogSnapshot => this.snapshot;

  private buildSnapshot(): TelegramDialogSnapshot {
    const hasToken = this.token.length > 0;
    const formatOk = isBotTokenFormatValid(this.token);
    const verified =
      hasToken &&
      this.verifiedRevision === this.revision &&
      this.revision > 0;
    return {
      hasToken,
      formatOk,
      showToken: this.showToken,
      editing: this.editing,
      verified,
      verifiedBot: verified ? this.verifiedBot : null,
      busy: this.busy,
      error: this.error,
      notice: this.notice,
      confirmDisconnect: this.confirmDisconnect,
      clearInputNonce: this.clearInputNonce,
      canClose: this.busy === null,
      canSave: verified && this.busy === null,
    };
  }

  private emit(): void {
    this.snapshot = this.buildSnapshot();
    if (this.disposed) return;
    for (const listener of this.listeners) listener();
  }

  private redact(text: string, token?: string): string {
    let out = text;
    const secrets = new Set<string>();
    if (token) {
      secrets.add(token);
      secrets.add(normalizeBotToken(token));
    }
    if (this.token) {
      secrets.add(this.token);
      secrets.add(normalizeBotToken(this.token));
    }
    for (const secret of secrets) {
      if (secret) out = out.split(secret).join('••••');
    }
    return out;
  }

  private safeError(
    err: unknown,
    fallback: string,
    token?: string
  ): string {
    const extract = this.deps.extractError ?? defaultExtractError;
    return this.redact(extract(err, fallback), token);
  }

  private isAbort(err: unknown): boolean {
    const check = this.deps.isAbortError ?? defaultIsAbortError;
    return check(err);
  }

  private isUncertain(err: unknown): boolean {
    if (this.isAbort(err)) return false;
    const check = this.deps.isUncertainError ?? defaultIsUncertainError;
    return check(err);
  }

  private newRequest(): { controller: AbortController; seq: number; epoch: number } {
    if (this.abortController) this.abortController.abort();
    const controller = new AbortController();
    this.abortController = controller;
    return { controller, seq: ++this.requestSeq, epoch: this.epoch };
  }

  private isCurrent(
    request: { controller: AbortController; seq: number; epoch: number }
  ): boolean {
    return (
      !this.disposed &&
      request.seq === this.requestSeq &&
      request.epoch === this.epoch &&
      !request.controller.signal.aborted
    );
  }

  private finishRequest(controller: AbortController): void {
    if (this.abortController === controller) this.abortController = null;
  }

  private wipeToken(): void {
    this.token = '';
    this.revision += 1;
    this.verifiedRevision = -1;
    this.verifiedBot = null;
    this.showToken = false;
    this.clearInputNonce += 1;
  }

  private wipeAllForm(): void {
    this.wipeToken();
    this.editing = false;
    this.error = null;
    this.notice = null;
    this.confirmDisconnect = false;
  }

  private abortInFlight(): void {
    this.requestSeq += 1;
    if (this.abortController) {
      this.abortController.abort();
      this.abortController = null;
    }
  }

  private toast(kind: 'success' | 'error', message: string): void {
    this.deps.onToast?.(kind, message);
  }

  private async refreshStateSafe(): Promise<TelegramConnectionState | null> {
    const epochAtStart = this.epoch;
    try {
      const state = await this.deps.fetchConnectionState();
      if (state && !this.disposed && epochAtStart === this.epoch) {
        this.deps.onState(state);
      }
      return state ?? null;
    } catch {
      return null;
    }
  }

  // -------------------------------------------------------------- token UI

  setToken(value: string): void {
    if (this.busy !== null || this.disposed) return;
    if (value === this.token) return;
    this.token = value;
    this.revision += 1;
    this.verifiedRevision = -1;
    this.verifiedBot = null;
    this.error = null;
    this.notice = null;
    this.confirmDisconnect = false;
    this.emit();
  }

  toggleShowToken(): void {
    if (this.disposed) return;
    this.showToken = !this.showToken;
    this.emit();
  }

  startEditing(): void {
    if (this.busy !== null || this.disposed) return;
    this.wipeAllForm();
    this.editing = true;
    this.emit();
  }

  cancelEditing(): void {
    if (this.busy !== null || this.disposed) return;
    this.wipeAllForm();
    this.emit();
  }

  // ---------------------------------------------------------------- check

  async check(): Promise<void> {
    if (this.busy !== null || this.disposed) return;
    const raw = this.token;
    const normalized = normalizeBotToken(raw);
    if (!isBotTokenFormatValid(raw)) {
      this.error =
        'Токен выглядит некорректно. Скопируйте его целиком из @BotFather.';
      this.notice = null;
      this.emit();
      return;
    }
    const request = this.newRequest();
    const revisionAtStart = this.revision;
    this.busy = 'check';
    this.error = null;
    this.notice = null;
    this.confirmDisconnect = false;
    this.emit();
    try {
      const result = await this.deps.checkToken(normalized, request.controller.signal);
      if (!this.isCurrent(request)) return;
      if (revisionAtStart !== this.revision) return;
      this.verifiedRevision = revisionAtStart;
      this.verifiedBot = result.bot;
      this.busy = null;
      this.emit();
    } catch (err) {
      if (!this.isCurrent(request) || this.isAbort(err)) {
        if (this.isCurrent(request)) {
          this.busy = null;
          this.emit();
        }
        return;
      }
      this.verifiedRevision = -1;
      this.verifiedBot = null;
      this.busy = null;
      this.error = this.safeError(err, MSG_CHECK_FAILED, normalized);
      this.emit();
    } finally {
      this.finishRequest(request.controller);
    }
  }

  // ---------------------------------------------------------------- save

  async save(): Promise<void> {
    const snapshot = this.snapshot;
    if (
      this.busy !== null ||
      this.disposed ||
      !snapshot.verified ||
      !snapshot.canSave
    ) {
      return;
    }
    const raw = this.token;
    const normalized = normalizeBotToken(raw);
    const revisionAtStart = this.revision;
    const previousState = this.deps.getConnectionState() ?? null;
    const wasConnected =
      !!previousState && previousState.status !== 'not_connected';
    const request = this.newRequest();
    this.busy = 'connect';
    this.error = null;
    this.notice = null;
    this.confirmDisconnect = false;
    this.emit();
    try {
      const result = await this.deps.connectToken(
        normalized,
        request.controller.signal
      );
      if (!this.isCurrent(request) || revisionAtStart !== this.revision) return;
      this.deps.onState(result);
      this.wipeAllForm();
      this.busy = null;
      if (this.busy === null && result.webhook.cleanup_pending) {
        this.notice =
          'Новый бот подключён. Снятие webhook прежнего бота будет повторено автоматически.';
      }
      if (result.status === 'active') {
        this.toast(
          'success',
          wasConnected ? 'Telegram-бот заменён' : 'Telegram-бот подключён'
        );
      } else {
        this.toast(
          'error',
          wasConnected
            ? 'Замена не подтверждена: webhook нового бота не настроен'
            : 'Токен сохранён, но webhook настроить не удалось'
        );
      }
      this.emit();
    } catch (err) {
      if (!this.isCurrent(request) || this.isAbort(err)) {
        if (this.isCurrent(request)) {
          this.busy = null;
          this.emit();
        }
        return;
      }
      if (this.isUncertain(err)) {
        const refreshed = await this.refreshStateSafe();
        if (!this.isCurrent(request)) return;
        const applied = connectionApplied(previousState, refreshed);
        this.wipeAllForm();
        this.busy = null;
        if (!refreshed) {
          this.error = MSG_TIMEOUT_CONNECT_REFRESH_FAILED;
          this.toast('error', MSG_TIMEOUT_CONNECT_REFRESH_FAILED);
        } else if (applied) {
          this.notice = MSG_TIMEOUT_CONNECT_APPLIED;
          this.toast('success', MSG_TIMEOUT_CONNECT_APPLIED);
        } else {
          this.error = MSG_TIMEOUT_CONNECT_NO_CHANGE;
          this.toast('error', MSG_TIMEOUT_CONNECT_NO_CHANGE);
        }
        this.emit();
        return;
      }

      const safeMessage = this.safeError(err, MSG_CONNECT_FAILED, normalized);
      if (wasConnected) {
        // Прежний бот должен остаться на месте; перечитываем фактическое
        // состояние и явно показываем результат замены.
        const refreshed = await this.refreshStateSafe();
        if (!this.isCurrent(request)) return;
        this.busy = null;
        if (refreshed && connectionApplied(previousState, refreshed)) {
          this.wipeAllForm();
          this.notice = 'Состояние обновлено по данным сервера.';
          this.toast('success', 'Состояние подключения обновлено');
        } else {
          this.error = this.redact(
            safeMessage.includes(MSG_REPLACE_FAILED)
              ? safeMessage
              : `${MSG_REPLACE_FAILED} ${safeMessage}`
          );
          this.toast('error', this.error);
        }
        this.emit();
        return;
      }

      this.busy = null;
      this.error = safeMessage;
      this.emit();
    } finally {
      this.finishRequest(request.controller);
    }
  }

  // -------------------------------------------------- retry/verify webhook

  async retryWebhook(): Promise<void> {
    if (this.busy !== null || this.disposed) return;
    const request = this.newRequest();
    this.busy = 'retry';
    this.error = null;
    this.notice = null;
    this.confirmDisconnect = false;
    this.emit();
    try {
      const result = await this.deps.retryWebhook(request.controller.signal);
      if (!this.isCurrent(request)) return;
      this.deps.onState(result);
      this.busy = null;
      if (result.status === 'active') {
        this.toast('success', 'Webhook настроен');
      } else {
        this.toast('error', 'Webhook по-прежнему не настроен');
      }
      this.emit();
    } catch (err) {
      if (!this.isCurrent(request) || this.isAbort(err)) {
        if (this.isCurrent(request)) {
          this.busy = null;
          this.emit();
        }
        return;
      }
      if (this.isUncertain(err)) {
        const refreshed = await this.refreshStateSafe();
        if (!this.isCurrent(request)) return;
        this.busy = null;
        if (refreshed && refreshed.status === 'active') {
          this.notice = 'Состояние webhook подтверждено после ожидания.';
          this.toast('success', 'Webhook настроен');
        } else {
          this.error =
            'Ответ не получен вовремя. Состояние проверено: webhook не подтверждён.';
          this.toast('error', this.error);
        }
        this.emit();
        return;
      }
      const refreshed = await this.refreshStateSafe();
      if (!this.isCurrent(request)) return;
      this.busy = null;
      this.error = this.safeError(err, 'Не удалось настроить webhook');
      this.toast('error', this.error);
      if (refreshed) this.emit();
      else this.emit();
    } finally {
      this.finishRequest(request.controller);
    }
  }

  async verifyWebhook(): Promise<void> {
    if (this.busy !== null || this.disposed) return;
    const request = this.newRequest();
    this.busy = 'verify';
    this.error = null;
    this.notice = null;
    this.confirmDisconnect = false;
    this.emit();
    try {
      const result = await this.deps.verifyWebhook(request.controller.signal);
      if (!this.isCurrent(request)) return;
      this.deps.onState(result);
      this.busy = null;
      if (result.status === 'active') {
        this.toast('success', 'Webhook подтверждён Telegram');
      } else {
        this.toast(
          'error',
          result.webhook.last_error || 'Webhook не подтверждён Telegram'
        );
      }
      this.emit();
    } catch (err) {
      if (!this.isCurrent(request) || this.isAbort(err)) {
        if (this.isCurrent(request)) {
          this.busy = null;
          this.emit();
        }
        return;
      }
      this.busy = null;
      this.error = this.safeError(
        err,
        'Не удалось проверить состояние webhook'
      );
      this.toast('error', this.error);
      this.emit();
    } finally {
      this.finishRequest(request.controller);
    }
  }

  // ----------------------------------------------------------- disconnect

  requestDisconnect(): void {
    if (this.busy !== null || this.disposed) return;
    this.confirmDisconnect = true;
    this.error = null;
    this.notice = null;
    this.emit();
  }

  cancelDisconnect(): void {
    if (this.busy !== null || this.disposed) return;
    this.confirmDisconnect = false;
    this.emit();
  }

  async confirmDisconnectAction(): Promise<void> {
    if (this.busy !== null || this.disposed) return;
    const request = this.newRequest();
    this.busy = 'disconnect';
    this.confirmDisconnect = false;
    this.error = null;
    this.notice = null;
    this.emit();
    try {
      const result = await this.deps.disconnect(request.controller.signal);
      if (!this.isCurrent(request)) return;
      this.deps.onState(result);
      this.wipeAllForm();
      this.busy = null;
      this.toast('success', 'Telegram-бот отключён');
      this.emit();
    } catch (err) {
      if (!this.isCurrent(request) || this.isAbort(err)) {
        if (this.isCurrent(request)) {
          this.busy = null;
          this.emit();
        }
        return;
      }
      if (this.isUncertain(err)) {
        const refreshed = await this.refreshStateSafe();
        if (!this.isCurrent(request)) return;
        this.busy = null;
        if (refreshed && refreshed.status === 'not_connected') {
          this.wipeAllForm();
          this.toast('success', 'Telegram-бот отключён');
        } else {
          this.error = MSG_TIMEOUT_DISCONNECT_ACTIVE;
          this.toast('error', this.error);
        }
        this.emit();
        return;
      }
      const refreshed = await this.refreshStateSafe();
      if (!this.isCurrent(request)) return;
      this.busy = null;
      this.error = this.safeError(err, 'Не удалось отключить бота');
      this.toast('error', this.error);
      if (refreshed) {
        this.emit();
        return;
      }
      this.emit();
    } finally {
      this.finishRequest(request.controller);
    }
  }

  // -------------------------------------------------------- lifecycle/UI

  /** Закрытие диалога: во время запроса запрещено; иначе стирает секреты. */
  requestClose(): boolean {
    if (this.disposed) return true;
    if (this.busy !== null) return false;
    this.abortInFlight();
    this.wipeAllForm();
    this.emit();
    return true;
  }

  /** Смена tenant/агента: прервать запросы, стереть токен, результат устарел. */
  handleContextChange(agentId: string, tenantId: string | null): boolean {
    if (this.disposed) return true;
    if (this.deps.agentId === agentId && this.deps.tenantId === tenantId) {
      return false;
    }
    this.deps = { ...this.deps, agentId, tenantId };
    this.epoch += 1;
    this.abortInFlight();
    this.busy = null;
    this.wipeAllForm();
    this.emit();
    return true;
  }

  /**
   * Очистка при размонтировании/смене контекста без «убийства» контроллера:
   * безопасно для StrictMode (повторный mount эффекта в dev) — прерывает
   * запросы, стирает токен, но объект остаётся пригодным для новых действий.
   */
  release(): void {
    if (this.disposed) return;
    this.epoch += 1;
    this.abortInFlight();
    this.busy = null;
    this.wipeAllForm();
    this.emit();
  }

  /** Unmount: стереть токен и отменить незавершённые запросы. */
  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.epoch += 1;
    this.abortInFlight();
    this.busy = null;
    this.wipeAllForm();
    this.listeners.clear();
    this.snapshot = this.buildSnapshot();
  }
}
