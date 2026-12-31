import "@fontsource-variable/familjen-grotesk";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, Link, Navigate, Outlet, RouterProvider, ScrollRestoration } from "react-router-dom";
import { BidPage } from "./BidPage";
import "./index.css";
import { TendersPage } from "./TendersPage";

const queryClient = new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false, retry: 1 } } });

function Layout() {
  const root = document.documentElement;
  const [theme, setTheme] = useState(root.dataset.theme ?? "");
  function choose(next: string) {
    if (next) root.dataset.theme = next;
    else delete root.dataset.theme;
    try { localStorage.setItem("theme", next); } catch { /* storage is blocked: the choice lasts for this visit */ }
    setTheme(next);
  }
  return (
    <>
      <header className="top">
        <Link to="/" viewTransition className="brand">Bid review</Link>
        <a href="https://github.com/Deimos2002/eu-tenders-response-agents">Source</a>
        <select aria-label="Theme" value={theme} onChange={(e) => choose(e.target.value)}>
          <option value="">Device theme</option>
          <option value="light">Light theme</option>
          <option value="dark">Dark theme</option>
        </select>
      </header>
      <Outlet />
      <ScrollRestoration />
    </>
  );
}

// A data router: the declarative one does not run view transitions.
const router = createBrowserRouter([{
  element: <Layout />,
  children: [
    { path: "/", element: <TendersPage /> },
    { path: "/bids/:id", element: <BidPage /> },
    { path: "*", element: <Navigate to="/" replace /> },
  ],
}]);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
