import { useState, useEffect, memo } from 'react';
import { Card, CardContent, CardHeader, CardTitle, Input, Label, Button } from '@/shared/components/ui';
import { useSettings } from '../hooks/use-settings';
import { useToast } from '@/shared/hooks/use-toast';

export const OrganizationSection = memo(function OrganizationSection() {
  const { success, error } = useToast();
  const { organization, updateOrganization, isUpdating } = useSettings();
  const [name, setName] = useState(organization.name);
  const [description, setDescription] = useState(organization.description);
  const [status, setStatus] = useState(organization.status);
  const [isDirty, setIsDirty] = useState(false);

  useEffect(() => {
    if (!isDirty) {
      setName(organization.name);
      setDescription(organization.description);
      setStatus(organization.status);
    }
  }, [organization, isDirty]);
  const handleFieldChange = () => {
    if (!isDirty) setIsDirty(true);
  };

  const handleSave = async () => {
    if (!organization.id) {
      error('Организация не выбрана');
      return;
    }

    try {
      await updateOrganization.mutateAsync({
        id: organization.id,
        data: { 
          name: name.trim(), 
          description: description.trim(), 
          status 
        },
      });
      setIsDirty(false);
      success('Настройки организации сохранены');
    } catch (err) {
      console.error('❌ Ошибка сохранения:', err);
      error('Ошибка при сохранении настроек');
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm font-medium text-muted-foreground uppercase tracking-wider">
          Настройки организации
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor="org-name">Название организации</Label>
          <Input
            id="org-name"
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              handleFieldChange();
            }}
            disabled={!organization.id || isUpdating}
            placeholder="Введите название организации"
          />
        </div>

        <div className="space-y-2">
          <Label htmlFor="org-desc">Описание</Label>
          <textarea
            id="org-desc"
            value={description}
            onChange={(e) => {
              setDescription(e.target.value);
              handleFieldChange();
            }}
            disabled={!organization.id || isUpdating}
            placeholder="Введите описание организации"
            className="w-full min-h-20 px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-50"
          />
        </div>

        <div className="space-y-2">
          <Label htmlFor="org-status">Статус</Label>
          <select
            id="org-status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as 'active' | 'archived');
              handleFieldChange();
            }}
            disabled={!organization.id || isUpdating}
            className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-50"
          >
            <option value="active">Активна</option>
            <option value="archived">Архив</option>
          </select>
        </div>

        <Button 
          onClick={handleSave} 
          disabled={!organization.id || isUpdating || !name.trim() || !isDirty} 
          className="mt-2"
        >
          {isUpdating ? 'Сохранение...' : 'Сохранить изменения'}
        </Button>
      </CardContent>
    </Card>
  );
});