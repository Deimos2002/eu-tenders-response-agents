import "@fontsource-variable/familjen-grotesk";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, Link, Navigate, Outlet, RouterProvider, ScrollRestoration } from "react-router-dom";
import { BidPage } from "./BidPage";
import "./index.css";
import { TendersPage } from "./TendersPage";
import { french, t } from "./text";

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
  function read(lang: string) {
    try { localStorage.setItem("lang", lang); } catch { /* storage is blocked: the address carries the choice */ }
    const next = new URL(location.href);
    next.searchParams.set("lang", lang);
    location.assign(next); // a page that is half edited asks first, as for any other way out
  }
  return (
    <>
      <header className="top">
        <Link to="/" viewTransition className="brand">{t("Bid review")}</Link>
        <button className="link" lang={french ? "en" : "fr"} onClick={() => read(french ? "en" : "fr")}>{french ? "English" : "Français"}</button>
        <select aria-label={t("Theme")} value={theme} onChange={(e) => choose(e.target.value)}>
          <option value="">{t("Device theme")}</option>
          <option value="light">{t("Light theme")}</option>
          <option value="dark">{t("Dark theme")}</option>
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
}], { basename: import.meta.env.BASE_URL });

document.title = t("Bid review");
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
