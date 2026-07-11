'use client'

import { useState, useEffect } from 'react'
import { MainScreen } from "@/features/mainpage/main-screen"
import { Header } from "@/features/mainpage/components/header"

export default function HomePage() {
  const [apiKey, setApiKey] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const scriptTag = document.currentScript || document.querySelector('script[data-api-key]');
    const productionKey = scriptTag?.getAttribute('data-api-key');
    if (productionKey) {
      setApiKey(productionKey);
      return;
    }
    const devKey = process.env.NEXT_PUBLIC_WIDGET_API_KEY;
    if (devKey) {
      setApiKey(devKey);
      return;
    }
    setError("Критическая ошибка конфигурации: Widget API Key не найден.");
  }, [])
  if (error) {
    return (
      <div className="flex items-center justify-center h-full min-h-100 bg-destructive/5 p-4 text-center">
        <div className="p-4 bg-background border border-destructive/20 rounded-xl shadow-sm">
          <p className="text-xs font-semibold text-destructive">{error}</p>
        </div>
      </div>
    );
  }

  if (!apiKey) {
    return (
      <div className="flex items-center justify-center h-full bg-background">
        <div className="animate-pulse text-xs text-muted-foreground">Инициализация...</div>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-150 w-95 bg-background border-2 border-border rounded-2xl overflow-hidden shadow-2xl mx-auto my-8">
      <Header />
      <MainScreen apiKey={apiKey} />
    </div>
  )
}
