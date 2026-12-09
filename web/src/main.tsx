import "@fontsource-variable/hanken-grotesk";
import "@fontsource-variable/newsreader/opsz.css";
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
  const [light, setLight] = useState(root.dataset.theme === "light");
  function toggle() {
    const theme = light ? "dark" : "light";
    const apply = () => { root.dataset.theme = theme; };
    if (document.startViewTransition) document.startViewTransition(apply);
    else apply();
    try { localStorage.setItem("theme", theme); } catch { /* storage is blocked: the choice lasts for this visit */ }
    setLight(!light);
  }
  return (
    <>
      <header className="top">
        <Link to="/" viewTransition className="brand">Bid review</Link>
        <a href="https://github.com/Deimos2002/eu-tenders-response-agents">Source code</a>
        <button className="quiet" onClick={toggle}>{light ? "Dark" : "Light"} theme</button>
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
