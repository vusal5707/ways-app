import { useEffect } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Toaster } from "sonner";
import { api, type Me } from "./lib/api";
import { Logo } from "./components/ui";
import Layout from "./components/Layout";
import Login from "./pages/Login";
import Home from "./pages/Home";
import Create from "./pages/Create";
import Library from "./pages/Library";
import Clips from "./pages/Clips";
import LinkVideo from "./pages/LinkVideo";
import Ugc from "./pages/Ugc";
import Tools from "./pages/Tools";
import Settings from "./pages/Settings";
import StylePage from "./pages/Style";
import Publications from "./pages/Publications";
import Scenarios from "./pages/Scenarios";
import ScenarioEdit from "./pages/ScenarioEdit";
import Trends from "./pages/Trends";
import Admin from "./pages/Admin";

export function useMe() {
  return useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/auth/me"), retry: false, staleTime: 60_000 });
}

export default function App() {
  const qc = useQueryClient();
  const me = useMe();

  useEffect(() => {
    const onLogout = () => qc.setQueryData(["me"], null);
    window.addEventListener("ways:logout", onLogout);
    return () => window.removeEventListener("ways:logout", onLogout);
  }, [qc]);

  useEffect(() => {
    const theme = me.data?.prefs.theme ?? "dark";
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme === "dark" ? "#08080a" : "#f6f6f8");
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [me.data?.prefs.theme]);

  const theme = me.data?.prefs.theme ?? "dark";
  const toaster = <Toaster position="top-center" richColors theme={theme} closeButton />;

  if (me.isLoading) {
    return (
      <div className="grid h-full place-items-center">
        <div className="animate-pulse"><Logo size={44} /></div>
      </div>
    );
  }
  if (!me.data) return <>{toaster}<Login /></>;
  const owner = me.data.role === "owner";

  return (
    <>
      {toaster}
      <Routes>
        <Route element={<Layout me={me.data} />}>
          <Route index element={<Home me={me.data} />} />
          <Route path="create" element={<Create me={me.data} />} />
          <Route path="clips" element={<Clips />} />
          <Route path="link-video" element={<LinkVideo />} />
          <Route path="ugc" element={<Ugc />} />
          <Route path="tools" element={<Tools me={me.data} />} />
          <Route path="library" element={<Library />} />
          <Route path="publications" element={<Publications />} />
          <Route path="scenarios" element={<Scenarios />} />
          <Route path="scenarios/:id" element={<ScenarioEdit />} />
          <Route path="trends" element={<Trends me={me.data} />} />
          <Route path="style" element={<StylePage />} />
          <Route path="settings" element={<Settings me={me.data} />} />
          {owner && <Route path="admin/*" element={<Admin />} />}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </>
  );
}
