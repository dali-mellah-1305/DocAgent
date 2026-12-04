import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, StrictMode, Suspense, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Outlet, Route, Routes } from "react-router";
import { Toaster } from "sonner";
import { session } from "./lib/api";
import { AppFrame } from "./components/AppFrame";
import { Spinner } from "./components/ui";
import { fr } from "./i18n/fr";
import { HomePage } from "./pages/HomePage";
import { LoginPage } from "./pages/LoginPage";
import { useUi } from "./stores/ui";
import "./styles/globals.css";
import "./styles/workspace.css";

const DocumentPage = lazy(async () => ({ default: (await import("./pages/DocumentPage")).DocumentPage }));
const ProposalPage = lazy(async () => ({ default: (await import("./pages/ProposalPage")).ProposalPage }));

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});

function Protected() {
  return session.get() ? <Outlet /> : <Navigate to="/login" replace />;
}

function App() {
  const theme = useUi((state) => state.theme);
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);
  return (
    <>
      <Suspense fallback={<AppFrame><main><Spinner label={fr.common.loading} /></main></AppFrame>}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route element={<Protected />}>
            <Route path="/" element={<HomePage />} />
            <Route path="/documents/:id" element={<DocumentPage />} />
            <Route path="/documents/:id/proposals/:versionId" element={<ProposalPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
      <Toaster theme={theme} position="bottom-center" closeButton />
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
