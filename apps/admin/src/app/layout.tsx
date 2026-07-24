import "./globals.css";
import { Geist } from "next/font/google";
import { cn } from "@/shared/lib/utils";
import QueryProvider from "@/providers/query-provider"; 
import { SidebarProvider } from "@/providers/sidebar-provider"; 
import { Toaster } from "sonner";
import { TenantProvider } from "@/providers/TenantProvider";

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
          <TenantProvider>
            <SidebarProvider>
              {children}
              <Toaster position="bottom-right" richColors />
            </SidebarProvider>
          </TenantProvider>
        </QueryProvider>
      </body>
    </html>
  );
}