import { useEffect, useRef, useState } from 'react';
import { Upload, FileSpreadsheet } from 'lucide-react';
import { Card, CardContent, Button } from '@/shared/components/ui';
import { useToast } from '@/shared/hooks/use-toast';
import { usePricing } from '../hooks/use-pricing';
import {
  pricingApi,
  type PriceImportPreview,
  type PriceImportStatus,
} from '../api/pricing-api';
import {
  IMPORT_ACCEPTED_EXTENSION,
  IMPORT_TEMPLATE_COLUMNS,
  formatRowError,
  isTerminalImportStatus,
  summarizeImportResult,
  validateImportFile,
  type ImportTaskStatus,
} from '../lib/import-flow';

const POLL_INTERVAL_MS = 2000;

const STATUS_BADGES: Record<ImportTaskStatus, { label: string; className: string; pulse: boolean }> = {
  pending: {
    label: 'В очереди',
    className: 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400',
    pulse: true,
  },
  processing: {
    label: 'Обрабатывается',
    className: 'bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400',
    pulse: true,
  },
  completed: {
    label: 'Завершён',
    className: 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400',
    pulse: false,
  },
  failed: {
    label: 'Ошибка',
    className: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400',
    pulse: false,
  },
  cancelled: {
    label: 'Отменён',
    className: 'bg-muted text-muted-foreground',
    pulse: false,
  },
};

