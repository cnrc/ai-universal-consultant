'use client';

import { useState } from 'react';
import { Key, Globe, Copy, CheckCircle } from 'lucide-react';
import { useWidget } from './hooks/use-widget';
import { ApiKeysTab } from './components/ApiKeysTab';
import { DomainsTab } from './components/DomainsTab';
import { CreateKeyModal } from './components/CreateKeyModal';
import { useToast } from '@/shared/hooks/use-toast';
import { DataState } from '@/shared/components/ui';

type TabType = 'keys' | 'domains';

const TABS: { id: TabType; label: string; icon: React.ReactNode }[] = [
  { id: 'keys', label: 'API-ключи', icon: <Key className="w-4 h-4" /> },
  { id: 'domains', label: 'Домены', icon: <Globe className="w-4 h-4" /> },
];

export function WidgetPage() {
  const { success, error } = useToast();
  const [activeTab, setActiveTab] = useState<TabType>('keys');
  const {
    apiKeys,
    domains,
    isKeysLoading,
    isDomainsLoading,
    isError,
    refetch,
    createKey,
    rotateKey,
    deleteKey,
    addDomain,
    deleteDomain,
    isCreating,
    isAddingDomain,
  } = useWidget({ includeDomains: activeTab === 'domains' });
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const [newKey, setNewKey] = useState<{ api_key: string; name: string } | null>(null);

  const handleGenerateKey = async (data: { agent_id: string; name: string }) => {
    const result = await createKey.mutateAsync(data);
    setNewKey({ api_key: result.api_key, name: result.name });

    try {
      await navigator.clipboard.writeText(result.api_key);
      success('Ключ скопирован в буфер обмена');
    } catch {
      // ignore
    }

    setTimeout(() => setNewKey(null), 30000);
  };

  const handleRotateKey = async (id: string) => {
    try {
      const result = await rotateKey.mutateAsync(id);
      setNewKey({ api_key: result.api_key, name: result.name });
      success('Ключ обновлён');

      try {
        await navigator.clipboard.writeText(result.api_key);
        success('Новый ключ скопирован в буфер обмена');
      } catch {
      }

      setTimeout(() => setNewKey(null), 30000);
    } catch {
      error('Ошибка при ротации ключа');
    }
  };

  const handleDeleteKey = async (id: string) => {
    if (!confirm('Удалить API-ключ?')) return;
    try {
      await deleteKey.mutateAsync(id);
      success('Ключ удалён');
    } catch {
      error('Ошибка при удалении ключа');
    }
  };

  const handleAddDomain = async (data: { api_key_id: string; domain_name: string }) => {
    await addDomain.mutateAsync(data);
  };

  const handleDeleteDomain = async (id: string) => {
    if (!confirm('Удалить домен?')) return;
    try {
      await deleteDomain.mutateAsync(id);
      success('Домен удалён');
    } catch {
      error('Ошибка при удалении домена');
    }
  };

  const handleCopyKey = (key: string) => {
    navigator.clipboard.writeText(key);
    success('Ключ скопирован');
  };

  const renderTab = () => {
    switch (activeTab) {
      case 'keys':
        if (isKeysLoading || isError) {
          return (
            <DataState
              isLoading={isKeysLoading}
              isError={isError}
              onRetry={refetch}
              loadingLabel="Загружаем API-ключи…"
              errorLabel="Не удалось загрузить API-ключи"
            />
          );
        }
        return (
          <>
            {newKey && (
              <div className="bg-green-50 border border-green-200 rounded-lg p-4 text-sm text-green-800 space-y-2">
                <div className="flex items-center gap-2">
                  <CheckCircle className="w-5 h-5 text-green-600" />
                  <p className="font-medium">Новый ключ создан!</p>
                </div>
                <code className="block font-mono text-xs bg-white/50 p-2 rounded break-all">
                  {newKey.api_key}
                </code>
                <p className="text-xs text-green-600">
                  Сохраните его сейчас — он не будет показан снова.
                </p>
                <button
                  onClick={() => handleCopyKey(newKey.api_key)}
                  className="text-xs text-green-700 hover:text-green-900 underline flex items-center gap-1"
                >
                  <Copy className="w-3 h-3" />
                  Копировать ключ
                </button>
              </div>
            )}
            <ApiKeysTab
              apiKeys={apiKeys}
              onGenerate={() => setIsCreateModalOpen(true)}
              onRevoke={handleDeleteKey}
              onRotate={handleRotateKey}
            />
            {isCreateModalOpen && (
              <CreateKeyModal
                open
                onOpenChange={setIsCreateModalOpen}
                onCreate={handleGenerateKey}
                isCreating={isCreating}
              />
            )}
          </>
        );
      case 'domains':
        if (isDomainsLoading || isError) {
          return (
            <DataState
              isLoading={isDomainsLoading}
              isError={isError}
              onRetry={refetch}
              loadingLabel="Загружаем домены…"
              errorLabel="Не удалось загрузить домены"
            />
          );
        }
        return (
          <DomainsTab
            domains={domains}
            apiKeys={apiKeys}
            onAdd={handleAddDomain}
            onDelete={handleDeleteDomain}
            isAdding={isAddingDomain}
          />
        );
      default:
        return null;
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Виджет сайта</h1>
        <p className="text-muted-foreground text-sm">
          Ключи доступа и разрешённые домены
        </p>
      </div>

      <div className="flex gap-6 border-b">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`flex items-center gap-2 pb-2 text-sm font-medium transition-colors border-b-2 ${
              activeTab === tab.id
                ? 'border-primary text-primary'
                : 'border-transparent text-muted-foreground hover:text-foreground'
            }`}
          >
            {tab.icon}
            {tab.label}
          </button>
        ))}
      </div>

      {renderTab()}
    </div>
  );
}
