import React, { useCallback, useEffect, useState } from "react";
import Sidebar from "./components/Sidebar.jsx";
import Toast from "./components/Toast.jsx";
import OverviewPage from "./pages/OverviewPage.jsx";
import PlatformsPage from "./pages/PlatformsPage.jsx";
import ProvidersPage from "./pages/ProvidersPage.jsx";
import KnowledgePage from "./pages/KnowledgePage.jsx";
import LearningPage from "./pages/LearningPage.jsx";
import PlaygroundPage from "./pages/PlaygroundPage.jsx";
import { api } from "./lib/api.js";

export default function App() {
  const [page, setPage] = useState("overview");
  const [platforms, setPlatforms] = useState([]);
  const [selectedId, setSelectedId] = useState("");
  const [toast, setToast] = useState(null);

  const notify = useCallback((message, type = "success") => {
    setToast({ message, type });
    setTimeout(() => setToast(null), 3600);
  }, []);

  const loadPlatforms = useCallback(
    async (preferId) => {
      try {
        const list = await api.listPlatforms();
        setPlatforms(list);
        if (preferId) {
          setSelectedId(preferId);
        } else if (list.length > 0 && !list.some((p) => p.id === selectedId)) {
          setSelectedId(list[0].id);
        } else if (list.length === 0) {
          setSelectedId("");
        }
      } catch (err) {
        notify(`Backend unreachable: ${err.message}`, "error");
      }
    },
    [notify, selectedId]
  );

  useEffect(() => {
    loadPlatforms();
  }, []);

  const selectedPlatform = platforms.find((p) => p.id === selectedId) || null;

  return (
    <div className="flex min-h-screen bg-slate-50">
      <Sidebar
        activePage={page}
        onNavigate={setPage}
        platforms={platforms}
        selectedId={selectedId}
        onSelectPlatform={setSelectedId}
      />

      <main className="flex-1 overflow-y-auto p-6 lg:p-8">
        <div className="mx-auto max-w-6xl">
          {page === "overview" && (
            <OverviewPage platform={selectedPlatform} onNavigate={setPage} notify={notify} />
          )}
          {page === "platforms" && (
            <PlatformsPage
              platforms={platforms}
              selectedPlatform={selectedPlatform}
              onRefresh={loadPlatforms}
              onSelect={setSelectedId}
              notify={notify}
            />
          )}
          {page === "providers" && <ProvidersPage platform={selectedPlatform} notify={notify} />}
          {page === "knowledge" && <KnowledgePage platform={selectedPlatform} notify={notify} />}
          {page === "learning" && <LearningPage platform={selectedPlatform} notify={notify} />}
          {page === "playground" && <PlaygroundPage platform={selectedPlatform} notify={notify} />}
        </div>
      </main>

      <Toast toast={toast} onClose={() => setToast(null)} />
    </div>
  );
}
