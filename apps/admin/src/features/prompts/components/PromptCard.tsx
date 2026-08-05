import { Edit, Trash2, Eye, FileText } from 'lucide-react';
import { Card, CardContent } from '@/shared/components/ui';
import { Prompt } from '../hooks/use-prompts';

interface PromptCardProps {
  prompt: Prompt;
  onEdit?: (prompt: Prompt) => void;
  onDelete?: (id: string) => void;
  onView?: (prompt: Prompt) => void;
}

export function PromptCard({ prompt, onEdit, onDelete, onView }: PromptCardProps) {
  const formatDate = (date: string) => {
    return new Date(date).toLocaleDateString('ru-RU', {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
    });
  };

  const truncateText = (text: string, maxLength: number = 120) => {
    if (text.length <= maxLength) return text;
    return text.slice(0, maxLength) + '...';
  };

  return (
    <Card className="hover:shadow-md transition-shadow">
      <CardContent className="pt-6">
        <div className="flex justify-between items-start">
          <div className="flex items-start gap-3">
            <div className="w-9 h-9 rounded-md bg-primary/10 text-primary flex items-center justify-center shrink-0 mt-0.5">
              <FileText className="w-4 h-4" />
            </div>
            <div>
              <h3 className="font-semibold">{prompt.name}</h3>
              <p className="text-xs text-muted-foreground">ID: {prompt.customer_id.slice(0, 8)}...</p>
            </div>
          </div>
          <div className="flex gap-1">
            {onView && (
              <button
                onClick={() => onView(prompt)}
                className="p-1 rounded hover:bg-muted transition-colors"
                aria-label="Просмотр"
              >
                <Eye className="w-4 h-4" />
              </button>
            )}
            {onEdit && (
              <button
                onClick={() => onEdit(prompt)}
                className="p-1 rounded hover:bg-muted transition-colors"
                aria-label="Редактировать"
              >
                <Edit className="w-4 h-4" />
              </button>
            )}
            {onDelete && (
              <button
                onClick={() => onDelete(prompt.id)}
                className="p-1 rounded hover:bg-muted transition-colors text-destructive"
                aria-label="Удалить"
              >
                <Trash2 className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>

        <p className="text-sm text-muted-foreground mt-3 leading-relaxed">
          {truncateText(prompt.template_text)}
        </p>

        <div className="flex justify-between items-center mt-3 pt-3 border-t text-xs text-muted-foreground">
          <span>Обновлён {formatDate(prompt.updated_at)}</span>
          <span>{prompt.template_text.length} символов</span>
        </div>
      </CardContent>
    </Card>
  );
}