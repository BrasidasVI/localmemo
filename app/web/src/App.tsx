import * as React from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AskChatView } from "@/components/AskChatView";
import { ChatHeader } from "@/components/ChatHeader";
import { ChatSidebar } from "@/components/ChatSidebar";
import { ChatThread } from "@/components/ChatThread";
import {
  InspectorPanel,
  type InspectorView,
} from "@/components/InspectorPanel";
import { MatterDetailView } from "@/components/MatterDetailView";
import { MatterDialog } from "@/components/MatterDialog";
import { SettingsView } from "@/components/SettingsView";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { fetchEnv, fetchItem, fetchRuns } from "@/lib/api";
import { parseHash, replaceHash, type HashState } from "@/lib/hash-route";
import { reportUploads, useMattersStore, type Matter } from "@/lib/matters";
import { useLocalSettings } from "@/lib/settings";
import type { ReaderId, RunItemSummary } from "@/lib/types";

function useThemeState() {
  const [theme, setTheme] = React.useState<"light" | "dark">(() => {
    try {
      const saved = window.localStorage.getItem("savant-theme");
      if (saved === "light" || saved === "dark") return saved;
    } catch {
      // ignore storage errors
    }
    return "dark";
  });

  React.useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    try {
      window.localStorage.setItem("savant-theme", theme);
    } catch {
      // ignore storage errors
    }
  }, [theme]);

  const toggleTheme = React.useCallback(() => {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }, []);

  return { theme, toggleTheme };
}

