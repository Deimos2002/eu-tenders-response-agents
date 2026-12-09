import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Navigate, Route, Routes } from "react-router-dom";
import { BidPage } from "./BidPage";
import { TendersPage } from "./TendersPage";
import "./index.css";

const queryClient = new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false, retry: 1 } } });

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <header className="top">
          <Link to="/">Bid review</Link>
          <a href="https://github.com/Deimos2002/eu-tenders-response-agents">Source and evaluation</a>
        </header>
        <main>
          <Routes>
            <Route path="/" element={<TendersPage />} />
            <Route path="/bids/:id" element={<BidPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
