import { useEffect, useState } from "react";
import { fetchMe, getAccessToken } from "./api/client";
import type { User } from "./api/types";
import { Auth } from "./components/Auth";
import { Chat } from "./components/Chat";

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      if (!getAccessToken()) {
        setLoading(false);
        return;
      }
      try {
        setUser(await fetchMe());
      } catch {
        /* невалидный токен — покажем форму входа */
      }
      setLoading(false);
    })();
  }, []);

  if (loading) {
    return (
      <div className="flex h-screen items-center justify-center text-slate-400">
        Загрузка…
      </div>
    );
  }

  if (!user) return <Auth onLogin={setUser} />;
  return <Chat user={user} onLogout={() => setUser(null)} />;
}
