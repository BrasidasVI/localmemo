import * as React from "react";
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
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import type { Matter } from "@/lib/matters";

const message = (e: unknown, fallback: string) => (e instanceof Error && e.message ? e.message : fallback);

export function RenameMatterDialog({
  matter,
  onClose,
  onRename,
}: {
  matter: Matter | null;
  onClose: () => void;
  onRename: (id: string, name: string) => Promise<unknown>;
}) {
  const [name, setName] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  React.useEffect(() => {
    if (matter) setName(matter.name);
  }, [matter]);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!matter || !name.trim() || saving) return;
    setSaving(true);
    try {
      if (name.trim() !== matter.name) await onRename(matter.id, name.trim());
      onClose();
    } catch (err) {
      toast.error(message(err, "Could not rename the matter."));
    } finally {
      setSaving(false);
    }
  };
  return (
    <Dialog open={matter !== null} onOpenChange={(open) => !open && !saving && onClose()}>
      <DialogContent className="sm:max-w-sm">
        <form onSubmit={submit} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>Rename matter</DialogTitle>
            <DialogDescription>
              The file of your answers is renamed with it. The matter does not need mapping again.
            </DialogDescription>
          </DialogHeader>
          <Field>
            <FieldLabel htmlFor="rename-matter">Matter name</FieldLabel>
            <Input
              id="rename-matter"
              value={name}
              maxLength={200}
              autoFocus
              disabled={saving}
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose} disabled={saving}>
              Cancel
            </Button>
            <Button type="submit" disabled={saving || !name.trim()}>
              Rename
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function DeleteMatterDialog({
  matter,
  onClose,
  onDelete,
}: {
  matter: Matter | null;
  onClose: () => void;
  onDelete: (id: string) => Promise<void>;
}) {
  const [deleting, setDeleting] = React.useState(false);
  const files = matter?.files.length ?? 0;
  const remove = async () => {
    if (!matter) return;
    setDeleting(true);
    try {
      await onDelete(matter.id);
      toast.success(`Deleted "${matter.name}" and its local files.`);
      onClose();
    } catch (err) {
      toast.error(message(err, "Could not delete the matter."));
    } finally {
      setDeleting(false);
    }
  };
  return (
    <Dialog open={matter !== null} onOpenChange={(open) => !open && !deleting && onClose()}>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>Delete this matter?</DialogTitle>
          <DialogDescription>
            &ldquo;{matter?.name}&rdquo;, its {files} file{files === 1 ? "" : "s"}, your answers, the redaction table
            and the map will be removed from this machine. Research memos about it stay in Recents. This cannot be
            undone.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button type="button" variant="ghost" onClick={onClose} disabled={deleting}>
            Cancel
          </Button>
          <Button type="button" variant="destructive" onClick={() => void remove()} disabled={deleting}>
            Delete matter
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
