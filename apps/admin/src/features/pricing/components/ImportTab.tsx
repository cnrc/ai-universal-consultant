import { useState } from 'react';
import { Upload, Plus, X } from 'lucide-react';
import { Card, CardContent } from '@/shared/components/ui';

export function ImportTab() {
  const [whitelist, setWhitelist] = useState<string[]>([
    'https://pricelist.romashka-retail.ru',
    'https://cdn.techservice-plus.com',
    'https://files.sever-clinic.ru',
  ]);
  const [newDomain, setNewDomain] = useState('');
  const [importUrl, setImportUrl] = useState('');

  const addDomain = () => {
    if (newDomain && !whitelist.includes(newDomain)) {
      setWhitelist([...whitelist, newDomain]);
      setNewDomain('');
    }
  };

  const removeDomain = (domain: string) => {
    setWhitelist(whitelist.filter((d) => d !== domain));
  };

  const handleImport = () => {
    console.log('Import from:', importUrl);
  };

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
              <button
                onClick={handleImport}
                className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 transition-colors"
              >
                <Upload className="w-4 h-4 inline mr-2" />
                Импортировать
              </button>
            </div>
          </div>

          <div className="space-y-2">
            <p className="text-sm font-medium">Допустимые домены для загрузки</p>
            <div className="flex flex-wrap gap-2">
              {whitelist.map((domain) => (
                <span
                  key={domain}
                  className="inline-flex items-center gap-1.5 px-3 py-1 bg-muted rounded-full text-sm"
                >
                  <span className="font-mono text-xs">{domain}</span>
                  <button
                    onClick={() => removeDomain(domain)}
                    className="p-0.5 rounded hover:bg-muted-foreground/20 transition-colors"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </span>
              ))}
            </div>
            <div className="flex gap-2">
              <input
                type="url"
                placeholder="https://example.com"
                value={newDomain}
                onChange={(e) => setNewDomain(e.target.value)}
                className="flex-1 px-3 py-1.5 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              />
              <button
                onClick={addDomain}
                className="px-3 py-1.5 border rounded-lg text-sm hover:bg-muted transition-colors"
              >
                <Plus className="w-4 h-4" />
              </button>
            </div>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="p-6 space-y-2">
          <h3 className="font-medium">Статус последней задачи</h3>
          <div className="flex items-center gap-3">
            <span className="font-mono text-sm bg-muted px-3 py-1 rounded">task_c81f2e</span>
            <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-blue-100 text-blue-800">
              <span className="w-1.5 h-1.5 rounded-full bg-blue-500 animate-pulse mr-1.5" />
              Обрабатывается
            </span>
          </div>
          <p className="text-xs text-muted-foreground">
            Импорт обычно занимает 1–3 минуты в зависимости от размера файла.
          </p>
        </CardContent>
      </Card>
    </div>
  );
}