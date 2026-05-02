'use client'
import { useSidebar } from "@/providers/sidebar-provider";

export function Header() {
  const { toggle } = useSidebar();

  return (
    <header className="bg-secondary border-border border-2 grid grid-cols-12 items-center w-[99%] text-3xl py-4 my-1 mx-1 " >
      <button onClick={toggle} className=" border-border w-35 h-25 col-span-2 p-2">Боковая панель</button>
      <h1 className="text-foreground text-6xl col-span-10 flex justify-center"> Админ панель</h1>
    </header>
  )
}