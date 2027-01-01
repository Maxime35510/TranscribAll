import { FolderOpen } from "lucide-react";
import { useState } from "react";
import { api } from "../lib/api";
import { Button, Input, useFeedback } from "./ui";

export function ExportFolder({ value, onChange, label = "Export folder" }: {
  value: string; onChange: (value: string) => void; label?: string;
}) {
  const { attempt } = useFeedback();
  const [picking, setPicking] = useState(false);
  async function pick() {
    setPicking(true);
    await attempt(async () => {
      const result = await api.post<{ folder: string }>("/exports/pick");
      if (result.folder) onChange(result.folder);
    });
    setPicking(false);
  }
  return (
    <div className="min-w-0">
      <div className="flex items-end gap-2">
        <label className="min-w-0 flex-1">
          <span className="mb-1 block font-medium">{label}</span>
          <Input className="w-full" placeholder="Enter a local folder path" value={value} disabled={picking}
            maxLength={1024} onChange={(e) => onChange(e.target.value)} />
        </label>
        <Button onClick={pick} disabled={picking}><FolderOpen size={15} /> {picking ? "Choosing…" : "Browse"}</Button>
      </div>
    </div>
  );
}
