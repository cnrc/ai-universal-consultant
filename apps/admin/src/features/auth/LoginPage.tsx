import { Suspense } from 'react';
import { LoginForm } from './components/LoginForm';
import { Icon } from '@/shared/components/ui/Icons';

interface LoginPageProps {
  searchParams?: {
    redirect?: string;
  };
}

export function LoginPage({ searchParams }: LoginPageProps) {
  const redirectUrl = searchParams?.redirect || '/dashboard';

  return (
    <div className="min-h-screen flex items-center justify-center bg-background p-4">
      <div className="w-full max-w-100">
        <div className="flex justify-center mb-8">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-primary flex items-center justify-center text-primary-foreground font-bold text-lg">
              AI
            </div>
            <span className="font-semibold text-lg text-foreground">
              AI Universal Consultant
            </span>
          </div>
        </div>

        <Suspense fallback={<LoginFormSkeleton />}>
          <LoginForm redirectUrl={redirectUrl} />
        </Suspense>

        <div className="mt-6 pt-4 border-t border-border flex items-center justify-center gap-2 text-xs text-muted-foreground">
          <Icon name="Lock" className="h-3 w-3" />
          <span>Доступ защищён и журналируется</span>
        </div>
      </div>
    </div>
  );
}

function LoginFormSkeleton() {
  return (
    <div className="rounded-xl border border-border bg-card shadow-sm p-6 space-y-4">
      <div className="space-y-1">
        <div className="h-6 w-32 bg-muted animate-pulse rounded" />
        <div className="h-4 w-48 bg-muted animate-pulse rounded" />
      </div>
      <div className="space-y-4">
        <div className="space-y-2">
          <div className="h-4 w-12 bg-muted animate-pulse rounded" />
          <div className="h-10 w-full bg-muted animate-pulse rounded" />
        </div>
        <div className="space-y-2">
          <div className="h-4 w-12 bg-muted animate-pulse rounded" />
          <div className="h-10 w-full bg-muted animate-pulse rounded" />
        </div>
        <div className="h-10 w-full bg-muted animate-pulse rounded" />
      </div>
    </div>
  );
}