export function App() {
  const queryClient = useQueryClient();
  const { theme, toggleTheme } = useThemeState();
  const { settings, updateSettings } = useLocalSettings();

  const [route, setRoute] = React.useState<HashState>(() =>
    parseHash(window.location.hash)
  );
  const [sidebarOpen, setSidebarOpen] = React.useState(true);
  const [inspectorOpen, setInspectorOpen] = React.useState(true);

  const {
    publicAuthorities,
    clientMatters,
    allMatters,
    progress: mapProgress,
    createMatter,
    addFiles,
    removeFile,
    updateMatter,
    deleteMatter,
    remapMatter,
    approveMatter,
    discardReview,
  } = useMattersStore();

  const [viewingMatterId, setViewingMatterId] = React.useState<string | null>(
    null
  );
  const [composerMatterId, setComposerMatterId] = React.useState<string | null>(
    null
  );
  const [matterDialogOpen, setMatterDialogOpen] = React.useState(false);
  const [dialogPrefillFiles, setDialogPrefillFiles] = React.useState<File[]>(
    []
  );

  const runsQuery = useQuery({
    queryKey: ["runs"],
    queryFn: fetchRuns,
  });

  const envQuery = useQuery({
    queryKey: ["env"],
    queryFn: fetchEnv,
  });

  const itemQuery = useQuery({
    queryKey: ["item", route.item?.run, route.item?.model, route.item?.id],
    queryFn: () =>
      fetchItem(route.item!.run, route.item!.model, route.item!.id),
    enabled: route.mode === "replay" && Boolean(route.item),
  });

  React.useEffect(() => {
    const onHashChange = () => {
      setViewingMatterId(null);
      setRoute(parseHash(window.location.hash));
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const readers = React.useMemo(
    () => (itemQuery.data ? Object.keys(itemQuery.data.readers) : []),
    [itemQuery.data]
  );

  const activeReader: ReaderId | null = React.useMemo(() => {
    if (route.tab?.startsWith("reader:")) {
      const r = route.tab.slice("reader:".length);
      if (readers.includes(r)) return r;
    }
    if (readers.includes("sonnet")) return "sonnet";
    return readers[0] ?? null;
  }, [route.tab, readers]);

  const inspectorView: InspectorView = React.useMemo(() => {
    if (route.tab === "memo") return "memo";
    if (route.tab === "sent") return "egress";
    return "overview";
  }, [route.tab]);

  React.useEffect(() => {
    if (route.src || route.tab === "memo" || route.tab === "sent") {
      setInspectorOpen(true);
    }
  }, [route.src, route.tab]);

  React.useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && route.src) {
        setRoute((prev) => {
          const next = { ...prev, src: null };
          replaceHash(next);
          return next;
        });
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [route.src]);

  const updateRoute = React.useCallback(
    (updater: (prev: HashState) => HashState) => {
      setRoute((prev) => {
        const next = updater(prev);
        replaceHash(next);
        return next;
      });
    },
    []
  );

  const handleNewResearch = React.useCallback(() => {
    setViewingMatterId(null);
    setComposerMatterId(null);
    updateRoute(() => ({
      mode: "ask",
      item: null,
      tab: null,
      src: null,
    }));
  }, [updateRoute]);

  const handleOpenSettings = React.useCallback(() => {
    setViewingMatterId(null);
    updateRoute(() => ({
      mode: "settings",
      item: null,
      tab: null,
      src: null,
    }));
  }, [updateRoute]);

  const handleSelectItem = React.useCallback(
    (item: RunItemSummary) => {
      setViewingMatterId(null);
      const defaultTab = item.readers.length
        ? `reader:${item.readers[0]}`
        : "memo";
      updateRoute(() => ({
        mode: "replay",
        item: { run: item.run, model: item.model, id: item.id },
        tab: defaultTab,
        src: null,
      }));
    },
    [updateRoute]
  );

  const handleSelectMatter = React.useCallback((matter: Matter) => {
    setViewingMatterId(matter.id);
  }, []);

  const handleStartResearchInMatter = React.useCallback(
    (matter: Matter) => {
      setComposerMatterId(matter.id);
      setViewingMatterId(null);
      updateRoute(() => ({
        mode: "ask",
        item: null,
        tab: null,
        src: null,
      }));
    },
    [updateRoute]
  );

  const handleOpenNewMatter = React.useCallback((prefillFiles?: File[]) => {
    setDialogPrefillFiles(prefillFiles ?? []);
    setMatterDialogOpen(true);
  }, []);

  const handleCreateMatter = React.useCallback(
    async (
      input: { name: string; matterNumber?: string; files: File[] },
      onUploaded?: (done: number) => void
    ) => {
      const created = await createMatter({
        name: input.name,
        matterNumber: input.matterNumber,
      });
      setComposerMatterId(created.id);
      setViewingMatterId(created.id);
      if (input.files.length > 0) {
        reportUploads(await addFiles(created.id, input.files, onUploaded));
      }
      return created;
    },
    [createMatter, addFiles]
  );

  const handleDeleteMatter = React.useCallback(
    async (matterId: string) => {
      await deleteMatter(matterId);
      setViewingMatterId((cur) => (cur === matterId ? null : cur));
      setComposerMatterId((cur) => (cur === matterId ? null : cur));
    },
    [deleteMatter]
  );

  const handleInspectorViewChange = React.useCallback(
    (nextView: InspectorView) => {
      setInspectorOpen(true);
      updateRoute((prev) => ({
        ...prev,
        tab:
          nextView === "memo"
            ? "memo"
            : nextView === "egress"
              ? "sent"
              : activeReader
                ? `reader:${activeReader}`
                : prev.tab,
      }));
    },
    [activeReader, updateRoute]
  );

  const handleOpenSource = React.useCallback(
    (key: string) => {
      setInspectorOpen(true);
      updateRoute((prev) => ({ ...prev, src: key }));
    },
    [updateRoute]
  );

  const handleCloseSource = React.useCallback(() => {
    updateRoute((prev) => ({ ...prev, src: null }));
  }, [updateRoute]);

  const handleJobDone = React.useCallback(
    async (run: string, model: string, id: string) => {
      await queryClient.invalidateQueries({ queryKey: ["runs"] });
      setViewingMatterId(null);
      updateRoute(() => ({
        mode: "replay",
        item: { run, model, id },
        tab: null,
        src: null,
      }));
    },
    [queryClient, updateRoute]
  );

  const allItems = React.useMemo(
    () => (runsQuery.data ?? []).flatMap((r) => r.items),
    [runsQuery.data]
  );

  const sampleItems = React.useMemo(() => allItems.slice(0, 3), [allItems]);

  const viewingMatter = React.useMemo(
    () => allMatters.find((m) => m.id === viewingMatterId) ?? null,
    [allMatters, viewingMatterId]
  );

  const relatedMatterItems = React.useMemo(() => {
    if (!viewingMatter?.docId) return [];
    return allItems.filter((it) => it.doc === viewingMatter.docId).slice(0, 8);
  }, [viewingMatter, allItems]);

  const item = itemQuery.data;
  const sentTotal = item
    ? Object.values(item.readers).reduce(
        (sum, r) =>
          sum +
          r.rounds.reduce((acc, round) => acc + (round.prompt_chars || 0), 0),
        0
      )
    : 0;
  const memoPct =
    item?.doc_chars && item.doc_chars > 0
      ? ((item.memo.length / item.doc_chars) * 100).toFixed(2)
      : null;

  const activeView: "ask" | "replay" | "matter" | "settings" =
    viewingMatter
      ? "matter"
      : route.mode === "settings"
        ? "settings"
        : route.mode === "replay" && Boolean(route.item)
          ? "replay"
          : "ask";

  return (
    <TooltipProvider delay={200}>
      <div className="flex h-screen w-screen overflow-hidden bg-background text-foreground">
        {/* Left Sidebar */}
        {sidebarOpen && (
          <ChatSidebar
            runs={runsQuery.data ?? []}
            isLoading={runsQuery.isLoading}
            error={runsQuery.error instanceof Error ? runsQuery.error : null}
            activeView={activeView}
            selectedItem={route.item}
            activeMatterId={viewingMatterId}
            clientMatters={clientMatters}
            publicAuthorities={publicAuthorities}
            env={envQuery.data}
            theme={theme}
            onToggleTheme={toggleTheme}
            onOpenSettings={handleOpenSettings}
            onNewResearch={handleNewResearch}
            onOpenNewMatter={() => handleOpenNewMatter()}
            onSelectMatter={handleSelectMatter}
            onSelectItem={handleSelectItem}
            onCollapse={() => setSidebarOpen(false)}
          />
        )}

        {/* Center Workspace */}
        <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
          <ChatHeader
            activeView={activeView}
            item={item}
            activeMatter={viewingMatter}
            sidebarOpen={sidebarOpen}
            onOpenSidebar={() => setSidebarOpen(true)}
            inspectorOpen={inspectorOpen}
            onToggleInspector={() => setInspectorOpen((v) => !v)}
            memoPct={memoPct}
            onOpenEgress={() => handleInspectorViewChange("egress")}
          />

          {activeView === "settings" ? (
            <SettingsView
              env={envQuery.data}
              settings={settings}
              onUpdateSettings={updateSettings}
            />
          ) : activeView === "matter" && viewingMatter ? (
            <MatterDetailView
              matter={viewingMatter}
              relatedItems={relatedMatterItems}
              progress={mapProgress[viewingMatter.id]}
              onAddFiles={addFiles}
              onRemoveFile={removeFile}
              onUpdateMatter={updateMatter}
              onDeleteMatter={handleDeleteMatter}
              onRemap={remapMatter}
              onApprove={approveMatter}
              onDiscardReview={discardReview}
              onStartResearchInMatter={handleStartResearchInMatter}
              onSelectItem={handleSelectItem}
            />
          ) : activeView === "replay" ? (
            <ChatThread
              item={item}
              isLoading={itemQuery.isLoading}
              error={itemQuery.error instanceof Error ? itemQuery.error : null}
              activeReader={activeReader}
              memoPct={memoPct}
              sentTotal={sentTotal}
              onOpenSource={handleOpenSource}
              onOpenMemo={() => handleInspectorViewChange("memo")}
              onOpenEgress={() => handleInspectorViewChange("egress")}
              onNewResearch={handleNewResearch}
            />
          ) : (
            <AskChatView
              env={envQuery.data}
              localModel={settings.localModel}
              clientMatters={clientMatters}
              publicAuthorities={publicAuthorities}
              selectedMatterId={composerMatterId}
              onSelectMatterId={setComposerMatterId}
              onOpenNewMatter={handleOpenNewMatter}
              sampleItems={sampleItems}
              onSelectSample={handleSelectItem}
              onJobDone={handleJobDone}
            />
          )}
        </div>

        {/* Right Inspector Panel */}
        {activeView === "replay" && inspectorOpen && item && (
          <InspectorPanel
            item={item}
            view={inspectorView}
            onViewChange={handleInspectorViewChange}
            sourceKey={route.src}
            onOpenSource={handleOpenSource}
            onCloseSource={handleCloseSource}
            sentTotal={sentTotal}
            memoPct={memoPct}
          />
        )}

        <MatterDialog
          open={matterDialogOpen}
          onOpenChange={setMatterDialogOpen}
          initialFiles={dialogPrefillFiles}
          onCreate={handleCreateMatter}
        />

        <Toaster theme={theme} position="bottom-right" />
      </div>
    </TooltipProvider>
  );
}

export default App;
