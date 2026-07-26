import { useState, useEffect } from 'react';
import { X } from 'lucide-react';
import { Service } from '../hooks/use-pricing';

interface ServiceModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSave: (data: { name: string; description?: string; category?: string; duration_minutes?: number }) => Promise<void>;
  initialData?: Service | null;
}

export function ServiceModal({ isOpen, onClose, onSave, initialData }: ServiceModalProps) {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [category, setCategory] = useState('');
  const [durationMinutes, setDurationMinutes] = useState<number | string>(30);
  const [isLoading, setIsLoading] = useState(false);

  useEffect(() => {
    if (initialData) {
      setName(initialData.name || '');
      setDescription(initialData.description || '');
      setCategory(initialData.category || '');
      setDurationMinutes(initialData.duration_minutes || 30);
    } else {
      setName('');
      setDescription('');
      setCategory('');
      setDurationMinutes(30);
    }
  }, [initialData, isOpen]);

  if (!isOpen) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    
    let duration: number | undefined = undefined;
    if (durationMinutes !== '' && durationMinutes !== null && durationMinutes !== undefined) {
      const parsed = typeof durationMinutes === 'string' ? parseInt(durationMinutes) : durationMinutes;
      const MAX_INT = 2147483647;
      if (parsed > MAX_INT) {
        alert('Длительность не может превышать 2 147 483 647 минут');
        return;
      }
      if (parsed < 0) {
        alert('Длительность не может быть отрицательной');
        return;
      }
      duration = parsed;
    }
    
    setIsLoading(true);
    try {
      await onSave({
        name: name.trim(),
        description: description.trim(),
        category: category.trim(),
        duration_minutes: duration,
      });
      onClose();
    } catch (error) {
      console.error('Failed to save service:', error);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-background rounded-lg shadow-lg w-full max-w-md">
        <div className="flex items-center justify-between p-4 border-b">
          <h2 className="text-lg font-semibold">{initialData ? 'Редактировать услугу' : 'Создать услугу'}</h2>
          <button onClick={onClose} className="p-1 rounded hover:bg-muted transition-colors">
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          <div className="space-y-2">
            <label className="text-sm font-medium">Название *</label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Введите название услуги"
              required
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
            />
          </div>

          <div className="space-y-2">
            <label className="text-sm font-medium">Категория</label>
            <input
              type="text"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              placeholder="Сервис, Консультация..."
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
            />
          </div>

          <div className="space-y-2">
            <label className="text-sm font-medium">Длительность (минуты)</label>
            <input
              type="number"
              value={durationMinutes}
              onChange={(e) => setDurationMinutes(e.target.value)}
              min={0}
              max={2147483647}
              step={1}
              placeholder="30"
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary"
            />
            <div className="text-[10px] text-muted-foreground">
              Максимальное значение: 2 147 483 647
            </div>
          </div>

          <div className="space-y-2">
            <label className="text-sm font-medium">Описание</label>
            <textarea
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Описание услуги..."
              rows={3}
              className="w-full px-3 py-2 border rounded-lg text-sm bg-background focus:outline-none focus:ring-2 focus:ring-primary resize-none"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2 border-t">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 border rounded-lg text-sm hover:bg-muted transition-colors"
            >
              Отмена
            </button>
            <button
              type="submit"
              disabled={!name.trim() || isLoading}
              className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {isLoading ? 'Сохранение...' : (initialData ? 'Сохранить' : 'Создать')}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}