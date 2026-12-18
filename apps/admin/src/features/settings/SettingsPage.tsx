'use client';

import { useSettings } from './hooks/use-settings';
import { ProfileSection } from './components/ProfileSection';
import { OrganizationSection } from './components/OrganizationSection';
import { ManagersSection } from '@/features/managers/components/ManagersSection';
import { TechnicalSection } from './components/TechnicalSection';
import { DangerZone } from './components/DangerZone';
import { DataState } from '@/shared/components/ui';
import { usePagePerformance } from '@/shared/hooks/use-page-performance';
import { PagePerfProfiler } from '@/shared/components/ui/PagePerfProfiler';

export function SettingsPage() {
  const { isLoading, isError, refetch } = useSettings();

  usePagePerformance('settings', isLoading);

  return (
    <PagePerfProfiler id="settings">
    <div className="space-y-6 max-w-2xl">
      <div>
        <h1 className="text-2xl font-bold">Настройки</h1>
        <p className="text-muted-foreground text-sm">
          Управление настройками профиля и организации
        </p>
      </div>

      {/* Профиль и технические данные не зависят от загрузки организации. */}
      <ProfileSection />

      {isLoading || isError ? (
        <DataState
          isLoading={isLoading}
          isError={isError}
          onRetry={refetch}
          loadingLabel="Загружаем настройки…"
          errorLabel="Не удалось загрузить настройки организации"
        />
      ) : (
        <OrganizationSection />
      )}

      <ManagersSection />
      <TechnicalSection />
      {!isLoading && !isError && <DangerZone />}
    </div>
    </PagePerfProfiler>
  );
}
