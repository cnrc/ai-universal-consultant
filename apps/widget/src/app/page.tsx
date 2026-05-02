import { MainScreen } from "@/features/mainpage/main-screen"
import { Header } from "@/features/mainpage/components/header";

export default function HomePage() {
  return (
    <div className="flex flex-col h-full bg-background border-border border-2 overflow-hidden mx-2 my-4 max-w-200">
      <Header/>
      <MainScreen />
    </div>
  )
}