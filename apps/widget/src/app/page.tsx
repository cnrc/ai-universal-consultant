'use client'

import { useState, useEffect } from 'react'
import { MainScreen } from "@/features/mainpage/main-screen"
import { Header } from "@/features/mainpage/components/header";

export default function HomePage() {
  const [apiKey, setApiKey] = useState<string | null>(null)

  useEffect(() => {
    const scriptTag = document.currentScript || document.querySelector('script[data-api-key]');
    const productionKey = scriptTag?.getAttribute('data-api-key');

    if (productionKey) {
      setApiKey(productionKey);
    } else {
      // Хардкод (для локальных тестов) — если тега скрипта нет, берем наш валидный дев-ключ
      setApiKey("wgt_live_a1b2c3d4e5f6g7h8_securetokenforwebwidget32bytes");
    }
  }, [])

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
