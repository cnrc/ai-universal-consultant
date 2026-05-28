'use client'
import { useSidebar } from "@/providers/sidebar-provider";
import { cn } from "@/shared/lib/utils";

export function Sidebar(){
    const { isOpen } = useSidebar();
    return(
        <aside className={cn(
      "fixed bg-secondary h-screen transition-all duration-300 overflow-hidden text-2xl border-border border-2 mx-1 z-50",
      isOpen ? "h-64 w-64 p-4" : "w-0 p-0 border-0"
    )}>
        <div  className="border-border border-2">Главная</div>
        <div  className="border-border border-2">Аналитика</div>
        </aside>
    )
    
}