import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { useProviders } from "../hooks/useProviders";
import { Plug, CheckCircle, XCircle, Plus, X } from "lucide-react";
import {
  PROVIDER_GROUPS,
  FieldInput,
} from "./SetupWizard";
import type { ProviderDef } from "./SetupWizard";

export default function Providers() {
  const { data: providers, isLoading, error } = useProviders();
  const [adding, setAdding] = useState(false);
  const [selectedProvider, setSelectedProvider] = useState<ProviderDef | null>(null);
  const [formValues, setFormValues] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState(false);

  const handleSave = async () => {
    if (!selectedProvider) return;
    setSaving(true);
    setSaveError(null);
    try {
      await invoke("write_env_file", { entries: formValues });
      setSaveSuccess(true);
      setTimeout(() => {
        setAdding(false);
        setSelectedProvider(null);
        setFormValues({});
        setSaveSuccess(false);
      }, 1500);
    } catch (e) {
      setSaveError(String(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Providers</h1>
        {!adding && (
          <button
            onClick={() => setAdding(true)}
            className="inline-flex items-center gap-2 rounded-lg bg-brand px-3 py-1.5 text-sm font-medium text-white transition-colors hover:bg-brand-dark"
          >
            <Plus className="h-4 w-4" /> Add Provider
          </button>
        )}
      </div>

      {/* Add provider panel */}
      {adding && (
        <div className="rounded-xl border border-gray-800 bg-gray-900 p-6">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-lg font-semibold">
              {selectedProvider ? `${selectedProvider.name} Credentials` : "Select Provider"}
            </h2>
            <button
              onClick={() => {
                setAdding(false);
                setSelectedProvider(null);
                setFormValues({});
                setSaveError(null);
              }}
              className="text-gray-400 hover:text-gray-200"
            >
              <X className="h-5 w-5" />
            </button>
          </div>

          {!selectedProvider && (
            <div className="max-h-[350px] space-y-4 overflow-y-auto pr-1">
              {PROVIDER_GROUPS.map((group) => (
                <div key={group.label}>
                  <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-gray-500">
                    {group.label}
                  </h4>
                  <div className="grid grid-cols-3 gap-2">
                    {group.providers
                      .filter((p) => p.slug !== "demo")
                      .map((p) => (
                        <button
                          key={p.slug}
                          onClick={() => {
                            setSelectedProvider(p);
                            const defaults: Record<string, string> = {};
                            for (const f of p.fields) {
                              if (f.default) defaults[f.key] = f.default;
                            }
                            setFormValues(defaults);
                          }}
                          className="rounded-lg border border-gray-700 px-3 py-2 text-left text-sm text-gray-300 transition-colors hover:border-gray-600 hover:bg-gray-800/50"
                        >
                          {p.name}
                        </button>
                      ))}
                  </div>
                </div>
              ))}
            </div>
          )}

          {selectedProvider && (
            <div className="space-y-4">
              {selectedProvider.fields.map((field) => (
                <FieldInput
                  key={field.key}
                  field={field}
                  value={formValues[field.key] ?? field.default ?? ""}
                  onChange={(v) => setFormValues((prev) => ({ ...prev, [field.key]: v }))}
                />
              ))}

              {saveError && (
                <p className="text-sm text-danger">{saveError}</p>
              )}
              {saveSuccess && (
                <p className="text-sm text-success">Saved! Restart services to apply.</p>
              )}

              <div className="flex items-center gap-3 pt-2">
                <button
                  onClick={() => {
                    setSelectedProvider(null);
                    setFormValues({});
                  }}
                  className="text-sm text-gray-400 hover:text-gray-200"
                >
                  Back
                </button>
                <button
                  onClick={handleSave}
                  disabled={saving}
                  className="rounded-lg bg-brand px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-brand-dark disabled:opacity-50"
                >
                  {saving ? "Saving..." : "Save Credentials"}
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {isLoading && <p className="text-sm text-gray-400">Loading...</p>}
      {error && <p className="text-sm text-danger">Error: {String(error)}</p>}

      {providers && providers.length === 0 && !adding && (
        <p className="text-sm text-gray-500">
          No providers configured. Click "Add Provider" or run the setup wizard.
        </p>
      )}

      {providers && providers.length > 0 && (
        <div className="grid gap-4 sm:grid-cols-2">
          {providers.map((p) => (
            <div
              key={p.id}
              className="rounded-xl border border-gray-800 bg-gray-900 p-5"
            >
              <div className="mb-3 flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-gray-800">
                    <Plug className="h-4 w-4 text-gray-400" />
                  </div>
                  <div>
                    <h3 className="font-semibold capitalize">{p.type}</h3>
                    <p className="text-xs text-gray-500">
                      {p.otp_pending ? "OTP pending" : p.authenticated ? "Connected" : "Not connected"}
                    </p>
                  </div>
                </div>
                {p.authenticated ? (
                  <CheckCircle className="h-5 w-5 text-success" />
                ) : (
                  <XCircle className="h-5 w-5 text-danger" />
                )}
              </div>

              <div className="text-xs text-gray-500">
                {p.vehicle_count} vehicle{p.vehicle_count !== 1 ? "s" : ""}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
