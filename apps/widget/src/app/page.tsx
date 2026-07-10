'use client'

import { MainScreen } from "@/features/mainpage/main-screen"
import { Header } from "@/features/mainpage/components/header";

export default function HomePage() {
  // 1. Получаем ключ (сейчас из переменных окружения, в будущем — из БД/конфига)
  const apiKey = process.env.NEXT_PUBLIC_WIDGET_API_KEY || "your-test-api-key-from-db";

  return (
    <div className="flex flex-col h-full bg-background border-border border-2 overflow-hidden mx-2 my-4 max-w-200">
      <Header />
      {/* 2. Пробрасываем ключ в основной экран фичи */}
      <MainScreen apiKey={apiKey} />
    </div>
  )
}