function StatusBadge({ status }: { status: ImportTaskStatus }) {
  const badge = STATUS_BADGES[status];
  return (
    <span
      className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ${badge.className}`}
    >
      <span
        className={`w-1.5 h-1.5 rounded-full bg-current mr-1.5 ${badge.pulse ? 'animate-pulse' : ''}`}
      />
      {badge.label}
    </span>
  );
}

function Stat({ label, value, tone }: { label: string; value: number; tone?: 'danger' }) {
  return (
    <div className="rounded-lg border p-3">
      <div className={`text-2xl font-semibold ${tone === 'danger' && value > 0 ? 'text-red-600' : ''}`}>
        {value}
      </div>
      <div className="text-xs text-muted-foreground">{label}</div>
    </div>
  );
}

export function ImportTab() {
  const { uploadImport, confirmImport, isUploadingImport, isConfirmingImport, invalidatePricing } =
    usePricing();
  const { error: toastError, success: toastSuccess } = useToast();

  const fileInputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<PriceImportPreview | null>(null);
  const [taskId, setTaskId] = useState<string | null>(null);
  const [task, setTask] = useState<PriceImportStatus | null>(null);

  // Актуальные колбэки для эффекта опроса (иначе он перезапускался бы на каждый рендер).
  const onFinishedRef = useRef<(status: PriceImportStatus) => void>(() => {});
  onFinishedRef.current = (status) => {
    if (status.status === 'completed') {
      toastSuccess?.('Импорт завершён');
      invalidatePricing();
    } else if (status.status === 'failed') {
      toastError?.('Импорт завершился с ошибкой');
    }
  };

  // Опрос статуса задачи, пока она не завершится или вкладку не закроют.
  useEffect(() => {
    if (!taskId) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const tick = async () => {
      try {
        const status = await pricingApi.getImportStatus(taskId);
        if (cancelled) return;
        setTask(status);
        if (isTerminalImportStatus(status.status)) {
          onFinishedRef.current(status);
          return;
        }
      } catch (error) {
        console.error('Status check error:', error);
        if (cancelled) return;
      }
      timer = setTimeout(tick, POLL_INTERVAL_MS);
    };
    tick();

    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [taskId]);

  const reset = () => {
    setFile(null);
    setPreview(null);
    setTaskId(null);
    setTask(null);
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const handleFileChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const selected = event.target.files?.[0] ?? null;
    setPreview(null);
    if (!selected) {
      setFile(null);
      return;
    }
    const problem = validateImportFile(selected);
    if (problem) {
      toastError?.(problem);
      setFile(null);
      event.target.value = '';
      return;
    }
    setFile(selected);
  };

  const handleUpload = async () => {
    if (!file) return;
    try {
      setPreview(await uploadImport.mutateAsync(file));
    } catch (error) {
      toastError?.(error instanceof Error ? error.message : 'Не удалось проверить файл');
    }
  };

  const handleConfirm = async () => {
    if (!preview) return;
    try {
      const result = await confirmImport.mutateAsync(preview.import_id);
      toastSuccess?.('Импорт поставлен в очередь');
      setTask(null);
      setTaskId(result.task_id);
    } catch (error) {
      toastError?.(error instanceof Error ? error.message : 'Не удалось запустить импорт');
    }
  };

  const importing = taskId !== null;
  const hasErrors = !!preview && preview.error_rows > 0;

  return (
    <div className="space-y-6 max-w-3xl">
      {!importing && (
        <Card>
          <CardContent className="p-6 space-y-4">
            <h3 className="font-medium">Импорт прайс-листа из файла</h3>

            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept={`${IMPORT_ACCEPTED_EXTENSION},application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`}
                  onChange={handleFileChange}
                  className="hidden"
                  data-testid="price-import-file"
                />
                <Button variant="outline" onClick={() => fileInputRef.current?.click()}>
                  <FileSpreadsheet className="w-4 h-4 inline mr-2" />
                  {file ? 'Выбрать другой файл' : 'Выбрать файл .xlsx'}
                </Button>
                {file && <span className="text-sm font-mono break-all">{file.name}</span>}
              </div>
              <Button onClick={handleUpload} disabled={!file || isUploadingImport}>
                <Upload className="w-4 h-4 inline mr-2" />
                {isUploadingImport ? 'Проверка файла...' : 'Проверить файл'}
              </Button>
            </div>

            <div className="text-xs text-muted-foreground space-y-1">
              <p>Формат: .xlsx, до 10 МБ. Данные прайса не меняются, пока вы не подтвердите импорт.</p>
              <p>
                Колонки (первая строка):{' '}
                <span className="font-mono">{IMPORT_TEMPLATE_COLUMNS.join(', ')}</span>. Порядок
                любой, лишние колонки игнорируются.
              </p>
              <ul className="list-disc pl-5 space-y-0.5">
                <li>
                  <span className="font-mono">type</span> — обязательно: product (товар) или service
                  (услуга), только латиницей.
                </li>
                <li>
                  <span className="font-mono">sku</span> — артикул, обязателен для product,
                  уникален в файле, до 100 символов.
                </li>
                <li>
                  <span className="font-mono">name</span> — обязательно, до 255 символов (для
                  service по названию обновляется существующая услуга).
                </li>
                <li>
                  <span className="font-mono">price</span> — обязательно: число от 0, не более двух
                  знаков после запятой.
                </li>
                <li>
                  <span className="font-mono">currency</span> — код из трёх букв (RUB, USD, EUR),
                  по умолчанию RUB.
                </li>
                <li>
                  <span className="font-mono">description</span>,{' '}
                  <span className="font-mono">category</span> (до 100 символов),{' '}
                  <span className="font-mono">unit</span> (только товар, до 50),{' '}
                  <span className="font-mono">duration_minutes</span> (только услуга, целое число
                  минут) — необязательно.
                </li>
              </ul>
            </div>
          </CardContent>
        </Card>
      )}

      {preview && !importing && (
        <Card>
          <CardContent className="p-6 space-y-4">
            <h3 className="font-medium">
              Предпросмотр: <span className="font-mono text-sm">{preview.file_name}</span>
            </h3>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <Stat label="Всего строк" value={preview.total_rows} />
              <Stat label="Новых" value={preview.new_rows} />
              <Stat label="Обновляется" value={preview.update_rows} />
              <Stat label="С ошибками" value={preview.error_rows} tone="danger" />
            </div>

            {preview.ignored_columns.length > 0 && (
              <p className="text-xs text-muted-foreground">
                Игнорируемые колонки: {preview.ignored_columns.join(', ')}
              </p>
            )}

            {hasErrors && (
              <div className="space-y-2">
                <p className="text-sm text-red-600">
                  Импорт невозможен: исправьте файл и загрузите его заново. Частичный импорт не
                  выполняется.
                </p>
                <ul
                  className="max-h-64 overflow-auto rounded-lg border divide-y text-sm"
                  data-testid="price-import-errors"
                >
                  {preview.errors.map((error, index) => (
                    <li key={`${error.row}-${error.column}-${index}`} className="px-3 py-2">
                      {formatRowError(error)}
                    </li>
                  ))}
                </ul>
                {preview.errors_truncated && (
                  <p className="text-xs text-muted-foreground">
                    Показаны не все ошибки — исправьте эти и проверьте файл снова.
                  </p>
                )}
              </div>
            )}

            <div className="flex flex-wrap gap-2">
              <Button
                onClick={handleConfirm}
                disabled={!preview.can_confirm || isConfirmingImport}
              >
                {isConfirmingImport ? 'Запуск...' : 'Подтвердить импорт'}
              </Button>
              <Button variant="outline" onClick={reset}>
                Загрузить другой файл
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {importing && (
        <Card>
          <CardContent className="p-6 space-y-3">
            <h3 className="font-medium">Статус импорта</h3>
            <div className="flex items-center gap-3 flex-wrap">
              <span className="font-mono text-sm bg-muted px-3 py-1 rounded break-all">{taskId}</span>
              <StatusBadge status={task?.status ?? 'pending'} />
            </div>

            {task && !isTerminalImportStatus(task.status) && (
              <p className="text-sm text-muted-foreground">
                {task.status === 'processing' ? 'Запись данных...' : 'В очереди...'}
                {typeof task.progress === 'number' && task.progress > 0 ? ` ${task.progress}%` : ''}
              </p>
            )}
            {task?.status === 'completed' && (
              <p className="text-sm">
                {summarizeImportResult(task.result) ?? 'Импорт успешно завершён.'}
              </p>
            )}
            {task?.status === 'failed' && (
              <p className="text-sm text-red-600">
                Ошибка: {task.error || 'Неизвестная ошибка'}. Данные прайса не изменены.
              </p>
            )}

            {task && isTerminalImportStatus(task.status) && (
              <div className="flex gap-2">
                {task.status === 'failed' && preview && (
                  <Button
                    onClick={() => {
                      setTaskId(null);
                      setTask(null);
                    }}
                    variant="outline"
                    size="sm"
                  >
                    Вернуться к предпросмотру
                  </Button>
                )}
                <Button variant="outline" size="sm" onClick={reset}>
                  Новый импорт
                </Button>
              </div>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
