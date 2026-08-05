'use client';

import { useSettings } from './hooks/use-settings';
import { ProfileSection } from './components/ProfileSection';
import { OrganizationSection } from './components/OrganizationSection';
import { TechnicalSection } from './components/TechnicalSection';
import { DangerZone } from './components/DangerZone';

export function SettingsPage() {
  const { isLoading } = useSettings();

  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-[60vh]">
        <div className="animate-pulse text-muted-foreground">Загрузка...</div>
      </div>
    );
  }

  return (
    <div className="space-y-6 max-w-2xl">
      <div>
        <h1 className="text-2xl font-bold">Настройки</h1>
        <p className="text-muted-foreground text-sm">
          Управление настройками профиля и организации
        </p>
      </div>

      <ProfileSection />
      <OrganizationSection />
      <TechnicalSection />
      <DangerZone />
    </div>
  );
}