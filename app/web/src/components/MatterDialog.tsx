import * as React from "react";
import {
  FileTextIcon,
  FolderPlusIcon,
  LockIcon,
  UploadIcon,
  XIcon,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { formatBytes, type Matter } from "@/lib/matters";

interface MatterDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialFiles?: File[];
  onCreate: (input: {
    name: string;
    matterNumber?: string;
    files: File[];
  }) => Matter;
}

export function MatterDialog({
  open,
  onOpenChange,
  initialFiles,
  onCreate,
}: MatterDialogProps) {
  const [name, setName] = React.useState("");
  const [matterNumber, setMatterNumber] = React.useState("");
  const [files, setFiles] = React.useState<File[]>([]);
  const fileInputRef = React.useRef<HTMLInputElement | null>(null);

  React.useEffect(() => {
    if (open) {
      setName("");
      setMatterNumber("");
      setFiles(initialFiles ?? []);
    }
  }, [open, initialFiles]);

  const handleFilePick = (e: React.ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(e.target.files ?? []);
    if (picked.length > 0) {
      setFiles((prev) => [...prev, ...picked]);
    }
    e.target.value = "";
  };

  const handleRemoveFile = (index: number) => {
    setFiles((prev) => prev.filter((_, i) => i !== index));
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      toast.error("Enter a matter name.");
      return;
    }
    const created = onCreate({
      name: name.trim(),
      matterNumber: matterNumber.trim() || undefined,
      files,
    });
    toast.success(
      `Created matter "${created.name}" (${files.length} file${files.length === 1 ? "" : "s"} queued for mapping)`
    );
    onOpenChange(false);
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <FolderPlusIcon className="size-4 text-muted-foreground" />
            New client matter
          </DialogTitle>
          <DialogDescription>
            Group a client&apos;s case files into one matter so Savant maps all
            provisions and cross-references once. Adding files later triggers a
            single re-map.
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          <FieldGroup>
            <Field>
              <FieldLabel htmlFor="matter-name">Matter name</FieldLabel>
              <Input
                id="matter-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Acme Supply Agreement — 2026 Renewal"
                required
                autoFocus
              />
            </Field>

            <Field>
              <FieldLabel htmlFor="matter-number">
                Matter number <span className="text-muted-foreground">(optional)</span>
              </FieldLabel>
              <Input
                id="matter-number"
                value={matterNumber}
                onChange={(e) => setMatterNumber(e.target.value)}
                placeholder="e.g. 2026-0412"
                className="font-mono text-xs"
              />
            </Field>

            <Field>
              <FieldLabel>Case files</FieldLabel>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept=".pdf,.txt,.md,.docx,.xml,.html"
                onChange={handleFilePick}
                className="hidden"
              />
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="flex cursor-pointer flex-col items-center justify-center gap-1.5 rounded-lg border border-dashed border-border bg-muted/30 px-4 py-4 text-center transition-colors hover:border-ring hover:bg-muted/50"
              >
                <UploadIcon className="size-4 text-muted-foreground" />
                <span className="text-xs font-medium text-foreground">
                  Import contracts, pleadings, discovery, or statutes
                </span>
                <span className="text-[11px] text-muted-foreground">
                  PDF, DOCX, TXT, MD, XML · Redacted locally before mapping
                </span>
              </button>

              {files.length > 0 && (
                <ul className="mt-2 flex max-h-32 flex-col gap-1 overflow-y-auto">
                  {files.map((f, idx) => (
                    <li
                      key={`${f.name}-${idx}`}
                      className="flex items-center justify-between gap-2 rounded-md border border-border bg-card px-2.5 py-1.5 text-xs"
                    >
                      <span className="flex min-w-0 items-center gap-1.5">
                        <FileTextIcon className="size-3.5 shrink-0 text-muted-foreground" />
                        <span className="truncate text-foreground">{f.name}</span>
                        <span className="shrink-0 font-mono text-[10px] text-muted-foreground">
                          {formatBytes(f.size)}
                        </span>
                      </span>
                      <button
                        type="button"
                        onClick={() => handleRemoveFile(idx)}
                        aria-label={`Remove ${f.name}`}
                        className="cursor-pointer rounded p-0.5 text-muted-foreground hover:text-foreground"
                      >
                        <XIcon className="size-3" />
                      </button>
                    </li>
                  ))}
                </ul>
              )}

              <FieldDescription className="flex items-center gap-1.5 pt-1 text-[11px]">
                <LockIcon className="size-3 shrink-0 text-local" />
                Private names, amounts, and identifiers are redacted on this
                machine before Savant builds the map.
              </FieldDescription>
            </Field>
          </FieldGroup>

          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              onClick={() => onOpenChange(false)}
            >
              Cancel
            </Button>
            <Button type="submit">Create matter</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
