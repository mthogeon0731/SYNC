import NavBar from "@/components/NavBar";
import Header from "@/components/Header";
import AuthGuard from "@/components/AuthGuard";
import { DateProvider } from "@/contexts/DateContext";
import { PushSubscriber } from "./PushSubscriber";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <AuthGuard>
      <DateProvider>
        <div className="flex h-screen overflow-hidden">
          <NavBar />
          <div className="flex-1 flex flex-col h-full relative overflow-hidden">
            <Header />
            <PushSubscriber />
            <main className="flex-1 relative overflow-hidden">
              {children}
            </main>
          </div>
        </div>
      </DateProvider>
    </AuthGuard>
  );
}
