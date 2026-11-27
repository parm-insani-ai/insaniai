import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Insani",
  description: "Agentic construction commerce marketplace",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body
        style={{
          margin: 0,
          fontFamily:
            '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
          background: "#0b0d10",
          color: "#e6e7ea",
          minHeight: "100vh",
        }}
      >
        {children}
      </body>
    </html>
  );
}
