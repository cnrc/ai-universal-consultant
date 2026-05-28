import { Header } from "@/shared/components/header";
import "./globals.css";
import { Geist } from "next/font/google";
import { cn } from "@/shared/lib/utils";
import QueryProvider from "@/providers/query-provider"; 
import { SidebarProvider }  from "@/providers/sidebar-provider"; 
import { Sidebar } from "@/shared/components/sidebar";

const geist = Geist({subsets:['latin'],variable:'--font-sans'});


export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="ru" className={cn("font-sans", geist.variable)}>
      <body>
         <QueryProvider>
          <SidebarProvider>
            <Header/>
             <Sidebar/>
            {children}
          </SidebarProvider>
        </QueryProvider>
      </body>
    </html>
  );
}
