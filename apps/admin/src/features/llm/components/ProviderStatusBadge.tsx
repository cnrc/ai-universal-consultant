import { cn } from '@/shared/lib/utils';

interface ProviderStatusBadgeProps {
  providerType: string;
}

const PROVIDER_COLORS: Record<string, string> = {
  openai: 'bg-emerald-100 text-emerald-800',
  gigachat: 'bg-blue-100 text-blue-800',
  yandex: 'bg-purple-100 text-purple-800',
  other: 'bg-gray-100 text-gray-800',
};

export function ProviderStatusBadge({ providerType }: ProviderStatusBadgeProps) {
  return (
    <span
      className={cn(
        'inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium',
        PROVIDER_COLORS[providerType] || PROVIDER_COLORS.other
      )}
    >
      {providerType}
    </span>
  );
}