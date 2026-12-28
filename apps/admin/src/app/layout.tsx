import "./globals.css";
import { GeistSans } from "geist/font/sans";
import { cn } from "@/shared/lib/utils";
import QueryProvider from "@/providers/query-provider"; 
import { SidebarProvider } from "@/providers/sidebar-provider"; 
import { Toaster } from "sonner";
import { TenantProvider } from "@/providers/TenantProvider";
import { AuthProvider } from "@/providers/auth-provider";

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="ru" className={cn("font-sans", GeistSans.variable)}>
      <body>
        <QueryProvider>
          <AuthProvider>
            <TenantProvider>
              <SidebarProvider>
                {children}
                <Toaster position="bottom-right" richColors />
              </SidebarProvider>
            </TenantProvider>
          </AuthProvider>
        </QueryProvider>
      </body>
    </html>
  );
}