import "./globals.css";
import { Geist } from "next/font/google";
import { cn } from "@/shared/lib/utils";
import QueryProvider from "@/providers/query-provider";

const geist = Geist({subsets:['latin'],variable:'--font-sans'});

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="ru" className={cn("font-sans", geist.variable)}>
      <body className="bg-transparent antialiased overflow-hidden">
        <QueryProvider>
          {children}
        </QueryProvider>
      </body>
    </html>
  );
}
