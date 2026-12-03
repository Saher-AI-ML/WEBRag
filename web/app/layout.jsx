import "./style.css";

export const metadata = {
  title: "Website RAG",
  description: "Ask questions about a website and inspect its sources.",
};

export default function RootLayout({ children }) {
  return <html lang="en"><body>{children}</body></html>;
}
