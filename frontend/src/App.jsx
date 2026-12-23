import React, { useEffect, useState } from "react";
import { Menu } from "lucide-react";
import Sidebar, { NAV_ITEMS } from "./components/Sidebar";
import { api } from "./api/client";
import OverviewPage from "./pages/OverviewPage";
import IncrementalityPage from "./pages/IncrementalityPage";
import CampaignsPage from "./pages/CampaignsPage";
import CitiesPage from "./pages/CitiesPage";
import AnomaliesPage from "./pages/AnomaliesPage";
import AnalystPage from "./pages/AnalystPage";
import QuestionsPage from "./pages/QuestionsPage";
import ReportsPage from "./pages/ReportsPage";
import RestaurantPortalPage from "./pages/RestaurantPortalPage";
import BudgetOptimizerPage from "./pages/BudgetOptimizerPage";

const PAGES = {
  overview: OverviewPage,
  incrementality: IncrementalityPage,
  campaigns: CampaignsPage,
  cities: CitiesPage,
  anomalies: AnomaliesPage,
  optimizer: BudgetOptimizerPage,
  analyst: AnalystPage,
  questions: QuestionsPage,
  reports: ReportsPage,
  restaurant: RestaurantPortalPage,
};

export default function App() {
  const [activePage, setActivePage] = useState("overview");
  const [mobileOpen, setMobileOpen] = useState(false);
  const [apiStatus, setApiStatus] = useState("checking");

  useEffect(() => {
    api
      .health()
      .then((res) => setApiStatus(res.status))
      .catch(() => setApiStatus("error"));
  }, []);

  const ActiveComponent = PAGES[activePage] || OverviewPage;
  const activeLabel = NAV_ITEMS.find((i) => i.id === activePage)?.label || "Overview";

  return (
    <div className="flex h-screen overflow-hidden bg-slate-50">
      <Sidebar
        activePage={activePage}
        onSelect={setActivePage}
        apiStatus={apiStatus}
        mobileOpen={mobileOpen}
        onClose={() => setMobileOpen(false)}
      />

      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        <header className="lg:hidden bg-white border-b border-slate-200 px-4 py-3 flex items-center justify-between shrink-0">
          <div className="flex items-center gap-3">
            <button
              onClick={() => setMobileOpen(true)}
              className="p-1.5 rounded-lg border border-slate-200 text-slate-700"
              aria-label="Open navigation"
            >
              <Menu className="w-5 h-5" />
            </button>
            <span className="text-sm font-bold text-slate-900">AdTruth AI · {activeLabel}</span>
          </div>
        </header>

        <main className="flex-1 overflow-y-auto p-5 lg:p-8">
          <div className="max-w-7xl mx-auto">
            <ActiveComponent />
          </div>
        </main>
      </div>
    </div>
  );
}
