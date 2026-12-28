// Хук и провайдер живут в src/providers/auth-provider.tsx, чтобы всё
// приложение использовало одно состояние авторизации и один таймер проверки
// токена. Здесь оставлен реэкспорт для существующих импортов.
export { AuthProvider, useAuth } from '@/providers/auth-provider';
