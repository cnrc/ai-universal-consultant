import { useState, useEffect, useRef } from 'react';
import { Upload, Plus, X } from 'lucide-react';
import { Card, CardContent, Button } from '@/shared/components/ui';
import { useToast } from '@/shared/hooks/use-toast';
import { usePricing } from '../hooks/use-pricing';

type ImportStatus = 'idle' | 'pending' | 'processing' | 'completed' | 'failed';

export function ImportTab() {
  const { 
    importPrices, 
    getImportStatus, 
    isImporting,
    whitelist,
    addToWhitelist,
    removeFromWhitelist,
    refetchWhitelist,
  } = usePricing(undefined, {
    products: false,
    services: false,
    prices: false,
    whitelist: true,
  });
  
  const { error: toastError, success: toastSuccess } = useToast();
  
  const [newDomain, setNewDomain] = useState('');
  const [importUrl, setImportUrl] = useState('');
  const [taskId, setTaskId] = useState<string | null>(null);
  const [status, setStatus] = useState<ImportStatus>('idle');
  const [statusMessage, setStatusMessage] = useState('');
  const [isAddingDomain, setIsAddingDomain] = useState(false);
  const [isRemovingDomain, setIsRemovingDomain] = useState(false);
  const pollIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const pollTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    refetchWhitelist();
    return () => {
      if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
      if (pollTimeoutRef.current) clearTimeout(pollTimeoutRef.current);
    };
  }, []);

  const addDomain = async () => {
    if (!newDomain) return;
    
    try {
      new URL(newDomain);
    } catch {
      toastError?.('Введите корректный URL (например, https://example.com)');
      return;
    }

    if (whitelist.data?.includes(newDomain)) {
      toastError?.('Этот домен уже в списке');
      return;
    }

    setIsAddingDomain(true);
    try {
      await addToWhitelist.mutateAsync(newDomain);
      toastSuccess?.('Домен добавлен в список разрешенных');
      setNewDomain('');
    } catch (error) {
      console.error('Add domain error:', error);
      toastError?.('Ошибка добавления домена');
    } finally {
      setIsAddingDomain(false);
    }
  };

  const removeDomain = async (domain: string) => {
    setIsRemovingDomain(true);
    try {
      await removeFromWhitelist.mutateAsync(domain);
      toastSuccess?.('Домен удален из списка разрешенных');
    } catch (error) {
      console.error('Remove domain error:', error);
      toastError?.('Ошибка удаления домена');
    } finally {
      setIsRemovingDomain(false);
    }
  };

  const handleImport = async () => {
    if (!importUrl) {
      toastError?.('Введите ссылку на файл');
      return;
    }

    try {
      const url = new URL(importUrl);
      const origin = url.origin;
      
      const whitelistData = whitelist.data || [];
      if (!whitelistData.includes(origin)) {
        toastError?.(`Домен ${origin} не входит в список разрешенных`);
        return;
      }
    } catch {
      toastError?.('Некорректный URL');
      return;
    }

    try {
      const result = await importPrices.mutateAsync({ file_url: importUrl });
      
      toastSuccess?.('Импорт запущен');
      
      if (result.task_id) {
        setTaskId(result.task_id);
        setStatus('pending');
        setStatusMessage('Задача поставлена в очередь');
        pollStatus(result.task_id);
      }
    } catch (error) {
      console.error('Import error:', error);
      toastError?.('Ошибка запуска импорта');
    }
  };

  const stopPolling = () => {
    if (pollIntervalRef.current) {
      clearInterval(pollIntervalRef.current);
      pollIntervalRef.current = null;
    }
    if (pollTimeoutRef.current) {
      clearTimeout(pollTimeoutRef.current);
      pollTimeoutRef.current = null;
    }
  };

  const pollStatus = async (taskId: string) => {
    stopPolling();
    const interval = setInterval(async () => {
      // Скрытая вкладка не создаёт лишних запросов.
      if (typeof document !== 'undefined' && document.hidden) return;
      try {
        const result = await getImportStatus.mutateAsync(taskId);
        
        const currentStatus = result.status as ImportStatus;
        setStatus(currentStatus);
        
        if (currentStatus === 'completed') {
          setStatusMessage('Импорт успешно завершен!');
          stopPolling();
          toastSuccess?.('Импорт завершен');
        } else if (currentStatus === 'failed') {
          setStatusMessage(`Ошибка: ${result.error || 'Неизвестная ошибка'}`);
          stopPolling();
          toastError?.('Импорт завершился с ошибкой');
        } else if (currentStatus === 'processing') {
          setStatusMessage('Обработка файла...');
        } else if (currentStatus === 'pending') {
          setStatusMessage('В очереди...');
        }
      } catch (error) {
        console.error('Status check error:', error);
        stopPolling();
      }
    }, 3000);
    pollIntervalRef.current = interval;
    pollTimeoutRef.current = setTimeout(stopPolling, 300000);
  };

  const getStatusBadge = () => {
    switch (status) {
      case 'pending':
        return (
          <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400">
            <span className="w-1.5 h-1.5 rounded-full bg-yellow-500 animate-pulse mr-1.5" />
            В очереди
          </span>
        );
      case 'processing':
        return (
          <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400">
            <span className="w-1.5 h-1.5 rounded-full bg-blue-500 animate-pulse mr-1.5" />
            Обрабатывается
          </span>
        );
      case 'completed':
        return (
          <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400">
            <span className="w-1.5 h-1.5 rounded-full bg-green-500 mr-1.5" />
            Завершен
          </span>
        );
      case 'failed':
        return (
          <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400">
            <span className="w-1.5 h-1.5 rounded-full bg-red-500 mr-1.5" />
            Ошибка
          </span>
        );
      default:
        return null;
    }
  };

  if (whitelist.isLoading) {
    return (
      <div className="flex items-center justify-center min-h-50">
        <div className="animate-pulse text-muted-foreground">Загрузка...</div>
      </div>
    );
  }

  const whitelistData = whitelist.data || [];

  return (
    <div className="space-y-6 max-w-2xl">
      <Card>
        <CardContent className="p-6 space-y-4">
          <h3 className="font-medium">Импорт прайс-листа по ссылке</h3>
          <div className="space-y-2">
            <label className="text-sm font-medium">HTTPS-ссылка на файл (CSV/XLSX)</label>
            <div className="flex gap-2">
              <input
                type="url"
                placeholder="https://example.com/pricelist.csv"
                value={importUrl}
                onChange={(e) => setImportUrl(e.target.value)}
                className="flex-1 px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              />
              <Button
                onClick={handleImport}
                disabled={isImporting || !importUrl}
              >
                <Upload className="w-4 h-4 inline mr-2" />
                {isImporting ? 'Импорт...' : 'Импортировать'}
              </Button>
            </div>
            <div className="text-xs text-muted-foreground">
              Поддерживаются форматы: .csv, .xlsx, .xls
            </div>
          </div>

          <div className="space-y-2">
            <p className="text-sm font-medium">Допустимые домены для загрузки</p>
            <div className="flex flex-wrap gap-2">
              {whitelistData.map((domain) => (
                <span
                  key={domain}
                  className="inline-flex items-center gap-1.5 px-3 py-1 bg-muted rounded-full text-sm"
                >
                  <span className="font-mono text-xs">{domain}</span>
                  <button
                    onClick={() => removeDomain(domain)}
                    disabled={isRemovingDomain}
                    className="p-0.5 rounded hover:bg-muted-foreground/20 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </span>
              ))}
              {whitelistData.length === 0 && (
                <span className="text-sm text-muted-foreground">
                  Нет разрешенных доменов
                </span>
              )}
            </div>
            <div className="flex gap-2">
              <input
                type="url"
                placeholder="https://example.com"
                value={newDomain}
                onChange={(e) => setNewDomain(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && addDomain()}
                className="flex-1 px-3 py-1.5 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              />
              <Button
                onClick={addDomain}
                disabled={isAddingDomain || !newDomain}
                variant="outline"
                size="sm"
              >
                <Plus className="w-4 h-4" />
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      {(taskId || status !== 'idle') && (
        <Card>
          <CardContent className="p-6 space-y-2">
            <h3 className="font-medium">Статус последней задачи</h3>
            <div className="flex items-center gap-3 flex-wrap">
              {taskId && (
                <span className="font-mono text-sm bg-muted px-3 py-1 rounded break-all">
                  {taskId}
                </span>
              )}
              {getStatusBadge()}
            </div>
            {statusMessage && (
              <p className="text-sm text-muted-foreground">{statusMessage}</p>
            )}
            <p className="text-xs text-muted-foreground">
              Импорт обычно занимает 1–3 минуты в зависимости от размера файла.
            </p>
            {(status === 'completed' || status === 'failed') && (
              <Button 
                variant="outline" 
                size="sm" 
                onClick={() => {
                  setStatus('idle');
                  setTaskId(null);
                  setStatusMessage('');
                }}
              >
                Очистить
              </Button>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}