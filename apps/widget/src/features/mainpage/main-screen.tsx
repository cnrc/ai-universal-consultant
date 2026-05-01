'use client'

export function MainScreen() {
  return (
    <div>

      {/* Контент виджета */}
      <main className="flex-1 p-4 min-h-100 flex items-center justify-center text-center">
        <div className="space-y-4">
          <p className="text-muted-foreground">Добро пожаловать! Чем я могу вам помочь?</p>
          <button className="bg-primary text-primary-foreground px-4 py-2 w-full">
            Начать чат
          </button>
        </div>
      </main>
    </div>
  )
}
