import { useEffect, useState } from "react";
import { createApiKey, fetchApiKeys, revokeApiKey } from "../api/client";
import type { ApiKey } from "../api/types";

export function ApiKeysPanel({ onClose }: { onClose: () => void }) {
  const [keys, setKeys] = useState<ApiKey[]>([]);
  const [name, setName] = useState("");
  const [createdKey, setCreatedKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      setKeys(await fetchApiKeys());
    } catch {
      setKeys([]);
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function create() {
    if (!name.trim()) return;
    setError(null);
    try {
      const k = await createApiKey(name.trim());
      setCreatedKey(k.key);
      setName("");
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Ошибка");
    }
  }

  async function revoke(id: number) {
    await revokeApiKey(id);
    load();
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b border-slate-200 p-4">
        <h2 className="text-sm font-semibold text-slate-900">Ключи устройств</h2>
        <button onClick={onClose} className="text-sm text-slate-400 hover:text-slate-600">
          ✕
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-4">
        {createdKey && (
          <div className="mb-4 rounded-lg border border-amber-300 bg-amber-50 p-3">
            <p className="text-xs font-medium text-amber-800">
              Сохраните ключ — он показывается только один раз:
            </p>
            <code className="mt-1 block break-all text-xs text-amber-900">{createdKey}</code>
            <button
              onClick={() => setCreatedKey(null)}
              className="mt-2 text-xs text-amber-700 underline"
            >
              Понятно
            </button>
          </div>
        )}

        <div className="flex gap-2">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Название (напр. «телефон»)"
            className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-indigo-500"
          />
          <button
            onClick={create}
            className="rounded-lg bg-indigo-600 px-3 py-2 text-sm text-white hover:bg-indigo-700"
          >
            Создать
          </button>
        </div>
        {error && <p className="mt-2 text-xs text-red-600">{error}</p>}

        <ul className="mt-4 space-y-2">
          {keys.map((k) => (
            <li
              key={k.id}
              className="flex items-center justify-between rounded-lg border border-slate-200 p-3"
            >
              <div>
                <p className="text-sm font-medium text-slate-800">{k.name}</p>
                <p className="text-xs text-slate-400">
                  {k.key_prefix}… · {k.is_revoked ? "отозван" : "активен"}
                </p>
              </div>
              {!k.is_revoked && (
                <button
                  onClick={() => revoke(k.id)}
                  className="text-xs text-red-500 hover:underline"
                >
                  Отозвать
                </button>
              )}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
