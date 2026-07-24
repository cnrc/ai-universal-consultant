'use client';

import { useState, useEffect } from 'react';
import { X } from 'lucide-react';

interface EditOrganizationDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialData: {
    id: string;
    name: string;
    description: string;
    status: 'active' | 'archived';
  };
  onSubmit: (data: { name: string; description: string; status: 'active' | 'archived' }) => void;
  isSubmitting: boolean;
}

export function EditOrganizationDialog({
  open,
  onOpenChange,
  initialData,
  onSubmit,
  isSubmitting,
}: EditOrganizationDialogProps) {
  const [name, setName] = useState(initialData.name);
  const [description, setDescription] = useState(initialData.description);
  const [status, setStatus] = useState<'active' | 'archived'>(initialData.status);

  useEffect(() => {
    if (open) {
      setName(initialData.name);
      setDescription(initialData.description);
      setStatus(initialData.status);
    }
  }, [open, initialData]);

  if (!open) return null;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSubmit({ name: name.trim(), description: description.trim(), status });
  };

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">Редактировать организацию</h2>
          <button
            onClick={() => onOpenChange(false)}
            className="p-1 rounded hover:bg-muted transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-4 space-y-4">
          <div className="space-y-2">
            <label htmlFor="edit-org-name" className="text-sm font-medium">
              Название организации
            </label>
            <input
              id="edit-org-name"
              type="text"
              placeholder="Например: ООО «Ромашка Ритейл»"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
              required
              autoFocus
            />
          </div>

          <div className="space-y-2">
            <label htmlFor="edit-org-desc" className="text-sm font-medium">
              Описание
            </label>
            <textarea
              id="edit-org-desc"
              placeholder="Краткое описание организации"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full min-h-20 px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
            />
          </div>

          <div className="space-y-2">
            <label htmlFor="edit-org-status" className="text-sm font-medium">
              Статус
            </label>
            <select
              id="edit-org-status"
              value={status}
              onChange={(e) => setStatus(e.target.value as 'active' | 'archived')}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
            >
              <option value="active">Активна</option>
              <option value="archived">Архив</option>
            </select>
          </div>

          <div className="flex justify-end gap-2 pt-2 border-t">
            <button
              type="button"
              onClick={() => onOpenChange(false)}
              className="px-4 py-2 border rounded-lg text-sm hover:bg-muted transition-colors"
            >
              Отмена
            </button>
            <button
              type="submit"
              disabled={!name.trim() || isSubmitting}
              className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {isSubmitting ? 'Сохранение...' : 'Сохранить'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}