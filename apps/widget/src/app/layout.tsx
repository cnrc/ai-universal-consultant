import "./globals.css";
import { GeistSans } from "geist/font/sans";
import { cn } from "@/shared/lib/utils";
import QueryProvider from "@/providers/query-provider";

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="ru" className={cn("font-sans", GeistSans.variable)}>
      <body className="bg-transparent antialiased overflow-hidden">
        <QueryProvider>
          {children}
        </QueryProvider>
      </body>
    </html>
  );
}
