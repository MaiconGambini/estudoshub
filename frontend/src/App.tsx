import { useCallback, useEffect, useRef, useState } from "react";
import { HubView } from "./views/HubView";
import { StudyRoomView } from "./views/StudyRoomView";
import { Toast } from "./components/Toast";

function readSlugFromHash(): string | null {
  const hash = window.location.hash;
  const match = hash.match(/^#\/study\/(.+)$/);
  return match ? decodeURIComponent(match[1]) : null;
}

export function App() {
  const [activeSlug, setActiveSlug] = useState<string | null>(() => readSlugFromHash());
  const [toastMsg, setToastMsg] = useState<string | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  useEffect(() => {
    const onHashChange = () => setActiveSlug(readSlugFromHash());
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const showToast = useCallback((msg: string) => {
    setToastMsg(msg);
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    toastTimerRef.current = window.setTimeout(() => {
      setToastMsg(null);
    }, 2400);
  }, []);

  const openStudy = useCallback((slug: string) => {
    window.location.hash = `#/study/${encodeURIComponent(slug)}`;
    setActiveSlug(slug);
  }, []);

  const backToHub = useCallback(() => {
    window.location.hash = "#/";
    setActiveSlug(null);
  }, []);

  return (
    <>
      {activeSlug ? (
        <StudyRoomView
          key={activeSlug}
          slug={activeSlug}
          onBackToHub={backToHub}
          onToast={showToast}
        />
      ) : (
        <HubView onOpenStudy={openStudy} onToast={showToast} />
      )}
      <Toast message={toastMsg} />
    </>
  );
}

export default App;
