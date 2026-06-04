'use client';

import { useEffect } from 'react';
import { Button } from '@/shared/components/ui/button'; 

interface ErrorProps {
  error: Error & { digest?: string };
  reset: () => void;
}

export default function Error({ error, reset }: ErrorProps) {
  useEffect(() => {
    if (process.env.NODE_ENV !== 'production') {
      console.error(error);
    }
  }, [error]);

  return (
    <div className="flex min-h-screen w-full flex-col items-center justify-center gap-4 p-8">
      <h2 className="text-lg font-bold">Что-то пошло не так</h2>
      <p className="text-sm text-gray-500">Произошла непредвиденная ошибка.</p>
      <Button onClick={() => reset()}>Попробовать снова</Button>
    </div>
  );
}
